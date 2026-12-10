import numpy as np
from collections import deque
import heapq

# ---------- общая подготовка: N-мерная сетка -> плоские индексы ----------
def neighbor_offsets(shape):
    """Смещения 4-связности (2D) / 6-связности (3D) в плоских индексах (C-order)."""
    strides = np.cumprod((shape[1:] + (1,))[::-1])[::-1]  # (ny*nz, nz, 1)
    offs = []
    for s in strides:
        offs += [int(s), -int(s)]
    return strides, offs

def pad_blocked(blocked):
    """Обнести сетку стеной толщиной 1: тогда соседи по плоскому индексу не 'перескакивают' через край."""
    return np.pad(blocked, 1, constant_values=True)

def bfs(blocked, sources):
    """Multi-source BFS. blocked: bool ndarray (2D/3D), True = стена.
    sources: список кортежей координат. Возвращает dist (int32, -1 = недостижимо) и parent (плоские индексы в padded)."""
    b = pad_blocked(blocked)
    shape = b.shape
    _, offs = neighbor_offsets(shape)
    free = ~b.ravel()
    dist = np.full(b.size, -1, np.int32)
    parent = np.full(b.size, -1, np.int64)
    q = deque()
    for s in sources:
        i = np.ravel_multi_index(tuple(c + 1 for c in s), shape)
        if free[i] and dist[i] < 0:
            dist[i] = 0; q.append(i)
    while q:
        u = q.popleft(); du = dist[u] + 1
        for o in offs:
            v = u + o
            if free[v] and dist[v] < 0:
                dist[v] = du; parent[v] = u; q.append(v)
    crop = tuple(slice(1, -1) for _ in shape)
    return dist.reshape(shape)[crop], parent, shape

def path_from_parent(parent, shape, target):
    """Путь от источника до target (координаты без паддинга), включая оба конца."""
    i = np.ravel_multi_index(tuple(c + 1 for c in target), shape)
    out = []
    while i >= 0:
        out.append(tuple(int(c) - 1 for c in np.unravel_index(i, shape)))
        i = parent[i]
    return out[::-1]

def astar(cost, start, goal):
    """A* на сетке со стоимостью входа в клетку. cost: float ndarray (2D/3D), np.inf = стена, >=1 иначе.
    Эвристика: манхэттен * min(cost) — допустимая. Возвращает список координат или None."""
    c = np.pad(cost.astype(np.float64), 1, constant_values=np.inf)
    shape = c.shape
    _, offs = neighbor_offsets(shape)
    cf = c.ravel()
    cmin = float(np.min(cost[np.isfinite(cost)]))
    g_goal = np.array(goal) + 1
    def h(i):
        return cmin * int(np.abs(np.array(np.unravel_index(i, shape)) - g_goal).sum())
    s = int(np.ravel_multi_index(tuple(np.array(start) + 1), shape))
    t = int(np.ravel_multi_index(tuple(g_goal), shape))
    g = {s: 0.0}; parent = {s: -1}
    pq = [(h(s), 0.0, s)]
    while pq:
        f, gu, u = heapq.heappop(pq)
        if u == t:
            out = []
            while u >= 0:
                out.append(tuple(int(x) - 1 for x in np.unravel_index(u, shape))); u = parent[u]
            return out[::-1]
        if gu > g[u]:
            continue
        for o in offs:
            v = u + o
            w = cf[v]
            if w == np.inf:
                continue
            gv = gu + w
            if gv < g.get(v, np.inf):
                g[v] = gv; parent[v] = u
                heapq.heappush(pq, (gv + h(v), gv, v))
    return None

def bfs01(cost01, source):
    """0-1 BFS: cost01 — int ndarray, 0/1 = стоимость входа, -1 = стена."""
    c = np.pad(cost01, 1, constant_values=-1)
    shape = c.shape
    _, offs = neighbor_offsets(shape)
    cf = c.ravel()
    dist = np.full(c.size, np.iinfo(np.int32).max, np.int64)
    s = np.ravel_multi_index(tuple(x + 1 for x in source), shape)
    dist[s] = 0
    dq = deque([s])
    while dq:
        u = dq.popleft()
        for o in offs:
            v = u + o; w = cf[v]
            if w < 0: continue
            nd = dist[u] + w
            if nd < dist[v]:
                dist[v] = nd
                (dq.appendleft if w == 0 else dq.append)(v)
    crop = tuple(slice(1, -1) for _ in shape)
    return dist.reshape(shape)[crop]

def voronoi(blocked, my_sources, enemy_sources):
    """Territory: клетки, куда мы приходим строго раньше врага. Возвращает (мои, чужие, ничьи)."""
    dm, _, _ = bfs(blocked, my_sources)
    de, _, _ = bfs(blocked, enemy_sources)
    dm = np.where(dm < 0, 10**9, dm); de = np.where(de < 0, 10**9, de)
    reach = (dm < 10**9) | (de < 10**9)
    mine = (dm < de) & reach; theirs = (de < dm) & reach
    return int(mine.sum()), int(theirs.sum()), int(((dm == de) & reach).sum())

if __name__ == "__main__":
    import time
    rng = np.random.default_rng(0)
    g2 = rng.random((300, 300)) < 0.2; g2[0, 0] = g2[299, 299] = False
    t = time.perf_counter(); d, par, sh = bfs(g2, [(0, 0)]); print("bfs 300x300 ms", round((time.perf_counter()-t)*1e3, 1), "dist", d[299, 299])
    if d[299, 299] > 0:
        p = path_from_parent(par, sh, (299, 299)); assert p[0] == (0, 0) and p[-1] == (299, 299) and len(p) == d[299, 299] + 1
    cost = np.where(g2, np.inf, 1.0)
    t = time.perf_counter(); p2 = astar(cost, (0, 0), (299, 299)); print("astar ms", round((time.perf_counter()-t)*1e3, 1), "len", len(p2) if p2 else None)
    assert p2 is None or len(p2) == d[299, 299] + 1
    g3 = rng.random((40, 40, 40)) < 0.2; g3[0, 0, 0] = g3[39, 39, 39] = False
    t = time.perf_counter(); d3, _, _ = bfs(g3, [(0, 0, 0)]); print("bfs 40^3 ms", round((time.perf_counter()-t)*1e3, 1), d3[39, 39, 39])
    p3 = astar(np.where(g3, np.inf, 1.0), (0, 0, 0), (39, 39, 39)); assert p3 is None or len(p3) == d3[39, 39, 39] + 1
    c01 = np.where(g2, -1, (rng.random((300, 300)) < 0.5).astype(int))
    t = time.perf_counter(); d01 = bfs01(c01, (0, 0)); print("0-1 bfs ms", round((time.perf_counter()-t)*1e3, 1), d01[299, 299])
    print("voronoi", voronoi(g2, [(0, 0)], [(299, 299)]))
