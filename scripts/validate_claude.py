"""Проверка и очистка разбора Claude перед публикацией.
Claude-аналитик пушит только в ветку claude-analysis; отсюда в приложение попадает ровно один файл,
и только поля из белого списка: ссылки https, ограниченная длина текста, числа в допустимых пределах.
Запуск: python scripts/validate_claude.py <вход.json> <выход.json>"""
import json
import math
import re
import sys
from urllib.parse import urlparse

MAX_MATCHES = 20
FACTORS = ("injuries", "lineups", "motivation", "fatigue", "tactics", "coach", "home_away")
BET = re.compile(r"[a-z0-9]{2,4}:[0-9A-Z-]{1,4}:-?[0-9.]{0,5}")   # ключ совета, например ou:O:2.5


def text(v, limit):
    return str(v).replace("\x00", "")[:limit] if isinstance(v, (str, int, float)) else ""


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def items(v):
    return v if isinstance(v, list) else []


def https(u):
    try:
        p = urlparse(str(u))
    except ValueError:
        return None
    return p.geturl()[:400] if p.scheme == "https" and p.netloc else None


def clean(raw):
    out = {"generated_at": None, "model": "Claude", "matches": {}}
    if num(raw.get("generated_at")):
        out["generated_at"] = int(raw["generated_at"])
    out["model"] = text(raw.get("model", "Claude"), 40) or "Claude"
    for mid, m in list(raw["matches"].items() if isinstance(raw.get("matches"), dict) else [])[:MAX_MATCHES]:
        if not str(mid).isdigit() or not isinstance(m, dict):
            continue
        verdict = m.get("verdict")
        if verdict not in ("bet", "skip", "against"):
            continue
        item = {"verdict": verdict, "pick": text(m.get("pick", ""), 80), "summary": text(m.get("summary", ""), 600),
                "points": [text(x, 300) for x in items(m.get("points"))[:6] if text(x, 300)],
                "sources": []}
        if num(m.get("at")):
            item["at"] = int(m["at"])
        if isinstance(m.get("for_pick"), str):  # к какой ставке относится вердикт
            item["for_pick"] = text(m["for_pick"], 30)
        if isinstance(m.get("best"), str):  # какой из советов приложения Claude считает лучшим
            item["best"] = text(m["best"], 30)
        try:
            c = int(m.get("confidence", 0))
            if 1 <= c <= 3:
                item["confidence"] = c
        except (TypeError, ValueError, OverflowError):
            pass
        p = m.get("p")
        if isinstance(p, dict) and all(num(p.get(k)) and 0 <= p[k] <= 1 for k in ("1", "X", "2")):
            s = p["1"] + p["X"] + p["2"]
            if 0.9 <= s <= 1.1:
                item["p"] = {k: round(p[k] / s, 3) for k in ("1", "X", "2")}
        item["against"] = [text(x, 200) for x in items(m.get("against"))[:4] if text(x, 200)]
        # отклонённые советы: только известный вид ключа и только вместе с причиной
        bad = m.get("reject") if isinstance(m.get("reject"), dict) else {}
        item["reject"] = {k: text(v, 200) for k, v in list(bad.items())[:6] if isinstance(k, str) and BET.fullmatch(k) and len(text(v, 200)) >= 15}
        fac = m.get("factors") if isinstance(m.get("factors"), dict) else {}
        item["factors"] = {k: text(fac[k], 220) for k in FACTORS if isinstance(fac.get(k), str) and fac[k].strip()}
        item["missing"] = [text(x, 120) for x in items(m.get("missing"))[:4] if text(x, 120)]
        seen = m.get("checked") if isinstance(m.get("checked"), dict) else {}
        item["checked"] = {k: seen.get(k) is True for k in ("injuries", "lineups", "news")}
        experts = {}
        for x in items(m.get("experts"))[:10]:  # мнение = сайт из ссылки + исход; один сайт — один голос
            u = https(x.get("url")) if isinstance(x, dict) else None
            if u and x.get("pick") in ("1", "X", "2"):
                site = (urlparse(u).hostname or "").removeprefix("www.")[:40]
                experts.setdefault(site, {"site": site, "name": text(x.get("name", ""), 60), "pick": x["pick"], "url": u})
        if experts:
            item["experts"] = list(experts.values())
        for src in items(m.get("sources"))[:6]:
            if isinstance(src, dict):
                u = https(src.get("url"))
                if u:
                    item["sources"].append({"title": text(src.get("title") or u, 160), "url": u})
        out["matches"][str(mid)] = item
    rev = raw.get("reviews") if isinstance(raw.get("reviews"), dict) else {}
    out["reviews"] = {str(k): {"why": text(v.get("why", ""), 500), "at": int(v["at"]) if num(v.get("at")) else 0}
                      for k, v in list(rev.items())[:40] if str(k).isdigit() and isinstance(v, dict) and text(v.get("why", ""), 500)}
    out["lessons"] = [text(x, 220) for x in items(raw.get("lessons"))[:8] if isinstance(x, str) and x.strip()]
    return out


if __name__ == "__main__":
    try:
        raw = json.load(open(sys.argv[1], encoding="utf-8"))
        assert isinstance(raw, dict)
        res = clean(raw)
    except Exception as e:
        print("claude.json не прошёл проверку:", type(e).__name__)
        sys.exit(0)  # оставляем прежний разбор
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("разбор Claude: матчей", len(res["matches"]))
