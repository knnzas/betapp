"""Футбол для ядра. Новый вид спорта = такой же модуль с теми же функциями плюс строка в engine.SPORTS.
Сама модель голов живёт в tips.py (Пуассон с поправкой Диксона и Коулза), сила команд в strength.py, здесь только доступ к ним."""
import tips

from . import value

check = tips.check
FAM = tips.FAM
OUT = ("1", "X", "2")


def _three(p, market, outcome):
    """Ставка на исход из вероятностей П1, X, П2 -> (шанс выиграть, шанс возврата) или None."""
    if market == "1x2":
        return p[outcome], 0.0
    if market == "dc":
        return sum(p[x] for x in outcome), 0.0
    if market == "dnb":
        return p[outcome], p["X"]
    return None


def _grid(goals, rho, market, outcome, line):
    win, push = tips.chance(tips.grid(goals[0], goals[1], rho), market, outcome, line)
    return (win, push) if push < 0.99 else None


def _fair(m):
    """Исход по свежей линии Pinnacle (или медиане букмекеров). Старую линию не берём."""
    one = next((k for k in m["markets"] if k["key"] == "1x2"), None)
    p = {o["key"]: o.get("fair_p") for o in one["outcomes"]} if one and not m.get("line_old") else {}
    return p if len(p) == 3 and all(p.values()) else None


def market_range(m, market, outcome, line):
    """Что говорит рынок без нашей статистики -> (уровень, [(шанс, возврат) по разным методам]). Первый метод основной. Уровни:
    direct: цена Pinnacle именно на эту ставку; market: медиана букмекеров; model: посчитано по исходу и тоталу Pinnacle; self: в расчёте участвуют цены самой misli."""
    fair, s = _fair(m), m.get("sharp") if not m.get("line_old") else None
    g = m.get("goals") or {}
    if fair and market in ("1x2", "dc", "dnb"):
        if s:
            return "direct", [_three(dict(zip(OUT, p)), market, outcome) for p in value.fair_range(s["q"])]
        return "market", [_three(fair, market, outcome)]
    base = _grid(g["mk"][:2], g["mk"][2], market, outcome, line) if g.get("mk") else None
    pair = next((v for ln, v in ((s or {}).get("ou") or {}).items() if market == "ou" and float(ln) == line), None)
    if pair and base and fair:
        return "direct", [((1 - base[1]) * p["OU".index(outcome)], base[1]) for p in value.fair_range(pair)]
    if not base:
        return "self", []
    return "model" if fair and s and g.get("sharp") else "self", [base]


def market_view(m, market, outcome, line):
    """Только цены букмекеров, основной метод -> (шанс выиграть, шанс возврата) или None."""
    got = market_range(m, market, outcome, line)[1]
    return got[0] if got else None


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
            out["Сила команд"] = s[0] / (1 - s[1])
    for name, p in (m.get("src_p") or {}).items():
        x = _three(p, market, outcome)
        if x is not None:
            out["ClubElo" if name == "clubelo" else name] = x[0] / (1 - x[1])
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
