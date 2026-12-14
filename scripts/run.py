"""Главный запуск: собрать данные -> посчитать -> сохранить для приложения -> уведомить в Telegram.
Запускается GitHub Actions каждые 15 минут. Локально: python scripts/run.py"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import accuracy  # noqa: E402
import coupon  # noqa: E402
import footballdata  # noqa: E402
import misli  # noqa: E402
import model  # noqa: E402
import oddsapi  # noqa: E402
import opinions  # noqa: E402
import rest  # noqa: E402
import review  # noqa: E402
import sources  # noqa: E402
import stats as day_stats  # noqa: E402
import tips  # noqa: E402
from onibet_ai import arena, decision, engine, learning  # noqa: E402
from common import (DATA_DIR, ROOT, STATE_DIR, load_json, local_dt, log, match_events,  # noqa: E402
                    now_ms, save_json)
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
            f"➜ {esc(p['label'])}, коэф. <b>{p['odds']:.2f}</b>, шанс {p['p'] * 100:.0f}% {stars}")


def fmt_scan(ai, tz):
    """Итог поиска выгодных ставок. Нет выгоды: так и пишем."""
    s = (ai or {}).get("scan")
    if not s or not s["matches"]:
        return None
    head = f"🧠 <b>ONIBET AI</b>\nПроверено ставок: {s['bets']}, матчей: {s['matches']}."
    if not s["found"]:
        return head + "\nВыгодных цен сейчас нет. Пропустить тоже решение." + (
            f"\nПод наблюдением: {len(s['watch'])}, подробности в приложении." if s.get("watch") else "")
    risk = {"low": "низкий", "mid": "средний", "high": "высокий"}
    return head + "".join(f"\n\n<b>{esc(b['home'])} — {esc(b['away'])}</b>, {local_dt(b['kickoff'], tz).strftime('%d.%m %H:%M')}\n➜ {esc(b['label'])}, коэф. <b>{b['odds']:.2f}</b>, "
                          f"шанс {b['p'] * 100:.0f}%, выгода {b['ev'] * 100:+.1f}%, риск {risk[b['risk']]}, до {b['share'] * 100:.1f}% банка" for b in s["found"][:5]) + "\n\nЛюбая ставка может проиграть."


def fmt_tip(m, t, tz):
    return (f"{local_dt(m['kickoff'], tz).strftime('%H:%M')} <b>{esc(m['home'])} — {esc(m['away'])}</b>\n"
            f"➜ {esc(t['label'])}, коэф. <b>{t['odds']:.2f}</b>, шанс {t['p'] * 100:.0f}%")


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


def approved(m):
    """Звать ставить можно, только если ядро согласно. Нет решения ядра (сбой) — молчим."""
    return ((m.get("pick") or {}).get("ai") or {}).get("status") in (decision.STRONG, decision.VALUE)


SECRET_ENVS = ("ODDS_API_KEY", "FOOTBALL_DATA_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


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
    if os.environ.get("MAY_REST") == "1" and sleeping(state):
        return
    try:
        run(state)
    finally:  # отметки «уже отправлено» и счётчики лимитов сохраняем даже при сбое
        save_json(STATE_DIR / "state.json", state, pretty=True)


def sleeping(state):
    """День отдыха: ничего не скачиваем и не сохраняем. Команда боту или сбой проверки будят."""
    cfg, now = load_json(ROOT / "config.json", {}), now_ms()
    prev = load_json(DATA_DIR / "matches.json", {})
    if not rest.asleep(prev, state.get("known", {}), load_json(DATA_DIR / "results.json", {}), now, cfg):
        return False
    if Bot(os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"), None).asked(state.get("tg", {})):
        log("день отдыха, но пришла команда: обновляю данные")
        return False
    log("день отдыха: матчей", prev["rest"]["n"], "- следующая проверка", local_dt(prev["rest"]["next"], cfg.get("timezone_offset_hours", 4)).strftime("%d.%m %H:%M"))
    return True


def run(state):
    cfg = load_json(ROOT / "config.json", {})
    tz = cfg.get("timezone_offset_hours", 4)
    sharp_cache = load_json(STATE_DIR / "sharp_cache.json", {})
    fd_cache = load_json(STATE_DIR / "footballdata.json", {})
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

    # живой счёт (с самой misli): для купона вечера и для своих купонов в приложении
    live = {}
    if coupon.playing(coupons, now) or any(0 <= now - v["kickoff"] < 2.5 * H for v in state.get("known", {}).values()):
        try:
            live = misli.fetch_live()
        except Exception as e:
            errors.append(f"misli.az, живой счёт: {e}")
    due = coupon.due(coupons, live, now)

    # понятные (английские) названия команд вместо азербайджанской транслитерации misli
    for m in matches:
        if "home_az" in m:
            continue
        sev = sharp_for.get(m["id"], (None, None))[0]
        m["home_az"], m["away_az"] = m["home"], m["away"]
        if sev:
            m["home"], m["away"] = sev["home"], sev["away"]

    src_cache = load_json(STATE_DIR / "sources.json", {})
    errors += sources.update(matches, src_cache, now)
    op_cache = load_json(STATE_DIR / "opinions.json", {})
    status["opinions"] = opinions.update(matches, op_cache, now)

    # 3) football-data.org: итоги сыгранных матчей, форма и таблица
    results = load_json(DATA_DIR / "results.json", {})
    for k in ("fixture_map", "apif"):  # осталось от прежнего сервиса
        state.pop(k, None)
    known = state.setdefault("known", {})
    for m in matches:
        known[str(m["id"])] = {"league": m["league"], "kickoff": m["kickoff"], "home": m["home"], "away": m["away"]}
    for k in [k for k, v in known.items() if v["kickoff"] < now - 4 * 24 * H]:
        del known[k]
    fd_key = os.environ.get("FOOTBALL_DATA_KEY")
    waiting = {k: v for k, v in known.items() if k not in results and now > v["kickoff"] + 110 * 60000}
    done, errs = footballdata.update(fd_key, cfg["leagues"], matches, waiting, fd_cache, now)
    errors += [f"football-data.org: {e}" for e in errs]
    for k, r in done.items():
        results[k] = {**r, **{f: known[k][f] for f in ("home", "away", "kickoff")}}
    footballdata.attach(matches, fd_cache)
    if not errs:
        errors += [f"football-data.org: {e}" for e in footballdata.head2head(fd_key, matches, fd_cache, now)]
        hist = load_json(STATE_DIR / "seasons.json", {})
        size = len(hist)
        errors += [f"football-data.org: {e}" for e in footballdata.backfill(fd_key, cfg["leagues"], hist, now)]
        if len(hist) != size:
            save_json(STATE_DIR / "seasons.json", hist)
    status["footballdata"] = {"key": bool(fd_key), "ok": bool(fd_key) and not errs, "leagues": len(fd_cache.get("comps", {}))}

    for m in matches:
        sev, age = sharp_for.get(m["id"], (None, None))
        model.analyze(m, sev, age, cfg)
    if not status["misli"]["ok"]:  # старые коэффициенты — рекомендации не выдаём
        for m in matches:
            m["pick"] = None

    # сила команд: какая модель считает, решает проверка на прошлых матчах (раз в неделю); сбой не мешает обычному расчёту
    models = load_json(STATE_DIR / "models.json", {})
    try:
        rows = arena.history(load_json(STATE_DIR / "seasons.json", {}), fd_cache.get("comps", {}))
        arena.review(rows, models, now, cfg.get("team_model"))
        arena.attach(matches, rows, models, now)
        save_json(STATE_DIR / "models.json", models)
    except Exception as e:
        errors.append(f"сила команд: {type(e).__name__}: {e}")

    # лучшие ставки каждого матча из полного списка misli; расчёт подстроен по прошлым промахам
    reviews = load_json(STATE_DIR / "reviews.json", {"rows": {}})
    learned = learning.validated(reviews)   # поправки включаются, только если помогли на новых матчах
    if status["misli"]["ok"]:
        errors += tips.update(matches, prev, learned, now, misli.fetch_full)
        review.record(reviews, matches, now)
    today = tips.daily(matches, now) if status["misli"]["ok"] else []

    # 4) итоги матчей купона, которых ещё нет: спрашиваем The Odds API по лигам (это тратит лимит)
    has_fd = {lg["key"] for lg in cfg["leagues"] if lg.get("fd")} if status["footballdata"]["ok"] else set()
    need = {}
    for g in due:
        lk = (known.get(str(g["mid"])) or {}).get("league")
        if lk in has_fd and now < g["kickoff"] + 150 * 60000:  # бесплатный источник ещё может успеть
            continue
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
    review.settle(reviews, results, now)

    # ONIBET AI: расчёт, риск, доводы против и вердикт каждому совету, поиск выгодных ставок, проверка прошлых прогнозов
    ai_store = load_json(STATE_DIR / "ai.json", {})
    ai = load_json(DATA_DIR / "ai.json", {})
    try:
        ai = engine.update(matches if misli_ok else [], claude, ai_store, results, reviews, learned, today, fd_cache.get("comps", {}), cfg, now, arena.brief(models))
        save_json(STATE_DIR / "ai.json", ai_store)
    except Exception as e:   # ядро не должно ронять приложение: останутся обычные советы
        errors.append(f"ONIBET AI: {type(e).__name__}: {e}")
        log("ONIBET AI", repr(e))

    # купон вечера: сначала счёт уже собранных, потом новый (раз в день)
    before = coupon.snapshot(coupons)
    coupon.track(coupons, live, results, now)
    coupon_news = coupon.news(coupons, before)
    if misli_ok:
        coupon.build(coupons, matches, now, tz)

    # 6) Telegram
    bot = Bot(os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"), app_url())
    tg = state.setdefault("tg", {})
    cmds = bot.process_updates(tg)
    bot.setup_menu(tg)
    notified = tg.setdefault("notified", {})
    fresh = [m for m in matches if m.get("pick") and misli_ok and m["kickoff"] > now and approved(m)]
    new_picks = [m for m in fresh if m["pick"]["ev"] >= cfg["notify_min_ev"] and m["kickoff"] - now < 36 * H
                 and not notified.get(f"pick:{m['id']}:{m['pick']['key']}")]
    if new_picks:
        txt = ("🎯 <b>Нашёл цену выше обычной</b>\n\n" + "\n\n".join(fmt_pick_line(m, tz) for m in new_picks[:6]) +
               "\n\nСтавка может проиграть. Сумма по твоим настройкам есть в приложении.")
        if bot.send(txt):
            for m in new_picks[:6]:
                notified[f"pick:{m['id']}:{m['pick']['key']}"] = now
    # движение коэффициента по рекомендованным ставкам
    for h in history["picks"]:
        if not misli_ok or h["kickoff"] < now or "odds_close" not in h or notified.get(f"mv:{h['key']}:{h['outcome']}"):
            continue
        drop = 1 - h["odds_close"] / h["odds_first"]
        if abs(drop) >= cfg.get("odds_move_alert", 0.07):
            arrow = "📉 падает" if drop > 0 else "📈 растёт"
            still = h.get("ev_close")
            tail = ("Цена всё ещё хорошая." if still > 0 else "Ставить уже невыгодно.") if still is not None else ""
            if bot.send(f"{arrow} коэффициент\n<b>{esc(h['home'])} — {esc(h['away'])}</b>\n{esc(h['label'])}: "
                        f"{h['odds_first']:.2f} → <b>{h['odds_close']:.2f}</b>. {tail}"):
                notified[f"mv:{h['key']}:{h['outcome']}"] = now
    loc = local_dt(now, tz)
    today_coupons = [c for c in coupons["list"] if c["day"] == loc.strftime("%Y-%m-%d") and c["legs"][0]["kickoff"] > now]
    if today_coupons and not notified.get(f"cp:{today_coupons[0]['day']}"):
        if bot.send(coupon.text_new(today_coupons, tz, esc)):
            notified[f"cp:{today_coupons[0]['day']}"] = now
    if coupon_news and not tg.get("quiet"):  # ночью приходит без звука
        bot.send(coupon.text_news(coupon_news, esc), silent=loc.hour >= 23 or loc.hour < 9)
    if loc.hour >= 9 or loc.hour < 1:  # ночью не будим, итог придёт утром
        for d, cs in coupon.finished_days(coupons).items():
            if now - max(g["kickoff"] for c in cs for g in c["legs"]) < 4 * 24 * H and not notified.get(f"cpr:{d}"):
                if bot.send(coupon.text_done(cs)):
                    notified[f"cpr:{d}"] = now
    if "value" in cmds:
        bot.send(fmt_scan(ai, tz) or "Данных пока нет, попробуй позже.")
    # утренняя подборка (и по команде /today)
    day = loc.strftime("%Y-%m-%d")
    auto = loc.hour >= cfg.get("digest_hour_local", 10) and tg.get("digest_day") != day
    if "today" in cmds or auto:
        soon = [m for m in fresh if m["kickoff"] - now < 24 * H]
        soon.sort(key=lambda m: -m["pick"]["ev"] * m["pick"]["confidence"])
        y = [h for h in history["picks"] if h.get("result") and h["result"] != "void" and now - h["kickoff"] < 30 * H]
        lines = [f"☀️ <b>Ставки на {loc.strftime('%d.%m')}</b>"]
        lines += [fmt_tip(m, t, tz) for m, t in today] or ["Подходящих матчей на ближайшие часы нет."]
        if soon:
            lines.append("🎯 <b>Цена выше обычной</b>")
            lines += [fmt_pick_line(m, tz) for m in soon[:3]]
        lines += [x for x in (fmt_scan(ai, tz),) if x]
        if today or soon:
            lines.append("Почему именно так, смотри в приложении. Любая ставка может проиграть.")
        lines += [x for x in (review.text_day(reviews, now, esc),) if x]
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
        "daily": [[m["id"], t["k"]] for m, t in today],
        "rest": rest.plan(known, results, bool(((ai or {}).get("scan") or {}).get("found")), now, cfg) if misli_ok else None,
        "matches": matches,
    }
    save_json(DATA_DIR / "matches.json", out)
    save_json(DATA_DIR / "ai.json", ai)
    save_json(DATA_DIR / "results.json", results)
    save_json(DATA_DIR / "history.json", history)
    save_json(DATA_DIR / "stats.json", stats)
    ours = {int(k) for k in known}
    save_json(DATA_DIR / "live.json", {"at": now, "m": {str(k): v for k, v in live.items() if k in ours}})
    save_json(DATA_DIR / "coupons.json", {"at": now, "totals": coupon.totals(coupons), "list": coupons["list"]})
    save_json(DATA_DIR / "accuracy.json", accuracy.summary(forecasts, {**accuracy.NAMES, **sources.NAMES}, now))
    save_json(STATE_DIR / "forecasts.json", forecasts)
    save_json(STATE_DIR / "sources.json", src_cache)
    save_json(STATE_DIR / "opinions.json", op_cache)
    save_json(STATE_DIR / "reviews.json", reviews)
    save_json(DATA_DIR / "reviews.json", review.summary(reviews, learned, now))
    if not (DATA_DIR / "claude.json").exists():
        save_json(DATA_DIR / "claude.json", {"generated_at": None, "matches": {}}, pretty=True)
    save_json(STATE_DIR / "sharp_cache.json", sharp_cache)
    save_json(STATE_DIR / "footballdata.json", fd_cache)
    picks = sum(1 for m in matches if m.get("pick"))
    log(f"готово: {len(matches)} матчей, {picks} value-ставок, ошибок {len(errors)}")
    for e in errors:
        log("  !", redact(e))


if __name__ == "__main__":
    main()
