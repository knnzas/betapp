"""Помощник Claude-аналитика: что разбирать сейчас и как сохранить разбор, не стирая прежние.
  python scripts/analyst.py todo            -> список матчей или строка НЕЧЕГО_РАЗБИРАТЬ
  python scripts/analyst.py save new.json   -> дописывает новые разборы в docs/data/claude.json
Прежние разборы берутся из ветки claude-analysis: её каждый запуск пушит заново."""
import json
import subprocess
import sys

from common import DATA_DIR, ROOT, load_json, local_dt, now_ms, save_json

H = 3600 * 1000
TOP = ("epl", "laliga", "seriea", "bundesliga", "ligue1", "ucl", "uel", "azerbaijan")
MAX_MATCHES = 20  # как в validate_claude.py


def pick_key(m):
    p = m.get("pick")
    return f"{p['market']}:{p['outcome']}:{p.get('line')}" if p else None


def previous():
    r = subprocess.run(["git", "show", "origin/claude-analysis:docs/data/claude.json"], cwd=ROOT, capture_output=True)
    try:
        d = json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def todo(data, prev, now):
    """Ставки без разбора — всегда; громкие матчи без ставки — только утром (до 14:00)."""
    if now - data.get("generated_at", 0) > 6 * H:
        return []
    done = prev.get("matches") or {}
    soon = [m for m in data["matches"] if 10 * 60000 < m["kickoff"] - now < 36 * H]
    picks = [m for m in soon if m.get("pick") and (done.get(str(m["id"])) or {}).get("for_pick") != pick_key(m)]
    picks.sort(key=lambda m: m["kickoff"])
    loud = []
    if local_dt(now, data["tz"]).hour < 14:
        loud = [m for m in soon if not m.get("pick") and m["league"] in TOP]
    return picks[:12] + loud


def merge(new, prev, data, now):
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
    return {"generated_at": now, "model": "Claude", "matches": out}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    data, prev, now = load_json(DATA_DIR / "matches.json", {"matches": []}), previous(), now_ms()
    if sys.argv[1] == "todo":
        items = todo(data, prev, now)
        if not items:
            print("НЕЧЕГО_РАЗБИРАТЬ")
        for m in items:
            p = m.get("pick")
            print(json.dumps({"id": m["id"], "league": m["league_name"], "home": m["home"], "away": m["away"],
                              "kickoff_baku": local_dt(m["kickoff"], data["tz"]).strftime("%Y-%m-%d %H:%M"),
                              "pick": p and {k: p[k] for k in ("label", "odds", "p", "ev", "confidence", "reasons")},
                              "apif": m.get("apif") if p else None}, ensure_ascii=False))
    elif sys.argv[1] == "save":
        with open(sys.argv[2], encoding="utf-8") as f:
            res = merge(json.load(f), prev, data, now)
        save_json(DATA_DIR / "claude.json", res, pretty=True)
        print("сохранено разборов:", len(res["matches"]))
