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


# Подтип ставки на misli -> (наш рынок, исходы по номерам). Берём только то, что можно проверить по счёту матча.
OU2 = {1: "U", 2: "O"}
FULL = {
    1: ("1x2", {1: "1", 2: "X", 3: "2"}), 92: ("dc", {1: "1X", 2: "12", 3: "X2"}), 696: ("dnb", {1: "1", 2: "2"}), 100: ("hc", {1: "1", 3: "2"}),
    785: ("ou", OU2), 603: ("hou", OU2), 604: ("aou", OU2), 89: ("btts", {1: "Y", 2: "N"}), 4: ("rng", {1: "0-1", 2: "2-3", 3: "4-5", 4: "6-99"}),
    7: ("ro", {1: "1U", 2: "XU", 3: "2U", 4: "1O", 5: "XO", 6: "2O"}), 698: ("rb", {1: "1Y", 2: "1N", 3: "XY", 4: "XN", 5: "2Y", 6: "2N"}),
    700: ("ob", {1: "OY", 2: "UY", 3: "ON", 4: "UN"}), 731: ("or", {1: "1U"}), 732: ("or", {1: "1O"}), 733: ("or", {1: "2U"}), 734: ("or", {1: "2O"}),
    735: ("or", {1: "XU"}), 736: ("or", {1: "XO"}), 643: ("hwn", {1: "Y"}), 644: ("awn", {1: "Y"}),
}
LINED = ("hc", "ou", "hou", "aou", "ro", "ob", "or")


def fetch_full(event_id):
    """Все ставки одного матча: [(рынок, линия, исход, коэффициент, как называется на misli)]."""
    data, _ = http_json(f"{BASE}/event/{event_id}/single", HEADERS)
    out = []
    for q in (data.get("data") or {}).get("m") or []:
        market, outs = FULL.get(q.get("st"), (None, {}))
        if not market or q.get("s") != 1 or (q["st"] == 1) != (q.get("t") == 1):
            continue
        line = None
        if market in LINED:
            try:
                line = float(str(q.get("ov")).replace(",", "."))
            except ValueError:
                continue
        for o in q.get("o", []):
            if o.get("on") in outs and (o.get("od") or 0) > 1.01:
                name = " ".join(str(q.get("n", "")).replace("{0}", "").split())
                out.append((market, line, outs[o["on"]], round(float(o["od"]), 2), f"{name} → {' '.join(str(o.get('n', '')).split())}"))
    return out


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
