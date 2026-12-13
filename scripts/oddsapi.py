"""The Odds API: «честные» линии Pinnacle и рынка. Бесплатно 500 кредитов в месяц — экономим."""
import calendar
import math
from datetime import datetime, timezone
from urllib.parse import urlencode

from common import HttpError, http_json, iso_to_ms, log, now_ms

BASE = "https://api.the-odds-api.com/v4/sports"
SHARP_KEEP_MS = 36 * 3600 * 1000
DAY = 24 * 3600 * 1000
CLOSE = 2 * 3600 * 1000
FRESH = 3 * 3600 * 1000  # сколько линия годится для ставки (max_line_age_hours)


def _simplify(ev):
    books = {}
    for b in ev.get("bookmakers", []):
        bk = {}
        for m in b.get("markets", []):
            if m["key"] == "h2h":
                d = {}
                for o in m["outcomes"]:
                    if o["name"] == ev["home_team"]:
                        d["1"] = o["price"]
                    elif o["name"] == ev["away_team"]:
                        d["2"] = o["price"]
                    elif o["name"].lower() == "draw":
                        d["X"] = o["price"]
                if len(d) == 3:
                    bk["h2h"] = d
            elif m["key"] == "totals":
                tot = {}
                for o in m["outcomes"]:
                    line = str(o.get("point"))
                    tot.setdefault(line, {})["O" if o["name"].lower() == "over" else "U"] = o["price"]
                bk["totals"] = {k: v for k, v in tot.items() if len(v) == 2}
        if bk:
            books[b["key"]] = bk
    return {"home": ev["home_team"], "away": ev["away_team"], "kickoff": iso_to_ms(ev["commence_time"]), "books": books}


def _daily_allowance(st):
    """Сколько кредитов можно потратить сегодня, чтобы хватило до конца месяца."""
    today = datetime.now(timezone.utc)
    month = today.strftime("%Y-%m")
    if st.get("month") != month:
        st.update({"month": month, "remaining": st.get("remaining_reset", 500), "used_today": 0, "day": None})
    if st.get("day") != today.strftime("%Y-%m-%d"):
        st["day"] = today.strftime("%Y-%m-%d")
        st["used_today"] = 0
    remaining = st.get("remaining", 500)
    # в выходные матчей в разы больше, поэтому им тройная доля; потраченное сегодня возвращаем в остаток, чтобы не вычесть дважды
    last = calendar.monthrange(today.year, today.month)[1]
    weight = [3 if calendar.weekday(today.year, today.month, d) >= 5 else 1 for d in range(today.day, last + 1)]
    share = (remaining + st["used_today"]) * weight[0] // sum(weight)
    return min(remaining, max(0, share - st["used_today"])), remaining


def update(api_key, leagues, misli_matches, state, cache, regions="eu", markets="h2h,totals"):
    """Обновляет кэш линий по лигам с ближайшими матчами в пределах дневного бюджета."""
    st = state.setdefault("oddsapi", {})
    cost = len(markets.split(",")) * len(regions.split(","))
    allowance, remaining = _daily_allowance(st)
    now = now_ms()

    starts = {}
    for m in misli_matches:
        starts.setdefault(m["league"], []).append(m["kickoff"])
    starts = {k: sorted(v) for k, v in starts.items()}

    # Ставки даём только по свежей линии, поэтому главное — обновить каждую играющую сегодня лигу перед матчем.
    # 0: линия к началу матча устареет, а до него < 2 ч; 1: повторное (раз в ~1.5 ч); 2: раннее (раз в 12 ч, до матча < 24 ч).
    # Повторные и ранние берут только то, что останется сверх запаса на обязательные обновления.
    day_end = (now // DAY + 1) * DAY

    def needed(key):
        """Сколько ещё обязательных обновлений нужно лиге сегодня (утренние и вечерние матчи — отдельно)."""
        n, covered = 0, cache.get(key, {}).get("fetched_at", 0) + FRESH
        for k in starts[key]:
            if k > covered and k - CLOSE < day_end:
                n += 1
                covered = k - CLOSE + FRESH
        return n

    queue, active = [], []
    for lg in leagues:
        if not lg.get("odds_api") or lg["key"] not in starts:
            continue
        active.append(lg["key"])
        start = starts[lg["key"]][0]
        until = start - now
        fetched = cache.get(lg["key"], {}).get("fetched_at", 0)
        age = now - fetched
        if until < CLOSE and start > fetched + FRESH:
            queue.append((0, until, lg))
        elif until < CLOSE and age > 95 * 60 * 1000:
            queue.append((1, until, lg))
        elif until < DAY and age > 12 * 3600 * 1000:
            queue.append((2, until, lg))
    queue.sort(key=lambda x: (x[0], x[1]))
    status = {"remaining": remaining, "allowance_today": allowance, "fetched": [], "errors": []}
    if not api_key:
        status["errors"].append("нет ключа ODDS_API_KEY")
        return status
    for rank, _, lg in queue:
        if allowance < cost:
            break
        if rank and allowance - cost * sum(needed(k) for k in active) < cost:
            continue
        # тоталы стоят ещё один кредит: берём их перед матчем, если после этого хватает на все обязательные обновления
        both = rank < 2 and "totals" not in markets and allowance >= cost * (sum(needed(k) for k in active) + 2)
        qs = urlencode({"apiKey": api_key, "regions": regions, "markets": markets + (",totals" if both else ""),
                        "oddsFormat": "decimal", "dateFormat": "iso"})
        try:
            data, headers = http_json(f"{BASE}/{lg['odds_api']}/odds?{qs}")
        except HttpError as e:
            status["errors"].append(f"{lg['key']}: HTTP {e.status}")
            if e.status in (401, 429):
                break
            continue
        except Exception as e:  # сеть
            status["errors"].append(f"{lg['key']}: {type(e).__name__}")
            continue
        spent = int(headers.get("x-requests-last", cost) or cost)
        allowance -= spent
        st["used_today"] = st.get("used_today", 0) + spent
        if headers.get("x-requests-remaining"):
            st["remaining"] = int(float(headers["x-requests-remaining"]))
            used = int(float(headers.get("x-requests-used", 0)))
            st["remaining_reset"] = st["remaining"] + used
        cache[lg["key"]] = {"fetched_at": now_ms(), "events": [_simplify(e) for e in data]}
        status["fetched"].append(lg["key"])
        log("odds-api", lg["key"], len(data), "событий, осталось кредитов", st.get("remaining"))

    # чистим старое
    for k in list(cache):
        cache[k]["events"] = [e for e in cache[k].get("events", []) if e["kickoff"] > now - 3 * 3600 * 1000]
        if now - cache[k].get("fetched_at", 0) > SHARP_KEEP_MS * 3:
            del cache[k]
    status["remaining"] = st.get("remaining", remaining)
    return status


SCORES_PER_DAY = 14  # не больше стольких кредитов в день на результаты (2 за лигу)


def scores(api_key, sport, oldest, state):
    """Итоги сыгранных матчей лиги. oldest: начало самого раннего нужного матча. Стоит 2 кредита."""
    st = state.setdefault("oddsapi", {})
    _, remaining = _daily_allowance(st)
    day = st.setdefault("scores", {})
    if day.get("day") != st["day"]:
        day.update({"day": st["day"], "used": 0})
    if not api_key or remaining < 2 or day["used"] + 2 > SCORES_PER_DAY:
        return []
    qs = urlencode({"apiKey": api_key, "daysFrom": min(3, max(1, math.ceil((now_ms() - oldest) / DAY))), "dateFormat": "iso"})
    data, headers = http_json(f"{BASE}/{sport}/scores/?{qs}")
    spent = int(headers.get("x-requests-last", 2) or 2)
    day["used"] += spent
    st["used_today"] = st.get("used_today", 0) + spent
    if headers.get("x-requests-remaining"):
        st["remaining"] = int(float(headers["x-requests-remaining"]))
    out = []
    for ev in data:
        g = {x.get("name"): x.get("score") for x in ev.get("scores") or []}
        try:
            gh, ga = int(g[ev["home_team"]]), int(g[ev["away_team"]])
        except (KeyError, TypeError, ValueError):
            continue
        if ev.get("completed"):
            out.append({"home": ev["home_team"], "away": ev["away_team"], "kickoff": iso_to_ms(ev["commence_time"]), "gh": gh, "ga": ga})
    log("odds-api итоги", sport, len(out))
    return out
