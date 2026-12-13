"""Коэффициенты misli.az (открытые данные их сайта, без входа в аккаунт)."""
from common import http_json, norm_team, now_ms

BASE = "https://apivx.misli.az/api/web/v1/sportsbook"
HEADERS = {"Origin": "https://www.misli.az", "Referer": "https://www.misli.az/"}


def _competitions():
    """{competition_id: (country_code, normalized_name, name)} из меню сайта."""
    data, _ = http_json(f"{BASE}/left-menu?type=PRE_EVENT", HEADERS)
    out = {}
    for sport in data.get("data", []):
        if sport.get("st") != "SOCCER":
            continue
        for country in sport.get("c", []):
            for comp in country.get("c", []):
                out[comp["i"]] = (country.get("i"), norm_team(comp.get("n", "")), comp.get("n", ""))
    return out


def _league_for(comp_id, comps, leagues):
    cc, nname, _ = comps.get(comp_id, (None, "", ""))
    for lg in leagues:
        if comp_id in lg.get("misli_ids", []):
            return lg
        for want in lg.get("misli_names", []):
            if norm_team(want) and norm_team(want) in nname:
                return lg
    return None


def _parse_markets(ev):
    markets = []
    for m in ev.get("m", []):
        if m.get("st") != "OPEN":
            continue
        key = f'{m.get("t")}-{m.get("s")}'
        odds = {o["on"]: (o.get("od"), o.get("lodd")) for o in m.get("o", []) if o.get("od")}
        if key == "1-1":
            mk = {"key": "1x2", "name": "Исход матча", "line": None,
                  "outcomes": [("1", "П1", 1), ("X", "Ничья", 2), ("2", "П2", 3)]}
        elif key == "2-92":
            mk = {"key": "dc", "name": "Двойной шанс", "line": None,
                  "outcomes": [("1X", "1X", 1), ("12", "12", 2), ("X2", "X2", 3)]}
        elif key == "2-785":
            line = float(str(m.get("ov", "2.5")).replace(",", "."))
            mk = {"key": "ou", "name": f"Тотал голов {line:g}", "line": line,
                  "outcomes": [("O", f"ТБ {line:g}", 2), ("U", f"ТМ {line:g}", 1)]}
        elif key == "2-89":
            mk = {"key": "btts", "name": "Обе забьют", "line": None,
                  "outcomes": [("Y", "Обе забьют — да", 1), ("N", "Обе забьют — нет", 2)]}
        else:
            continue
        outs = []
        for okey, label, on in mk.pop("outcomes"):
            if on in odds:
                od, prev = odds[on]
                outs.append({"key": okey, "label": label, "odds": round(float(od), 2),
                             "prev": round(float(prev), 2) if prev else None})
        if len(outs) >= 2:
            mk["outcomes"] = outs
            markets.append(mk)
    return markets


def fetch(leagues, days_ahead):
    comps = _competitions()
    data, _ = http_json(f"{BASE}/event/0?sportType=SOCCER&betType=PRE_EVENT", HEADERS, timeout=60)
    events = data.get("data", {}).get("e", [])
    horizon = now_ms() + days_ahead * 86400000
    out = []
    for ev in events:
        ko = ev.get("d", 0)  # поле "l" значит «будет в лайве», а не «идёт сейчас»
        if ko < now_ms() or ko > horizon:
            continue
        lg = _league_for(ev.get("cp"), comps, leagues)
        if not lg or len(ev.get("p", [])) < 2:
            continue
        markets = _parse_markets(ev)
        if not markets:
            continue
        out.append({
            "id": ev["i"],
            "league": lg["key"],
            "league_name": lg["name"],
            "kickoff": ko,
            "home": ev["p"][0]["n"],
            "away": ev["p"][1]["n"],
            "mbs": ev.get("mbs", 1),
            "markets": markets,
        })
    out.sort(key=lambda x: x["kickoff"])
    return out


def fetch_live():
    """Живой счёт: {id матча: {"gh", "ga", "min"}}. Дополнительное время не берём: ставки считаются по 90 минутам."""
    data, _ = http_json(f"{BASE}/event/0?sportType=SOCCER&betType=LIVE", HEADERS, timeout=60)
    out = {}
    for ev in (data.get("data") or {}).get("e", []):
        sc = ev.get("sc") or {}
        gh, ga = (sc.get("ht") or {}).get("r"), (sc.get("at") or {}).get("r")
        if type(gh) is int and type(ga) is int and not any(w in str(sc.get("s")).upper() for w in ("EXTRA", "OVER", "PENAL")):
            out[ev["i"]] = {"gh": gh, "ga": ga, "min": sc.get("min")}
    return out
