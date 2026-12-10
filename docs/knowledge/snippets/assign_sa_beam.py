import numpy as np, time, math, random, heapq
from scipy.optimize import linear_sum_assignment

def assign_units(dist, value=None, idle_cost=1e6, unreachable=1e9):
    """dist[u, t]: расстояние (BFS) юнита u до цели t, <0 = недостижимо.
    value[t]: ценность цели (опц.). Минимизируем dist - value; юнит может остаться без цели (dummy-столбцы).
    Возвращает dict unit -> target (или None)."""
    U, T = dist.shape
    c = np.where(dist < 0, unreachable, dist).astype(float)
    if value is not None:
        c = c - value[None, :]
    c = np.hstack([c, np.full((U, U), idle_cost)])   # dummy: "ничего не делать"
    rows, cols = linear_sum_assignment(c)
    return {int(r): (int(k) if k < T and c[r, k] < unreachable / 2 else None) for r, k in zip(rows, cols)}

def anneal(x0, score, neighbor, time_budget_s=0.05, t0=1.0, t1=1e-3, seed=0):
    """Максимизирует score(x). neighbor(x, rng) -> новый x (не мутирует старый). Укладывается в time_budget_s."""
    rng = random.Random(seed)
    x, fx = x0, score(x0); best, fbest = x, fx
    start = time.perf_counter(); end = start + time_budget_s
    while True:
        now = time.perf_counter()
        if now >= end: break
        frac = (now - start) / time_budget_s
        T = t0 * (t1 / t0) ** frac                  # геометрическое охлаждение по времени, а не по итерациям
        y = neighbor(x, rng); fy = score(y)
        if fy >= fx or rng.random() < math.exp((fy - fx) / T):
            x, fx = y, fy
            if fx > fbest: best, fbest = x, fx
    return best, fbest

def two_opt_neighbor(tour, rng):
    i, j = sorted(rng.sample(range(1, len(tour)), 2))
    return tour[:i] + tour[i:j + 1][::-1] + tour[j + 1:]

class Reservations:
    """Таблица резервирований для cooperative / space-time A*: (клетка, тик) и встречные обмены (u->v, v->u)."""
    def __init__(self): self.cells = set(); self.edges = set()
    def reserve(self, path):           # path: список клеток по тикам, path[k] = где юнит в тик k
        for k, p in enumerate(path):
            self.cells.add((p, k))
            if k: self.edges.add((path[k - 1], p, k))
        for k in range(len(path), len(path) + 20): self.cells.add((path[-1], k))  # стоит на финише
    def free(self, u, v, k):           # можно ли шагнуть u->v, прибыв в тик k
        return (v, k) not in self.cells and (v, u, k) not in self.edges

def st_astar(passable, start, goal, res, max_t=200):
    """Space-time A* на 2D (4 хода + ожидание). passable(cell)->bool, cells = (x,y)."""
    h = lambda p: abs(p[0] - goal[0]) + abs(p[1] - goal[1])
    pq = [(h(start), 0, start)]; parent = {(start, 0): None}
    while pq:
        f, k, p = heapq.heappop(pq)
        if p == goal:
            out, node = [], (p, k)
            while node: out.append(node[0]); node = parent[node]
            return out[::-1]
        if k >= max_t: continue
        x, y = p
        for q in ((x, y), (x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (q, k + 1) in parent or not passable(q) or not res.free(p, q, k + 1): continue
            parent[(q, k + 1)] = (p, k)
            heapq.heappush(pq, (k + 1 + h(q), k + 1, q))
    return None

def beam_search(state, actions, apply, evaluate, depth=5, width=50):
    """Возвращает первое действие лучшей цепочки. apply(state, a) -> новый state (копия)."""
    beam = [(evaluate(state), state, None)]
    for _ in range(depth):
        cand = []
        for _, s, first in beam:
            for a in actions(s):
                s2 = apply(s, a); cand.append((evaluate(s2), s2, first if first is not None else a))
        if not cand: break
        beam = heapq.nlargest(width, cand, key=lambda t: t[0])
    return max(beam, key=lambda t: t[0])[2]

if __name__ == "__main__":
    rng = np.random.default_rng(1)
    d = rng.integers(1, 50, (6, 10)); d[0, :] = -1
    a = assign_units(d, value=np.full(10, 5.0)); print("assign", a); assert a[0] is None
    t = time.perf_counter(); linear_sum_assignment(rng.random((500, 500))); print("lsa 500x500 ms", round((time.perf_counter()-t)*1e3, 1))
    pts = rng.random((60, 2))
    L = lambda tr: -sum(np.hypot(*(pts[tr[i]] - pts[tr[i - 1]])) for i in range(len(tr)))
    tour = list(range(60)); best, fb = anneal(tour, L, two_opt_neighbor, 0.3, t0=0.5)
    print("SA tour", round(-L(tour), 2), "->", round(-fb, 2))
    res = Reservations(); ok = lambda p: 0 <= p[0] < 10 and 0 <= p[1] < 10
    p1 = st_astar(ok, (0, 5), (9, 5), res); res.reserve(p1)
    p2 = st_astar(ok, (9, 5), (0, 5), res); print("st paths", len(p1), len(p2))
    for k in range(min(len(p1), len(p2))): assert p1[k] != p2[k]
    act = lambda s: [-1, 1]; ap = lambda s, a: s + a
    print("beam first action", beam_search(0, act, ap, lambda s: -abs(s - 7)))
