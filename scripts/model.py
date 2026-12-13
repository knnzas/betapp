"""Честные вероятности, перевес (value), размер ставки и объяснения."""
import statistics

SHARP_BOOKS = [("pinnacle", "Pinnacle"), ("betfair_ex_eu", "Betfair Exchange")]
H = 3600 * 1000


def devig(prices):
    """Степенной метод: наценка сидит в основном в аутсайдерах, простое деление на сумму занижает фаворитов."""
    inv = [1 / p for p in prices]
    s = sum(inv)
    if s <= 1 or max(inv) >= 1:
        return [x / s for x in inv], s - 1
    lo, hi = 1.0, 10.0
    for _ in range(50):
        k = (lo + hi) / 2
        if sum(x ** k for x in inv) > 1:
            lo = k
        else:
            hi = k
    p = [x ** hi for x in inv]
    return [x / sum(p) for x in p], s - 1  # вероятности и маржа


def _market_median(books, getter, keys):
    rows = []
    for bk in books.values():
        try:
            vals = getter(bk)
            if vals and all(k in vals for k in keys):
                rows.append(devig([vals[k] for k in keys])[0])
        except (KeyError, ZeroDivisionError, TypeError):
            continue
    if len(rows) < 4:
        return None, len(rows)
    med = [statistics.median(r[i] for r in rows) for i in range(len(keys))]
    s = sum(med)
    return {k: med[i] / s for i, k in enumerate(keys)}, len(rows)


def fair_probs(sharp_ev):
    """{market_key: {"sharp": (name, {outcome: p}), "market": ({...}, n)}}"""
    out = {}
    if not sharp_ev:
        return out
    books = sharp_ev["books"]

    def sharp_for(getter, keys):
        for bkey, bname in SHARP_BOOKS:
            vals = getter(books.get(bkey, {}))
            if vals and all(k in vals for k in keys):
                p, margin = devig([vals[k] for k in keys])
                return bname, {k: p[i] for i, k in enumerate(keys)}, margin
        return None

    keys = ["1", "X", "2"]
    g = lambda bk: bk.get("h2h")
    out["1x2"] = {"sharp": sharp_for(g, keys), "market": _market_median(books, g, keys)}
    lines = set()
    for bk in books.values():
        lines.update(bk.get("totals", {}).keys())
    for line in lines:
        g2 = lambda bk, L=line: bk.get("totals", {}).get(L)
        out[f"ou:{float(line):g}"] = {"sharp": sharp_for(g2, ["O", "U"]), "market": _market_median(books, g2, ["O", "U"])}
    return out


def _best_fair(entry):
    """-> (p_dict, source_name, quality) ; quality 2 = sharp, 1 = рынок."""
    if not entry:
        return None, None, 0
    if entry.get("sharp"):
        name, p, _ = entry["sharp"]
        return p, name, 2
    mk, n = entry.get("market") or (None, 0)
    if mk:
        return mk, f"медиана {n} букмекеров", 1
    return None, None, 0


def pct(x):
    return f"{x * 100:.0f}%"


def analyze(match, sharp_ev, sharp_age_ms, cfg):
    """Добавляет в match: fair-вероятности по исходам, pick, причины."""
    fair = fair_probs(sharp_ev)
    f1x2, src1x2, q1x2 = _best_fair(fair.get("1x2"))
    books = (sharp_ev or {}).get("books", {})
    rows = [devig([b["h2h"][k] for k in ("1", "X", "2")])[0] for b in books.values() if len(b.get("h2h") or {}) == 3 and min(b["h2h"].values()) > 1]
    match["books"] = {"n": len(rows), "sd": round(max(statistics.pstdev(r[i] for r in rows) for i in range(3)), 4)} if len(rows) >= 4 else None
    match["sharp"] = next(({"src": name, "q": [books[b]["h2h"][k] for k in ("1", "X", "2")],
                            "ou": {ln: [v["O"], v["U"]] for ln, v in (books[b].get("totals") or {}).items()}}
                           for b, name in SHARP_BOOKS if len((books.get(b) or {}).get("h2h") or {}) == 3), None)
    # по старой линии «перевес» часто ложный (рынок уже сдвинулся) — ставок по ней не даём
    too_old = sharp_age_ms is not None and sharp_age_ms > cfg["max_line_age_hours"] * H
    best = None

    for mk in match["markets"]:
        if mk["key"] == "1x2":
            p, src, q = f1x2, src1x2, q1x2
        elif mk["key"] == "dc" and f1x2:
            p = {"1X": f1x2["1"] + f1x2["X"], "12": f1x2["1"] + f1x2["2"], "X2": f1x2["X"] + f1x2["2"]}
            src, q = src1x2, q1x2
        elif mk["key"] == "ou":
            p, src, q = _best_fair(fair.get(f"ou:{mk['line']:g}"))
        else:
            p, src, q = None, None, 0
        if mk["key"] == "dc":  # исходы пересекаются: сумма вероятностей = 2
            inv = [1 / o["odds"] for o in mk["outcomes"]]
            misli_p, misli_margin = [x / sum(inv) * 2 for x in inv], sum(inv) / 2 - 1
        else:
            misli_p, misli_margin = devig([o["odds"] for o in mk["outcomes"]])
        mk["margin"] = round(misli_margin, 4)
        for i, o in enumerate(mk["outcomes"]):
            o["misli_p"] = round(misli_p[i], 4)
            if mk["key"] == "1x2" and fair.get("1x2", {}).get("market") and fair["1x2"]["market"][0]:
                o["market_p"] = round(fair["1x2"]["market"][0][o["key"]], 4)
            if not p or o["key"] not in p or o["odds"] <= 1.01:
                continue
            fp = p[o["key"]]
            ev = fp * o["odds"] - 1
            o["fair_p"] = round(fp, 4)
            o["fair_odds"] = round(1 / fp, 2)
            o["ev"] = round(ev, 4)
            o["src"] = src
            if (not too_old and cfg["min_ev"] <= ev <= 0.30 and fp >= cfg["min_prob"] and o["odds"] <= cfg["max_odds"]):
                kelly = ev / (o["odds"] - 1)
                score = (ev >= cfg["notify_min_ev"], kelly * (1.0 if q == 2 else 0.6))
                if not best or score > best[0]:
                    best = (score, mk, o, q, kelly)

    match["sharp_age_min"] = round(sharp_age_ms / 60000) if sharp_age_ms is not None else None
    match["has_fair"] = f1x2 is not None
    match["line_old"] = too_old
    if not best:
        match["pick"] = None
        return match

    _, mk, o, q, kelly = best
    conf = 1
    reasons = []
    reasons.append(f"misli.az даёт коэффициент {o['odds']:.2f}. По ценам {o['src']} шанс {pct(o['fair_p'])}, "
                   f"а misli платит так, будто он {pct(1 / o['odds'])}.")
    if q == 2:
        conf += 1
        reasons.append(f"{o['src']} — самая точная линия в мире (маленькая маржа, принимает крупные ставки профи). "
                       "Если misli платит больше неё, это и есть value.")
    else:
        reasons.append("Pinnacle по этому рынку нет, поэтому сравниваю с медианой нескольких букмекеров — надёжность ниже.")
    if o["ev"] >= 0.05:
        conf += 1
    if match.get("stat"):
        ru = lambda f: f.translate(str.maketrans("WDL", "ВНП"))
        reasons.append(f"Последние 5 игр (В победа, Н ничья, П поражение): {match['home']} {ru(match['stat']['home']['form'])}, "
                       f"{match['away']} {ru(match['stat']['away']['form'])}.")
    reasons.append("Составы выходят примерно за час до матча. Посмотри их перед ставкой.")
    if match["sharp_age_min"] and match["sharp_age_min"] >= 60:
        reasons.append(f"Честную линию проверяли {match['sharp_age_min'] // 60} ч {match['sharp_age_min'] % 60} мин назад.")
    if match.get("mbs", 1) > 1:
        reasons.append(f"На misli этот матч нельзя поставить одиночной: минимум {match['mbs']} события в купоне (MBS).")

    match["pick"] = {
        "key": f"{mk['key']}:{o['key']}:{mk.get('line')}", "market": mk["key"], "market_name": f"{o['label']} · {mk['name']}", "line": mk.get("line"), "outcome": o["key"],
        "label": human_label(match, mk["key"], o["key"], mk.get("line")),
        "odds": o["odds"], "p": o["fair_p"], "ev": o["ev"], "kelly": round(kelly, 4),
        "confidence": max(1, min(3, conf)), "source": o["src"], "reasons": reasons,
    }
    return match


def human_label(m, market, outcome, line):
    h, a = m["home"], m["away"]
    if market == "1x2":
        return {"1": f"Победа {h}", "X": "Ничья", "2": f"Победа {a}"}[outcome]
    if market == "dc":
        return {"1X": f"{h} не проиграет", "X2": f"{a} не проиграет", "12": "Без ничьей"}[outcome]
    if market == "ou":
        return f"{'Больше' if outcome == 'O' else 'Меньше'} {line:g} голов"
    if market == "btts":
        return "Обе забьют" if outcome == "Y" else "Хотя бы одна не забьёт"
    return outcome


def settle(market, outcome, line, gh, ga):
    """-> 'won' | 'lost' | 'void' | None"""
    if gh is None or ga is None:
        return None
    if market == "1x2":
        r = "1" if gh > ga else "2" if ga > gh else "X"
        return "won" if outcome == r else "lost"
    if market == "dc":
        r = "1" if gh > ga else "2" if ga > gh else "X"
        return "won" if r in outcome else "lost"
    if market == "ou":
        t = gh + ga
        if t == line:
            return "void"
        return "won" if (t > line) == (outcome == "O") else "lost"
    if market == "btts":
        yes = gh > 0 and ga > 0
        return "won" if yes == (outcome == "Y") else "lost"
    return None
