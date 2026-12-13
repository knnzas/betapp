"""Мнения сайтов с прогнозами: кто победит. Берём только исход (1, X, 2) и храним его до матча,
чтобы потом посчитать, кто угадывает. Двойной шанс и тоталы не берём.
Сюда входят только сайты, у которых robots.txt и правила не запрещают такой сбор (проверено 13.12.2026)."""
import re
import urllib.request
from html import unescape
from urllib.parse import urlparse

from common import log, team_sim

H = 3600 * 1000
MAX_BYTES = 5_000_000
AGENT = "betapp-personal/1.0"  # честно представляемся, под браузер не маскируемся
OUT = ("1", "X", "2")
# вторые составы, молодёжь и женщины: «Osasuna B» не должна попасть в счёт «Osasuna»
OTHER = re.compile(r"\b(b|c|ii|iii|u ?-?\d\d|women|w|ladies|fem\w*|youth|reserves?|castilla)\b", re.I)


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if urlparse(r.geturl()).hostname != urlparse(url).hostname or not r.geturl().startswith("https://"):
            raise ValueError("чужой адрес после перехода")
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("слишком большой ответ")
    return body.decode("utf-8", "replace")


def plain(s):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def by_score(a, b):
    return "1" if a > b else "2" if b > a else "X"


def zulubet(h):
    for row in re.split(r'class="m\d"', h)[1:]:  # внутри строки есть своя таблица, поэтому режем по названию матча
        t, p = re.search(r"/match-\d+\.html\">([^<]+) - ([^<]+)</a>", row), re.search(r"<b>\s*([1X2]{1,2})\s*</b>", row)
        if t and p:
            yield t[1], t[2], p[1]


def statarea(h):
    for row in h.split("<div class='cmatch'>")[1:]:
        p, t = re.search(r"<div class='type\d'>([^<]+)</div>", row), re.search(r"<div class='teams'>(.*?)</div>", row, re.S)
        names = re.findall(r">([^<>]+)</a>", t[1]) if t else []
        if p and len(names) == 2:
            yield names[0], names[1], p[1]


def adibet(h):
    for row in h.split("<tr")[1:]:
        cells = [plain("<" + c) for c in re.split(r"<td", row)[1:]]
        cells = [c.split(">", 1)[-1].strip() for c in cells]
        for a, b in zip(cells, cells[1:]):
            if a.count(" - ") == 1 and b in OUT:
                yield (*a.split(" - "), b)
                break


def mybets(h):
    for row in h.split("class='event-fixtures'")[1:]:
        names = re.findall(r"class='(?:home|away)span'>([^<]+)<", row)
        p = re.search(r"class='tipdiv'><span>([^<]+)<", row)
        if p and len(names) == 2:
            yield names[0], names[1], p[1]


def footballpredictions(h):
    for row in h.split('class="fp-hub-card"')[1:]:
        names = re.findall(r'class="fp-hub-card-name">([^<]+)<', row)
        s = re.search(r'class="bd-s">(\d+)-(\d+)<', row)
        if s and len(names) == 2:
            yield names[0], names[1], by_score(int(s[1]), int(s[2]))


def scorepredictor(h):
    for row in h.split("<tr")[1:]:
        c = [plain(x) for x in re.findall(r"<h4>(.*?)</h4>", row, re.S)]
        if len(c) == 5 and c[1].isdigit() and c[2].isdigit() and c[4] == by_score(int(c[1]), int(c[2])):
            yield c[0], c[3], c[4]


def sportytrader(h):
    """Совет словами: «Porto wins», «Draw». Если кроме победы просят ещё и тотал, победу всё равно засчитываем."""
    for t, tip in re.findall(r'data-trans="tips\.our\.tip\.card[^>]*>([^<]+) Prediction</a>\s*<p[^>]*>([^<]+)</p>', h):
        names, tip = plain(t).split(" vs "), plain(tip)
        if len(names) != 2 or " or " in tip.lower():
            continue
        if tip.lower() == "draw":
            yield names[0], names[1], "X"
            continue
        w = re.match(r"(.+?) (?:to win|wins?)\b", tip)
        if w:
            a, b = team_sim(w[1], names[0]), team_sim(w[1], names[1])
            if max(a, b) >= 0.7 and abs(a - b) > 0.15:
                yield names[0], names[1], "1" if a > b else "2"


SITES = {
    "zulubet.com": ("https://www.zulubet.com/", zulubet),
    "statarea.com": ("https://www.statarea.com/predictions", statarea),
    "adibet.com": ("https://www.adibet.com/", adibet),
    "mybets.today": ("https://www.mybets.today/soccer-predictions/", mybets),
    "footballpredictions.com": ("https://footballpredictions.com/footballpredictions/", footballpredictions),
    "scorepredictor.net": ("https://scorepredictor.net/index.php?action=tips", scorepredictor),
    "sportytrader.com": ("https://www.sportytrader.com/en/betting-tips/football/", sportytrader),
}


def parse(site, html):
    rows = []
    for a, b, p in SITES[site][1](html):
        a, b, p = plain(a)[:60], plain(b)[:60], plain(p)
        if a and b and p in OUT and not OTHER.search(a) and not OTHER.search(b):
            rows.append([a, b, p])
    return rows


def find(m, rows):
    """Дат на страницах часто нет, зато одна и та же пара дома два раза за двое суток не играет."""
    best, score = None, 0
    for a, b, p in rows:
        sa, sb = team_sim(m["home"], a), team_sim(m["away"], b)
        if min(sa, sb) >= 0.6 and sa + sb >= 1.5 and sa + sb > score:
            best, score = p, sa + sb
    return best


def update(matches, cache, now):
    """Раз в 4 часа читаем сайты и дописываем мнения матчам ближайших 40 часов: m["exp"] = {сайт: исход}."""
    status = {}
    for site, (url, _) in SITES.items():
        c = cache.setdefault(site, {"at": 0, "ok": 0, "rows": []})
        if now - c["at"] > 4 * H:
            c["at"] = now  # и при сбое ждём, чтобы не стучаться каждые 15 минут
            try:
                rows = parse(site, fetch(url))
                if not rows:
                    raise ValueError("прогнозы не найдены")
                c.update(rows=rows, ok=now, err=None)
            except Exception as e:
                c["err"] = type(e).__name__
            log(site, c.get("err") or len(c["rows"]))
        n = 0
        if now - c["ok"] < 12 * H:
            for m in matches:
                p = find(m, c["rows"]) if 0 < m["kickoff"] - now < 40 * H else None
                if p:
                    m.setdefault("exp", {})[site] = p
                    n += 1
        status[site] = {"n": n, "err": c.get("err")}
    for k in [k for k in cache if k not in SITES]:
        del cache[k]
    return status
