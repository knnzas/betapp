"""Внешние модели прогнозов. Чужой сайт — только данные: адрес вшит в код, размер ответа ограничен,
берём лишь время, названия и три числа. Сбой источника не мешает остальному приложению."""
import math
import re
import urllib.request
from html import unescape
from urllib.parse import urlparse

from common import UA, iso_to_ms, log, match_events

H = 3600 * 1000
MAX_BYTES = 5_000_000
NAMES = {"clubelo": "ClubElo (рейтинг)"}


def http_text(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if urlparse(r.geturl()).hostname != urlparse(url).hostname or not r.geturl().startswith("https://"):
            raise ValueError("чужой адрес после перехода")
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("слишком большой ответ")
    return body.decode("utf-8", "replace")


def parse_clubelo(html):
    """Страница матчей ClubElo: у каждой игры две строки — хозяева (П1 и X) и гости (П2)."""
    out = []
    for block in html.split("data-live-status-game-id=")[1:]:
        rows = block.split('<tr style="height: 20px;">')
        if len(rows) < 2:
            continue
        t = re.search(r"data-utc-time='(\d{4}-\d\d-\d\dT\d\d:\d\dZ)'", rows[0])
        names = [re.search(r'<span class="min641">([^<]{2,60})</span>', r) for r in rows[:2]]
        nums = [[float(x) / 100 for x in re.findall(r'<span class="min1081">(\d{1,3}(?:\.\d+)?)</span>', r)] for r in rows[:2]]
        if not t or not all(names) or len(nums[0]) < 2 or not nums[1]:
            continue
        p = {"1": nums[0][0], "X": nums[0][1], "2": nums[1][0]}
        s = sum(p.values())
        if not math.isfinite(s) or not 0.97 <= s <= 1.03:
            continue
        out.append({"kickoff": iso_to_ms(t[1]), "home": unescape(names[0][1]), "away": unescape(names[1][1]),
                    "p": {k: round(v / s, 4) for k, v in p.items()}})
    return out


SOURCES = {"clubelo": ("https://clubelo.com/Fixtures", parse_clubelo)}


def update(matches, cache, now):
    """Обновляет кэш (раз в 6 ч) и кладёт в матчи m["src_p"] = {источник: {1, X, 2}}."""
    errors = []
    for name, (url, parse) in SOURCES.items():
        c = cache.setdefault(name, {"at": 0, "rows": []})
        if now - c["at"] > 6 * H:
            c["at"] = now  # и при сбое ждём 6 ч, чтобы не стучаться каждые 15 минут
            try:
                rows = parse(http_text(url))
                if not rows:
                    raise ValueError("матчи не найдены")
                old = {(r["kickoff"], r["home"]): r for r in c["rows"] if r["kickoff"] > now}
                old.update({(r["kickoff"], r["home"]): r for r in rows})
                c["rows"] = list(old.values())
                log(name, len(rows), "матчей")
            except Exception as e:
                errors.append(f"{NAMES[name]}: {type(e).__name__}")
        rows = [r for r in c["rows"] if r["kickoff"] > now]
        mp = match_events(matches, rows, lambda m: (m["kickoff"], m["home"], m["away"]), lambda r: (r["kickoff"], r["home"], r["away"]))
        for i, j in mp.items():
            matches[i].setdefault("src_p", {})[name] = rows[j]["p"]
    return errors
