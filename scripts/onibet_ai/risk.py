"""Риск и размер ставки. Размер зависит от шанса, цены, неточности шанса и уже занятой части банка.
Прошлых проигрышей среди входных данных нет, поэтому «догнать» проигрыш увеличенной ставкой нельзя."""
import math
import random

KELLY = 0.25        # четверть от формулы Келли: полная даёт слишком сильные качели банка
MAX_SHARE = 0.03    # не больше 3% банка на ставку (и на матч)
MAX_DAY = 0.08      # не больше 8% банка на все ставки одного дня
MAX_LEAGUE = 0.05   # и не больше 5% на одну лигу
MAX_MARKET = 0.05   # и на один вид ставок
SD_FLOOR = 0.015    # точнее, чем на полтора пункта, шанс не знает никто
OTHERS = 0.3        # примерно с таким весом статистика участвует и в самом расчёте
MIN_STAKE = 0.002   # меньше 0.2% банка нет смысла ставить

LIQ = {"1x2": "high", "ou": "high", "dc": "mid", "dnb": "mid", "hc": "mid", "btts": "mid"}   # остальное редкие рынки: цена там грубее


def liquidity(market):
    """Насколько рынок ставки большой. Прямых данных об обороте у нас нет, это деление по виду ставки."""
    return LIQ.get(market, "low")


def spread(p, market, others):
    """Неточность шанса p. Складываем три части: то, чего не знает даже Pinnacle (SD_FLOOR), разницу способов снять наценку
    и спор с остальными источниками. Остальные слабее рынка, поэтому их спор весит OTHERS, а не целиком."""
    if not market:
        return 0.06          # проверить нечем: считаем неточность большой
    m = sum(market) / len(market)
    a = sum((x - m) ** 2 for x in market) / len(market)
    b = sum((x - p) ** 2 for x in others) / len(others) if others else 0.04 ** 2
    return math.sqrt(SD_FLOOR ** 2 + a + OTHERS ** 2 * b)


def confidence(sd):
    return "high" if sd <= 0.02 else "mid" if sd <= 0.035 else "low"


def level(p, conf, liq, qual):
    """low, mid или high: как часто такая ставка проигрывает плюс то, чего мы не знаем."""
    n = (0 if p >= 0.6 else 1 if p >= 0.45 else 2) * 2 + (conf == "low") + (liq == "low") + (qual == "low")
    return "low" if n <= 1 else "mid" if n <= 3 else "high"


def kelly(p, odds):
    """Полная доля по Келли. p: шанс, если возврат не считать."""
    return max(0.0, (p * odds - 1) / (odds - 1))


def share(p, odds, sd=0.0):
    """Доля банка. Чем менее точен шанс, тем меньше ставка: поправка Бейкера и Макхейла (2013) к Келли."""
    f, b = kelly(p, odds), odds - 1
    if f <= 0:
        return 0.0
    f *= f * f / (f * f + ((b + 1) / b) ** 2 * sd * sd)
    return round(min(MAX_SHARE, f * KELLY), 4)


def portfolio(cands, busy):
    """Общий лимит. cands: [{mid, league, fam, day, share}] от лучшей к худшей, меняем share и пишем cut: почему урезано.
    busy: ещё не сыгранные ставки из журнала ядра. Две ставки на один матч зависят друг от друга, поэтому берём одну."""
    used = {}
    add = lambda c, x: [used.__setitem__(k, used.get(k, 0.0) + x) for k in (("day", c["day"]), ("lg", c["day"], c["league"]), ("fam", c["day"], c["fam"]), ("mid", c["mid"]))]
    for b in busy:
        add(b, b["share"])
    for c in cands:
        left = [(MAX_DAY - used.get(("day", c["day"]), 0), "лимит на день"), (MAX_LEAGUE - used.get(("lg", c["day"], c["league"]), 0), "лимит на лигу"),
                (MAX_MARKET - used.get(("fam", c["day"], c["fam"]), 0), "лимит на вид ставок"),
                (0.0 if used.get(("mid", c["mid"]), 0) > 0 else MAX_SHARE, "на этот матч ставка уже есть, они зависят друг от друга")]
        room, why = min(left, key=lambda x: x[0])
        if room < c["share"]:
            c["share"], c["cut"] = round(room, 4) if room >= MIN_STAKE else 0.0, why
        add(c, c["share"])
    return cands


def ruin(p, odds, f, bets=300, runs=1500, floor=0.5):
    """Шанс потерять половину банка за 300 таких ставок подряд (Монте-Карло с постоянным зерном, чтобы число не прыгало)."""
    if f <= 0:
        return 0.0
    rnd, bad = random.Random(1), 0
    win, lose = 1 + f * (odds - 1), 1 - f
    for _ in range(runs):
        bank = 1.0
        for _ in range(bets):
            bank *= win if rnd.random() < p else lose
            if bank <= floor:
                bad += 1
                break
    return round(bad / runs, 3)
