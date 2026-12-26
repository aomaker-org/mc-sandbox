#!/usr/bin/env python3
"""Minimal pure-stdlib Minecraft Anvil (.mca) region shifter."""
import os
import re
import struct
import sys
import zlib

# NBT tag types
TAG_END, TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG = 0, 1, 2, 3, 4
TAG_FLOAT, TAG_DOUBLE, TAG_BYTE_ARRAY, TAG_STRING = 5, 6, 7, 8
TAG_LIST, TAG_COMPOUND, TAG_INT_ARRAY, TAG_LONG_ARRAY = 9, 10, 11, 12


class Buf:
    def __init__(self, data: bytes):
        self.d = data
        self.i = 0

    def read(self, n: int) -> bytes:
        b = self.d[self.i : self.i + n]
        self.i += n
        return b

    def u8(self): return self.read(1)[0]
    def i16(self): return struct.unpack(">h", self.read(2))[0]
    def u16(self): return struct.unpack(">H", self.read(2))[0]
    def i32(self): return struct.unpack(">i", self.read(4))[0]
    def i64(self): return struct.unpack(">q", self.read(8))[0]
    def f32(self): return struct.unpack(">f", self.read(4))[0]
    def f64(self): return struct.unpack(">d", self.read(8))[0]


def read_payload(b: Buf, t: int):
    if t == TAG_BYTE: return b.read(1)
    if t == TAG_SHORT: return b.read(2)
    if t == TAG_INT: return b.i32()
    if t == TAG_LONG: return b.read(8)
    if t == TAG_FLOAT: return b.read(4)
    if t == TAG_DOUBLE: return b.f64()
    if t == TAG_BYTE_ARRAY:
        n = b.i32()
        return b.read(n)
    if t == TAG_STRING:
        n = b.u16()
        return b.read(n)
    if t == TAG_LIST:
        et = b.u8()
        n = b.i32()
        return (et, [read_payload(b, et) for _ in range(n)])
    if t == TAG_COMPOUND:
        out = []
        while True:
            et = b.u8()
            if et == TAG_END:
                break
            nl = b.u16()
            name = b.read(nl)
            out.append((et, name, read_payload(b, et)))
        return out
    if t == TAG_INT_ARRAY:
        n = b.i32()
        return b.read(4 * n)
    if t == TAG_LONG_ARRAY:
        n = b.i32()
        return b.read(8 * n)
    raise ValueError(f"Unknown NBT tag {t}")


def write_payload(out: bytearray, t: int, val):
    if t in (TAG_BYTE, TAG_SHORT, TAG_LONG, TAG_FLOAT):
        out.extend(val)
    elif t == TAG_INT:
        out.extend(struct.pack(">i", val))
    elif t == TAG_DOUBLE:
        out.extend(struct.pack(">d", val))
    elif t == TAG_BYTE_ARRAY:
        out.extend(struct.pack(">i", len(val)))
        out.extend(val)
    elif t == TAG_STRING:
        out.extend(struct.pack(">H", len(val)))
        out.extend(val)
    elif t == TAG_LIST:
        et, items = val
        out.append(et)
        out.extend(struct.pack(">i", len(items)))
        for item in items:
            write_payload(out, et, item)
    elif t == TAG_COMPOUND:
        for et, name, p in val:
            out.append(et)
            out.extend(struct.pack(">H", len(name)))
            out.extend(name)
            write_payload(out, et, p)
        out.append(TAG_END)
    elif t == TAG_INT_ARRAY:
        out.extend(struct.pack(">i", len(val) // 4))
        out.extend(val)
    elif t == TAG_LONG_ARRAY:
        out.extend(struct.pack(">i", len(val) // 8))
        out.extend(val)
    else:
        raise ValueError(f"Unknown NBT tag {t}")


def shift_compound_xyz(items, dx_b: int, dz_b: int):
    new_items = []
    for t, name, val in items:
        if name == b"x" and t == TAG_INT:
            val += dx_b
        elif name == b"z" and t == TAG_INT:
            val += dz_b
        elif name == b"Pos" and t == TAG_LIST and val[0] == TAG_DOUBLE and len(val[1]) == 3:
            val = (TAG_DOUBLE, [val[1][0] + dx_b, val[1][1], val[1][2] + dz_b])
        new_items.append((t, name, val))
    return new_items


def shift_chunk_nbt(raw: bytes, dx_c: int, dz_c: int) -> bytes:
    dx_b = dx_c * 16
    dz_b = dz_c * 16
    b = Buf(raw)
    rt = b.u8()
    assert rt == TAG_COMPOUND
    rname = b.read(b.u16())
    items = read_payload(b, TAG_COMPOUND)

    new_items = []
    for t, name, val in items:
        if name == b"xPos" and t == TAG_INT:
            val += dx_c
        elif name == b"zPos" and t == TAG_INT:
            val += dz_c
        elif name in (b"block_entities", b"entities", b"block_ticks", b"fluid_ticks") and t == TAG_LIST and val[0] == TAG_COMPOUND:
            val = (TAG_COMPOUND, [shift_compound_xyz(c, dx_b, dz_b) for c in val[1]])
        new_items.append((t, name, val))

    out = bytearray()
    out.append(TAG_COMPOUND)
    out.extend(struct.pack(">H", len(rname)))
    out.extend(rname)
    write_payload(out, TAG_COMPOUND, new_items)
    return bytes(out)


def shift_mca(src_path: str, dst_path: str, dx_reg: int, dz_reg: int) -> int:
    data = open(src_path, "rb").read()
    if len(data) < 8192:
        return 0
    dx_c = dx_reg * 32
    dz_c = dz_reg * 32
    locations = bytearray(4096)
    timestamps = data[4096:8192]
    body = bytearray()
    next_sector = 2
    chunks = 0

    for i in range(1024):
        entry = struct.unpack(">I", data[i * 4 : i * 4 + 4])[0]
        if entry == 0:
            continue
        offset = entry >> 8
        sectors = entry & 0xFF
        if offset < 2 or sectors == 0:
            continue
        pos = offset * 4096
        clen = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4]
        if ctype != 2:
            raise ValueError(f"Unsupported compression type {ctype} in {src_path}")
        raw = zlib.decompress(data[pos + 5 : pos + 4 + clen])
        shifted = shift_chunk_nbt(raw, dx_c, dz_c)
        comp = zlib.compress(shifted)
        payload = struct.pack(">IB", len(comp) + 1, 2) + comp
        pad = (4096 - (len(payload) % 4096)) % 4096
        n_sec = (len(payload) + pad) // 4096
        if n_sec > 255:
            raise ValueError(f"Chunk too large ({n_sec} sectors)")
        body.extend(payload)
        body.extend(b"\x00" * pad)
        struct.pack_into(">I", locations, i * 4, (next_sector << 8) | n_sec)
        next_sector += n_sec
        chunks += 1

    with open(dst_path, "wb") as f:
        f.write(locations)
        f.write(timestamps)
        f.write(body)
    return chunks


def main():
    src_dir, dst_dir, dx_s, dz_s = sys.argv[1:5]
    dx_reg, dz_reg = int(dx_s), int(dz_s)
    os.makedirs(dst_dir, exist_ok=True)
    pat = re.compile(r"^r\.(-?\d+)\.(-?\d+)\.mca$")
    total = 0
    for fn in sorted(os.listdir(src_dir)):
        m = pat.match(fn)
        if not m:
            continue
        rx, rz = int(m.group(1)), int(m.group(2))
        dst_fn = f"r.{rx + dx_reg}.{rz + dz_reg}.mca"
        src_p = os.path.join(src_dir, fn)
        dst_p = os.path.join(dst_dir, dst_fn)
        n = shift_mca(src_p, dst_p, dx_reg, dz_reg)
        print(f"{fn} -> {dst_fn} ({n} chunks)")
        total += n
    print(f"DONE: {total} total chunks shifted by ({dx_reg}, {dz_reg}) regions ({dx_reg*512}, {dz_reg*512} blocks)")


if __name__ == "__main__":
    main()
