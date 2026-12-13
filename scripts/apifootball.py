"""API-Football: матчи, составы, травмы, прогнозы, результаты. Бесплатно 100 запросов в день."""
import time
from datetime import datetime, timedelta, timezone

from common import HttpError, http_json, iso_to_ms, log, now_ms

BASE = "https://v3.football.api-sports.io"
H = 3600 * 1000


class Budget:
    def __init__(self, state, daily_limit):
        st = state.setdefault("apif", {})
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if st.get("day") != today:
            st.update({"day": today, "used": 0, "pred_today": 0})
        self.st = st
        self.limit = daily_limit
        self.last_call = 0.0
        # доступ закрыт сервисом: не стучимся каждый запуск, проверяем раз в 12 часов
        self.blocked = st.get("suspended") if now_ms() - st.get("suspended_at", 0) < 12 * H else None

    def ok(self, n=1):
        return self.blocked is None and self.st["used"] + n <= self.limit


class Client:
    def __init__(self, key, budget):
        self.key = key
        self.b = budget

    def get(self, path):
        if not self.key:
            raise HttpError(0, "нет ключа API_FOOTBALL_KEY")
        if not self.b.ok():
            raise HttpError(0, "дневной лимит API-Football исчерпан")
        wait = 6.5 - (time.time() - self.b.last_call)  # бесплатно ~10 запросов в минуту
        if wait > 0:
            time.sleep(wait)
        self.b.last_call = time.time()
        data, headers = http_json(BASE + path, {"x-apisports-key": self.key})
        self.b.st["used"] += 1
        rem = headers.get("x-ratelimit-requests-remaining")
        if rem is not None:
            self.b.st["server_remaining"] = int(rem)
            if int(rem) <= 2:
                self.b.blocked = "лимит на сервере"
        errs = data.get("errors")
        if errs:
            msg = "; ".join(f"{k}: {v}" for k, v in errs.items()) if isinstance(errs, dict) else str(errs)
            low = msg.lower()
            if any(w in low for w in ("token", "key", "suspended", "request limit", "reached the limit")):
                self.b.blocked = msg
                if "suspended" in low:
                    self.b.st.update({"suspended": msg[:140], "suspended_at": now_ms()})
            raise HttpError(200, msg)
        self.b.st.pop("suspended", None)
        return data.get("response", [])


def _fixture(item):
    f, t, g = item["fixture"], item["teams"], item["goals"]
    if f["status"]["short"] in ("AET", "PEN", "ET", "BT", "P"):  # ставки считаются по основному времени
        g = (item.get("score") or {}).get("fulltime") or g
    return {"id": f["id"], "kickoff": iso_to_ms(f["date"]), "status": f["status"]["short"],
            "league": item["league"]["id"], "home": t["home"]["name"], "away": t["away"]["name"],
            "gh": g.get("home"), "ga": g.get("away"), "el": f["status"].get("elapsed")}


def _prediction(resp):
    if not resp:
        return None
    r = resp[0]
    p = r.get("predictions", {})
    pct = p.get("percent") or {}

    def num(x):
        try:
            return round(float(str(x).rstrip("%")) / 100, 3)
        except ValueError:
            return None

    teams = r.get("teams", {})
    comp = r.get("comparison", {})
    return {
        "p": {"1": num(pct.get("home")), "X": num(pct.get("draw")), "2": num(pct.get("away"))},
        "advice": p.get("advice"),
        "under_over": p.get("under_over"),
        "winner": (p.get("winner") or {}).get("name"),
        "form": {"home": (teams.get("home", {}).get("league", {}) or {}).get("form", "")[-6:],
                 "away": (teams.get("away", {}).get("league", {}) or {}).get("form", "")[-6:]},
        "last5": {side: {"att": teams.get(side, {}).get("last_5", {}).get("att"),
                         "def": teams.get(side, {}).get("last_5", {}).get("def"),
                         "gf": ((teams.get(side, {}).get("last_5", {}).get("goals") or {}).get("for") or {}).get("average"),
                         "ga": ((teams.get(side, {}).get("last_5", {}).get("goals") or {}).get("against") or {}).get("average")}
                  for side in ("home", "away")},
        "comparison": {k: v for k, v in comp.items() if isinstance(v, dict)},
        "h2h": [{"date": h["fixture"]["date"][:10], "home": h["teams"]["home"]["name"], "away": h["teams"]["away"]["name"],
                 "gh": h["goals"]["home"], "ga": h["goals"]["away"]} for h in (r.get("h2h") or [])[:5]],
    }


def _lineups(resp):
    if len(resp) < 2:
        return None
    out = []
    for t in resp[:2]:
        out.append({"team": t["team"]["name"], "formation": t.get("formation"),
                    "coach": (t.get("coach") or {}).get("name"),
                    "xi": [{"n": p["player"]["name"], "no": p["player"].get("number"), "pos": p["player"].get("pos")}
                           for p in t.get("startXI", [])]})
    if not out[0]["xi"]:
        return None
    return out


def _injuries(resp):
    return [{"player": i["player"]["name"], "team": i["team"]["name"],
             "type": i["player"].get("type"), "reason": i["player"].get("reason")} for i in resp]


def refresh_fixtures(client, cache, league_ids, due=()):
    """Список матчей по датам (1 запрос на дату, все лиги сразу). due: даты, где матч купона доиграли, а итога ещё нет."""
    fx = cache.setdefault("fixtures", {})
    now = now_ms()
    today = datetime.now(timezone.utc).date()
    start_today = int(datetime(today.year, today.month, today.day, tzinfo=timezone.utc).timestamp() * 1000)
    # бесплатный тариф даёт только вчера / сегодня / завтра
    plan = [(today - timedelta(days=1), "y"), (today, 3 * H), (today + timedelta(days=1), 3 * H)]
    errors = []
    if client.b.blocked:
        return [f"доступ закрыт: {client.b.blocked[:120]}"]
    for d, max_age in plan:
        ds = d.strftime("%Y-%m-%d")
        c = fx.get(ds)
        if max_age == "y":
            need = not c or c["fetched_at"] < start_today + H
        else:
            need = not c or now - c["fetched_at"] > max_age
        if c and ds in due and now - c["fetched_at"] > 13 * 60000 and client.b.ok(8):
            need = True
        if not need:
            continue
        try:
            items = client.get(f"/fixtures?date={ds}&timezone=UTC")
        except HttpError as e:
            errors.append(f"fixtures {ds}: {str(e)[:120]}")
            if client.b.blocked:
                break
            continue
        fx[ds] = {"fetched_at": now, "items": [_fixture(i) for i in items if i["league"]["id"] in league_ids]}
        log("api-football fixtures", ds, len(fx[ds]["items"]))
    for ds in list(fx):
        if ds < (today - timedelta(days=3)).strftime("%Y-%m-%d"):
            del fx[ds]
    return errors


def all_fixtures(cache):
    out = []
    for c in cache.get("fixtures", {}).values():
        out.extend(c["items"])
    return out


def enrich(client, cache, targets, pred_limit):
    """targets: список (priority, fixture, is_pick). Тянет прогнозы, составы, травмы в пределах бюджета."""
    preds = cache.setdefault("predictions", {})
    lineups = cache.setdefault("lineups", {})
    injuries = cache.setdefault("injuries", {})
    tries = cache.setdefault("lineup_tries", {})
    now = now_ms()
    errors = []
    targets = sorted(targets, key=lambda t: t[0])

    def safe(fn):
        try:
            return fn(), None
        except HttpError as e:
            return None, str(e)

    # 1) составы — только для матчей с рекомендацией, за 75 минут до начала; резерв 10 запросов на результаты
    for _, f, is_pick in targets:
        fid = str(f["id"])
        until = f["kickoff"] - now
        if not is_pick or fid in lineups or not (-15 * 60000 < until < 75 * 60000) or tries.get(fid, 0) >= 3:
            continue
        if not client.b.ok(10):
            break
        tries[fid] = tries.get(fid, 0) + 1
        res, err = safe(lambda: _lineups(client.get(f"/fixtures/lineups?fixture={fid}")))
        if err:
            errors.append(f"lineups {fid}: {err}")
        elif res:
            lineups[fid] = {"fetched_at": now, "teams": res}
            log("составы получены", f["home"], "-", f["away"])

    # 2) прогнозы модели API-Football — по одному разу на матч, ближайшие 48 часов
    for _, f, is_pick in targets:
        fid = str(f["id"])
        if fid in preds or f["kickoff"] - now > 48 * H or f["kickoff"] < now:
            continue
        if client.b.st.get("pred_today", 0) >= pred_limit or not client.b.ok(15):
            break
        res, err = safe(lambda: _prediction(client.get(f"/predictions?fixture={fid}")))
        client.b.st["pred_today"] = client.b.st.get("pred_today", 0) + 1
        if err:
            errors.append(f"predictions {fid}: {err}")
        else:
            preds[fid] = {"fetched_at": now, "data": res}

    # 3) травмы — только для матчей с рекомендацией, за сутки до начала
    for _, f, is_pick in targets:
        fid = str(f["id"])
        if not is_pick or fid in injuries or f["kickoff"] - now > 24 * H or f["kickoff"] < now:
            continue
        if not client.b.ok(12):
            break
        res, err = safe(lambda: _injuries(client.get(f"/injuries?fixture={fid}")))
        if err:
            errors.append(f"injuries {fid}: {err}")
        else:
            injuries[fid] = {"fetched_at": now, "items": res}

    # чистим кэш от прошедших матчей
    keep = {str(f["id"]) for _, f, _ in targets}
    for store in (preds, lineups, injuries, tries):
        for k in list(store):
            if k not in keep:
                v = store[k]
                ts = v.get("fetched_at", 0) if isinstance(v, dict) else 0
                if not isinstance(v, dict) or now - ts > 72 * H:
                    del store[k]
    return errors
