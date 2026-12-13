"""Математика цены. Ставка выгодна, только если коэффициент больше, чем 1 / шанс."""

BET, NO_BET = "BET", "NO BET"
TOO_GOOD = 0.12   # выгода больше 12% почти всегда ошибка: устаревшая цена или перепутанная ставка


def implied(odds):
    """Шанс, с которым ставка выходит в ноль при таком коэффициенте (implied probability)."""
    return 1 / odds


def expected(win, push, odds):
    """Средний итог на 1 поставленную единицу (EV). push: шанс возврата."""
    return win * odds + push - 1


def verdict(ev, market_ev, min_ev, fresh, quality, mbs=1, claude_against=False):
    """-> (BET или NO BET, причина). Для BET должны сойтись все условия, иначе честное NO BET."""
    if ev < min_ev:
        return NO_BET, "Выгоды по цене нет: misli платит меньше, чем нужно при таком шансе." if ev < 0 else "Выгода слишком мала, её съест неточность расчёта."
    if ev > TOO_GOOD:
        return NO_BET, "Цена слишком хороша, чтобы быть правдой. Скорее всего, она устарела."
    if not fresh:
        return NO_BET, "Нет свежей цены Pinnacle, сверить выгоду не с чем."
    if market_ev is None or market_ev <= 0:
        return NO_BET, "Выгода видна только по статистике команд, цены букмекеров её не подтверждают."
    if quality == "low":
        return NO_BET, "Слишком мало данных по матчу."
    if claude_against:
        return NO_BET, "Claude нашёл причину пропустить."
    if mbs > 1:
        return NO_BET, f"Одиночной не поставить: misli требует минимум {mbs} матча в купоне."
    return BET, "Цена выше расчётной, и цены букмекеров это подтверждают."
