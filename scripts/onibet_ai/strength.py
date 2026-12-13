"""Сила команд: атака и оборона каждой команды с учётом соперников, дома и в гостях, свежие игры весят больше.
Метод: взвешенная модель Диксона и Коулза (1997). Множители ищем перебором к точке максимума, к среднему по лиге
тянет «запас» PRIOR голов, поэтому три удачные игры не делают команду сильнейшей.
Какие настройки лучше, решает не вкус, а проверка на прошлых сезонах: scripts/backtest.py."""
import math

DAY = 86400          # время в этих данных в секундах
HALF = 400           # через столько дней игра весит вдвое меньше
PRIOR = 12.0         # сила притяжения к среднему, в голах
WINDOW = 800         # старше стольких дней игры не берём
MIN_GAMES = 5        # меньше игр у команды: не судим
MIN_ROWS = 60


def fit(rows, now, half=HALF, prior=PRIOR, iters=25):
    """rows: [[секунды, хозяева, гости, голы, голы]]. Берём только матчи, сыгранные ДО now: будущее сюда попасть не может."""
    data = [(0.5 ** ((now - t) / DAY / half), h, a, gh, ga) for t, h, a, gh, ga in rows if now - WINDOW * DAY < t < now - 3 * 3600]
    if len(data) < MIN_ROWS:
        return None
    teams = {x for r in data for x in r[1:3]}
    att, dfn = dict.fromkeys(teams, 1.0), dict.fromkeys(teams, 1.0)
    games = dict.fromkeys(teams, 0)
    sw = sum(r[0] for r in data)
    mh, ma = sum(r[0] * r[3] for r in data) / sw, sum(r[0] * r[4] for r in data) / sw
    scored, missed = dict.fromkeys(teams, prior), dict.fromkeys(teams, prior)
    for w, h, a, gh, ga in data:
        scored[h] += w * gh
        scored[a] += w * ga
        missed[h] += w * ga
        missed[a] += w * gh
        games[h] += 1
        games[a] += 1
    for _ in range(iters):
        ea, ed = dict.fromkeys(teams, prior), dict.fromkeys(teams, prior)
        for w, h, a, _gh, _ga in data:
            ea[h] += w * mh * dfn[a]
            ea[a] += w * ma * dfn[h]
        new = {t: scored[t] / ea[t] for t in teams}
        for w, h, a, _gh, _ga in data:
            ed[a] += w * mh * new[h]
            ed[h] += w * ma * new[a]
        nd = {t: missed[t] / ed[t] for t in teams}
        th = sum(w * new[h] * nd[a] for w, h, a, _, _ in data)
        ta = sum(w * new[a] * nd[h] for w, h, a, _, _ in data)
        mh, ma = sum(r[0] * r[3] for r in data) / th, sum(r[0] * r[4] for r in data) / ta
        step = max(abs(new[t] - att[t]) + abs(nd[t] - dfn[t]) for t in teams)
        att, dfn = new, nd
        if step < 1e-4:
            break
    return {"mh": mh, "ma": ma, "att": att, "dfn": dfn, "games": games, "n": len(data)}


def goals(model, home, away):
    """-> [ожидаемые голы хозяев, гостей] или None, если о команде мало известно."""
    if not model or min(model["games"].get(home, 0), model["games"].get(away, 0)) < MIN_GAMES:
        return None
    return [max(0.15, min(5.0, model["mh"] * model["att"][home] * model["dfn"][away])),
            max(0.15, min(5.0, model["ma"] * model["att"][away] * model["dfn"][home]))]


def elo(rows, now, k=20.0, home=60.0, scale=0.7):
    """Рейтинг Эло по той же истории: запасной кандидат для сравнения. -> функция (хозяева, гости) -> голы."""
    r, games, sh, sa, n = {}, {}, 0.0, 0.0, 0
    for t, h, a, gh, ga in rows:
        if not now - WINDOW * DAY < t < now - 3 * 3600:
            continue
        d = r.get(h, 0.0) - r.get(a, 0.0) + home
        e = 1 / (1 + 10 ** (-d / 400))
        move = k * math.log(abs(gh - ga) + 1.7) * ((gh > ga) + 0.5 * (gh == ga) - e)
        r[h], r[a] = r.get(h, 0.0) + move, r.get(a, 0.0) - move
        games[h], games[a] = games.get(h, 0) + 1, games.get(a, 0) + 1
        sh, sa, n = sh + gh, sa + ga, n + 1
    if n < MIN_ROWS:
        return lambda h, a: None

    def predict(h, a):
        if min(games.get(h, 0), games.get(a, 0)) < MIN_GAMES:
            return None
        x = math.exp(scale * (r[h] - r[a]) / 400)
        return [max(0.15, min(5.0, sh / n * x)), max(0.15, min(5.0, sa / n / x))]
    return predict
