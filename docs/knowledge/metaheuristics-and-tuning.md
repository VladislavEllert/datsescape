# Метаэвристики внутри тика и подбор весов стратегии

Это две разные задачи:
1. **Внутри тика** (бюджет 10–500 мс): улучшить план (маршрут, расстановку, порядок действий). Методы: SA, local search, LNS, иногда GA.
2. **Оффлайн / ночью** (минуты–часы): подобрать веса оценочной функции по счёту в симуляторе или на тестовом сервере. Методы: Optuna (TPE / CMA-ES), Nevergrad, CMA-ES. GA (DEAP) нужен редко.

## 1. Внутри тика

| Метод | Когда | Реализация | Не подходит, когда |
|---|---|---|---|
| Hill climbing / local search | есть хорошее начальное решение (жадное), ходов мало | свой цикл «сосед → лучше? → принять» | много локальных оптимумов |
| **Simulated annealing** | маршрут/перестановка/расстановка, функция оценки быстрая (< 10 мкс) | `snippets/assign_sa_beam.anneal`: охлаждение **по времени**, а не по числу итераций | оценка дорогая (симуляция на 100 тиков): итераций будет < 100, SA не успеет |
| LNS (разрушить 10–30% решения, починить жадно/точно) | VRP, расписания, большое назначение с ограничениями | свой цикл, «починку» делает CP-SAT или жадность; в OR-Tools routing это уже встроено | маленькая задача: точный метод быстрее |
| GA | почти никогда внутри тика: популяции в Python медленные | DEAP (LGPL-3.0) | бюджет < 1 с |
| Tabu search | перестановки с зацикливанием SA | свой | |

Сниппет SA (проверен на TSP из 60 точек: длина 30.9 → ~7 за 0.3 с):

```python
import math, random, time
def anneal(x0, score, neighbor, time_budget_s=0.05, t0=1.0, t1=1e-3, seed=0):
    rng = random.Random(seed); x, fx = x0, score(x0); best, fbest = x, fx
    start = time.perf_counter(); end = start + time_budget_s
    while (now := time.perf_counter()) < end:
        T = t0 * (t1 / t0) ** ((now - start) / time_budget_s)
        y = neighbor(x, rng); fy = score(y)
        if fy >= fx or rng.random() < math.exp((fy - fx) / T):
            x, fx = y, fy
            if fx > fbest: best, fbest = x, fx
    return best, fbest
```

Настройка: `t0` ≈ типичная разница `|fy − fx|` для плохого хода в начале (тогда принимается ~30–50% ухудшений), `t1` в 100–1000 раз меньше. Соседи: swap, 2-opt (`two_opt_neighbor`), «переназначить один юнит». Score считаем **инкрементально** (дельтой), иначе на 1e4 итераций не хватит времени.

## 2. Подбор весов стратегии (ночью)

Цель: вектор весов `θ` (10–30 чисел), метрика = средний счёт за N симуляций или реплеев. Метрика **шумная** (случайные карты, мобы, соперники), поэтому:
- каждый кандидат прогоняем на одном и том же наборе сидов/карт (common random numbers), иначе сравнение тонет в шуме;
- сравниваем с текущим чемпионом на тех же сидах; принимаем, только если выигрыш больше ~2 стандартных ошибок;
- лучший θ перепроверяем на отложенных сидах (защита от переобучения на «удачные» карты).

| Инструмент | Лицензия | Когда брать | Ключевой API |
|---|---|---|---|
| **Optuna** | MIT | по умолчанию: смешанные параметры (float/int/категории), параллельные воркеры через SQLite/journal storage, прунинг плохих кандидатов по промежуточному счёту | `study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=0))`; `study.optimize(obj, n_trials=200, n_jobs=4)`; в `obj`: `trial.suggest_float("w_food", 0, 5)`; `trial.report(score, step)` + `trial.should_prune()`; `CmaEsSampler` для непрерывных весов (нужен пакет `cmaes`, MIT) |
| **Nevergrad** | MIT | только непрерывные/дискретные веса, нужен «просто лучший» оптимизатор без настройки, есть шум | `ng.optimizers.NGOpt(parametrization=ng.p.Array(shape=(k,)), budget=300)`; ask/tell: `x = opt.ask(); opt.tell(x, -score)`; для шума `TBPSA`/`NoisyDE` |
| CMA-ES (`cmaes`, MIT; `pycma`, BSD-3) | MIT / BSD | 5–50 непрерывных весов, шумная метрика, хорошо параллелится по популяции | `from cmaes import CMA; opt = CMA(mean=x0, sigma=0.5)`; цикл `ask()` → оценить популяцию → `tell([(x, -score), ...])` |
| DEAP | LGPL-3.0 | нужен именно GA/GP со своими операторами (структуры правил) | громоздко; для весов хуже CMA-ES |
| scipy `differential_evolution` | BSD-3 | быстрый вариант без новых зависимостей | `workers=-1`, `polish=False` для шумной метрики |

Сниппет Optuna (каркас: `simulate` — оффлайн-симулятор или прогон реплея, `SEEDS` — фиксированный набор):

```python
import optuna, numpy as np
SEEDS = list(range(20))
def objective(trial):
    w = {k: trial.suggest_float(k, lo, hi) for k, (lo, hi) in SPACE.items()}
    scores = []
    for i, seed in enumerate(SEEDS):
        scores.append(simulate(w, seed))
        trial.report(np.mean(scores), i)
        if trial.should_prune(): raise optuna.TrialPruned()
    return float(np.mean(scores))
study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=0),
                            pruner=optuna.pruners.MedianPruner(n_warmup_steps=5),
                            storage="sqlite:///runs/optuna.db", study_name="weights", load_if_exists=True)
study.enqueue_trial(CURRENT_BEST)   # начинаем с текущих весов
study.optimize(objective, n_trials=300, n_jobs=4)
```

Важно: если оценка идёт **на живом тестовом сервере**, один «прогон» длится раунд (минуты), и за ночь получится десятки оценок. Тогда тюнинг весов на сервере почти бесполезен. Нужен оффлайн-симулятор, хотя бы приблизительный, по записанным ответам сервера из `runs/`. Проверить его адекватность можно так: прогнать текущего бота в симуляторе на записанном начальном состоянии и сравнить с реальным счётом.

## Справочник

cp-algorithms `num_methods/simulated_annealing`, `num_methods/ternary_search` (подбор одного унимодального параметра).
airbus/discrete-optimization: готовые SA/hill climber/GA/NSGA/LNS над своими моделями задач. Код можно читать как образец LNS-цикла, зависимость не нужна.
