"""football-data.org: результаты, форма и таблица. Бесплатно: 12 турниров, 10 запросов в минуту.
Условия сервиса требуют подпись в приложении: "Football data provided by the Football-Data.org API"."""
import time
from datetime import datetime, timedelta, timezone

from common import HttpError, http_json, iso_to_ms, log, match_events, now_ms

BASE = "https://api.football-data.org/v4"
H = 3600 * 1000
REFRESH = 6 * H      # форма и таблица лиги
PER_RUN = 4          # лиг за один запуск, чтобы не упереться в 10 запросов в минуту
STATUS = {"FINISHED": "FT", "POSTPONED": "PST", "CANCELLED": "CANC", "AWARDED": "AWD"}


def _match(x):
    s = x.get("score") or {}
    g = (s.get("regularTime") if s.get("duration", "REGULAR") != "REGULAR" else s.get("fullTime")) or {}  # ставки считаются по 90 минутам
    return {"id": x.get("id"), "k": iso_to_ms(x["utcDate"]), "h": x["homeTeam"]["name"], "a": x["awayTeam"]["name"],
            "gh": g.get("home"), "ga": g.get("away"), "st": STATUS.get(x["status"], x["status"])}


def _table(rows):
    """Из сыгранных матчей сезона: очки, место, форма и голы за последние 5 игр, счёт последних 8, [игры, забито, пропущено] дома (H) и в гостях (A)."""
    t = {}
    played = sorted((r for r in rows if r["st"] == "FT" and r["gh"] is not None and r["ga"] is not None), key=lambda r: r["k"])
    for r in played:
        for me, gf, ga in ((r["h"], r["gh"], r["ga"]), (r["a"], r["ga"], r["gh"])):
            t.setdefault(me, []).append((gf, ga))
    out = {}
    for name, gs in t.items():
        last = gs[-5:]
        out[name] = {"pl": len(gs), "pts": sum(3 if f > a else f == a for f, a in gs), "gd": sum(f - a for f, a in gs), "gs": sum(f for f, _ in gs),
                     "form": "".join("W" if f > a else "L" if f < a else "D" for f, a in last),
                     "last": [list(x) for x in gs[-8:]],
                     **{side: [sum(r[me] == name for r in played), sum(r[f] for r in played if r[me] == name), sum(r[a] for r in played if r[me] == name)]
                        for side, me, f, a in (("H", "h", "gh", "ga"), ("A", "a", "ga", "gh"))},
                     "gf": round(sum(f for f, _ in last) / len(last), 1), "ga": round(sum(a for _, a in last) / len(last), 1)}
    for i, name in enumerate(sorted(out, key=lambda n: (-out[n]["pts"], -out[n]["gd"], -out[n]["gs"], n))):
        out[name]["pos"] = i + 1
    return out


def _avg(rows):
    """Сколько в среднем забивают в этой лиге хозяева и гости."""
    done = [r for r in rows if r["st"] == "FT" and r["gh"] is not None and r["ga"] is not None]
    return [round(sum(r[k] for r in done) / len(done), 3) for k in ("gh", "ga")] if len(done) >= 20 else None


def _facts(rows):
    """Чем отличается лига: доля побед хозяев, ничьих, гостей и голов. Только сыгранные матчи этого сезона."""
    d = [(r["gh"], r["ga"]) for r in rows if r["st"] == "FT" and r["gh"] is not None and r["ga"] is not None]
    if len(d) < 20:
        return None
    share = lambda f: round(sum(f(h, a) for h, a in d) / len(d), 3)
    return {"n": len(d), "home": share(lambda h, a: h > a), "draw": share(lambda h, a: h == a), "away": share(lambda h, a: h < a),
            "goals": round(sum(h + a for h, a in d) / len(d), 2), "over25": share(lambda h, a: h + a > 2), "btts": share(lambda h, a: h > 0 and a > 0)}


def pack(rows):
    """Сыгранные матчи коротко: [начало в секундах, хозяева, гости, голы хозяев, голы гостей]. По ним считаются рейтинги и сравниваются модели."""
    return sorted([r["k"] // 1000, r["h"], r["a"], r["gh"], r["ga"]] for r in rows if r["st"] == "FT" and r["gh"] is not None and r["ga"] is not None)


def backfill(key, leagues, hist, now, per_run=8, seasons=3):
    """Прошлые сезоны: каждый берём один раз и больше не трогаем. Сбой или отказ сервиса остальным данным не мешает.
    hist: {"лига:год": {"at", "rows"}}; у недоступного сезона вместо rows стоит off."""
    if not key or now < hist.get("retry_at", 0):
        return []
    d = datetime.fromtimestamp(now / 1000, timezone.utc)
    year = d.year if d.month >= 7 else d.year - 1
    todo = [(lg, y) for y in range(year - 1, year - 1 - seasons, -1) for lg in leagues if lg.get("fd") and lg["key"] != "ucl" and f"{lg['key']}:{y}" not in hist]
    for lg, y in todo[:per_run]:
        try:
            rows = pack(_get(key, f"/competitions/{lg['fd']}/matches?season={y}", [1]))
        except HttpError as e:
            if e.status in (400, 403, 404):   # этого сезона в бесплатном доступе нет
                hist[f"{lg['key']}:{y}"] = {"at": now, "off": e.status}
                continue
            hist["retry_at"] = now + H
            return [f"прошлые сезоны: HTTP {e.status}"]
        hist[f"{lg['key']}:{y}"] = {"at": now, "rows": rows}
        log("прошлый сезон", lg["key"], y, len(rows))
    return []


def _get(key, path, calls):
    if calls:
        time.sleep(6.5)
    calls.append(path)
    data, _ = http_json(BASE + path, {"X-Auth-Token": key})
    return [_match(x) for x in data.get("matches", []) if (x.get("homeTeam") or {}).get("name") and (x.get("awayTeam") or {}).get("name")]


def update(key, leagues, matches, waiting, cache, now):
    """waiting: сыгранные матчи без итога {id: {league, kickoff, home, away}}. Возвращает (итоги по id, ошибки)."""
    comps = cache.setdefault("comps", {})
    if not key or now < cache.get("retry_at", 0):
        return {}, [cache["error"]] if key and cache.get("error") else []
    cache.pop("error", None)
    calls, done = [], {}
    try:
        codes = {lg["key"]: lg["fd"] for lg in leagues if lg.get("fd")}
        wait = {k: v for k, v in waiting.items() if v["league"] in codes}
        if wait:  # один запрос на все лиги сразу
            day = lambda ms, plus: (datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(days=plus)).strftime("%Y-%m-%d")
            rows = _get(key, f"/matches?competitions={','.join(sorted(set(codes.values())))}"
                             f"&dateFrom={day(min(v['kickoff'] for v in wait.values()), 0)}&dateTo={day(now, 1)}", calls)
            rows = [r for r in rows if r["st"] in ("PST", "CANC", "AWD") or r["st"] == "FT" and r["gh"] is not None and r["ga"] is not None]
            ours = list(wait.items())
            for i, j in match_events(ours, rows, lambda x: (x[1]["kickoff"], x[1]["home"], x[1]["away"]), lambda r: (r["k"], r["h"], r["a"])).items():
                done[ours[i][0]] = {"gh": rows[j]["gh"], "ga": rows[j]["ga"], "status": rows[j]["st"]}
        playing = {m["league"] for m in matches}
        old = sorted((k for k in codes if k in playing and (now - comps.get(k, {}).get("at", 0) > REFRESH or "rows" not in comps[k])), key=lambda k: comps.get(k, {}).get("at", 0))
        for k in old[:PER_RUN]:
            rows = _get(key, f"/competitions/{codes[k]}/matches", calls)
            comps[k] = {"at": now_ms(), "teams": _table(rows), "avg": _avg(rows), "facts": _facts(rows), "rows": pack(rows),
                        "next": [{f: r[f] for f in ("id", "k", "h", "a")} for r in rows if now - 3 * H < r["k"] < now + 9 * 24 * H]}
            log("football-data", k, len(rows))
    except HttpError as e:
        cache["error"] = f"HTTP {e.status}"
        cache["retry_at"] = now + (6 * H if e.status in (400, 401, 403) else H // 2)  # ключ не принят или сервис занят: не стучимся каждый запуск
        return done, [cache["error"]]
    return done, []


def attach(matches, cache):
    """Матчу добавляем stat: форма, голы, место обеих команд."""
    comps = cache.get("comps", {})
    home_league = {n: t for k, c in comps.items() if k != "ucl" for n, t in c["teams"].items()}
    by = {}
    for m in matches:
        m["stat"] = None
        by.setdefault(m["league"], []).append(m)
    for k, ms in by.items():
        c = comps.get(k)
        if not c:
            continue
        for i, j in match_events(ms, c["next"], lambda m: (m["kickoff"], m["home"], m["away"]), lambda r: (r["k"], r["h"], r["a"])).items():
            r = c["next"][j]
            # в Лиге чемпионов форму берём из домашнего чемпионата
            t = [(home_league if k == "ucl" else {}).get(n) or c["teams"].get(n) for n in (r["h"], r["a"])]
            if all(t):
                ms[i]["stat"] = {"home": t[0], "away": t[1], "avg": c.get("avg")}
            h2h = (cache.get("h2h") or {}).get(str(r.get("id")))
            if h2h and h2h.get("rows"):
                ms[i]["h2h"] = h2h["rows"]
            ms[i]["fd_id"] = r.get("id")
            ms[i]["fd_names"] = [r["h"], r["a"]]


def head2head(key, matches, cache, now, per_run=2):
    """Прошлые встречи команд для ближайших матчей: не больше двух запросов за запуск, один раз на матч.
    Сбой здесь не трогает результаты и форму. На шанс не влияет, только показываем."""
    store = cache.setdefault("h2h", {})
    for k in [k for k, v in store.items() if now - v["at"] > 10 * 24 * H]:
        del store[k]
    if not key or now < max(cache.get("h2h_off", 0), cache.get("retry_at", 0)):
        return []
    todo = sorted((m for m in matches if m.get("fd_id") and 0 < m["kickoff"] - now < 36 * H and str(m["fd_id"]) not in store), key=lambda m: m["kickoff"])
    for m in todo[:per_run]:
        try:
            rows = [r for r in _get(key, f"/matches/{int(m['fd_id'])}/head2head?limit=10", [1]) if r["st"] == "FT" and r["gh"] is not None and r["ga"] is not None]
        except HttpError as e:
            cache["h2h_off"] = now + (H // 2 if e.status == 429 else 24 * H)
            return [f"встречи команд: HTTP {e.status}"]
        rows = [{f: r[f] for f in ("k", "h", "a", "gh", "ga")} for r in sorted(rows, key=lambda r: -r["k"])[:6]]
        store[str(m["fd_id"])] = {"at": now, "rows": rows}
        m["h2h"] = rows
    return []
