"""Работа над ошибками: запоминаем советы до матча, после игры сверяем со счётом, объясняем промах
и чуть-чуть подстраиваем расчёт. Один матч почти ничего не доказывает, поэтому правки маленькие и копятся медленно."""
import math

from tips import FAMS, blend, check

H = 3600 * 1000
DAY = 24 * H
W0 = 0.2                     # с какого веса статистики команд начинаем
FINAL = {"FT", "AET", "PEN"}


def record(store, matches, now):
    """Пока матч не начался, держим последний совет. После начала он уже не меняется."""
    rows = store.setdefault("rows", {})
    for m in matches:
        if m.get("tips") and now < m["kickoff"] < now + 36 * H:
            rows[str(m["id"])] = {"league": m["league_name"], "home": m["home"], "away": m["away"], "kickoff": m["kickoff"], "goals": m["goals"],
                                  "tips": [{f: t[f] for f in ("k", "m", "l", "o", "label", "odds", "p", "pr", "fam") if f in t} for t in m["tips"]]}


def _near(t, gh, ga):
    """Хватило бы одного гола в ту или другую сторону?"""
    return any(check(t["m"], t["o"], t["l"], x, y) for x, y in ((gh + 1, ga), (gh, ga + 1), (gh - 1, ga), (gh, ga - 1)) if x >= 0 and y >= 0)


def _loglik(goals, gh, ga):
    return sum(k * math.log(x) - x for x, k in zip(goals, (gh, ga)))


def explain(r):
    """Почему совет не зашёл или зашёл. Только то, что видно из цифр: причины внутри игры ищет Claude."""
    gh, ga, t = r["gh"], r["ga"], r["tips"][0]
    lh, la = r["goals"]["p"]
    out = [f"Ждал примерно {lh:.1f} гола от {r['home']} и {la:.1f} от {r['away']}, вышло {gh}:{ga}."]
    diff = gh + ga - lh - la
    if t["res"] == "lost":
        if _near(t, gh, ga):
            out.append("Не хватило одного гола, такое бывает часто.")
        elif abs(gh - lh) >= 1.5 or abs(ga - la) >= 1.5:
            x, e, n = max(((gh, lh, r["home"]), (ga, la, r["away"])), key=lambda v: abs(v[0] - v[1]))
            out.append(f"{n} {'забивает намного больше' if x > e else 'забивает намного меньше'}, чем ждал. Тут расчёт промахнулся.")
        else:
            out.append("Голов вышло примерно столько, сколько ждал, но распределились они не так.")
        out.append(f"Шанс был {t['p'] * 100:.0f}%, то есть {round((1 - t['p']) * 100)} раз из 100 такая ставка проигрывает.")
    elif t["res"] == "won":
        out.append("Игра пошла как ждал." if abs(diff) < 1.5 else "Ставка зашла, но голы угадал плохо: здесь помогла удача.")
    else:
        out.append("Ставка возвращается.")
    st = r["goals"].get("st")
    if st:
        a, b = _loglik(st, gh, ga), _loglik(r["goals"]["mk"][:2], gh, ga)
        if abs(a - b) > 0.15:
            out.append("Статистика команд была ближе к правде, чем букмекеры." if a > b else "Букмекеры были ближе к правде, чем статистика команд.")
    return " ".join(out)


def settle(store, results, now):
    rows = store.setdefault("rows", {})
    for mid, r in list(rows.items()):
        f = results.get(mid)
        if "gh" in r:
            if now - r["kickoff"] > 180 * DAY:
                del rows[mid]
        elif f and f["status"] in FINAL and f["gh"] is not None and f["ga"] is not None:
            r["gh"], r["ga"] = f["gh"], f["ga"]
            for t in r["tips"]:
                c = check(t["m"], t["o"], t["l"], r["gh"], r["ga"])
                t["res"] = "void" if c is None else "won" if c else "lost"
            r["text"] = explain(r)
        elif f or now - r["kickoff"] > 4 * DAY:   # отменён или счёт так и не пришёл
            del rows[mid]


def _tally(tips):
    done = [t for t in tips if t["res"] != "void"]
    return {"n": len(done), "won": sum(t["res"] == "won" for t in done), "exp": round(sum(t["p"] for t in done), 2),
            "profit": round(sum(t["odds"] - 1 if t["res"] == "won" else -1 for t in done), 2)}


def learn(store):
    """Что подстроить: w — вес статистики команд, k — поправка к шансу по видам ставок."""
    done = [r for r in store.get("rows", {}).values() if "gh" in r]
    k = {}
    for fam in FAMS:
        # ждали считаем по шансу до поправок (pr), иначе поправка со временем гасила бы сама себя
        s = _tally([{**t, "p": t.get("pr", t["p"])} for r in done for t in r["tips"] if t["fam"] == fam])
        k[fam] = round(max(0.85, min(1.1, (s["won"] + 60) / (s["exp"] + 60))), 3)   # 60 «ничейных» ставок гасят случайность
    both = [r for r in done if r["goals"].get("st")]
    w = W0
    if len(both) >= 30:
        score = lambda x: sum(_loglik(blend(r["goals"]["mk"], r["goals"]["st"], x), r["gh"], r["ga"]) for r in both) - (x - W0) ** 2 / 0.02
        w = max((i / 20 for i in range(11)), key=score)
    return {"w": w, "k": k, "n_w": len(both)}


def lessons(store, ln):
    """Выводы словами. Пока матчей мало, честно говорим, что выводов нет."""
    done = [r for r in store.get("rows", {}).values() if "gh" in r]
    out = []
    for fam, name in FAMS.items():
        s = _tally([t for r in done for t in r["tips"] if t["fam"] == fam])
        if s["n"] < 20:
            continue
        real, exp, c = s["won"] / s["n"], s["exp"] / s["n"], round((ln["k"][fam] - 1) * 100)
        if abs(c) >= 1:
            out.append(f"{name}: ждал {exp * 100:.0f}%, зашло {real * 100:.0f}%. Шанс таких ставок теперь считаю {'ниже' if c < 0 else 'выше'} на {abs(c)}%.")
    if ln["n_w"] >= 30 and ln["w"] != W0:
        out.append(f"Статистика команд {'помогает' if ln['w'] > W0 else 'часто сбивает'}: её вес был {W0 * 100:.0f}%, стал {ln['w'] * 100:.0f}%.")
    return out


def summary(store, ln, now):
    """Для приложения: общий счёт и последние разборы."""
    done = sorted((dict(r, id=mid) for mid, r in store.get("rows", {}).items() if "gh" in r), key=lambda r: -r["kickoff"])
    return {"at": now, "n": len(done), "main": _tally([r["tips"][0] for r in done]),
            "fams": {f: _tally([t for r in done for t in r["tips"] if t["fam"] == f]) for f in FAMS}, "lessons": lessons(store, ln),
            "list": [{f: r[f] for f in ("id", "league", "home", "away", "kickoff", "gh", "ga", "text")} |
                     {"tips": [{f: t[f] for f in ("label", "odds", "p", "res")} for t in r["tips"]]} for r in done[:40]]}


def text_day(store, now, esc):
    """Вчерашние матчи для утреннего сообщения."""
    day = [r for r in store.get("rows", {}).values() if "gh" in r and now - r["kickoff"] < 30 * H]
    s = _tally([r["tips"][0] for r in day])
    if not s["n"]:
        return None
    out = f"📝 <b>Работа над ошибками</b>\nГлавные советы вчера: зашло {s['won']} из {s['n']}, ждал примерно {s['exp']:.0f}. По 1 ₼ на каждый: {s['profit']:+.2f} ₼."
    bad = max((r for r in day if r["tips"][0]["res"] == "lost"), key=lambda r: r["tips"][0]["p"], default=None)
    if bad:
        t = bad["tips"][0]
        out += f"\nСамый обидный промах: {esc(bad['home'])} — {esc(bad['away'])}, «{esc(t['label'])}». {esc(bad['text'])}"
    return out
