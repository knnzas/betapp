"""Обучение с проверкой. review.learn предлагает поправки по прошлым матчам. Мы включаем их, только если на более поздних
матчах, которых они не видели, прогноз с ними точнее, и разница больше случайной. Проверка идёт тремя шагами вперёд по времени
(walk-forward): учимся на прошлом, судим на следующем отрезке, сдвигаемся. Проверка повторяется каждый запуск, поэтому
поправки, которые перестали помогать, выключаются сами."""
import math

import review
from tips import FAMS, blend

NEED = 100                    # сколько сыгранных матчей нужно, чтобы вообще проверять
CUTS = (0.4, 0.6, 0.8, 1.0)   # учимся до первой отметки, судим до следующей, и так трижды
Z = 1.64                      # улучшение должно быть больше случайного разброса (95%, в одну сторону)


def _loss(r, w, k):
    """Ошибка прогноза одного матча: log loss советов плюс ошибка прогноза голов."""
    s = 0.0
    done = [t for t in r["tips"] if t["res"] != "void"]
    if done:
        s -= sum(math.log(min(0.99, max(0.01, (lambda p: p if t["res"] == "won" else 1 - p)(t.get("pr", t["p"]) * k.get(t["fam"], 1.0))))) for t in done) / len(done)
    if r["goals"].get("st"):
        s -= review._loglik(blend(r["goals"]["mk"], r["goals"]["st"], w), r["gh"], r["ga"])
    return s


def zscore(d):
    """Среднее улучшение и во сколько раз оно больше своего случайного разброса."""
    m = sum(d) / len(d)
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / max(1, len(d) - 1))
    return m, m / (sd / math.sqrt(len(d))) if sd else 0.0


def validated(store):
    """-> {w, k, n_w, on, n, why}: то, с чем считать советы."""
    rows = sorted(((k, r) for k, r in store.get("rows", {}).items() if "gh" in r), key=lambda x: x[1]["kickoff"])
    off = {"w": review.W0, "k": {f: 1.0 for f in FAMS}, "n_w": 0, "on": False, "n": len(rows)}
    if len(rows) < NEED:
        return {**off, "why": f"Поправок пока нет: сыграно {len(rows)} из {NEED} матчей, нужных для проверки."}
    gain = []
    for a, b in zip(CUTS, CUTS[1:]):
        ln = review.learn({"rows": dict(rows[:int(len(rows) * a)])})
        fresh = [_loss(r, review.W0, {}) - _loss(r, ln["w"], ln["k"]) for _, r in rows[int(len(rows) * a):int(len(rows) * b)]]
        gain += fresh
    m, z = zscore(gain)
    late = sum(fresh) <= 0         # самый свежий отрезок решает отдельно: старая удачная полоса его не перевесит
    if m <= 0 or z < Z or late:
        return {**off, "why": f"Поправки проверил на {len(gain)} новых матчах: {'точнее не стало' if m <= 0 else 'на самых свежих они уже не помогают' if late else 'стало чуть точнее, но это может быть случайность'}. Считаю без них."}
    return {**review.learn(store), "on": True, "n": len(rows), "why": f"Поправки включены: на {len(gain)} новых матчах прогноз с ними точнее, и это не похоже на случайность."}
