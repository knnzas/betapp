"""The Odds API: «честные» линии Pinnacle и рынка. Бесплатно 500 кредитов в месяц — экономим."""
import calendar
from datetime import datetime, timezone
from urllib.parse import urlencode

from common import HttpError, http_json, iso_to_ms, log, now_ms

BASE = "https://api.the-odds-api.com/v4/sports"
SHARP_KEEP_MS = 36 * 3600 * 1000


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
        st["far_today"] = 0
    days_left = calendar.monthrange(today.year, today.month)[1] - today.day + 1
    remaining = st.get("remaining", 500)
    return max(0, remaining // days_left - st["used_today"]), remaining


def update(api_key, leagues, misli_matches, state, cache, regions="eu", markets="h2h,totals"):
    """Обновляет кэш линий по лигам с ближайшими матчами в пределах дневного бюджета."""
    st = state.setdefault("oddsapi", {})
    cost = len(markets.split(",")) * len(regions.split(","))
    allowance, remaining = _daily_allowance(st)
    now = now_ms()

    # ближайший матч misli по каждой лиге
    soonest = {}
    for m in misli_matches:
        soonest[m["league"]] = min(soonest.get(m["league"], 1 << 62), m["kickoff"])

    # «далёкие» обновления (раз в 12 ч, до матча < 24 ч) тратят не больше половины дневной нормы,
    # остальное бережём на свежую линию перед стартом (до матча < 4 ч, раз в ~1.5 ч)
    daily = allowance + st.get("used_today", 0)
    far_left = max(0, daily // 2 - st.get("far_today", 0))
    queue = []
    for lg in leagues:
        key = lg.get("odds_api")
        if not key or lg["key"] not in soonest:
            continue
        until = soonest[lg["key"]] - now
        age = now - cache.get(lg["key"], {}).get("fetched_at", 0)
        if until < 4 * 3600 * 1000 and age > 95 * 60 * 1000:
            queue.append((0, until, lg))
        elif until < 24 * 3600 * 1000 and age > 12 * 3600 * 1000:
            queue.append((1, until, lg))
    queue.sort(key=lambda x: (x[0], x[1]))
    status = {"remaining": remaining, "allowance_today": allowance, "fetched": [], "errors": []}
    if not api_key:
        status["errors"].append("нет ключа ODDS_API_KEY")
        return status
    for far, _, lg in queue:
        if allowance < cost:
            break
        if far and far_left < cost:
            continue
        qs = urlencode({"apiKey": api_key, "regions": regions, "markets": markets,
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
        if far:
            far_left -= spent
            st["far_today"] = st.get("far_today", 0) + spent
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
