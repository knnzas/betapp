"""День отдыха: матчей почти нет, значит обходить сайты каждые 15 минут незачем.
Сутки считаем с 06:00 до 06:00 по Баку: матч в 00:45 относится к вечеру накануне.
В такой день полное обновление идёт раз в несколько часов, к утренней подборке, перед матчем и после него."""
from common import local_dt

MIN = 60 * 1000
H = 60 * MIN
START = 6                  # час, с которого начинаются новые футбольные сутки
BEFORE, AFTER = 60 * MIN, 150 * MIN   # проверки вокруг единственного матча: свежая цена и итог


def day_start(now, tz):
    shift = (tz - START) * H
    return (now + shift) // (24 * H) * 24 * H - shift


def plan(known, results, found, now, cfg):
    """-> {"day", "n", "next"} для дня отдыха или None, если работаем как обычно.
    known: матчи с временем начала, results: известные итоги, found: есть ли сейчас выгодные ставки."""
    tz, start = cfg.get("timezone_offset_hours", 4), day_start(now, cfg.get("timezone_offset_hours", 4))
    n = lambda a: [v["kickoff"] for v in known.values() if a <= v["kickoff"] < a + 24 * H]
    today, least = n(start), cfg.get("rest_min_matches", 2)
    if len(today) >= least or found:
        return None
    if any(k not in results and now - 5 * H < v["kickoff"] < start for k, v in known.items()):
        return None        # ночные матчи вчерашнего дня ещё идут или ждут итога
    times = [now + cfg.get("rest_every_hours", 6) * H, start + (cfg.get("digest_hour_local", 10) - START) * H]
    times += [k + d for k in today for d in (-BEFORE, AFTER)]
    if len(n(start + 24 * H)) >= least:
        times.append(start + 24 * H)     # завтра матчи есть: с 06:00 снова обычный ритм
    return {"day": local_dt(start, tz).strftime("%Y-%m-%d"), "n": len(today), "next": min(t for t in times if t > now + MIN)}


def asleep(prev, known, results, now, cfg):
    """Можно ли пропустить этот запуск. prev: прошлый matches.json."""
    r = prev.get("rest")
    if not r or not (prev.get("status", {}).get("misli") or {}).get("ok") or now >= r["next"]:
        return False
    p = plan(known, results, False, now, cfg)
    return bool(p) and p["day"] == r["day"]
