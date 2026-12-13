"""Математика цены. Ставка выгодна, только если коэффициент больше, чем 1 / шанс.
Высокий шанс сам по себе не выгода: 80% по цене 1.20 это минус."""
import math

BET, NO_BET = "BET", "NO BET"


def implied(odds):
    """Шанс, с которым ставка выходит в ноль при таком коэффициенте (implied probability). Наценка букмекера внутри."""
    return 1 / odds


def expected(win, push, odds):
    """Средний итог на 1 поставленную единицу (EV). push: шанс возврата."""
    return win * odds + push - 1


# ---------- снять наценку: разные предположения о том, где букмекер её прячет ----------
def _solve(f, lo, hi):
    """Корень убывающей функции делением пополам."""
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
    return (lo + hi) / 2


def proportional(prices):
    """Наценка размазана поровну."""
    inv = [1 / p for p in prices]
    return [x / sum(inv) for x in inv]


def power(prices):
    """Наценка больше сидит в аутсайдерах. Основной метод (model.devig)."""
    inv = [1 / p for p in prices]
    if sum(inv) <= 1 or max(inv) >= 1:
        return proportional(prices)
    k = _solve(lambda k: sum(x ** k for x in inv) - 1, 1.0, 10.0)
    return proportional([1 / x ** k for x in inv])


def shin(prices):
    """Шин (1993): букмекер защищается от игроков, которые знают больше."""
    inv = [1 / p for p in prices]
    s = sum(inv)
    if s <= 1 or max(inv) >= 1:
        return proportional(prices)
    p = lambda z: [(math.sqrt(z * z + 4 * (1 - z) * x * x / s) - z) / (2 * (1 - z)) for x in inv]
    return proportional([1 / x for x in p(_solve(lambda z: sum(p(z)) - 1, 0.0, 0.4))])


METHODS = {"power": power, "shin": shin, "proportional": proportional}


def fair_range(prices):
    """Шансы по всем трём методам: [[п1, x, п2], ...]. Расходятся сильно, значит выгода держится на допущении."""
    return [f(prices) for f in METHODS.values()]
