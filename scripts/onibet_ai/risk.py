"""Риск и размер ставки. Размер зависит только от шанса, цены и банка.
Прошлых проигрышей среди входных данных нет, поэтому «догнать» проигрыш увеличенной ставкой нельзя."""
KELLY = 0.25      # четверть от формулы Келли: полная даёт слишком сильные качели банка
MAX_SHARE = 0.03  # не больше 3% банка за раз


def level(p, lo, hi, quality):
    """low, mid или high. Разброс оценок и нехватка данных поднимают риск на ступень."""
    n = 0 if p >= 0.65 else 1 if p >= 0.5 else 2
    if quality == "low" or hi - lo > 0.15:
        n += 1
    return ("low", "mid", "high")[min(n, 2)]


def share(p, odds):
    """Доля банка: 0, если выгоды нет."""
    k = (p * odds - 1) / (odds - 1)
    return round(min(MAX_SHARE, k * KELLY), 4) if k > 0 else 0.0


def quality(m, claude, now):
    """Чего мы знаем о матче. Это список проверок, а не выдуманный процент."""
    st = m.get("stat")
    opinions = set(m.get("exp") or {}) | {x["site"] for x in (claude or {}).get("experts") or []}
    seen = (claude or {}).get("checked") or {}
    recent = claude and now - (claude.get("at") or 0) < 12 * 3600 * 1000
    checks = [
        ("свежая цена Pinnacle", bool(m.get("has_fair") and not m.get("line_old"))),
        ("полный список ставок misli", bool(m.get("tips_at"))),
        ("статистика обеих команд за сезон", bool(st and min(st["home"]["pl"], st["away"]["pl"]) >= 8)),
        ("независимая модель", bool(m.get("src_p"))),
        ("прогнозы минимум трёх сайтов", len(opinions) >= 3),
        ("травмы проверены за последние 12 часов", bool(recent and seen.get("injuries"))),
    ]
    n = sum(ok for _, ok in checks)
    return {"n": n, "of": len(checks), "level": "high" if n >= 5 else "mid" if n >= 3 else "low", "miss": [t for t, ok in checks if not ok]}
