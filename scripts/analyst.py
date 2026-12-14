"""Помощник Claude-аналитика: что разбирать сейчас и как сохранить разбор, не стирая прежние.
  python scripts/analyst.py todo            -> список матчей или строка НЕЧЕГО_РАЗБИРАТЬ
  python scripts/analyst.py save new.json   -> дописывает новые разборы в docs/data/claude.json
Прежние разборы берутся из ветки claude-analysis: её каждый запуск пушит заново."""
import json
import subprocess
import sys

from common import DATA_DIR, ROOT, load_json, local_dt, now_ms, save_json

H = 3600 * 1000
GOOD = ("strong", "value", "watch")   # ставки, где ядро видит выгоду: их надо попытаться опровергнуть
TOP = ("epl", "laliga", "seriea", "bundesliga", "ligue1", "ucl", "uel", "azerbaijan")
MAX_MATCHES = 20  # как в validate_claude.py


def pick_key(m):
    p = m.get("pick")
    return p["key"] if p else None


def candidates(m):
    """Возможные выгодные ставки матча с расчётом ядра: то, что Claude должен попробовать опровергнуть."""
    rows = [(m["pick"], f"{m['pick']['market']}:{m['pick']['outcome']}:{'' if m['pick'].get('line') is None else format(m['pick']['line'], 'g')}")] if m.get("pick") else []
    rows += [(t, t["k"]) for t in m.get("tips") or []]
    out = {}
    for t, k in rows:
        a = t.get("ai") or {}
        if a.get("status") in GOOD and k not in out:
            out[k] = {"k": k, "label": t["label"], "odds": t["odds"], "p": t["p"], "ev": t["ev"], "status": a["status"], "why": a["why"], "sources": a.get("src"), "against": a.get("against")}
    return list(out.values())


def previous():
    r = subprocess.run(["git", "show", "origin/claude-analysis:docs/data/claude.json"], cwd=ROOT, capture_output=True)
    try:
        d = json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def todo(data, prev, now):
    """Выгодные цены без разбора — всегда; громкие матчи — только утром (до 14:00), ставки дня — утром и за 4 часа до игры."""
    if now - data.get("generated_at", 0) > 6 * H:
        return []
    done = prev.get("matches") or {}
    soon = [m for m in data["matches"] if 10 * 60000 < m["kickoff"] - now < 36 * H]
    old = lambda m: done.get(str(m["id"])) or {}
    picks = [m for m in soon if m.get("pick") and old(m).get("for_pick") != pick_key(m)
             or not m.get("pick") and m["kickoff"] - now < 24 * H and candidates(m) and now - (old(m).get("at") or 0) > 12 * H]
    picks.sort(key=lambda m: m["kickoff"])
    loud = []
    if data.get("rest"):    # день отдыха: завтрашние матчи разберём завтра, сейчас только найденная выгода
        return picks[:12]
    if local_dt(now, data["tz"]).hour < 14:
        today = {mid for mid, _ in data.get("daily", [])}
        taken = {m["id"] for m in picks}
        loud = [m for m in soon if not m.get("pick") and m["id"] not in taken and (m["id"] in today or m["league"] in TOP)]
        loud.sort(key=lambda m: m["id"] not in today)
    else:   # ставки дня смотрим ещё раз ближе к игре: к этому времени известны травмы, а иногда и составы
        taken, today = {m["id"] for m in picks}, {mid for mid, _ in data.get("daily", [])}
        loud = [m for m in soon if m["id"] in today and m["id"] not in taken and m["kickoff"] - now < 4 * H
                and now - ((done.get(str(m["id"])) or {}).get("at") or 0) > 5 * H]
        loud.sort(key=lambda m: m["kickoff"])
    return picks[:12] + loud


def misses(reviews, prev, data, now):
    """Вчерашние главные советы, которые не зашли и ещё не объяснены. Только утром, не больше пяти."""
    if local_dt(now, data["tz"]).hour >= 14:
        return []
    done = prev.get("reviews") or {}
    return [r for r in reviews.get("list", []) if now - r["kickoff"] < 40 * H and r["tips"][0]["res"] == "lost" and str(r["id"]) not in done][:5]


def merge(new, prev, data, now, known=()):
    by_id = {str(m["id"]): m for m in data["matches"]}
    out = {}
    for mid, a in (new.get("matches") or {}).items():
        if mid in by_id:
            out[mid] = {**a, "at": now, "for_pick": pick_key(by_id[mid])}
    old = [(a.get("at") or prev.get("generated_at") or 0, mid, a) for mid, a in (prev.get("matches") or {}).items()
           if mid not in out and mid in by_id and by_id[mid]["kickoff"] > now]
    for at, mid, a in sorted(old, key=lambda x: -x[0]):
        if len(out) < MAX_MATCHES:
            out[mid] = {**a, "at": at}
    rev = {k: {**v, "at": now} for k, v in (new.get("reviews") or {}).items() if k in known and isinstance(v, dict)}
    for k, v in sorted((prev.get("reviews") or {}).items(), key=lambda x: -(x[1].get("at") or 0)):
        if k not in rev and len(rev) < 40:
            rev[k] = v
    return {"generated_at": now, "model": "Claude", "matches": out, "reviews": rev, "lessons": new.get("lessons") or prev.get("lessons") or []}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    data, prev, now = load_json(DATA_DIR / "matches.json", {"matches": []}), previous(), now_ms()
    reviews = load_json(DATA_DIR / "reviews.json", {})
    if sys.argv[1] == "todo":
        items, bad = todo(data, prev, now), misses(reviews, prev, data, now)
        if not items and not bad:
            print("НЕЧЕГО_РАЗБИРАТЬ")
        for m in items:
            p = m.get("pick")
            print(json.dumps({"id": m["id"], "league": m["league_name"], "home": m["home"], "away": m["away"],
                              "kickoff_baku": local_dt(m["kickoff"], data["tz"]).strftime("%Y-%m-%d %H:%M"),
                              "pick": p and {k: p[k] for k in ("label", "odds", "p", "ev", "confidence", "reasons")},
                              "tips": [{f: t[f] for f in ("k", "label", "odds", "p")} for t in m.get("tips") or []],
                              "candidates": candidates(m),
                              "quality": {f: ((m.get("ai") or {}).get("quality") or {}).get(f) for f in ("score", "miss", "warn")},
                              "market": [s["text"] for s in ((m.get("ai") or {}).get("move") or {}).get("sig") or []],
                              "goals": m.get("goals") and {"market": m["goals"]["mk"][:2], "teams": m["goals"].get("st")},
                              "stat": {s: {f: m["stat"][s][f] for f in ("form", "pos", "gf", "ga")} for s in ("home", "away")} if m.get("stat") else None},
                             ensure_ascii=False))
        for r in bad:
            print(json.dumps({"review": str(r["id"]), "league": r["league"], "home": r["home"], "away": r["away"],
                              "date": local_dt(r["kickoff"], data["tz"]).strftime("%Y-%m-%d"), "score": f"{r['gh']}:{r['ga']}",
                              "tip": r["tips"][0], "text": r["text"]}, ensure_ascii=False))
        if items or bad:
            print(json.dumps({"lessons": prev.get("lessons") or []}, ensure_ascii=False))
    elif sys.argv[1] == "save":
        with open(sys.argv[2], encoding="utf-8") as f:
            res = merge(json.load(f), prev, data, now, {str(r["id"]) for r in reviews.get("list", [])})
        save_json(DATA_DIR / "claude.json", res, pretty=True)
        print("сохранено разборов:", len(res["matches"]))
        few = [f"{mid} ({len(a.get('experts') or [])})" for mid, a in res["matches"].items() if a["at"] == now and len(a.get("experts") or []) < 3]
        if few:
            print("МАЛО ЭКСПЕРТОВ, поищи ещё и сохрани снова:", ", ".join(few))
