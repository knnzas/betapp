"""Кто угадывает лучше: запоминаем прогнозы источников до матча и сверяем с результатом.
Заодно считаем, что было бы, если каждый раз ставить 1 ₼ по простой тактике."""
H = 3600 * 1000
KEEP = 600        # сколько сыгранных матчей храним
OUT = ("1", "X", "2")
NAMES = {"pinnacle": "Pinnacle", "market": "Рынок (средняя)", "misli": "misli.az", "apif": "API-Football", "claude": "Claude"}


def _top(p):
    return max(OUT, key=lambda k: p[k])


def _value(row):
    """Самый близкий к честной цене исход (или выгодный, если такой есть)."""
    p = row["p"].get("pinnacle")
    return max(OUT, key=lambda k: p[k] * row["odds"][k]) if p else None


# тактика: строка -> исход или None (пропускаем матч)
TACTICS = {
    "fav": ("Всегда фаворит misli", lambda r: min(OUT, key=lambda k: r["odds"][k])),
    "claude": ("Исход от Claude", lambda r: _top(r["p"]["claude"]) if "claude" in r["p"] else None),
    "fair": ("Где цена лучше", _value),
}


def record(rows, matches, claude, now):
    """До начала матча обновляем прогнозы; после начала строка уже не меняется."""
    for m in matches:
        mk = next((x for x in m["markets"] if x["key"] == "1x2"), None)
        if m["kickoff"] <= now or not mk or len(mk["outcomes"]) != 3:
            continue
        o = {x["key"]: x for x in mk["outcomes"]}
        got = {"misli": {k: o[k].get("misli_p") for k in OUT}}
        if m.get("has_fair") and not m.get("line_old"):
            got["market"] = {k: o[k].get("market_p") for k in OUT}
            if o["1"].get("src") == "Pinnacle":
                got["pinnacle"] = {k: o[k].get("fair_p") for k in OUT}
        got["claude"] = ((claude.get("matches") or {}).get(str(m["id"])) or {}).get("p") or {}
        got.update(m.get("src_p") or {})
        row = rows.setdefault(str(m["id"]), {"p": {}})
        row.update({"home": m["home"], "away": m["away"], "kickoff": m["kickoff"], "odds": {k: o[k]["odds"] for k in OUT}})
        for name, p in got.items():
            if all(p.get(k) is not None for k in OUT):
                row["p"][name] = {k: round(p[k], 4) for k in OUT}
        for x in ((claude.get("matches") or {}).get(str(m["id"])) or {}).get("experts") or []:
            row.setdefault("e", {})[x["site"]] = x["pick"]
        if m.get("exp"):
            row.setdefault("e", {}).update(m["exp"])


def settle(rows, results, now):
    for mid, row in list(rows.items()):
        res = results.get(mid)
        if "r" not in row and res:
            if res["status"] not in ("FT", "AET", "PEN") or res["gh"] is None or res["ga"] is None:  # отмены не считаем; счёт за 90 минут
                del rows[mid]
                continue
            row["r"] = "1" if res["gh"] > res["ga"] else "2" if res["ga"] > res["gh"] else "X"
        elif "r" not in row and row["kickoff"] < now - 5 * 24 * H:
            del rows[mid]
    done = sorted((k for k in rows if "r" in rows[k]), key=lambda k: rows[k]["kickoff"])
    for k in done[:-KEEP]:
        del rows[k]


def _brier(p, r):
    return sum((p[k] - (k == r)) ** 2 for k in OUT)


def summary(rows, names, now):
    done = {k: r for k, r in rows.items() if "r" in r}
    sources = {}
    for s in {s for r in done.values() for s in r["p"]}:
        ms = [r for r in done.values() if s in r["p"]]
        both = [r for r in ms if "pinnacle" in r["p"]]
        sources[s] = {"name": names.get(s, s), "n": len(ms), "hit": round(sum(_top(r["p"][s]) == r["r"] for r in ms) / len(ms), 4),
                      "brier": round(sum(_brier(r["p"][s], r["r"]) for r in ms) / len(ms), 4),
                      # честное сравнение: только на матчах, где есть и Pinnacle; плюс = хуже Pinnacle
                      "vs": round(sum(_brier(r["p"][s], r["r"]) - _brier(r["p"]["pinnacle"], r["r"]) for r in both) / len(both), 4) if both else None,
                      "vs_n": len(both)}
    tactics = {}
    for key, (name, f) in TACTICS.items():
        bets = [(r, f(r)) for r in done.values()]
        bets = [(r, o) for r, o in bets if o]
        if bets:
            won = [r["odds"][o] for r, o in bets if o == r["r"]]
            tactics[key] = {"name": name, "n": len(bets), "won": len(won), "profit": round(sum(won) - len(bets), 2)}
    experts = {}
    for r in done.values():
        for site, o in (r.get("e") or {}).items():
            e = experts.setdefault(site, {"n": 0, "won": 0, "profit": 0})
            e["n"] += 1
            e["won"] += o == r["r"]
            e["profit"] = round(e["profit"] + (r["odds"][o] - 1 if o == r["r"] else -1), 2)
    wait = {}  # мнения записаны, матч ещё не сыгран
    for r in rows.values():
        if "r" not in r:
            for site in r.get("e") or {}:
                wait[site] = wait.get(site, 0) + 1
    last = sorted(done.items(), key=lambda x: -x[1]["kickoff"])[:150]
    return {"at": now, "sources": sources, "tactics": tactics, "experts": experts, "wait": wait,
            "matches": {k: {"home": r["home"], "away": r["away"], "kickoff": r["kickoff"], "r": r["r"],
                            "top": {s: _top(p) for s, p in r["p"].items()}} for k, r in last}}
