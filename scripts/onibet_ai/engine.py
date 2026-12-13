"""Сборка: берёт матчи с уже посчитанными советами и дописывает каждой ставке расчёт, риск, доводы против и вердикт."""
from . import VERSION, football, performance, risk, value

H = 3600 * 1000
SPORTS = {"football": football}
MOVE = 0.03   # сдвиг шанса на 3 пункта по Pinnacle уже заметный


def movement(m, odds, now):
    """Первая и последняя увиденная цена на победу, ничью и поражение."""
    one = next((k for k in m["markets"] if k["key"] == "1x2"), None)
    if not one:
        return None
    first = odds.setdefault(str(m["id"]), {"at": now, "kickoff": m["kickoff"], "o": {}, "p": {}})
    first["kickoff"] = m["kickoff"]
    out = {"at": first["at"], "o": {}, "p": {}}
    sharp = m.get("has_fair") and not m.get("line_old")
    for o in one["outcomes"]:
        k = o["key"]
        first["o"].setdefault(k, o["odds"])
        out["o"][k] = [first["o"][k], o["odds"]]
        if sharp and o.get("src") == "Pinnacle":
            first["p"].setdefault(k, o["fair_p"])
            out["p"][k] = [first["p"][k], o["fair_p"]]
    return out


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
    mv = ((m.get("ai") or {}).get("move") or {}).get("p", {}).get(team)
    if mv and mv[0] - mv[1] >= MOVE:
        out.append(f"Pinnacle стал меньше верить в эту команду: было {mv[0] * 100:.0f}%, стало {mv[1] * 100:.0f}%.")
    out += [f"Claude: {x}" for x in (claude or {}).get("against", [])[:3]]
    out.append(f"Даже если расчёт точный, такая ставка проигрывает в {round((1 - b['p']) * 100)} случаях из 100.")
    return out


def assess(m, b, cfg, claude, qual, exp, sport=football):
    """b: ставка {m, o, l, odds, p, ev}. Возвращает её карточку."""
    v = sport.views(m, b["m"], b["o"], b["l"])
    mv = sport.market_view(m, b["m"], b["o"], b["l"])
    market_ev = value.expected(mv[0], mv[1], b["odds"]) if mv else None
    ps = [*v.values(), b["p"]]
    card = {"implied": round(value.implied(b["odds"]), 4), "ev": b["ev"], "lo": min(ps), "hi": max(ps), "src": v}
    key = f"{b['m']}:{b['o']}:{b['l']}"
    no = bool(claude) and (claude.get("best") == "none" or claude.get("verdict") == "against" and claude.get("for_pick") == key)
    fresh = bool(m.get("has_fair") and not m.get("line_old"))
    card["verdict"], card["why"] = value.verdict(b["ev"], market_ev, cfg["min_ev"], fresh, qual["level"], m.get("mbs", 1), no)
    card["risk"] = risk.level(b["p"], card["lo"], card["hi"], qual["level"])
    card["share"] = risk.share(b["p"], b["odds"]) if card["verdict"] == value.BET else 0.0
    card["against"] = against(m, b, sport, card, claude, exp)
    card["pm"] = round(mv[0] / (1 - mv[1]), 4) if mv else None   # шанс только по ценам: с ним потом сравниваем наш расчёт
    return card


def _pick_row(m):
    p = m.get("pick")
    return p and {"k": f"{p['market']}:{p['outcome']}:{'' if p.get('line') is None else format(p['line'], 'g')}", "m": p["market"], "o": p["outcome"],
                  "l": p.get("line"), "label": p["label"], "odds": p["odds"], "p": p["p"], "ev": p["ev"]}


def update(matches, claude, store, results, reviews, learned, daily, fd_comps, cfg, now):
    """Главный вход. store: наша память между запусками (state/ai.json). Возвращает сводку для приложения."""
    notes = claude.get("matches") or {}
    odds = store.setdefault("odds", {})
    found, n_matches, n_bets = [], 0, 0
    for m in matches:
        sport = SPORTS.get(m.setdefault("sport", "football"))
        if not sport or m["kickoff"] <= now:
            continue
        c = notes.get(str(m["id"]))
        exp = {**{x["site"]: x["pick"] for x in (c or {}).get("experts") or []}, **(m.get("exp") or {})}
        qual = risk.quality(m, c, now)
        m["ai"] = {"quality": qual, "move": movement(m, odds, now)}
        rows = [(t, t) for t in m.get("tips") or []] + [(None, t) for t in m.get("more") or []]
        pick = _pick_row(m)
        if pick:
            rows.insert(0, (m["pick"], pick))
        n_matches += 1
        n_bets += m.get("n_bets") or len(rows)
        seen = set()
        for target, b in rows:
            if target is None and b["ev"] < cfg["min_ev"]:
                continue   # обычная ставка без выгоды: карточка нужна только советам
            card = assess(m, b, cfg, c, qual, exp, sport)
            if target is not None:
                target["ai"] = card
            if card["verdict"] == value.BET and b["k"] not in seen:
                seen.add(b["k"])
                found.append((m, b, card))
    found.sort(key=lambda x: -x[2]["share"])
    performance.record(store, matches, found, daily, now, SPORTS)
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
    return {"at": now, "version": VERSION, "sports": list(SPORTS),
            "scan": {"matches": n_matches, "bets": n_bets,
                     "found": [{"mid": m["id"], "k": b["k"], "label": b["label"], "odds": b["odds"], "p": b["p"], "ev": b["ev"],
                                "home": m["home"], "away": m["away"], "kickoff": m["kickoff"], "risk": c["risk"], "share": c["share"]} for m, b, c in found[:20]]},
            "perf": performance.summary(store), "calib": performance.calibration(reviews),
            "learn": {k: learned[k] for k in ("on", "n", "why")}, "leagues": leagues}
