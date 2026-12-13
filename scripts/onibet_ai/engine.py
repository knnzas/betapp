"""Сборка: берёт матчи с уже посчитанными советами и дописывает каждой ставке расчёт, риск, доводы против и решение."""
from . import VERSION, decision, football, market, performance, quality, risk, value

H = 3600 * 1000
SPORTS = {"football": football}


def bet_key(b):
    return f"{b['m']}:{b['o']}:{'' if b['l'] is None else format(b['l'], 'g')}"


def veto(claude, b):
    """Claude может отклонить весь матч, выгодную ставку или один совет. Шансы он при этом не меняет."""
    if not claude:
        return False
    why = (claude.get("reject") or {}).get(bet_key(b))
    if why:
        return why
    return claude.get("best") == "none" or claude.get("verdict") == "against" and claude.get("for_pick") == f"{b['m']}:{b['o']}:{b['l']}"


def against(m, b, sport, card, claude, exp):
    """Доводы против ставки: только то, что видно из данных."""
    out = []
    team = sport.side(b["m"], b["o"])
    if card["ev"] < 0:
        out.append(f"Цена: в среднем теряешь {-card['ev'] * 100:.1f} с каждых 100.")
    if team and len(exp) >= 3:
        no = sum(x == {"1": "2", "2": "1"}[team] for x in exp.values())
        if no * 2 >= len(exp):
            out.append(f"Сайты с прогнозами: {no} из {len(exp)} ждут победу соперника.")
    if card["hi"] - card["lo"] >= 0.1:
        out.append(f"Источники спорят: шанс от {card['lo'] * 100:.0f}% до {card['hi'] * 100:.0f}%.")
    r = sport.recent(m, b["m"], b["o"], b["l"])
    if r and r[1] >= 6 and r[0] / r[1] < 0.45:
        out.append(f"В последних играх команд такое заходило {r[0]} раз из {r[1]}.")
    mv = _drift(m, team)
    if mv and mv[0] - mv[1] >= market.SHIFT:
        out.append(f"Pinnacle стал меньше верить в эту команду: было {mv[0] * 100:.0f}%, стало {mv[1] * 100:.0f}%.")
    out += [f"Claude: {x}" for x in (claude or {}).get("against", [])[:3]]
    out.append(f"Даже если расчёт точный, такая ставка проигрывает в {round((1 - b['p']) * 100)} случаях из 100.")
    return out


def _drift(m, team):
    return (((m.get("ai") or {}).get("move") or {}).get("p") or {}).get(team)


def assess(m, b, cfg, claude, qual, exp, now, sport=football, weak=(), fresh_price=False):
    """b: ставка {m, o, l, odds, p, ev}. Возвращает её карточку."""
    v = sport.views(m, b["m"], b["o"], b["l"])
    tier, mr = sport.market_range(m, b["m"], b["o"], b["l"])
    ps = [*v.values(), b["p"]]
    sd = risk.spread(b["p"], [w / (1 - q) for w, q in mr], [x for k, x in v.items() if k != "Цены букмекеров"])
    conf, liq = risk.confidence(sd), risk.liquidity(b["m"])
    mv = _drift(m, sport.side(b["m"], b["o"]))
    low = min((value.expected(w, q, b["odds"]) for w, q in mr), default=None)
    card = {"implied": round(value.implied(b["odds"]), 4), "ev": b["ev"], "low": None if low is None else round(low, 4), "tier": tier,
            "lo": min(ps), "hi": max(ps), "src": v, "sd": round(sd, 4), "conf": conf, "liq": liq}
    status, why = decision.decide({
        "ev": b["ev"], "ev_low": low, "tier": tier, "fresh": bool(m.get("has_fair") and not m.get("line_old")),
        "price_ok": fresh_price or bool(m.get("tips_at") and now - m["tips_at"] <= quality.PRICE_MIN * 60000),
        "quality": qual["level"], "broken": qual["broken"], "veto": veto(claude, b), "mbs": m.get("mbs", 1), "min_ev": cfg["min_ev"],
        "sd": sd, "p": b["p"], "odds": b["odds"], "against_move": bool(mv and mv[0] - mv[1] >= market.SHIFT)})
    seg = next((weak[k] for k in (f"lg:{m['league']}", f"fam:{sport.FAM.get(b['m'])}") if k in weak), None) if weak else None
    if seg and status in (decision.STRONG, decision.VALUE):
        status, why = decision.WATCH, seg
    stake = risk.share(b["p"], b["odds"], sd)
    if status in (decision.STRONG, decision.VALUE) and stake < risk.MIN_STAKE:
        status, why = decision.WATCH, "Выгода есть, но источники спорят сильнее, чем она сама. Ставить по такому шансу рано."
    card["status"], card["why"], card["verdict"] = status, why, decision.verdict(status)
    card["risk"] = risk.level(b["p"], conf, liq, qual["level"])
    card["share"] = stake if card["verdict"] == value.BET else 0.0
    card["against"] = against(m, b, sport, card, claude, exp)
    card["pm"] = round(mr[0][0] / (1 - mr[0][1]), 4) if mr else None   # шанс только по ценам: с ним потом сравниваем наш расчёт
    return card


def _pick_row(m):
    p = m.get("pick")
    return p and {"k": f"{p['market']}:{p['outcome']}:{'' if p.get('line') is None else format(p['line'], 'g')}", "m": p["market"], "o": p["outcome"],
                  "l": p.get("line"), "label": p["label"], "odds": p["odds"], "p": p["p"], "ev": p["ev"]}


def update(matches, claude, store, results, reviews, learned, daily, fd_comps, cfg, now, model=None):
    """Главный вход. store: наша память между запусками (state/ai.json). model: какая модель силы команд сейчас работает."""
    notes = claude.get("matches") or {}
    odds = store.setdefault("odds", {})
    weak = performance.weak(store)
    found, watch, n_matches, n_bets = [], [], 0, 0
    live = [m for m in matches if SPORTS.get(m.setdefault("sport", "football")) and m["kickoff"] > now]
    recs = {m["id"]: market.track(m, odds, now) for m in live}
    limit = market.usual(odds)
    for m in live:
        sport = SPORTS[m["sport"]]
        c = notes.get(str(m["id"]))
        exp = {**{x["site"]: x["pick"] for x in (c or {}).get("experts") or []}, **(m.get("exp") or {})}
        qual = quality.assess(m, c, now, (fd_comps.get(m["league"]) or {}).get("at"))
        m["ai"] = {"quality": qual, "move": market.view(m, recs[m["id"]], limit)}
        rows = [(t, t) for t in m.get("tips") or []] + [(None, t) for t in m.get("more") or []]
        pick = _pick_row(m)
        if pick:
            rows.insert(0, (m["pick"], pick))
        n_matches += 1
        n_bets += m.get("n_bets") or len(rows)
        seen = set()
        for target, b in rows:
            if target is None and b["ev"] < 0:
                continue   # обычная ставка без выгоды: карточка нужна только советам
            card = assess(m, b, cfg, c, qual, exp, now, sport, weak, b is pick)   # pick посчитан по общей ленте, она свежая всегда
            if target is not None:
                target["ai"] = card
            if b["k"] not in seen and card["status"] != decision.NO:
                seen.add(b["k"])
                (found if card["verdict"] == value.BET else watch).append((m, b, card))
    found.sort(key=lambda x: (x[2]["status"] != decision.STRONG, -x[2]["share"]))
    watch.sort(key=lambda x: -x[1]["ev"])
    _limits(found, store, now)
    performance.record(store, matches, found, watch, daily, now, SPORTS, (model or {}).get("key", VERSION))
    performance.settle(store, results, now, SPORTS)
    for k in [k for k, v in odds.items() if v["kickoff"] < now - 24 * H]:
        del odds[k]
    names = {m["league"]: m["league_name"] for m in matches}
    margins = {}
    for m in matches:
        one = next((k for k in m["markets"] if k["key"] == "1x2"), None)
        if one and one.get("margin") is not None:
            margins.setdefault(m["league"], []).append(one["margin"])
    leagues = [{"key": k, "name": names[k], "margin": round(sum(v) / len(v), 4), **((fd_comps.get(k) or {}).get("facts") or {})}
               for k, v in margins.items()]
    row = lambda m, b, c: {"mid": m["id"], "k": b["k"], "label": b["label"], "odds": b["odds"], "p": b["p"], "ev": b["ev"], "status": c["status"], "why": c["why"],
                           "home": m["home"], "away": m["away"], "kickoff": m["kickoff"], "risk": c["risk"], "share": c["share"], **({"cut": c["cut"]} if c.get("cut") else {})}
    return {"at": now, "version": VERSION, "sports": list(SPORTS),
            "scan": {"matches": n_matches, "bets": n_bets, "found": [row(*x) for x in found[:20]], "watch": [row(*x) for x in watch[:10]]},
            "perf": performance.summary(store), "calib": performance.calibration(reviews), "stats": performance.details(store),
            "learn": {k: learned[k] for k in ("on", "n", "why")}, "model": model, "leagues": leagues}


def _limits(found, store, now):
    """Общий лимит на день, лигу и вид ставки; в журнале уже записанное учитывается."""
    day = lambda ms: ms // (24 * H)
    mine = {str(m["id"]) for m, _, _ in found}
    busy = [{"mid": r["mid"], "league": r["league"], "fam": football.FAM.get(r["m"]), "day": day(r["kickoff"]), "share": r.get("share") or 0.0}
            for r in store.get("ledger", {}).values() if r["kind"] == "bet" and "res" not in r and r["kickoff"] > now - 3 * H and r["mid"] not in mine]
    cands = [{"mid": str(m["id"]), "league": m["league"], "fam": football.FAM.get(b["m"]), "day": day(m["kickoff"]), "share": c["share"]} for m, b, c in found]
    for (m, b, c), x in zip(found, risk.portfolio(cands, busy)):
        c["share"] = x["share"]
        if x.get("cut"):
            c["cut"] = x["cut"]
        c["ruin"] = risk.ruin(b["p"], b["odds"], c["share"])
