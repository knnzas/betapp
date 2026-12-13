"""Проверка прогнозов делом. Запись появляется до матча и потом не правится, после игры сверяется со счётом.
Итог (yield): сколько заработано с каждых 100 поставленных. ROI: рост банка, если ставить по 1% от начального.
CLV: насколько взятая цена лучше последней цены рынка перед матчем. Плюс по CLV говорит о качестве раньше, чем итог.
Брайер и log loss: насколько проценты далеки от случившегося, меньше лучше. ECE: средний разрыв между обещанным и вышедшим."""
import math

from .football import FAM

H = 3600 * 1000
DAY = 24 * H
KEEP = 1500
AHEAD = 24 * H
CLOSE = 3 * H       # последняя цена рынка годится для CLV, если снята не раньше чем за 3 часа до матча
OFF = {"PST", "CANC", "ABD", "AWD", "WO"}
DONE = {"FT", "AET", "PEN"}
BINS = ((0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 1.01))
ODDS = ((1.0, 1.5), (1.5, 1.8), (1.8, 2.2), (2.2, 99.0))
KINDS = ("bet", "watch", "daily", "main")
ENOUGH = 30         # меньше ставок в группе: выводов не делаем
WEAK_Z = 2.5        # групп много, поэтому порог строже обычных двух


def record(store, matches, found, watch, daily, now, sports, ver=""):
    """main: главный совет матча, daily: «Ставки на сегодня», bet: выгодные, watch: «понаблюдать». Одна запись на матч и вид."""
    led = store.setdefault("ledger", {})
    new = [("main", m, m["tips"][0], m["tips"][0].get("ai")) for m in matches if m.get("tips") and m.get("tips_at") and now < m["kickoff"] < now + AHEAD]
    new += [("daily", m, t, t.get("ai")) for m, t in daily if m["kickoff"] > now]
    new += [("bet", m, b, c) for m, b, c in found if c["share"] > 0]
    new += [("watch", m, b, c) for m, b, c in watch]
    for kind, m, b, c in new:
        key = f"{m['id']}:{kind}"
        if c and key not in led:
            led[key] = {"kind": kind, "sport": m.get("sport", "football"), "mid": str(m["id"]), "league": m["league"], "home": m["home"], "away": m["away"], "kickoff": m["kickoff"],
                        "m": b["m"], "o": b["o"], "l": b["l"], "label": b["label"], "odds": b["odds"], "p": b["p"], "ev": b["ev"],
                        "pm": c["pm"], "v": c["verdict"], "st": c["status"], "risk": c["risk"], "at": now,
                        "ver": ver, "sd": c["sd"], "tier": c["tier"], "share": c["share"], "q": ((m.get("ai") or {}).get("quality") or {}).get("score")}
    by = {str(m["id"]): m for m in matches}
    for r in led.values():
        m = by.get(r["mid"])
        if "res" in r or not m or m["kickoff"] <= now:
            continue
        r["kickoff"] = m["kickoff"]
        price = _price(m, r)
        if price:
            r["last"] = price          # сколько misli платит за ту же ставку сейчас
        if m.get("has_fair") and not m.get("line_old") and m.get("sharp_age_min") is not None:
            tier, v = sports[r["sport"]].market_range(m, r["m"], r["o"], r["l"])
            if v:
                r["close"] = [round(v[0][0], 4), round(v[0][1], 4), now - m["sharp_age_min"] * 60000, tier]


def _price(m, r):
    for t in (m.get("tips") or []) + (m.get("more") or []):
        if (t["m"], t["o"], t["l"]) == (r["m"], r["o"], r["l"]):
            return t["odds"]
    return next((o["odds"] for k in m["markets"] if k["key"] == r["m"] and k.get("line") == r["l"] for o in k["outcomes"] if o["key"] == r["o"]), None)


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
    """Сколько стоила бы взятая цена по последней цене рынка. None, если свежей цены не было или в ней участвуют цены самой misli."""
    c = r.get("close")
    if not c or r["kickoff"] - c[2] > CLOSE:
        return None
    tier = c[3] if len(c) > 3 else "direct" if r["m"] in ("1x2", "dc") else "self"    # у записей версии 1.0 уровня не было
    return None if tier == "self" else c[0] * r["odds"] + c[1] - 1


# ---------- числа ----------
def brier(pairs):
    """pairs: [(шанс, зашло?)]"""
    return sum((p - w) ** 2 for p, w in pairs) / len(pairs) if pairs else None


def log_loss(pairs):
    return -sum(math.log(min(0.99, max(0.01, p if w else 1 - p))) for p, w in pairs) / len(pairs) if pairs else None


def ece(pairs, bins=5):
    """Expected calibration error: делим по шансу на равные по числу группы и усредняем разрыв."""
    if len(pairs) < bins * 10:
        return None
    xs, n = sorted(pairs, key=lambda x: x[0]), len(pairs)   # только по шансу: иначе при равных шансах проигрыши собьются в одну группу
    cut = [xs[i * n // bins:(i + 1) * n // bins] for i in range(bins)]
    return sum(abs(sum(p for p, _ in c) - sum(w for _, w in c)) for c in cut) / n


def drawdown(profits):
    """Самая глубокая просадка от лучшего момента, в ставках."""
    top = cur = worst = 0.0
    for x in profits:
        cur += x
        top = max(top, cur)
        worst = max(worst, top - cur)
    return worst


def _profit(r):
    return r["odds"] - 1 if r["res"] == "won" else -1


def _group(rows):
    rd = lambda x, n=4: None if x is None else round(x, n)
    done = sorted((r for r in rows if r.get("res") in ("won", "lost")), key=lambda r: r["kickoff"])
    n, pr = len(done), [_profit(r) for r in done]
    profit = sum(pr)
    cl = [x for x in (clv(r) for r in rows if "res" in r) if x is not None]
    after = [r["odds"] / r["last"] - 1 for r in rows if "res" in r and r.get("last")]
    ours = [(r["p"], r["res"] == "won") for r in done]
    both = [r for r in done if r.get("pm") is not None]
    b = lambda f: rd(brier([(r[f], r["res"] == "won") for r in both]))
    return {"n": n, "won": sum(w for _, w in ours), "void": sum(r.get("res") == "void" for r in rows), "wait": sum("res" not in r for r in rows),
            "exp": round(sum(r["p"] for r in done), 1), "profit": round(profit, 2), "yield": rd(profit / n) if n else None,
            "roi": rd(profit / 100) if n else None, "clv": rd(sum(cl) / len(cl)) if cl else None, "clv_n": len(cl),
            "hit": rd(sum(w for _, w in ours) / n) if n else None, "odds": rd(sum(r["odds"] for r in done) / n, 2) if n else None,
            "dd": round(drawdown(pr), 2), "ll": rd(log_loss(ours)), "ece": rd(ece(ours)),
            "after": rd(sum(after) / len(after)) if after else None,      # плюс: после записи misli снизила цену, значит взяли вовремя
            "brier": b("p"), "brier_market": b("pm")}


def summary(store):
    rows = list(store.get("ledger", {}).values())
    return {k: _group([r for r in rows if r["kind"] == k]) for k in KINDS}


def surprise(rows):
    """Во сколько раз отклонение от обещанного больше случайного (z). Минус: заходит реже, чем обещали."""
    done = [r for r in rows if r.get("res") in ("won", "lost")]
    var = sum(r["p"] * (1 - r["p"]) for r in done)
    return (sum(r["res"] == "won" for r in done) - sum(r["p"] for r in done)) / math.sqrt(var) if var else 0.0


def _cuts(rows):
    """Главные советы по лигам, видам ставок, коэффициентам и версиям модели."""
    out = {}
    for r in rows:
        band = next(i for i, (a, b) in enumerate(ODDS) if a <= r["odds"] < b)
        for k in (f"lg:{r['league']}", f"fam:{FAM.get(r['m'])}", f"odds:{band}", f"ver:{r.get('ver') or '1.0'}"):
            out.setdefault(k, []).append(r)
    return out


def details(store):
    """Разрезы для приложения. Считаем по одному главному совету на матч: советы одного матча зависят друг от друга."""
    out = {}
    for k, rows in _cuts([r for r in store.get("ledger", {}).values() if r["kind"] == "main"]).items():
        g = _group(rows)
        if g["n"]:
            out[k] = {**{f: g[f] for f in ("n", "won", "exp", "profit", "yield", "odds", "brier", "brier_market")}, "z": round(surprise(rows), 2)}
    return out


def weak(store):
    """Где мы стабильно завышаем шанс: {"lg:epl": причина}. Там выгоде не верим, пока не исправимся."""
    out = {}
    for k, rows in _cuts([r for r in store.get("ledger", {}).values() if r["kind"] == "main"]).items():
        done = [r for r in rows if r.get("res") in ("won", "lost")]
        if k.split(":")[0] in ("lg", "fam") and len(done) >= ENOUGH and surprise(done) <= -WEAK_Z:
            out[k] = (f"{'В этой лиге' if k.startswith('lg') else 'Такие ставки'} заходят реже, чем мы обещали: {sum(r['res'] == 'won' for r in done)} из {len(done)} "
                      f"вместо {sum(r['p'] for r in done):.0f}. Пока не доверяю такой выгоде.")
    return out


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
                    "from": round(a, 4), "to": round(b, 4), "ok": None if len(x) < 30 else a <= said <= b})
    pairs = [(t["p"], t["res"] == "won") for t in tips]
    rd = lambda x: None if x is None else round(x, 4)
    return {"n": len(tips), "bins": out, "brier": rd(brier(pairs)), "ll": rd(log_loss(pairs)), "ece": rd(ece(pairs))}
