# Path: docs/minecraft_pathfinder_python_port.md
# Architectural Investigation: Porting mineflayer-pathfinder to Native Python

This document details the components and requirements necessary to port the
Node.js-based `mineflayer-pathfinder` engine to native Python.

---

## 🗺️ Pathfinder Core Architecture

A complete pathfinder for Minecraft requires three main architectural layers:

```mermaid
graph TD
    A[A* Search Algorithm] --> B[3D Movement Cost Generator]
    B --> C[Minecraft World State & Physics Engine]
    C -->|Block Queries / Physics Tick| D[Minecraft Client API]
```

### 1. The Search Engine (A* Algorithm)
*   **Data Structures**: A priority queue (`heapq` in Python) sorted by $f(n) = g(n) + h(n)$, where $g(n)$ is the actual cost to reach a block, and $h(n)$ is the heuristic distance to the goal.
*   **Heuristics**: Typically calculated using 3D Euclidean distance or Manhattan distance to direct the search toward the destination.
*   **Thread Safety**: To prevent blocking the main Python asyncio loop, the path search execution should run asynchronously or inside a thread pool (`asyncio.to_thread`).

---

## 🛠️ Porting the Movements Class (The Core Challenge)

The `Movements` class calculates valid neighboring positions from a given node. It checks Minecraft-specific bounding boxes and block states.

### Key Movement Types to Model:
1.  **Standard Walk**: Checks if the block at $Y-1$ is solid, and blocks at $Y$ and $Y+1$ are air.
2.  **Jumps**: Allow jumping $+1$ block up if the space above is clear.
3.  **Falls**: Allow dropping down up to 4 blocks (safe distance before fall damage is incurred).
4.  **Diagonals**: Requires checking that adjacent blocks are clear to prevent clipping into corners.
5.  **Liquids**: Walking through water has high cost multipliers (`liquidCost = 100`).
6.  **Destructive Actions (Digging)**: Adds a cost penalty equal to the time it takes to break blocks (checks tool in inventory).
7.  **Placing Blocks (Scaffolding)**: Adds the cost of placing a block to step upward or bridge gaps.

### Bounding Box Check Logic (Python Prototype):
```python
def is_walkable(world, pos):
    # Check if we can stand here (1x2x1 air column over solid block)
    below = world.get_block(pos.x, pos.y - 1, pos.z)
    feet = world.get_block(pos.x, pos.y, pos.z)
    head = world.get_block(pos.x, pos.y + 1, pos.z)
    
    if not below.is_solid:
        return False
    if feet.is_solid or head.is_solid:
        return False
    return True
```

---

## ⚡ Simplified Python Pathfinder Implementation

Below is a prototype of a 3D A* Pathfinder in Python that could replace the JavaScript counterpart for basic navigation:

```python
import heapq
import math

class Vec3:
    def __init__(self, x, y, z):
        self.x = int(x)
        self.y = int(y)
        self.z = int(z)
        
    def __eq__(self, other):
        return self.x == other.x and self.y == other.y and self.z == other.z
        
    def __lt__(self, other):
        return False  # Necessary for heapq ties
        
    def __hash__(self):
        return hash((self.x, self.y, self.z))
        
    def distance(self, other):
        return math.sqrt((self.x - other.x)**2 + (self.y - other.y)**2 + (self.z - other.z)**2)

def reconstruct_path(came_from, current):
    path = [current]
    while current in came_from:
        current = came_from[current]
        path.append(current)
    path.reverse()
    return path

async def plan_path(world, start, goal):
    open_set = []
    heapq.heappush(open_set, (0, start))
    came_from = {}
    
    g_score = {start: 0}
    f_score = {start: start.distance(goal)}
    
    while open_set:
        _, current = heapq.heappop(open_set)
        
        if current.distance(goal) < 2.0:  # Goal reached
            return reconstruct_path(came_from, current)
            
        # Get valid 3D movements
        neighbors = []
        # Checks 6-axis cardinal movements
        for dx, dy, dz in [(1,0,0), (-1,0,0), (0,0,1), (0,0,-1), (0,1,0), (0,-1,0)]:
            candidate = Vec3(current.x + dx, current.y + dy, current.z + dz)
            if is_walkable(world, candidate):
                neighbors.append(candidate)
                
        for neighbor in neighbors:
            tentative_g = g_score[current] + current.distance(neighbor)
            if neighbor not in g_score or tentative_g < g_score[neighbor]:
                came_from[neighbor] = current
                g_score[neighbor] = tentative_g
                f_score[neighbor] = tentative_g + neighbor.distance(goal)
                heapq.heappush(open_set, (f_score[neighbor], neighbor))
                
    return None  # Path not found
```

---

## 📈 Roadmap to complete JavaScript Removal

To replace JavaScript entirely, we must implement these steps:

1.  **Replace Mineflayer with Quarry/SpockBot**: Re-write network socket handling to decode Minecraft protocol packets directly in Python.
2.  **State Representation**: Store chunk and block data in a fast memory cache.
3.  **Physics Engine**: Model gravity, bounding box collisions, and deceleration natively in Python.
4.  **Integrate Pathfinder**: Run the A* pathfinder over the custom memory cache and dispatch movement packets sequentially to the server.

<!-- end of file: docs/minecraft_pathfinder_python_port.md -->
