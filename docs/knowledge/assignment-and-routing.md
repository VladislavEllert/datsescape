# Распределение юнитов по целям, маршруты, LP/MIP/CP-SAT

Готовый проверенный код: `snippets/assign_sa_beam.py` (`assign_units` на `linear_sum_assignment`, SA для 2-opt). Самопроверка: `python docs/knowledge/snippets/assign_sa_beam.py`.

## Выбор метода

| Задача в игре | Модель | Библиотека / функция | Время на хакатонном размере | Не подходит, когда |
|---|---|---|---|---|
| N юнитов → M целей, каждая цель одному юниту, минимизировать сумму расстояний (или максимизировать ценность − расстояние) | линейное назначение (венгерский) | `scipy.optimize.linear_sum_assignment(cost, maximize=False)`: прямоугольные матрицы поддерживаются | 500×500 ≈ 6 мс | у цели вместимость > 1 (дублируем столбец k раз); юнит берёт цепочку целей (это VRP) |
| То же, но разреженный граф допустимых пар | разреженное назначение | `scipy.sparse.csgraph.min_weight_full_bipartite_matching` | быстрее на разреженном | нужен частичный матчинг: добавляем dummy |
| Юниты могут «ничего не делать» | назначение + dummy-столбцы со стоимостью простоя | `assign_units(..., idle_cost=)` | | |
| Ценность цели падает, если на неё уже идёт другой | жадно по убыванию `value/dist` с пересчётом | свой код, O(N·M) | мкс | взаимозаменяемость важна: лучше назначение |
| Минимизировать максимальное время (bottleneck), а не сумму | bottleneck assignment: бинпоиск по порогу + проверка паросочетания | `scipy...maximum_bipartite_matching` в цикле | O(log·E√V) | |
| Юнит за ход посещает несколько целей подряд | VRP / TSP | OR-Tools Routing (`pywrapcp.RoutingModel`, `GUIDED_LOCAL_SEARCH`, `time_limit`) или свой 2-opt/SA | 50–200 точек: 100–500 мс до хорошего решения | бюджет < 50 мс: жадная вставка + 2-opt (`two_opt_neighbor`) |
| Один маршрут по ≤ 15 точкам точно | TSP DP по подмножествам (Held–Karp) | свой numpy, O(2^n·n²) | n=15: ~0.1 с на numba | n > 18 |
| Выбрать подмножество действий под бюджет ресурса (золото, энергия) | рюкзак | DP (cp-algorithms `dynamic_programming/knapsack`), `ortools.algorithms.python.knapsack_solver` | мс | много ограничений: MIP |
| Распределить ресурс/постройки при линейных ограничениях | LP / MIP | `scipy.optimize.milp` / `linprog(method="highs")`, `highspy`; Pyomo только если модель большая и читаемость важнее скорости | LP 1e4 переменных: десятки мс; MIP: непредсказуемо, ставить `time_limit` | решение нужно каждый тик за < 50 мс и есть целочисленность: может не уложиться |
| Комбинаторика с логическими ограничениями (никакие два юнита в одной клетке, расписания, «если А, то не Б») | CP-SAT | `ortools.sat.python.cp_model.CpSolver`, `parameters.max_time_in_seconds = 0.2`, `num_workers = 8` | 0.05–1 с, всегда отдаёт лучшее найденное | переменных > 1e5 или бюджет < 20 мс |
| Потоки: провести максимум грузов через сеть с пропускными способностями | max flow / min cost flow | `networkx.max_flow_min_cost`, OR-Tools `SimpleMinCostFlow` (C++, быстро) | мс на 1e4 рёбер | |

## Типовая связка для DatsTeam-игр

1. BFS **от каждой цели** (или от каждого юнита, что меньше) → матрица `dist[unit, target]`. На numba: 50 BFS по 300×300 ≈ 40 мс.
2. `cost = dist - w_value * value[target] + штрафы (опасность, соседние цели заняты союзником)`.
3. `linear_sum_assignment` → каждому юниту цель → шаг по `dist`-карте цели.
4. Конфликты клеток на следующем ходе разрешаем приоритетами (юнит с меньшим slack ходит первым) или space-time A* (`pathfinding.md`).
5. Переназначаем каждый тик, но с бонусом за сохранение прошлой цели (гистерезис), иначе юниты «дрожат» между двумя целями.

Так делали топ-боты Halite III: в разборах (zandershah/halite-3, Jaraz/JarBot) пишут, что большая часть логики сводилась к linear sum assignment по оценкам «корабль × ход/цель», что заодно исключало столкновения своих кораблей.

## Сниппет

```python
import numpy as np
from scipy.optimize import linear_sum_assignment

def assign_units(dist, value=None, idle_cost=1e6, unreachable=1e9):
    """dist[u, t] — BFS-расстояние, <0 = недостижимо. Возвращает {unit: target|None}."""
    U, T = dist.shape
    c = np.where(dist < 0, unreachable, dist).astype(float)
    if value is not None:
        c = c - value[None, :]
    c = np.hstack([c, np.full((U, U), idle_cost)])   # dummy-столбцы: «ничего не делать»
    rows, cols = linear_sum_assignment(c)
    return {int(r): (int(k) if k < T and c[r, k] < unreachable / 2 else None) for r, k in zip(rows, cols)}
```

OR-Tools routing с лимитом времени (каркас; OR-Tools в репо не установлен, ставить только если понадобится VRP):

```python
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
m = pywrapcp.RoutingIndexManager(n_nodes, n_vehicles, starts, ends)  # starts/ends: списки индексов депо
r = pywrapcp.RoutingModel(m)
cb = r.RegisterTransitCallback(lambda i, j: int(D[m.IndexToNode(i), m.IndexToNode(j)]))
r.SetArcCostEvaluatorOfAllVehicles(cb)
p = pywrapcp.DefaultRoutingSearchParameters()
p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
p.time_limit.FromMilliseconds(300)
sol = r.SolveWithParameters(p)
```

Необязательные цели (собрать можно не всё) задаём через `r.AddDisjunction([m.NodeToIndex(i)], penalty)`. Без этого при нехватке времени решатель не найдёт допустимого решения.

## Симплекс и двойственность: когда это вообще нужно

В real-time ботах LP почти не встречается: решения целочисленные, и назначение решается быстрее специализированно. LP/MIP нужен для **планирования на раунд** (например, сколько и каких юнитов/построек купить) и для **оффлайн-анализа**. Двойственные цены (shadow prices из `res.ineqlin.marginals` в `scipy.optimize.linprog` с HiGHS) показывают, какой ресурс ограничивает счёт, и это помогает выбрать веса эвристик. Учебный разбор симплекса, искусственного базиса и двойственной задачи шаг за шагом есть в калькуляторе Соболева (см. `sources.md`), но это обучающая страница, а не инструмент.

## Справочник

cp-algorithms: `graph/hungarian-algorithm`, `graph/Assignment-problem-min-flow`, `graph/kuhn_maximum_bipartite_matching`, `graph/min_cost_flow`, `graph/dinic`, `graph/mst_kruskal`, `dynamic_programming/knapsack`, `dynamic_programming/profile-dynamics`.
airbus/discrete-optimization: готовые модели TSP/VRP/VRPTW/knapsack/facility/coloring с решателями CP-SAT, LNS, GA, Toulbar. Полезна как образец формулировок, в бот её не тащим (тяжёлые зависимости, оверхед).
