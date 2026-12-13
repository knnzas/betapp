"""Сравнение моделей на прошлых сезонах. Настройки подбираем на одном отрезке (tune), судим на другом, более позднем (test).
Запуск: python scripts/backtest.py tune | test | dist | form"""
import math
import sys
import time

from common import STATE_DIR, load_json
from onibet_ai import strength
from onibet_ai.arena import DAY, N, dc, elo, flat, history, losses, old_model, paired, poisson, score, table, walk


def load():
    return history(load_json(STATE_DIR / "seasons.json", {}), load_json(STATE_DIR / "footballdata.json", {}).get("comps", {}))


TS = lambda s: int(time.mktime(time.strptime(s, "%Y-%m-%d")))
TUNE, TEST = (TS("2024-08-01"), TS("2025-07-15")), (TS("2025-07-15"), TS("2027-01-01"))


def negbin(g, size):
    """Отрицательное биномиальное: голы разбросаны сильнее, чем у Пуассона. size: чем больше, тем ближе к Пуассону."""
    def one(mu):
        p = size / (size + mu)
        out = [p ** size]
        for k in range(1, N):
            out.append(out[-1] * (size + k - 1) / k * (1 - p))
        return out
    a, b = one(g[0]), one(g[1])
    s = sum(a) * sum(b)
    return [[x * y / s for y in b] for x in a]


def bivariate(g, both):
    """Двумерный Пуассон: общая часть both добавляет связь между голами команд."""
    both = min(both, 0.8 * min(g))
    f = [math.factorial(i) for i in range(N)]
    l1, l2 = g[0] - both, g[1] - both
    out = [[math.exp(-l1 - l2 - both) * sum(l1 ** (i - k) / f[i - k] * l2 ** (j - k) / f[j - k] * both ** k / f[k] for k in range(min(i, j) + 1)) for j in range(N)] for i in range(N)]
    s = sum(map(sum, out))
    return [[x / s for x in r] for r in out]


def tune(h):
    grid = {"среднее по лиге": flat, "прежняя модель": old_model}
    grid.update({f"сила, полураспад {a}, запас {b}": dc(a, b) for a in (90, 150, 240, 400) for b in (3, 6, 12, 20)})
    grid.update({f"Эло k={k}, множитель {s}": elo(k=k, scale=s) for k in (12, 20, 32) for s in (0.7, 1.0, 1.3)})
    table(grid, h, *TUNE, "прежняя модель")


def test(h):
    table({"среднее по лиге": flat, "прежняя модель": old_model, "сила команд": dc(), "Эло": elo()}, h, *TEST, "прежняя модель")


def dist(h):
    """Одинаковые ожидаемые голы, разная форма распределения."""
    forms = {"Пуассон": poisson, **{f"Диксон и Коулз rho={r}": (lambda g, r=r: poisson(g, r)) for r in (-0.03, -0.06, -0.1, 0.03)},
             **{f"отриц. биномиальное {s}": (lambda g, s=s: negbin(g, s)) for s in (8, 20, 50)},
             **{f"двумерный Пуассон {b}": (lambda g, b=b: bivariate(g, b)) for b in (0.05, 0.1, 0.2)}}
    for name, span in (("подбор", TUNE), ("экзамен", TEST)):
        pred = walk(h, dc(), *span)
        keys = sorted(pred)
        base = score(pred, keys)
        print(f"{name}: матчей {len(keys)}")
        for k, f in forms.items():
            s = score(pred, keys, f)
            print(f"{k:26}" + "".join(f"{sum(x[i] for x in s) / len(s):10.4f} ({paired(base, s, i)[1]:+5.1f})" for i in range(4)))


def form(h):
    """Добавляет ли «заходило в последних 8 играх» что-то к шансу модели? Наклон 0 значит нет."""
    import tips
    bets = [("1x2", "1", None), ("1x2", "2", None), ("ou", "O", 2.5), ("ou", "U", 2.5), ("btts", "Y", None), ("btts", "N", None)]
    for name, span in (("подбор", TUNE), ("экзамен", TEST)):
        last, pairs = {}, []
        pred = walk(h, dc(), *span)
        for lg, rows in h.items():
            for t, a, b, x, y in rows:
                key = (lg, t, a)
                if key in pred and len(last.get(a, [])) >= 8 and len(last.get(b, [])) >= 8:
                    grid = poisson(pred[key][0])
                    stat = {"home": {"last": last[a][-8:]}, "away": {"last": last[b][-8:]}}
                    for m, o, ln in bets:
                        pairs.append((tips.support(tips.past(m, o, ln, stat)) - 0.5, tips.check(m, o, ln, x, y) - tips.chance(grid, m, o, ln)[0]))
                last.setdefault(a, []).append((x, y))
                last.setdefault(b, []).append((y, x))
        mx = sum(x for x, _ in pairs) / len(pairs)
        sxx = sum((x - mx) ** 2 for x, _ in pairs)
        k = sum((x - mx) * y for x, y in pairs) / sxx
        se = math.sqrt(sum((y - k * (x - mx)) ** 2 for x, y in pairs) / len(pairs) / sxx)
        print(f"{name}: наклон {k:+.3f}, z {k / se:+.1f}, ставок {len(pairs)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    data = load()
    print({k: len(v) for k, v in data.items()})
    {"tune": tune, "test": test, "dist": dist, "form": form}[sys.argv[1] if len(sys.argv) > 1 else "test"](data)
