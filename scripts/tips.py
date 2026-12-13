"""Разбор матча: из всех ставок misli выбираем те, что подходят именно этой игре.
Шаг 1: из цен (Pinnacle, если свежая, и misli) узнаём, сколько голов ждёт рынок от каждой команды.
Шаг 2: отдельно считаем голы по результатам команд в сезоне и смешиваем, у рынка вес больше.
Шаг 3: из этого получаем шанс любой ставки, которую можно проверить по счёту, и берём лучшие по цене.
Что вышло после игры, разбирает review.py; он же подстраивает веса."""
import math
from concurrent.futures import ThreadPoolExecutor

from common import log
from model import devig

H = 3600 * 1000
N = 10                       # счёт считаем от 0 до 9 голов у каждой команды
DETAIL_AHEAD = 36 * H        # полный список ставок берём только по ближайшим матчам
MAX_FETCH = 40
ODDS, MIN_P = (1.40, 2.60), 0.42   # главные советы: не копеечные и не лотерея
FORM_PULL = 0.05             # насколько последние игры влияют на выбор между ставками: по проверке на 6 тысячах матчей польза почти нулевая
MAX_EV = 0.12                # «слишком хорошая» цена почти всегда ошибка расчёта или старая цена
FAMS = {"res": "Исход", "tot": "Голы в матче", "team": "Голы команды", "btts": "Обе забьют", "mix": "Комбо"}
FAM = {"1x2": "res", "dc": "res", "dnb": "res", "hc": "res", "ou": "tot", "rng": "tot", "hou": "team", "aou": "team", "btts": "btts",
       "ro": "mix", "rb": "mix", "ob": "mix", "or": "mix", "hwn": "mix", "awn": "mix"}


def check(market, outcome, line, gh, ga):
    """Зашла ли ставка при счёте gh:ga. True, False или None (возврат)."""
    r = "1" if gh > ga else "2" if ga > gh else "X"
    both = gh > 0 and ga > 0
    total = {"hou": gh, "aou": ga}.get(market, gh + ga)
    if market == "1x2":
        return outcome == r
    if market == "dc":
        return r in outcome
    if market == "dnb":
        return None if r == "X" else outcome == r
    if market == "hc":       # фора в целых мячах, «ничья» с форой считается проигрышем
        d = gh + line - ga
        return d > 0 if outcome == "1" else d < 0
    if market in ("ou", "hou", "aou"):
        return None if total == line else (total > line) == (outcome == "O")
    if market == "btts":
        return both == (outcome == "Y")
    if market == "rng":
        lo, _, hi = outcome.partition("-")
        return int(lo) <= total <= int(hi)
    if market == "ro":       # исход + тотал
        return outcome[0] == r and (total > line) == (outcome[1] == "O")
    if market == "rb":       # исход + обе забьют
        return outcome[0] == r and both == (outcome[1] == "Y")
    if market == "ob":       # тотал + обе забьют
        return (total > line) == (outcome[0] == "O") and both == (outcome[1] == "Y")
    if market == "or":       # исход ИЛИ тотал
        return outcome[0] == r or (total > line) == (outcome[1] == "O")
    if market == "hwn":
        return r == "1" and ga == 0
    if market == "awn":
        return r == "2" and gh == 0
    return False


def goals_n(n):
    """2 гола, 5 голов (для фор: в сколько мячей разница)."""
    return f"{n:g} " + ("гол" if n == 1 else "гола" if n < 5 else "голов")


def label(market, outcome, line, h, a):
    win = {"1": f"победа {h}", "X": "ничья", "2": f"победа {a}"}
    ou = lambda c, ln=line: f"{'больше' if c == 'O' else 'меньше'} {ln:g} голов"
    up = lambda s: s[0].upper() + s[1:]
    if market == "1x2":
        return up(win[outcome])
    if market == "dc":
        return {"1X": f"{h} не проиграет", "X2": f"{a} не проиграет", "12": "Без ничьей"}[outcome]
    if market == "dnb":
        return f"Победа {h if outcome == '1' else a}, при ничьей возврат"
    if market == "hc":
        team, need = (h, 1 - line) if outcome == "1" else (a, 1 + line)   # с какой разницей команда должна сыграть
        if need >= 1:
            return f"{team} победит минимум в {goals_n(need)}"
        return f"{team} не проиграет" if need == 0 else f"{team} не проиграет в {goals_n(1 - need)} и больше"
    if market == "ou":
        return up(ou(outcome)) + (f" (ровно {line:g}: возврат)" if line == int(line) else "")
    if market in ("hou", "aou"):
        t, k = h if market == "hou" else a, int(line)
        if outcome == "O":
            return f"{t} забьёт" + ("" if k == 0 else f" {k + 1}+")
        return f"{t} не забьёт" if k == 0 else f"{t} забьёт не больше {k}"
    if market == "btts":
        return "Обе забьют" if outcome == "Y" else "Хотя бы одна не забьёт"
    if market == "rng":
        return f"Всего голов: {'6 или больше' if outcome == '6-99' else outcome}"
    if market == "ro":
        return up(win[outcome[0]]) + " и " + ou(outcome[1])
    if market == "rb":
        return up(win[outcome[0]]) + (" и обе забьют" if outcome[1] == "Y" else " и хотя бы одна не забьёт")
    if market == "ob":
        return up(ou(outcome[0])) + (" и обе забьют" if outcome[1] == "Y" else " и хотя бы одна не забьёт")
    if market == "or":
        return up(win[outcome[0]]) + " или " + ou(outcome[1])
    return f"{h if market == 'hwn' else a} победит и не пропустит"


# ---------- счёт матча ----------
def grid(lh, la, rho=0.0):
    """Вероятность каждого счёта: Пуассон с поправкой Диксона—Коулза на 0:0, 1:0, 0:1, 1:1."""
    ph = [math.exp(-lh) * lh ** i / math.factorial(i) for i in range(N)]
    pa = [math.exp(-la) * la ** i / math.factorial(i) for i in range(N)]
    g = [[x * y for y in pa] for x in ph]
    for i, j, t in ((0, 0, 1 - lh * la * rho), (0, 1, 1 + lh * rho), (1, 0, 1 + la * rho), (1, 1, 1 - rho)):
        g[i][j] *= max(0.0, t)
    s = sum(map(sum, g))
    return [[x / s for x in row] for row in g]


def chance(g, market, outcome, line):
    """-> (шанс выиграть, шанс возврата)"""
    w = v = 0.0
    for i, row in enumerate(g):
        for j, p in enumerate(row):
            c = check(market, outcome, line, i, j)
            if c is None:
                v += p
            elif c:
                w += p
    return w, v


def over(tot, line):
    """Шанс «больше» без возвратов. tot[k]: шанс, что голов ровно k. Линия бывает 2.5, 3 и 2.75 (половина на 2.5, половина на 3)."""
    w = l = 0.0
    for ln in ((line,) if line * 2 == int(line * 2) else (line - 0.25, line + 0.25)):
        w += sum(p for k, p in enumerate(tot) if k > ln)
        l += sum(p for k, p in enumerate(tot) if k < ln)
    return w / (w + l) if w + l else 0.5


def fit(p3, ou, btts):
    """Сколько голов ждёт рынок: подбираем так, чтобы сошлись шансы на исход, тоталы и «обе забьют»."""
    def err(x):
        lh, la, rho = x
        if not (0.1 <= lh <= 6 and 0.1 <= la <= 6 and -0.2 <= rho <= 0.2):
            return 9.0
        g = grid(lh, la, rho)
        tot, w = [0.0] * (2 * N), [0.0, 0.0, 0.0]
        for i, row in enumerate(g):
            for j, p in enumerate(row):
                tot[i + j] += p
                w[0 if i > j else 2 if j > i else 1] += p
        e = 2 * sum((a - b) ** 2 for a, b in zip(w, p3))
        for line, p in ou.items():
            e += (over(tot, line) - p) ** 2
        if btts is not None:
            e += (1 - sum(g[0]) - sum(r[0] for r in g) + g[0][0] - btts) ** 2
        return e
    x, step = [1.4, 1.2, 0.0], [0.4, 0.4, 0.08]
    best = err(x)
    while step[0] > 0.004:
        moved = False
        for i in range(3):
            for s in (step[i], -step[i]):
                y = x[:]
                y[i] += s
                e = err(y)
                if e < best:
                    x, best, moved = y, e, True
                    break
        if not moved:
            step = [s / 2 for s in step]
    return x


def market_goals(m, quotes):
    """-> [голы хозяев, голы гостей, rho, тотал от Pinnacle?] по ценам или None"""
    one = next((k for k in m["markets"] if k["key"] == "1x2"), None)
    if not one or len(one["outcomes"]) != 3:
        return None
    fresh = not m.get("line_old") and all(o.get("fair_p") for o in one["outcomes"])
    p3 = [o["fair_p"] if fresh else o["misli_p"] for o in one["outcomes"]]
    q = {(k, ln, o): odds for k, ln, o, odds, _ in quotes}
    ou = {}
    for line in (1.5, 2.5, 3.5, 4.5):
        pair = [q.get(("ou", line, o), 0) for o in "OU"]
        if min(pair) > 1.05:
            ou[line] = devig(pair)[0][0]
    pair = [q.get(("btts", None, o), 0) for o in "YN"]
    sharp = {float(ln): devig(v)[0][0] for ln, v in ((m.get("sharp") or {}).get("ou") or {}).items()} if fresh else {}
    if sharp:
        return fit(p3, sharp, None) + [True]      # и исход, и тотал от Pinnacle: расчёт не зависит от цен misli
    if not ou:
        return None
    return fit(p3, ou, devig(pair)[0][0] if min(pair) > 1.05 else None) + [False]


def team_goals(stat):
    """Сколько голов ждать по результатам сезона: атака хозяев дома против обороны гостей в гостях и наоборот."""
    if not stat or not stat.get("avg"):
        return None
    ah, aa = stat["avg"]
    (hn, hf, hg), (gn, gf, gg) = stat["home"]["H"], stat["away"]["A"]
    if min(hn, gn) < 4:
        return None
    rate = lambda goals, n, avg: (goals + 6 * avg) / (n + 6) / avg   # при малом числе игр тянем к среднему по лиге
    return [ah * rate(hf, hn, ah) * rate(gg, gn, ah), aa * rate(gf, gn, aa) * rate(hg, hn, aa)]


def blend(mk, st, w):
    """Смешиваем голы рынка и статистики. Сильнее чем на 35% статистике с рынком спорить не даём."""
    if not st:
        return mk[:2]
    return [a * max(0.65, min(1.35, b / a)) ** w for a, b in zip(mk, st)]


# ---------- последние игры и объяснение ----------
def past(market, outcome, line, stat):
    """Как часто такая ставка заходила бы в последних играх: [(зашло, игр, возвратов) хозяева, то же гости] или None."""
    if not stat or not stat["home"].get("last") or not stat["away"].get("last"):
        return None
    out = []
    for rows in (stat["home"]["last"], [(y, x) for x, y in stat["away"]["last"]]):   # гостей ставим на место гостей
        res = [check(market, outcome, line, x, y) for x, y in rows]
        out.append((res.count(True), len(res), res.count(None)))
    return out


def support(p):
    """Доля игр, где ставка заходила бы (возврат за полигры). Без статистики ровно половина."""
    n = sum(x[1] for x in p) if p else 0
    return sum(x[0] + x[2] / 2 for x in p) / n if n else 0.5


def why(market, outcome, line, m, goals):
    h, a, s = m["home"], m["away"], m.get("stat")
    out = f"Жду примерно {goals[0]:.1f} гола от {h} и {goals[1]:.1f} от {a}."
    p = past(market, outcome, line, s)
    if not p:
        return out + " Статистики команд по этой лиге нет, расчёт по ценам misli" + (" и Pinnacle." if m.get("has_fair") and not m.get("line_old") else ".")
    if FAM[market] in ("res", "mix"):
        w = lambda f: f.translate(str.maketrans("WDL", "ВНП"))
        out += f" Форма: {h} {w(s['home']['form'])}, {a} {w(s['away']['form'])}. Места в таблице: {s['home']['pos']} и {s['away']['pos']}."
    out += f" Такая ставка зашла бы в {p[0][0]} из {p[0][1]} последних игр {h} и в {p[1][0]} из {p[1][1]} игр {a}."
    if p[0][2] + p[1][2]:
        out += f" Ещё в {p[0][2] + p[1][2]} играх был бы возврат."
    if support(p) < 0.45:
        out += " Это немного, но цена и расчёт по голам за неё."
    return out


# ---------- выбор ----------
def choose(m, quotes, learn):
    """Дописывает в матч tips (до 3 советов из разных групп), more (остальное) и goals."""
    mk = market_goals(m, quotes)
    m["tips"], m["more"], m["goals"] = [], [], None
    if not mk:
        return
    st = None if m["league"] == "ucl" else m.get("st_goals") or team_goals(m.get("stat"))
    goals = blend(mk, st, learn.get("w", 0.2))
    g = grid(goals[0], goals[1], mk[2])
    m["goals"] = {"mk": [round(x, 3) for x in mk[:3]], "sharp": mk[3], "st": st and [round(x, 3) for x in st], "p": [round(x, 2) for x in goals]}
    best = {}
    for k, ln, o, odds, az in quotes:
        pw, pv = chance(g, k, o, ln)
        raw = pw
        pw *= learn.get("k", {}).get(FAM[k], 1.0)
        if pv >= 0.99 or pw <= 0:
            continue
        name = label(k, o, ln, m["home"], m["away"])
        p = pw / (1 - pv)
        row = {"k": f"{k}:{o}:{'' if ln is None else format(ln, 'g')}", "m": k, "l": ln, "o": o, "label": name, "odds": odds,
               "p": round(min(p, 0.99), 4), "pr": round(raw / (1 - pv), 4), "ev": round(pw * odds + pv - 1, 4), "fam": FAM[k], "az": az}
        if name not in best or best[name]["odds"] < odds:   # одна и та же ставка бывает в двух местах: берём где дороже
            best[name] = row
    m["n_bets"] = len(best)
    # из близких по цене ставок берём ту, что чаще заходила в последних играх этих команд; на сам шанс это не влияет
    for r in best.values():
        r["rank"] = round(r["ev"] + FORM_PULL * (support(past(r["m"], r["o"], r["l"], m.get("stat"))) - 0.5), 4)
    rows = sorted(best.values(), key=lambda r: -r["rank"])
    used = set()
    for r in rows:
        if len(m["tips"]) == 3:
            break
        if r["fam"] in used or not (ODDS[0] <= r["odds"] <= ODDS[1] and r["p"] >= MIN_P and r["ev"] <= MAX_EV):
            continue
        used.add(r["fam"])
        m["tips"].append({**r, "why": why(r["m"], r["o"], r["l"], m, goals)})
    taken = {t["k"] for t in m["tips"]}
    for fam in FAMS:
        m["more"] += [r for r in rows if r["fam"] == fam and r["k"] not in taken and 1.2 <= r["odds"] <= 5 and r["ev"] <= MAX_EV][:5]


def basic_quotes(m):
    """Короткий список ставок из общей ленты misli: есть у каждого матча."""
    az = {"1x2": "Oyun Nəticəsi", "dc": "Cüt şans", "ou": "A/Ü 2,5", "btts": "Hər iki komanda qol vuracaq"}
    return [(k["key"], k.get("line"), o["key"], o["odds"], az[k["key"]]) for k in m["markets"] if k["key"] in az for o in k["outcomes"]]


def update(matches, prev, learn, now, fetch):
    """fetch(id) -> полный список ставок матча. Обновляем его раз в 3 часа, а перед игрой раз в 25 минут."""
    old = {m["id"]: m for m in prev.get("matches", [])}
    due = []
    for m in matches:
        o, left = old.get(m["id"]) or {}, m["kickoff"] - now
        m["tips_at"] = o.get("tips_at")
        line_at = now - m["sharp_age_min"] * 60000 if m.get("sharp_age_min") is not None else 0
        hot = any(t.get("ev", -1) >= 0 for t in (o.get("tips") or []) + (o.get("more") or []))   # похоже на выгоду: цену надо держать свежей
        wait = 25 * 60000 if left < 3 * H or hot or line_at > (m["tips_at"] or 0) else 3 * H
        if now < m["kickoff"] and left < DETAIL_AHEAD and now - (m["tips_at"] or 0) > wait:
            due.append(m)
    due.sort(key=lambda m: m["kickoff"])

    def one(m):
        try:
            return fetch(m["id"])
        except Exception as e:
            return e
    with ThreadPoolExecutor(4) as ex:
        got = dict(zip([m["id"] for m in due[:MAX_FETCH]], ex.map(one, due[:MAX_FETCH])))
    failed = [e for e in got.values() if isinstance(e, Exception)]
    for m in matches:
        q = got.get(m["id"])
        o = old.get(m["id"]) or {}
        if isinstance(q, list) and q:
            m["tips_at"] = now
            choose(m, q, learn)
        elif m["tips_at"] and now - m["tips_at"] < 6 * H and o.get("tips"):
            m.update({f: o.get(f) for f in ("tips", "more", "goals", "n_bets")})   # подробный список ещё свежий
        else:
            m["tips_at"] = None
            choose(m, basic_quotes(m), learn)
            m["more"] = []   # короткий список и так виден в «Ставки misli», не раздуваем файл
    log("разбор ставок: подробно", len(got) - len(failed), "матчей, ошибок", len(failed))
    return [f"misli.az, полный список ставок: {type(failed[0]).__name__}, матчей {len(failed)}"] if failed else []


def daily(matches, now, n=5):
    """Ставки на сегодня: лучшие советы ближайших 18 часов, один на матч и не больше двух одного вида."""
    pool = sorted(((t, m) for m in matches if now + 10 * 60000 < m["kickoff"] < now + 18 * H and m.get("mbs", 1) == 1 and m.get("tips_at")
                   for t in m["tips"]), key=lambda x: -x[0]["rank"])
    out, fams, seen = [], {}, set()
    for t, m in pool:
        if len(out) < n and m["id"] not in seen and fams.get(t["fam"], 0) < 2:
            seen.add(m["id"])
            fams[t["fam"]] = fams.get(t["fam"], 0) + 1
            out.append((m, t))
    return sorted(out, key=lambda x: x[0]["kickoff"])
