"""Футбол для ядра. Новый вид спорта = такой же модуль с теми же функциями плюс строка в engine.SPORTS.
Сама модель голов живёт в tips.py (Пуассон с поправкой Диксона и Коулза), здесь только доступ к ней."""
import tips

check = tips.check


def _three(p, market, outcome):
    """Шанс ставки на исход из трёх вероятностей П1, X, П2."""
    if market == "1x2":
        return p[outcome]
    if market == "dc":
        return sum(p[x] for x in outcome)
    if market == "dnb":
        return p[outcome] / (p["1"] + p["2"])
    return None


def _grid(goals, rho, market, outcome, line):
    win, push = tips.chance(tips.grid(goals[0], goals[1], rho), market, outcome, line)
    return (win, push) if push < 0.99 else None


def market_view(m, market, outcome, line):
    """Только цены букмекеров, без нашей статистики -> (шанс выиграть, шанс возврата) или None."""
    g = (m.get("goals") or {}).get("mk")
    got = _grid(g[:2], g[2], market, outcome, line) if g else None
    one = next((k for k in m["markets"] if k["key"] == "1x2"), None)
    fair = {o["key"]: o.get("fair_p") for o in one["outcomes"]} if one else {}
    if len(fair) == 3 and all(fair.values()) and market in ("1x2", "dc"):   # тут есть прямая цена, модель не нужна
        return _three(fair, market, outcome), 0.0
    return got


def views(m, market, outcome, line):
    """Что говорит каждый источник об этой ставке: {название: шанс, если не считать возврат}."""
    out = {}
    g = m.get("goals") or {}
    mv = market_view(m, market, outcome, line)
    if mv:
        out["Цены букмекеров"] = mv[0] / (1 - mv[1])
    if g.get("st"):
        s = _grid(g["st"], g["mk"][2], market, outcome, line)
        if s:
            out["Голы команд в сезоне"] = s[0] / (1 - s[1])
    for name, p in (m.get("src_p") or {}).items():
        x = _three(p, market, outcome)
        if x is not None:
            out["ClubElo" if name == "clubelo" else name] = x
    return {k: round(v, 4) for k, v in out.items()}


def side(market, outcome):
    """За какую команду ставка: 1, 2 или None."""
    if market in ("1x2", "dnb", "hc"):
        return outcome if outcome in "12" else None
    if market == "dc":
        return {"1X": "1", "X2": "2"}.get(outcome)
    if market in ("ro", "rb"):
        return outcome[0] if outcome[0] in "12" else None
    return {"hwn": "1", "awn": "2"}.get(market)


def recent(m, market, outcome, line):
    """-> (сколько раз зашло бы, сколько игр) в последних матчах обеих команд или None."""
    p = tips.past(market, outcome, line, m.get("stat"))
    return (sum(x[0] for x in p), sum(x[1] - x[2] for x in p)) if p else None
