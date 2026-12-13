"""Арена: модели силы команд предсказывают одни и те же матчи, каждый только по играм, сыгранным до него (walk-forward).
Раз в неделю run.py повторяет сравнение на свежих матчах. Действующую модель сменяет только та, что точнее и не случайно (z от 2).
Правило одно в обе стороны, поэтому неудачная замена откатывается сама; вручную: "team_model" в config.json."""
import math
import time

import tips
from . import strength
from .strength import DAY

N = 10


def history(seasons, comps):
    """{лига: [[секунды, хозяева, гости, голы, голы]]} по порядку: прошлые сезоны и текущий."""
    out = {}
    for key, v in seasons.items():
        if isinstance(v, dict) and v.get("rows"):
            out.setdefault(key.split(":")[0], []).extend(v["rows"])
    for lg, c in comps.items():
        if c.get("rows") and lg != "ucl":
            out.setdefault(lg, []).extend(c["rows"])
    return {k: sorted({(r[0], r[1], r[2]): r for r in v}.values()) for k, v in out.items()}


def old_model(rows, now):
    """Как считало прежнее ядро: средние голы дома и в гостях за текущий сезон, без учёта соперников."""
    y = time.gmtime(now)
    start = now - ((y.tm_yday - 196) % 365) * DAY          # сезон с середины июля
    cur = [r for r in rows if start < r[0] < now - 3 * 3600]
    if len(cur) < 20:
        return lambda h, a: None
    ah, aa = sum(r[3] for r in cur) / len(cur), sum(r[4] for r in cur) / len(cur)
    H, A = {}, {}
    for _, h, a, gh, ga in cur:
        x = H.setdefault(h, [0, 0, 0]); x[0] += 1; x[1] += gh; x[2] += ga
        x = A.setdefault(a, [0, 0, 0]); x[0] += 1; x[1] += ga; x[2] += gh
    rate = lambda g, n, avg: (g + 6 * avg) / (n + 6) / avg

    def predict(h, a):
        x, z = H.get(h), A.get(a)
        if not x or not z or min(x[0], z[0]) < 4:
            return None
        return [ah * rate(x[1], x[0], ah) * rate(z[2], z[0], ah), aa * rate(z[1], z[0], aa) * rate(x[2], x[0], aa)]
    return predict


def flat(rows, now):
    """Точка отсчёта: все команды одинаковые, только среднее по лиге."""
    cur = [r for r in rows if now - 400 * DAY < r[0] < now - 3 * 3600]
    if len(cur) < strength.MIN_ROWS:
        return lambda h, a: None
    g = [sum(r[3] for r in cur) / len(cur), sum(r[4] for r in cur) / len(cur)]
    return lambda h, a: g


def dc(half=strength.HALF, prior=strength.PRIOR):
    def make(rows, now):
        m = strength.fit(rows, now, half, prior)
        return lambda h, a: strength.goals(m, h, a)
    return make


def elo(**kw):
    return lambda rows, now: strength.elo(rows, now, **kw)


def walk(hist, make, lo, hi):
    """-> {(лига, начало, хозяева): (голы модели, счёт)} для матчей между lo и hi."""
    out = {}
    for lg, rows in hist.items():
        day, f = None, None
        for r in rows:
            if not lo <= r[0] < hi:
                continue
            if r[0] // DAY != day:              # раз в день хватает: внутри дня новых итогов почти нет
                day = r[0] // DAY
                f = make(rows, day * DAY)
            g = f(r[1], r[2])
            if g:
                out[(lg, r[0], r[1])] = (g, r[3], r[4])
    return out


def poisson(g, rho=0.0):
    return tips.grid(g[0], g[1], rho)


def losses(grid, gh, ga):
    """Ошибка (log loss) прогноза исхода, тотала 2,5, «обе забьют» и точного счёта. Чем меньше, тем лучше."""
    w = [0.0, 0.0, 0.0]
    over = both = 0.0
    for i, row in enumerate(grid):
        for j, p in enumerate(row):
            w[0 if i > j else 2 if j > i else 1] += p
            over += p * (i + j > 2)
            both += p * (i > 0 and j > 0)
    ll = lambda p: -math.log(max(1e-6, p))
    r = 0 if gh > ga else 2 if ga > gh else 1
    return (ll(w[r]), ll(over if gh + ga > 2 else 1 - over), ll(both if gh and ga else 1 - both), ll(grid[min(gh, N - 1)][min(ga, N - 1)]))


def score(pred, keys, dist=poisson):
    return [losses(dist(pred[k][0]), pred[k][1], pred[k][2]) for k in keys]


def paired(a, b, i):
    """Насколько b точнее a на одних и тех же матчах и во сколько раз это больше случайного разброса (z)."""
    d = [x[i] - y[i] for x, y in zip(a, b)]
    m = sum(d) / len(d)
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / (len(d) - 1))
    return m, (m / (sd / math.sqrt(len(d))) if sd else 0.0)


def table(models, hist, lo, hi, base):
    preds = {k: walk(hist, f, lo, hi) for k, f in models.items()}
    keys = sorted(set.intersection(*(set(p) for p in preds.values())))
    if len(keys) < 50:
        print("мало матчей:", len(keys))
        return {}
    sc = {k: score(p, keys) for k, p in preds.items()}
    print(f"матчей {len(keys)}; в скобках z против «{base}», больше 2 значит не случайность")
    print(f"{'модель':26}{'исход':>18}{'тотал 2,5':>18}{'обе забьют':>18}{'счёт':>18}")
    for k, s in sc.items():
        print(f"{k:26}" + "".join(f"{sum(x[i] for x in s) / len(s):10.4f} ({paired(sc[base], s, i)[1]:+5.1f})" for i in range(4)))
    return sc




# ---------- какая модель работает сейчас ----------
MODELS = {"old": ("прежняя модель", old_model), "dc": ("сила команд", dc()), "dc-fast": ("сила команд, свежие игры важнее", dc(half=150)), "elo": ("рейтинг Эло", elo())}
START = "dc"
EVERY = 7 * 24 * 3600 * 1000
SPAN = 365 * DAY       # судим по последнему году
NEED = 500             # и не меньше чем по 500 общим матчам
Z = 2.0


def review(hist, store, now, fixed=None):
    """Раз в неделю сравнивает действующую модель с остальными. Ошибка: среднее по исходу, тоталу 2,5 и «обе забьют»."""
    store.setdefault("active", START)
    store.setdefault("log", [])
    if fixed in MODELS:
        store["active"] = fixed
    if store["active"] not in MODELS:
        store["active"] = START
    if now - store.get("at", 0) < EVERY or sum(map(len, hist.values())) < NEED:
        return store
    sec = now // 1000
    preds = {k: walk(hist, f, sec - SPAN, sec) for k, (_, f) in MODELS.items()}
    keys = sorted(set.intersection(*(set(p) for p in preds.values())))
    if len(keys) < NEED:
        return store
    err = {k: [sum(x[:3]) / 3 for x in score(p, keys)] for k, p in preds.items()}
    cur = store["active"]
    rows, best = {}, (Z, None)
    for k, e in err.items():
        gain, z = paired([(x,) for x in err[cur]], [(x,) for x in e], 0)
        rows[k] = {"name": MODELS[k][0], "err": round(sum(e) / len(e), 4), "gain": round(gain, 5), "z": round(z, 2)}
        if k != cur and gain > 0 and z >= best[0]:
            best = (z, k)
    store.update(at=now, n=len(keys), table=rows)
    if best[1] and not fixed:
        store["log"] = (store["log"] + [{"at": now, "from": cur, "to": best[1], "z": round(best[0], 2), "n": len(keys)}])[-20:]
        store["active"] = best[1]
    return store


def attach(matches, hist, store, now):
    """Матчу добавляем st_goals: ожидаемые голы по действующей модели. Нет истории: остаётся прежний расчёт."""
    made = {}
    f = MODELS[store.get("active", START)][1]
    for m in matches:
        lg, names = m["league"], m.get("fd_names")
        if not names or not hist.get(lg):
            continue
        if lg not in made:
            made[lg] = f(hist[lg], now // 1000)
        g = made[lg](*names)
        if g:
            m["st_goals"] = [round(x, 3) for x in g]


def brief(store):
    """Для приложения и для отметки версии в журнале прогнозов."""
    from . import VERSION
    k = store.get("active", START)
    out = {"key": f"{VERSION}/{k}", "name": MODELS[k][0], "at": store.get("at"), "n": store.get("n"), "table": store.get("table"), "log": store.get("log", [])[-5:]}
    t = store.get("table")
    if t:
        rest = min((v["err"] for x, v in t.items() if x != k), default=None)
        out["why"] = f"Силу команд считает модель «{MODELS[k][0]}»: ошибка {t[k]['err']:.4f} на {store['n']} матчах, у лучшей из остальных {rest:.4f}. Раз в неделю сравниваю заново и меняю, только если другая точнее не случайно."
    return out
