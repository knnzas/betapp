"""Статистика по дням: сколько матчей сравнили, какой был лучший перевес, сколько набралось ставок.
Нужна, чтобы честно ответить на вопрос «как часто на misli вообще бывает value»."""
from common import local_dt

H = 3600 * 1000
KEEP_DAYS = 60
MAX_AGE_MIN = 3 * 60  # только свежая линия: со старой «лучший перевес» — это просто сдвиг рынка, а не value


def best_outcome(m, cfg):
    """Лучший исход матча по тем же правилам, что и рекомендация, но без порога перевеса."""
    age = m.get("sharp_age_min")
    if age is None or age > MAX_AGE_MIN:
        return None
    ok = [(o["ev"], mk, o) for mk in m["markets"] for o in mk["outcomes"]
          if o.get("ev") is not None and o["ev"] <= 0.30 and o["fair_p"] >= cfg["min_prob"] and o["odds"] <= cfg["max_odds"]]
    return max(ok, key=lambda x: x[0]) if ok else None


def update(stats, matches, now, tz, cfg, label):
    """Дописывает текущий запуск в сегодняшний день. Матч за день считается один раз."""
    days = stats.setdefault("days", {})
    d = days.setdefault(local_dt(now, tz).strftime("%Y-%m-%d"),
                        {"runs": 0, "compared": [], "picks": [], "notify": [], "best": None})
    d["runs"] += 1
    d["last_at"] = now

    def add(key, mid):
        if mid not in d[key]:
            d[key].append(mid)

    for m in matches:
        if m["kickoff"] <= now:
            continue
        b = best_outcome(m, cfg)
        if not b:
            continue
        ev, mk, o = b
        add("compared", m["id"])
        if m.get("pick"):
            add("picks", m["id"])
            if m["pick"]["ev"] >= cfg["notify_min_ev"] and m["kickoff"] - now < 36 * H:
                add("notify", m["id"])
        if d["best"] is None or ev > d["best"]["ev"]:
            d["best"] = {"ev": ev, "home": m["home"], "away": m["away"], "odds": o["odds"], "fair_odds": o["fair_odds"],
                         "label": label(m, mk["key"], o["key"], mk.get("line")), "at": now}
    for k in sorted(days)[:-KEEP_DAYS]:
        del days[k]
    return stats
