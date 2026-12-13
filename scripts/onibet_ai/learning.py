"""Обучение с проверкой. review.learn предлагает поправки по прошлым матчам. Мы включаем их, только если
на более поздних матчах, которых они не видели, прогноз с ними точнее, чем без них. Иначе считаем без поправок."""
import math

import review
from tips import FAMS, blend

NEED = 100       # сколько сыгранных матчей нужно, чтобы вообще проверять
TRAIN = 0.7      # на первых 70% учимся, на последних 30% проверяем


def _loss(rows, w, k):
    """Средняя ошибка прогноза (log loss) советов плюс ошибка прогноза голов, на матч."""
    s = 0.0
    for r in rows:
        done = [t for t in r["tips"] if t["res"] != "void"]
        if done:
            s -= sum(math.log(min(0.99, max(0.01, (lambda p: p if t["res"] == "won" else 1 - p)(t.get("pr", t["p"]) * k.get(t["fam"], 1.0))))) for t in done) / len(done)
        if r["goals"].get("st"):
            s -= review._loglik(blend(r["goals"]["mk"], r["goals"]["st"], w), r["gh"], r["ga"])
    return s / len(rows)


def validated(store):
    """-> {w, k, n_w, on, n, why}: то, с чем считать советы."""
    rows = sorted(((k, r) for k, r in store.get("rows", {}).items() if "gh" in r), key=lambda x: x[1]["kickoff"])
    off = {"w": review.W0, "k": {f: 1.0 for f in FAMS}, "n_w": 0, "on": False, "n": len(rows)}
    if len(rows) < NEED:
        return {**off, "why": f"Поправок пока нет: сыграно {len(rows)} из {NEED} матчей, нужных для проверки."}
    cut = int(len(rows) * TRAIN)
    ln = review.learn({"rows": dict(rows[:cut])})
    test = [r for _, r in rows[cut:]]
    before, after = _loss(test, review.W0, {}), _loss(test, ln["w"], ln["k"])
    if after >= before:
        return {**off, "why": f"Поправки проверил на {len(test)} новых матчах, точнее не стало. Считаю без них."}
    return {**review.learn(store), "on": True, "n": len(rows),
            "why": f"Поправки включены: на {len(test)} новых матчах ошибка стала меньше ({before:.3f} → {after:.3f})."}
