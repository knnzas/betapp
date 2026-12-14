"""«Купон вечера»: два набора матчей на вечер, спокойный и рискованный. Это для интереса, не для заработка.
Собранный купон больше не меняется, поэтому счёт за всё время честный."""
from common import local_dt
from tips import check

H = 3600 * 1000
MIN = 60 * 1000
KINDS = {  # сколько матчей и какие шансы подходят
    "calm": {"name": "Спокойный", "sizes": (3,), "p": (0.50, 0.75)},
    "risky": {"name": "Рискованный", "sizes": (5, 4), "p": (0.42, 0.62)},
}
START_HOUR, LATE_HOUR = 16, 19   # с 16:00 собираем, если выбор большой; с 19:00 из того, что есть
ENOUGH = 8
DONE = {"FT", "AET", "PEN"}
OFF = {"PST", "CANC", "ABD", "AWD", "WO"}


def _state(g, gh, ga):
    """Зашла ли нога купона при таком счёте. У старых купонов вида ставки нет: там всегда победа."""
    c = check(g.get("market", "1x2"), g["outcome"], g.get("line"), gh, ga)
    return "void" if c is None else "won" if c else "lost"


def leg_label(g):
    return g.get("label") or f"Победа {g['home'] if g['outcome'] == '1' else g['away']}"


def _open(store):
    return [g for c in store.get("list", []) for g in c["legs"] if g["state"] in ("wait", "on", "off")]


def playing(store, now):
    """Есть ли матч купона, который может идти прямо сейчас."""
    return any(g["kickoff"] <= now < g["kickoff"] + 3.5 * H for g in _open(store))


def due(store, live, now):
    """Матчи, которые уже должны были закончиться и пропали из живого счёта, а итога нет."""
    return [g for g in _open(store) if now > g["kickoff"] + 110 * MIN and g["mid"] not in live]


def cup_extra(league, ms):
    """Плей-офф еврокубков (февраль–август): там бывает дополнительное время, а нам нужен счёт за 90 минут."""
    return league in ("ucl", "uel", "uecl") and 2 <= local_dt(ms, 0).month <= 8


def _pool(matches, now, tz):
    """Советы по вечерним матчам, счёт которых мы сможем проверить."""
    loc = local_dt(now, tz)
    midnight = now - (loc.hour * 60 + loc.minute) * MIN - now % MIN
    lo, hi = max(now + 30 * MIN, midnight + 18 * H), midnight + 25 * H
    out = []
    for m in matches:
        if lo <= m["kickoff"] <= hi and m.get("tips_at") and (m.get("has_fair") or m.get("stat")) and not cup_extra(m["league"], m["kickoff"]):
            out += [(m, t) for t in m["tips"]]
    return out


def _choose(pool, kind, skip):
    lo, hi = KINDS[kind]["p"]
    ok = sorted(((m, o) for m, o in pool if lo <= o["p"] <= hi), key=lambda x: -x[1]["ev"])
    ok.sort(key=lambda x: x[0]["id"] in skip)  # сначала матчи, которых нет в другом купоне
    for cap in (True, False):  # один вид ставки не больше двух раз; не набралось — уже без этого правила
        for n in KINDS[kind]["sizes"]:
            legs, seen, fams = [], set(), {}
            for m, o in ok:
                if len(legs) < n and m["id"] not in seen and m.get("mbs", 1) <= n and not (cap and fams.get(o["fam"], 0) >= 2):
                    seen.add(m["id"])
                    fams[o["fam"]] = fams.get(o["fam"], 0) + 1
                    legs.append((m, o))
            if len(legs) == n:
                return sorted(legs, key=lambda x: x[0]["kickoff"])
    return None


def build(store, matches, now, tz):
    """Раз в день собирает купоны. Возвращает новые."""
    lst = store.setdefault("list", [])
    loc = local_dt(now, tz)
    day = loc.strftime("%Y-%m-%d")
    if loc.hour < START_HOUR or any(c["day"] == day for c in lst):
        return []
    pool = _pool(matches, now, tz)
    if loc.hour < LATE_HOUR and len({m["id"] for m, _ in pool}) < ENOUGH:
        return []
    new, skip = [], set()
    for kind in KINDS:
        legs = _choose(pool, kind, skip)
        if not legs:
            continue
        odds = p = 1.0
        for m, o in legs:
            skip.add(m["id"])
            odds *= o["odds"]
            p *= o["p"]
        new.append({"id": f"{day}:{kind}", "day": day, "kind": kind, "at": now, "odds": round(odds, 2), "p": round(p, 4),
                    "result": None, "legs": [
                        {"mid": m["id"], "league": m["league"], "home": m["home"], "away": m["away"], "kickoff": m["kickoff"], "market": o["m"], "line": o["l"],
                         "outcome": o["o"], "label": o["label"], "az": o["az"], "odds": o["odds"], "p": o["p"], "state": "wait", "score": None, "min": None} for m, o in legs]})
    lst += new
    return new


def track(store, live, results, now):
    """live: живой счёт misli, results: итоги. Без свежего ответа счёт не меняем, приложение видит его возраст по полю at."""
    for c in store.get("list", []):
        for g in c["legs"]:
            if g["state"] not in ("wait", "on", "off"):
                continue
            f, lv = results.get(str(g["mid"])), live.get(g["mid"])
            if f and f["status"] in OFF:
                g.update(state="void", score=None, min=None)   # счёта нет: значит матч отменён, а не возврат по счёту
            elif f and f["status"] in DONE and f["gh"] is not None and f["ga"] is not None:
                g.update(state=_state(g, f["gh"], f["ga"]), score=f"{f['gh']}:{f['ga']}", min=None)
            elif lv and g["kickoff"] <= now:
                g.update(state="on" if _state(g, lv["gh"], lv["ga"]) == "won" else "off", score=f"{lv['gh']}:{lv['ga']}", min=lv["min"], at=now)
            if g["state"] in ("wait", "on", "off") and now > g["kickoff"] + 3 * 24 * H:
                g.update(state="none", min=None)  # результат так и не пришёл
        if c["result"]:
            continue
        states = [g["state"] for g in c["legs"]]
        if "lost" in states:
            c.update(result="lost", profit=-1.0)
        elif all(s in ("won", "void") for s in states):
            k = 1.0
            for g in c["legs"]:
                k *= g["odds"] if g["state"] == "won" else 1
            c["final"] = round(k, 2)  # отменённый матч считается с коэффициентом 1
            c.update(result="won" if "won" in states else "void", profit=round(k - 1, 2))
        elif "none" in states and not {"wait", "on", "off"} & set(states):
            c.update(result="none", profit=0)


def snapshot(store):
    """Состояние живых купонов до обновления: по нему видно, что изменилось."""
    return {c["id"]: {g["mid"]: g["state"] for g in c["legs"]} for c in store.get("list", []) if not c["result"]}


def news(store, before):
    """Важные перемены по купонам, которые ещё были живы: [(купон, [матчи])]. 0:0 в начале матча новостью не считается."""
    out = []
    for c in store.get("list", []):
        old = before.get(c["id"])
        if old is None:
            continue
        legs = [g for g in c["legs"] if g["state"] != old.get(g["mid"]) and g["state"] not in ("wait", "none")
                and not (g["state"] in ("on", "off") and old.get(g["mid"]) == "wait" and g["score"] == "0:0")]
        if legs:
            out.append((c, legs))
    return out


def text_news(items, esc):
    blocks = []
    for c, legs in items:
        lines = [f"<b>{KINDS[c['kind']]['name']} купон</b>"]
        for g in legs:
            icon, word = {"won": ("✅", "зашёл"), "lost": ("❌", "не зашёл"), "void": ("↩", "возврат" if g["score"] else "матч отменён"),
                          "on": ("🟢", "пока заходит"), "off": ("🟡", "пока не заходит")}[g["state"]]
            score = f" {g['score']}" if g["score"] else ""
            lines.append(f"{icon} {esc(g['home'])} — {esc(g['away'])}{score}{' (' + str(g['min']) + '′)' if g['min'] else ''}: {word}\n     {esc(leg_label(g))}")
        n = len(c["legs"])
        hit = sum(g["state"] == "won" for g in c["legs"])
        lines.append({"lost": "Купон сгорел.", "won": f"🎉 Купон зашёл! Коэф. {c.get('final') or c['odds']:.2f}.", "void": "Это возврат."}
                     .get(c["result"], f"Готово {hit} из {n}, купон ещё жив."))
        blocks.append("\n".join(lines))
    return "🎫 " + "\n\n".join(blocks)


def totals(store):
    out = {}
    for kind in KINDS:
        done = [c for c in store.get("list", []) if c["kind"] == kind and c["result"] in ("won", "lost")]
        out[kind] = {"n": len(done), "won": sum(c["result"] == "won" for c in done), "profit": round(sum(c["profit"] for c in done), 2)}
    return out


def one_in(p):
    return max(1, round(1 / p))


def text_new(new, tz, esc):
    out = ["🎫 <b>Купон вечера готов</b>"]
    for c in new:
        legs = "\n".join(f"{local_dt(g['kickoff'], tz).strftime('%H:%M')} {esc(g['home'])} — {esc(g['away'])}: "
                         f"{esc(leg_label(g))}, {g['odds']:.2f}" for g in c["legs"])
        out.append(f"<b>{KINDS[c['kind']]['name']}, коэф. {c['odds']:.2f}</b>\n{legs}\nЗаходит примерно 1 раз из {one_in(c['p'])}.")
    out.append("Это для интереса: в среднем такие купоны в минусе. Больше 1–2 ₼ не ставь.")
    return "\n\n".join(out)


def text_done(day_list):
    words = {"won": "зашёл ✅", "lost": "не зашёл ❌", "void": "возврат", "none": "результат неизвестен"}
    lines = []
    for c in day_list:
        hit = sum(g["state"] == "won" for g in c["legs"])
        lines.append(f"{KINDS[c['kind']]['name']}: {words[c['result']]}, угадано {hit} из {len(c['legs'])}"
                     + (f", коэф. {c['final']:.2f}" if c["result"] == "won" else ""))
    return "🎫 <b>Итог купонов вечера</b>\n\n" + "\n".join(lines)


def finished_days(store):
    """Дни, где сыграны все матчи всех купонов."""
    days = {}
    for c in store.get("list", []):
        days.setdefault(c["day"], []).append(c)
    return {d: cs for d, cs in days.items() if all(c["result"] for c in cs)
            and not any(g["state"] in ("wait", "on", "off") for c in cs for g in c["legs"])}
