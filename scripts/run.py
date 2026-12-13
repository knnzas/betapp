"""Главный запуск: собрать данные -> посчитать -> сохранить для приложения -> уведомить в Telegram.
Запускается GitHub Actions каждые 15 минут. Локально: python scripts/run.py"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import accuracy  # noqa: E402
import apifootball as af  # noqa: E402
import coupon  # noqa: E402
import misli  # noqa: E402
import model  # noqa: E402
import oddsapi  # noqa: E402
import sources  # noqa: E402
import stats as day_stats  # noqa: E402
from common import (DATA_DIR, ROOT, STATE_DIR, load_json, local_dt, log, match_events,  # noqa: E402
                    now_ms, save_json, utc_date)
from telegram import Bot, esc  # noqa: E402

FINISHED = {"FT", "AET", "PEN"}
CANCELLED = {"PST", "CANC", "ABD", "AWD", "WO"}
H = 3600 * 1000


def app_url():
    if os.environ.get("APP_URL"):
        return os.environ["APP_URL"]
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return None


def fmt_pick_line(m, tz):
    p = m["pick"]
    t = local_dt(m["kickoff"], tz).strftime("%d.%m %H:%M")
    stars = "★" * p["confidence"] + "☆" * (3 - p["confidence"])
    return (f"<b>{esc(m['home'])} — {esc(m['away'])}</b>\n{t} · {esc(m['league_name'])}\n"
            f"➜ {esc(p['label'])}, коэф. <b>{p['odds']:.2f}</b>, справедливо {1 / p['p']:.2f} {stars}")


BIG = ("ucl", "epl", "laliga", "seriea", "bundesliga", "ligue1", "uel", "turkey", "azerbaijan")


def digest(matches, claude, forecasts, now, tz):
    """Три матча дня и вчерашние итоги: сводка полезна и без ставок."""
    def info(m):
        mk = next((x for x in m["markets"] if x["key"] == "1x2"), None)
        p = {o["key"]: o.get("fair_p") or o.get("misli_p") for o in mk["outcomes"]} if mk else {}
        return p if len(p) == 3 and all(p.values()) else None

    notes = claude.get("matches") or {}
    day = [m for m in matches if m["league"] in BIG and now < m["kickoff"] < now + 18 * H and info(m)]
    day.sort(key=lambda m: (str(m["id"]) not in notes, BIG.index(m["league"]), m["kickoff"]))
    out = []
    if day:
        out.append("⚽ <b>Матчи дня</b>")
    for m in day[:3]:
        p = info(m)
        s = (notes.get(str(m["id"])) or {}).get("summary", "")
        s = s if len(s) <= 180 else s[:180].rsplit(" ", 1)[0] + "…"
        out.append(f"<b>{esc(m['home'])} — {esc(m['away'])}</b>, {local_dt(m['kickoff'], tz).strftime('%H:%M')}\n"
                   f"Шансы: {p['1'] * 100:.0f}% / {p['X'] * 100:.0f}% / {p['2'] * 100:.0f}%" + (f"\n{esc(s)}" if s else ""))
    old = [r for r in forecasts.values() if "r" in r and now - r["kickoff"] < 30 * H and "pinnacle" in r["p"]]
    if old:
        top = lambda r: max(r["p"]["pinnacle"], key=r["p"]["pinnacle"].get)
        text = f"📊 Вчера фавориты выиграли {sum(top(r) == r['r'] for r in old)} из {len(old)}."
        miss = max((r for r in old if top(r) != r["r"]), key=lambda r: max(r["p"]["pinnacle"].values()), default=None)
        if miss:
            text += (f" Главная неожиданность: {esc(miss['home'])} — {esc(miss['away'])}, "
                     f"фаворит с шансом {max(miss['p']['pinnacle'].values()) * 100:.0f}% не выиграл.")
        out.append(text)
    return out


SECRET_ENVS = ("ODDS_API_KEY", "API_FOOTBALL_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


def redact(msg):
    """Короткий текст ошибки без значений секретов — он уходит в публичный matches.json."""
    msg = str(msg)
    for k in SECRET_ENVS:
        v = os.environ.get(k)
        if v and len(v) > 3:
            msg = msg.replace(v, "***")
    return msg[:140]


def main():
    for k in SECRET_ENVS:  # случайный перенос строки в секрете ломает запрос и может попасть в текст ошибки
        if os.environ.get(k):
            os.environ[k] = os.environ[k].strip()
    state = load_json(STATE_DIR / "state.json", {})
    try:
        run(state)
    finally:  # отметки «уже отправлено» и счётчики лимитов сохраняем даже при сбое
        save_json(STATE_DIR / "state.json", state, pretty=True)


def run(state):
    cfg = load_json(ROOT / "config.json", {})
    tz = cfg.get("timezone_offset_hours", 4)
    sharp_cache = load_json(STATE_DIR / "sharp_cache.json", {})
    af_cache = load_json(STATE_DIR / "apif_cache.json", {})
    prev = load_json(DATA_DIR / "matches.json", {})
    history = load_json(DATA_DIR / "history.json", {"picks": []})
    coupons = load_json(DATA_DIR / "coupons.json", {"list": []})
    errors, status = [], {}
    now = now_ms()

    # 1) misli.az
    try:
        matches = misli.fetch(cfg["leagues"], cfg["days_ahead"])
        status["misli"] = {"ok": True, "count": len(matches), "at": now}
    except Exception as e:
        errors.append(f"misli.az: {e}")
        matches = [m for m in prev.get("matches", []) if m["kickoff"] > now]
        for m in matches:
            m.pop("pick", None)
        status["misli"] = {"ok": False, "count": len(matches), "at": (prev.get("status", {}).get("misli") or {}).get("at")}
    log("misli:", len(matches), "матчей")

    # 2) The Odds API (Pinnacle и рынок)
    st_odds = oddsapi.update(os.environ.get("ODDS_API_KEY"), cfg["leagues"], matches, state, sharp_cache,
                             cfg.get("odds_api_regions", "eu"), cfg.get("odds_api_markets", "h2h,totals"))
    status["oddsapi"] = {k: v for k, v in st_odds.items() if k != "errors"}
    errors += [f"The Odds API: {e}" for e in st_odds["errors"]]

    sharp_for = {}
    by_league = {}
    for m in matches:
        by_league.setdefault(m["league"], []).append(m)
    for lkey, ms in by_league.items():
        c = sharp_cache.get(lkey)
        if not c:
            continue
        evs = c["events"]
        mp = match_events(ms, evs, lambda m: (m["kickoff"], m["home"], m["away"]),
                          lambda e: (e["kickoff"], e["home"], e["away"]))
        for i, j in mp.items():
            sharp_for[ms[i]["id"]] = (evs[j], now - c["fetched_at"])

    # живой счёт матчей купона (с самой misli, без лимита запросов)
    live = {}
    if coupon.playing(coupons, now):
        try:
            live = misli.fetch_live()
        except Exception as e:
            errors.append(f"misli.az, живой счёт: {e}")
    due = coupon.due(coupons, live, now)

    # 3) API-Football: список матчей -> сопоставление
    budget = af.Budget(state, cfg.get("apifootball_daily_budget", 90))
    client = af.Client(os.environ.get("API_FOOTBALL_KEY"), budget)
    league_ids = {lg["apif"] for lg in cfg["leagues"] if lg.get("apif")}
    errors += [f"API-Football: {e}" for e in af.refresh_fixtures(client, af_cache, league_ids, {utc_date(g["kickoff"]) for g in due})]
    fixtures = af.all_fixtures(af_cache)
    fmap = state.setdefault("fixture_map", {})
    apif_of = {lg["key"]: lg.get("apif") for lg in cfg["leagues"]}
    for lkey, ms in by_league.items():
        fx = [f for f in fixtures if f["league"] == apif_of.get(lkey)]
        mp = match_events(ms, fx, lambda m: (m["kickoff"], m["home"], m["away"]),
                          lambda f: (f["kickoff"], f["home"], f["away"]))
        for i, j in mp.items():
            m, f = ms[i], fx[j]
            fmap[str(m["id"])] = {"fid": f["id"], "kickoff": m["kickoff"], "home": m["home"], "away": m["away"]}
    for k in list(fmap):
        if fmap[k]["kickoff"] < now - 4 * 24 * H:
            del fmap[k]
    fix_by_id = {f["id"]: f for f in fixtures}

    # понятные (английские) названия команд вместо азербайджанской транслитерации misli
    for m in matches:
        if "home_az" in m:
            continue
        e = fmap.get(str(m["id"]))
        f = fix_by_id.get(e["fid"]) if e else None
        sev = sharp_for.get(m["id"], (None, None))[0]
        m["home_az"], m["away_az"] = m["home"], m["away"]
        src = f or sev
        if src:
            m["home"], m["away"] = src["home"], src["away"]

    src_cache = load_json(STATE_DIR / "sources.json", {})
    errors += sources.update(matches, src_cache, now)

    def apif_data(m):
        e = fmap.get(str(m["id"]))
        if not e:
            return None, None, None, None
        fid = str(e["fid"])
        pred = (af_cache.get("predictions", {}).get(fid) or {}).get("data")
        if pred and pred.get("advice"):
            pred = {**pred, "advice": model.ru_advice(pred["advice"])}
        lu = (af_cache.get("lineups", {}).get(fid) or {}).get("teams")
        inj = (af_cache.get("injuries", {}).get(fid) or {}).get("items")
        return e["fid"], pred, lu, inj

    def analyze_all():
        for m in matches:
            sev, age = sharp_for.get(m["id"], (None, None))
            fid, pred, lu, inj = apif_data(m)
            model.analyze(m, sev, age, pred, lu, inj, cfg)
            m["apif"] = {"fid": fid, "pred": pred, "lineups": lu, "injuries": inj} if fid else None

    analyze_all()
    targets = []
    for m in matches:
        e = fmap.get(str(m["id"]))
        f = fix_by_id.get(e["fid"]) if e else None
        if f and f["kickoff"] - now < 48 * H:
            pri = (0 if m.get("pick") else 1, m["kickoff"])
            targets.append((pri, f, bool(m.get("pick"))))
    errors += [f"API-Football: {e}" for e in af.enrich(client, af_cache, targets, cfg.get("apifootball_predictions_per_day", 25))]
    analyze_all()
    if not status["misli"]["ok"]:  # старые коэффициенты — рекомендации не выдаём
        for m in matches:
            m["pick"] = None
    status["apif"] = {"used_today": budget.st["used"], "limit": budget.limit, "blocked": budget.blocked and redact(budget.blocked),
                      "server_remaining": budget.st.get("server_remaining")}

    # 4) результаты
    results = load_json(DATA_DIR / "results.json", {})
    for mid, e in fmap.items():
        f = fix_by_id.get(e["fid"])
        if f and (f["status"] in FINISHED or f["status"] in CANCELLED):
            results[mid] = {"gh": f["gh"], "ga": f["ga"], "status": f["status"], "home": e["home"], "away": e["away"],
                            "kickoff": e["kickoff"]}
    # итоги матчей купона, которых нет у API-Football: спрашиваем The Odds API по лигам
    known = state.setdefault("known", {})
    key_of = {lg["apif"]: lg["key"] for lg in cfg["leagues"] if lg.get("apif")}
    for mid, e in fmap.items():
        if e["fid"] in fix_by_id:
            known.setdefault(mid, {"league": key_of.get(fix_by_id[e["fid"]]["league"]), "kickoff": e["kickoff"], "home": e["home"], "away": e["away"]})
    for m in matches:
        known[str(m["id"])] = {"league": m["league"], "kickoff": m["kickoff"], "home": m["home"], "away": m["away"]}
    for k in [k for k, v in known.items() if v["kickoff"] < now - 4 * 24 * H]:
        del known[k]
    need = {}
    for g in due:
        lk = (known.get(str(g["mid"])) or {}).get("league")
        if lk and str(g["mid"]) not in results and not coupon.cup_extra(lk, g["kickoff"]):
            need.setdefault(lk, []).append(g["kickoff"])
    asked = state.setdefault("scores_asked", {})
    for lg in cfg["leagues"]:
        if lg["key"] not in need or not lg.get("odds_api") or now - asked.get(lg["key"], 0) < 25 * 60000:
            continue
        asked[lg["key"]] = now
        try:
            done = oddsapi.scores(os.environ.get("ODDS_API_KEY"), lg["odds_api"], min(need[lg["key"]]), state)
        except Exception as e:
            errors.append(f"итоги {lg['key']}: {e}")
            continue
        ours = [(k, v) for k, v in known.items() if v["league"] == lg["key"] and k not in results]
        mp = match_events(ours, done, lambda x: (x[1]["kickoff"], x[1]["home"], x[1]["away"]), lambda e: (e["kickoff"], e["home"], e["away"]))
        for i, j in mp.items():
            k, v = ours[i]
            results[k] = {"gh": done[j]["gh"], "ga": done[j]["ga"], "status": "FT", "home": v["home"], "away": v["away"], "kickoff": v["kickoff"]}
    results = {k: v for k, v in results.items() if v.get("kickoff", now) > now - 60 * 24 * H}

    # 5) история рекомендаций: одна запись на матч (последняя рекомендация до начала)
    misli_ok = status["misli"]["ok"]
    hist = {}
    for h in history["picks"]:
        hist.setdefault(str(h["match_id"]), h)
    for m in matches:
        p = m.get("pick")
        if not p or not misli_ok or m["kickoff"] <= now:
            continue
        key = str(m["id"])
        h = hist.get(key)
        same = h and (h["market"], h["outcome"], h.get("line")) == (p["market"], p["outcome"], p.get("line"))
        if not same:
            hist[key] = {"key": key, "match_id": m["id"], "league": m["league_name"], "home": m["home"], "away": m["away"],
                         "kickoff": m["kickoff"], "market": p["market"], "line": p.get("line"), "outcome": p["outcome"],
                         "label": p["label"], "odds_first": p["odds"], "p_first": p["p"], "ev_first": p["ev"],
                         "conf": p["confidence"], "first_at": now}
    cur = {}
    for m in matches:
        for mk in m["markets"]:
            for o in mk["outcomes"]:
                cur[(m["id"], mk["key"], o["key"], mk.get("line"))] = o
    old_line = {m["id"] for m in matches if m.get("line_old")}
    for h in hist.values():
        o = cur.get((h["match_id"], h["market"], h["outcome"], h.get("line")))
        if o and h["kickoff"] > now and misli_ok:
            h["odds_close"] = o["odds"]
            h["ev_close"] = None if h["match_id"] in old_line else o.get("ev")
        r = results.get(str(h["match_id"]))
        if r and not h.get("result"):
            res = "void" if r["status"] in CANCELLED else model.settle(h["market"], h["outcome"], h.get("line"), r["gh"], r["ga"])
            if res:
                h["result"] = res
                h["score"] = f"{r['gh']}:{r['ga']}"
                h["profit"] = round(h["odds_first"] - 1, 3) if res == "won" else (0 if res == "void" else -1)
    history["picks"] = sorted(hist.values(), key=lambda h: h["kickoff"], reverse=True)[:600]

    # статистика по дням: лучший перевес и число ставок
    stats = load_json(DATA_DIR / "stats.json", {"days": {}})
    if misli_ok:
        day_stats.update(stats, matches, now, tz, cfg, model.human_label)

    # кто угадывает лучше: прогнозы запоминаем до матча, после сверяем
    forecasts = load_json(STATE_DIR / "forecasts.json", {})
    claude = load_json(DATA_DIR / "claude.json", {})
    if misli_ok:
        accuracy.record(forecasts, matches, claude, now)
    accuracy.settle(forecasts, results, now)

    # купон вечера: сначала счёт уже собранных, потом новый (раз в день)
    coupon.track(coupons, live, results, now)
    if misli_ok:
        coupon.build(coupons, matches, now, tz)

    # 6) Telegram
    bot = Bot(os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"), app_url())
    tg = state.setdefault("tg", {})
    cmds = bot.process_updates(tg)
    bot.setup_menu(tg)
    notified = tg.setdefault("notified", {})
    fresh = [m for m in matches if m.get("pick") and misli_ok and m["kickoff"] > now]
    new_picks = [m for m in fresh if m["pick"]["ev"] >= cfg["notify_min_ev"] and m["kickoff"] - now < 36 * H
                 and not notified.get(f"pick:{m['id']}:{m['pick']['key']}")]
    if new_picks:
        txt = ("🎯 <b>Нашёл цену выше обычной</b>\n\n" + "\n\n".join(fmt_pick_line(m, tz) for m in new_picks[:6]) +
               "\n\nСтавка может проиграть. Сумма по твоим настройкам есть в приложении.")
        if bot.send(txt):
            for m in new_picks[:6]:
                notified[f"pick:{m['id']}:{m['pick']['key']}"] = now
    # составы вышли
    for m in fresh:
        if m.get("apif") and m["apif"].get("lineups") and not notified.get(f"lu:{m['id']}"):
            if bot.send("📋 <b>Вышли составы</b>\n\n" + fmt_pick_line(m, tz) +
                        "\n\nПерепроверь в приложении, что ключевые игроки на поле."):
                notified[f"lu:{m['id']}"] = now
    # движение коэффициента по рекомендованным ставкам
    for h in history["picks"]:
        if not misli_ok or h["kickoff"] < now or "odds_close" not in h or notified.get(f"mv:{h['key']}:{h['outcome']}"):
            continue
        drop = 1 - h["odds_close"] / h["odds_first"]
        if abs(drop) >= cfg.get("odds_move_alert", 0.07):
            arrow = "📉 падает" if drop > 0 else "📈 растёт"
            still = h.get("ev_close")
            tail = (f"Перевес сейчас: {still * 100:+.1f}%." if still is not None else "")
            if bot.send(f"{arrow} коэффициент\n<b>{esc(h['home'])} — {esc(h['away'])}</b>\n{esc(h['label'])}: "
                        f"{h['odds_first']:.2f} → <b>{h['odds_close']:.2f}</b>. {tail}"):
                notified[f"mv:{h['key']}:{h['outcome']}"] = now
    loc = local_dt(now, tz)
    today_coupons = [c for c in coupons["list"] if c["day"] == loc.strftime("%Y-%m-%d") and c["legs"][0]["kickoff"] > now]
    if today_coupons and not notified.get(f"cp:{today_coupons[0]['day']}"):
        if bot.send(coupon.text_new(today_coupons, tz, esc)):
            notified[f"cp:{today_coupons[0]['day']}"] = now
    if loc.hour >= 9 or loc.hour < 1:  # ночью не будим, итог придёт утром
        for d, cs in coupon.finished_days(coupons).items():
            if now - max(g["kickoff"] for c in cs for g in c["legs"]) < 4 * 24 * H and not notified.get(f"cpr:{d}"):
                if bot.send(coupon.text_done(cs)):
                    notified[f"cpr:{d}"] = now
    # утренняя подборка (и по команде /today)
    day = loc.strftime("%Y-%m-%d")
    auto = loc.hour >= cfg.get("digest_hour_local", 10) and tg.get("digest_day") != day
    if "today" in cmds or auto:
        soon = [m for m in fresh if m["kickoff"] - now < 24 * H]
        soon.sort(key=lambda m: -m["pick"]["ev"] * m["pick"]["confidence"])
        y = [h for h in history["picks"] if h.get("result") and h["result"] != "void" and now - h["kickoff"] < 30 * H]
        lines = [f"☀️ <b>Подборка на {loc.strftime('%d.%m')}</b>"]
        if soon:
            lines += [fmt_pick_line(m, tz) for m in soon[:5]]
            lines.append("Ставка может проиграть. Сумма по твоим настройкам есть в приложении.")
        else:
            lines.append("Выгодных цен пока нет. Если появятся, напишу.")
        lines += digest(matches, claude, forecasts, now, tz)
        if y:
            pr = sum(h.get("profit", 0) for h in y)
            lines.append(f"Вчера по рекомендациям зашло {sum(h['result'] == 'won' for h in y)} из {len(y)}. "
                         f"Если ставить по 1 ₼ на каждую — итог {pr:+.2f} ₼.")
        if bot.send("\n\n".join(lines)) and auto:
            tg["digest_day"] = day
    for k in list(notified):
        if now - notified[k] > 10 * 24 * H:
            del notified[k]
    if budget.st.get("suspended") and not tg.get("apif_alerted"):
        if bot.send("⚠️ Сервис API-Football закрыл доступ. Пока не будет составов, травм и формы команд. Цены и купон работают.", button=False):
            tg["apif_alerted"] = now
    elif not budget.st.get("suspended"):
        tg.pop("apif_alerted", None)
    if not misli_ok and not tg.get("misli_alerted"):
        if bot.send("⚠️ Не получилось забрать коэффициенты с misli.az. Новые рекомендации приостановлены до восстановления.",
                    button=False):
            tg["misli_alerted"] = now
    elif misli_ok:
        tg.pop("misli_alerted", None)
    status["telegram"] = {"configured": bool(bot.token and bot.chat_id), "sent": bot.sent, **bot.diag}

    # 7) сохранить
    out = {
        "generated_at": now, "tz": tz, "status": status, "errors": [redact(e) for e in errors[:20]],
        "leagues": [{"key": lg["key"], "name": lg["name"], "sharp": bool(lg.get("odds_api"))} for lg in cfg["leagues"]],
        "settings": {k: cfg[k] for k in ("min_ev", "min_prob", "max_odds")},
        "source_names": {**accuracy.NAMES, **sources.NAMES},
        "matches": matches,
    }
    save_json(DATA_DIR / "matches.json", out)
    save_json(DATA_DIR / "results.json", results)
    save_json(DATA_DIR / "history.json", history)
    save_json(DATA_DIR / "stats.json", stats)
    save_json(DATA_DIR / "coupons.json", {"at": now, "totals": coupon.totals(coupons), "list": coupons["list"]})
    save_json(DATA_DIR / "accuracy.json", accuracy.summary(forecasts, {**accuracy.NAMES, **sources.NAMES}, now))
    save_json(STATE_DIR / "forecasts.json", forecasts)
    save_json(STATE_DIR / "sources.json", src_cache)
    if not (DATA_DIR / "claude.json").exists():
        save_json(DATA_DIR / "claude.json", {"generated_at": None, "matches": {}}, pretty=True)
    save_json(STATE_DIR / "sharp_cache.json", sharp_cache)
    save_json(STATE_DIR / "apif_cache.json", af_cache)
    picks = sum(1 for m in matches if m.get("pick"))
    log(f"готово: {len(matches)} матчей, {picks} value-ставок, ошибок {len(errors)}")
    for e in errors:
        log("  !", redact(e))


if __name__ == "__main__":
    main()
