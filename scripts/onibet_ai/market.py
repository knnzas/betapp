"""Рынок: история цен, резкие сдвиги, расхождения misli, Pinnacle и остальных букмекеров.
Сдвиг цены это только сдвиг цены. Причину (травма, состав, крупная ставка, округление) отсюда не видно, и мы её не придумываем."""
H = 3600 * 1000
KEEP = 30          # точек истории на матч
SHIFT = 0.03       # сдвиг шанса на 3 пункта уже заметный
FAST = 6 * H       # за такое время он считается резким
GAP = 0.05         # misli и Pinnacle расходятся на 5 пунктов
OUT = ("1", "X", "2")


def _one(m):
    k = next((k for k in m["markets"] if k["key"] == "1x2"), None)
    return {o["key"]: o for o in k["outcomes"]} if k and len(k["outcomes"]) == 3 else None


def track(m, odds, now):
    """Дописывает точку, если цена изменилась. Точка: [время, цены misli П1 X П2, шансы Pinnacle П1 X П2 или null].
    Первые цены (o, p) хранятся как раньше, поэтому старые записи подходят."""
    o = _one(m)
    if not o:
        return None
    rec = odds.setdefault(str(m["id"]), {"at": now, "kickoff": m["kickoff"], "o": {}, "p": {}})
    rec["kickoff"] = m["kickoff"]
    sharp = m.get("has_fair") and not m.get("line_old") and all(o[k].get("src") == "Pinnacle" for k in OUT)
    for k in OUT:
        rec["o"].setdefault(k, o[k]["odds"])
        if sharp:
            rec["p"].setdefault(k, o[k]["fair_p"])
    point = [now, [o[k]["odds"] for k in OUT], [o[k]["fair_p"] for k in OUT] if sharp else None]
    h = rec.setdefault("h", [])
    if not h or h[-1][1] != point[1] or point[2] and h[-1][2] != point[2]:
        h.append(point)
        if len(h) > KEEP:          # первую точку не теряем: это цена открытия
            del h[1]
    return rec


def _sharp(rec):
    return [(x[0], x[2]) for x in rec.get("h", []) if x[2]]


def biggest(rec):
    """Самый большой сдвиг шанса Pinnacle от первой увиденной цены: (исход, было, стало)."""
    h = _sharp(rec)
    if len(h) < 2:
        return None
    i = max(range(3), key=lambda i: abs(h[-1][1][i] - h[0][1][i]))
    return OUT[i], h[0][1][i], h[-1][1][i]


def usual(odds):
    """Какой сдвиг бывает у 95 матчей из 100 среди тех, что сейчас отслеживаем. Пока матчей мало, порог постоянный."""
    xs = sorted(abs(b[2] - b[1]) for b in map(biggest, odds.values()) if b)
    return max(SHIFT, xs[int(len(xs) * 0.95)]) if len(xs) >= 20 else 2 * SHIFT


def signals(m, rec, limit):
    """Что необычного в ценах. Каждая запись: {t: тип, k: исход, text}."""
    out, o = [], _one(m)
    if not rec or not o:
        return out
    name = {"1": f"победу {m['home']}", "X": "ничью", "2": f"победу {m['away']}"}
    pct = lambda x: f"{x * 100:.0f}%"
    h = _sharp(rec)
    b = biggest(rec)
    if b and abs(b[2] - b[1]) >= limit:
        out.append({"t": "unusual", "k": b[0], "text": f"Необычно большой сдвиг Pinnacle на {name[b[0]]}: {pct(b[1])} → {pct(b[2])}. Причину ищи в новостях."})
    for i, k in enumerate(OUT):
        back = next((p[i] for t, p in h if h[-1][0] - t <= FAST), None) if h else None
        if back is not None and abs(h[-1][1][i] - back) >= SHIFT and not out:      # о необычном сдвиге уже сказали, не повторяемся
            out.append({"t": "fast", "k": k, "text": f"За несколько часов шанс на {name[k]} изменился: {pct(back)} → {pct(h[-1][1][i])}."})
            break
    if m.get("has_fair") and not m.get("line_old") and all(o[k].get("misli_p") and o[k].get("fair_p") for k in OUT):
        k = max(OUT, key=lambda k: abs(o[k]["misli_p"] - o[k]["fair_p"]))
        if abs(o[k]["misli_p"] - o[k]["fair_p"]) >= GAP:
            out.append({"t": "gap", "k": k, "text": f"misli и {o[k].get('src', 'рынок')} не согласны про {name[k]}: {pct(o[k]['misli_p'])} против {pct(o[k]['fair_p'])}."})
        if h and rec["h"][0][1]:       # Pinnacle пошёл в одну сторону, misli в другую
            for i, k in enumerate(OUT):
                ours, theirs = 1 / o[k]["odds"] - 1 / rec["h"][0][1][i], h[-1][1][i] - h[0][1][i]
                if abs(theirs) >= SHIFT and abs(ours) >= 0.02 and ours * theirs < 0:
                    out.append({"t": "apart", "k": k, "text": f"Цены на {name[k]} идут в разные стороны: у Pinnacle шанс {'растёт' if theirs > 0 else 'падает'}, у misli наоборот."})
                    break
    if (m.get("books") or {}).get("sd", 0) >= 0.025:
        out.append({"t": "spread", "k": None, "text": f"Букмекеры сильно расходятся между собой ({m['books']['n']} контор)."})
    return out


def view(m, rec, limit):
    """Для приложения: первая и последняя цена, сигналы и число точек."""
    o = _one(m)
    if not rec or not o:
        return None
    sharp = m.get("has_fair") and not m.get("line_old")
    return {"at": rec["at"], "n": len(rec.get("h", [])), "o": {k: [rec["o"].get(k, o[k]["odds"]), o[k]["odds"]] for k in OUT},
            "p": {k: [rec["p"][k], o[k]["fair_p"]] for k in OUT if sharp and k in rec["p"] and o[k].get("src") == "Pinnacle"},
            "sig": signals(m, rec, limit)}
