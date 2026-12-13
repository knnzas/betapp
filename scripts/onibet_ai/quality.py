"""Качество данных матча: 0–100 по списку проверок. Это не шанс ставки, а ответ на вопрос «достаточно ли мы знаем»."""
H = 3600 * 1000
LINE_H = 3            # цена Pinnacle годится 3 часа
PRICE_MIN = 45        # цены misli по матчу: не старше 45 минут
STAT_H = 24
NEWS_H = 12


def _one(m):
    k = next((k for k in m["markets"] if k["key"] == "1x2"), None)
    return (k, {o["key"]: o for o in k["outcomes"]}) if k and len(k["outcomes"]) == 3 else (None, None)


def conflict(m):
    """Насколько источники спорят об исходе: самый большой разрыв шанса победы и между кем он."""
    _, o = _one(m)
    if not o:
        return 0.0, None
    src = {}
    if m.get("has_fair") and not m.get("line_old"):
        src["букмекеры"] = {k: v["fair_p"] for k, v in o.items()}
    elif all(v.get("misli_p") for v in o.values()):
        src["misli"] = {k: v["misli_p"] for k, v in o.items()}
    for name, p in (m.get("src_p") or {}).items():
        src["ClubElo" if name == "clubelo" else name] = p
    best = (0.0, None)
    names = list(src)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d = max(abs(src[a][k] - src[b][k]) for k in ("1", "2"))
            if d > best[0]:
                best = (d, f"{a} и {b}")
    return best


def assess(m, claude, now, stat_at=None):
    k, o = _one(m)
    st = m.get("stat")
    opinions = set(m.get("exp") or {}) | {x["site"] for x in (claude or {}).get("experts") or []}
    seen = (claude or {}).get("checked") or {}
    news = bool(claude) and now - (claude.get("at") or 0) < NEWS_H * H
    soon = m["kickoff"] - now < 1.5 * H
    gap, who = conflict(m)
    sane = bool(o) and all(1.01 < v["odds"] < 101 for v in o.values()) and (k.get("margin") is None or 0.0 < k["margin"] < 0.25)
    checks = [   # (что проверяем, вес, выполнено)
        ("свежая цена Pinnacle или рынка", 25, bool(m.get("has_fair") and not m.get("line_old"))),
        ("свежие цены misli по всем ставкам", 15, bool(m.get("tips_at") and now - m["tips_at"] <= PRICE_MIN * 60000)),
        ("статистика обеих команд за сезон", 15, bool(st and min(st["home"]["pl"], st["away"]["pl"]) >= 8 and (stat_at is None or now - stat_at < STAT_H * H))),
        ("независимая модель", 10, bool(m.get("src_p"))),
        ("прогнозы минимум трёх сайтов", 10, len(opinions) >= 3),
        ("травмы проверены за последние 12 часов", 15, bool(news and seen.get("injuries"))),
        ("официальные составы" if soon else "новости проверены за последние 12 часов", 10, bool(news and seen.get("lineups" if soon else "news"))),
    ]
    score = sum(w for _, w, ok in checks if ok)
    warn = []
    if gap >= 0.15:
        score -= 15
        warn.append(f"{who} расходятся на {gap * 100:.0f} пунктов")
    if not sane:
        score -= 30
        warn.append("коэффициенты misli выглядят неправильно")
    score = max(0, score)
    return {"score": score, "level": "high" if score >= 75 else "mid" if score >= 45 else "low", "n": sum(ok for _, _, ok in checks), "of": len(checks),
            "miss": [t for t, _, ok in checks if not ok], "warn": warn, "broken": not sane}
