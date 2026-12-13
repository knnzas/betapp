"""Решение: сводит шанс, цену, рынок, качество данных и мнение Claude в один статус с причиной.
strong: преимущество видно прямо по цене Pinnacle и держится при любом способе снять наценку. Это не гарантия.
value:  выгода есть и подтверждена, но запас меньше.
watch:  интересно, но чего-то не хватает, чтобы ставить.
no:     оснований нет. Это обычный ответ."""
from . import value

STRONG, VALUE, WATCH, NO = "strong", "value", "watch", "no"
TOO_GOOD = 0.12   # выгода больше 12% почти всегда ошибка: устаревшая цена или перепутанная ставка


def decide(x):
    """x: ev, ev_low (худший EV по цене рынка при разных методах) или None, tier (direct, model, self), fresh, price_ok,
    quality, broken, veto, mbs, min_ev, sd, p, odds, against_move. -> (статус, причина)"""
    ev, low = x["ev"], x["ev_low"]
    if x["broken"]:
        return NO, "Коэффициенты misli выглядят неправильно, считать по ним нельзя."
    if ev < 0:
        return NO, "Выгоды по цене нет: misli платит меньше, чем нужно при таком шансе."
    if ev > TOO_GOOD:
        return NO, "Цена слишком хороша, чтобы быть правдой. Скорее всего, она устарела."
    if x["veto"]:
        return NO, f"Claude отклонил эту ставку: {x['veto']}" if isinstance(x["veto"], str) else "Claude нашёл причину пропустить."
    if ev < x["min_ev"]:
        return NO, "Выгода слишком мала, её съест неточность расчёта."
    # дальше выгода по расчёту есть: проверяем, можно ли ей верить
    if not x["fresh"]:
        return WATCH, "Похоже на выгоду, но свежей цены Pinnacle нет, сверить не с чем."
    if not x["price_ok"]:
        return WATCH, "Похоже на выгоду, но цены misli по матчу старше 45 минут. Проверю при обновлении."
    if low is None or low <= 0:
        return NO, "Выгода видна только по нашей статистике, цены букмекеров её не подтверждают."
    if x["tier"] == "self":
        return WATCH, "Выгода посчитана по ценам самой misli: у Pinnacle такой ставки мы не видим, подтвердить нечем."
    if x["quality"] == "low":
        return WATCH, "Выгода есть, но данных по матчу слишком мало."
    if x["mbs"] > 1:
        return WATCH, f"Одиночной не поставить: misli требует минимум {x['mbs']} матча в купоне."
    if x["against_move"]:
        return WATCH, "Цена Pinnacle идёт против этой ставки. Подожди, пока рынок успокоится."
    safe = x["p"] - x["sd"] > value.implied(x["odds"])     # выгода остаётся, даже если шанс завышен на обычную неточность
    if x["tier"] == "direct" and low >= x["min_ev"] and safe and x["quality"] == "high":
        return STRONG, "Цена выше расчётной. Pinnacle это подтверждает при любом способе снять наценку, данных достаточно."
    return VALUE, "Цена выше расчётной, и цены букмекеров это подтверждают."


def verdict(status):
    """Прежнее поле verdict: его читают журнал и приложение."""
    return value.BET if status in (STRONG, VALUE) else value.NO_BET
