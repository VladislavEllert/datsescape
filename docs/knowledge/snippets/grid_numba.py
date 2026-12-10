import numpy as np, time
from collections import deque
from numba import njit

def bfs_list(blocked, sources):
    """То же, что bfs, но горячий цикл на python-списках (в ~3-5 раз быстрее numpy-скаляров)."""
    b = np.pad(blocked, 1, constant_values=True); shape = b.shape
    strides = [int(s) // b.itemsize for s in b.strides]
    offs = [d * s for s in strides for d in (1, -1)]
    free = (~b.ravel()).tolist(); dist = [-1] * b.size
    q = deque()
    for s in sources:
        i = int(np.ravel_multi_index(tuple(c + 1 for c in s), shape))
        if free[i] and dist[i] < 0: dist[i] = 0; q.append(i)
    while q:
        u = q.popleft(); du = dist[u] + 1
        for o in offs:
            v = u + o
            if free[v] and dist[v] < 0:
                dist[v] = du; q.append(v)
    return np.array(dist, np.int32).reshape(shape)[tuple(slice(1, -1) for _ in shape)]

@njit  # cache=True ускорит повторный запуск, но пишет __pycache__ рядом с файлом
def _bfs_nb(free, offs, srcs, dist, parent):
    q = np.empty(free.size, np.int64); head = 0; tail = 0
    for s in srcs:
        if free[s] and dist[s] < 0:
            dist[s] = 0; q[tail] = s; tail += 1
    while head < tail:
        u = q[head]; head += 1
        for o in offs:
            v = u + o
            if free[v] and dist[v] < 0:
                dist[v] = dist[u] + 1; parent[v] = u; q[tail] = v; tail += 1

def bfs_numba(blocked, sources):
    b = np.pad(blocked, 1, constant_values=True); shape = b.shape
    strides = [s // b.itemsize for s in b.strides]
    offs = np.array([d * s for s in strides for d in (1, -1)], np.int64)
    srcs = np.array([np.ravel_multi_index(tuple(c + 1 for c in s), shape) for s in sources], np.int64)
    dist = np.full(b.size, -1, np.int32); parent = np.full(b.size, -1, np.int64)
    _bfs_nb(~b.ravel(), offs, srcs, dist, parent)
    return dist.reshape(shape)[tuple(slice(1, -1) for _ in shape)], parent, shape

if __name__ == "__main__":
    import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from grid import bfs
    rng = np.random.default_rng(0)
    for shp in [(300, 300), (100, 100, 100)]:
        g = rng.random(shp) < 0.2; g[(0,)*len(shp)] = False
        src = [(0,)*len(shp)]
        t = time.perf_counter(); a = bfs_list(g, src); t1 = time.perf_counter() - t
        bfs_numba(g, src); t = time.perf_counter(); c, _, _ = bfs_numba(g, src); t2 = time.perf_counter() - t
        ref, _, _ = bfs(g, src) if g.size < 200000 else (c, 0, 0)
        assert (a == c).all() and (ref == c).all()
        print(shp, "list ms", round(t1*1e3, 1), "numba ms", round(t2*1e3, 2))
