"""Проверка прогнозов делом. Запись появляется до матча и потом не правится, после игры сверяется со счётом.
Итог (yield): сколько заработано с каждых 100 поставленных. ROI: рост банка, если ставить по 1% от начального.
CLV: насколько взятая цена лучше последней цены рынка перед матчем. Плюс по CLV говорит о качестве раньше, чем итог."""
import math

H = 3600 * 1000
DAY = 24 * H
KEEP = 1500
AHEAD = 24 * H
CLOSE = 3 * H       # последняя цена рынка годится для CLV, если снята не раньше чем за 3 часа до матча
OFF = {"PST", "CANC", "ABD", "AWD", "WO"}
DONE = {"FT", "AET", "PEN"}
BINS = ((0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 1.01))


def record(store, matches, found, daily, now, sports):
    """main: главный совет матча, daily: «Ставки на сегодня», bet: вердикт BET. Одна ставка на матч и вид записи."""
    led = store.setdefault("ledger", {})
    new = [("main", m, m["tips"][0], m["tips"][0].get("ai")) for m in matches if m.get("tips") and m.get("tips_at") and now < m["kickoff"] < now + AHEAD]
    new += [("daily", m, t, t.get("ai")) for m, t in daily if m["kickoff"] > now]
    new += [("bet", m, b, c) for m, b, c in found]
    for kind, m, b, c in new:
        key = f"{m['id']}:{kind}"
        if c and key not in led:
            led[key] = {"kind": kind, "sport": m.get("sport", "football"), "mid": str(m["id"]), "league": m["league"], "home": m["home"], "away": m["away"], "kickoff": m["kickoff"],
                        "m": b["m"], "o": b["o"], "l": b["l"], "label": b["label"], "odds": b["odds"], "p": b["p"], "ev": b["ev"],
                        "pm": c["pm"], "v": c["verdict"], "risk": c["risk"], "at": now}
    by = {str(m["id"]): m for m in matches}
    for r in led.values():
        m = by.get(r["mid"])
        if "res" in r or not m or m["kickoff"] <= now:
            continue
        r["kickoff"] = m["kickoff"]
        if m.get("has_fair") and not m.get("line_old") and m.get("sharp_age_min") is not None:
            v = sports[r["sport"]].market_view(m, r["m"], r["o"], r["l"])
            if v:
                r["close"] = [round(v[0], 4), round(v[1], 4), now - m["sharp_age_min"] * 60000]


def settle(store, results, now, sports):
    led = store.setdefault("ledger", {})
    for key, r in list(led.items()):
        f = results.get(r["mid"])
        if "res" not in r and f:
            if f["status"] in OFF:
                r["res"] = "void"
            elif f["status"] in DONE and f["gh"] is not None and f["ga"] is not None:
                c = sports[r["sport"]].check(r["m"], r["o"], r["l"], f["gh"], f["ga"])
                r.update(res="void" if c is None else "won" if c else "lost", score=f"{f['gh']}:{f['ga']}")
        if "res" not in r and r["kickoff"] < now - 5 * DAY:   # счёт так и не пришёл: в итог не берём
            del led[key]
    done = sorted((k for k in led if "res" in led[k]), key=lambda k: led[k]["kickoff"])
    for k in done[:-KEEP]:
        del led[k]


def clv(r):
    """Сколько стоила бы взятая цена по последней цене рынка. None, если свежей цены перед матчем не было."""
    c = r.get("close")
    return c[0] * r["odds"] + c[1] - 1 if c and r["kickoff"] - c[2] <= CLOSE else None


def _group(rows):
    done = [r for r in rows if r.get("res") in ("won", "lost")]
    profit = sum(r["odds"] - 1 if r["res"] == "won" else -1 for r in done)
    cl = [x for x in (clv(r) for r in rows if "res" in r) if x is not None]
    both = [r for r in done if r.get("pm") is not None]
    brier = lambda f: round(sum((r[f] - (r["res"] == "won")) ** 2 for r in both) / len(both), 4) if both else None
    return {"n": len(done), "won": sum(r["res"] == "won" for r in done), "void": sum(r.get("res") == "void" for r in rows), "wait": sum("res" not in r for r in rows),
            "exp": round(sum(r["p"] for r in done), 1), "profit": round(profit, 2), "yield": round(profit / len(done), 4) if done else None,
            "roi": round(profit / 100, 4) if done else None, "clv": round(sum(cl) / len(cl), 4) if cl else None, "clv_n": len(cl),
            "brier": brier("p"), "brier_market": brier("pm")}


def summary(store):
    rows = list(store.get("ledger", {}).values())
    return {k: _group([r for r in rows if r["kind"] == k]) for k in ("bet", "daily", "main")}


def wilson(won, n, z=1.96):
    """В каких пределах может быть настоящий шанс, если зашло won из n (95%)."""
    p, d = won / n, 1 + z * z / n
    mid, r = (p + z * z / 2 / n) / d, z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n) / d
    return max(0.0, mid - r), min(1.0, mid + r)


def calibration(reviews):
    """Если мы говорим 60%, заходит ли 60 из 100? Берём один главный совет на матч: советы одного матча зависят друг от друга."""
    tips = [r["tips"][0] for r in (reviews.get("rows") or {}).values() if "gh" in r and r["tips"][0].get("res") in ("won", "lost")]
    out = []
    for lo, hi in BINS:
        x = [t for t in tips if lo <= t["p"] < hi]
        if not x:
            continue
        won = sum(t["res"] == "won" for t in x)
        a, b = wilson(won, len(x))
        said = sum(t["p"] for t in x) / len(x)
        out.append({"lo": lo, "hi": min(hi, 1.0), "n": len(x), "won": won, "said": round(said, 4), "real": round(won / len(x), 4),
                    "ok": None if len(x) < 30 else a <= said <= b})
    return {"n": len(tips), "bins": out, "brier": round(sum((t["p"] - (t["res"] == "won")) ** 2 for t in tips) / len(tips), 4) if tips else None}
