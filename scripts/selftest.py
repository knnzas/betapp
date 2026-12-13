"""Самопроверка без настоящих ключей: подменяет ответы The Odds API, football-data.org и Telegram
искусственными и прогоняет весь run.py на живых коэффициентах misli.az.
Запуск: python scripts/selftest.py          — всё во временной папке, настоящие данные не трогает
        python scripts/selftest.py --demo   — записать демо-данные в docs/data (для просмотра интерфейса)"""
import json
import random
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import common  # noqa: E402

random.seed(7)
ENG = {"Mançester Siti": "Manchester City", "Çelsi": "Chelsea", "Liverpul": "Liverpool", "Lids Yunayted": "Leeds United",
       "Brayton": "Brighton and Hove Albion", "Bornmut": "AFC Bournemouth", "Tottenhem": "Tottenham Hotspur",
       "Kristal Pelas": "Crystal Palace", "Mançester Yunayted": "Manchester United", "Nyukasl Yunayted": "Newcastle United",
       "Nottinqem Forest": "Nottingham Forest", "Sanderlend": "Sunderland", "Fulhem": "Fulham", "Xetafe": "Getafe",
       "Sevilya": "Sevilla", "Barselona": "Barcelona", "Valensiya": "Valencia", "Selta": "Celta Vigo"}
sent = []
misli_cache = {}
FD_CALLS = []


def fake_http_json(url, headers=None, timeout=30, retries=2):
    if "misli.az" in url:
        if url not in misli_cache:
            misli_cache[url] = real_http_json(url, headers, timeout)
        return misli_cache[url]
    if "the-odds-api" in url:
        sport = url.split("/sports/")[1].split("/")[0]
        lg = next(l for l in CFG["leagues"] if l.get("odds_api") == sport)
        evs = []
        for m in MATCHES:
            if m["league"] != lg["key"]:
                continue
            one = next((k for k in m["markets"] if k["key"] == "1x2"), None)
            if not one:
                continue
            probs = [1 / o["odds"] for o in one["outcomes"]]
            s = sum(probs)
            probs = [p / s * random.uniform(0.9, 1.12) for p in probs]
            s = sum(probs)
            probs = [p / s for p in probs]
            home, away = ENG.get(m["home"], m["home"]), ENG.get(m["away"], m["away"])
            books = []
            for bk, margin in [("pinnacle", 1.025), ("bet365", 1.06), ("unibet", 1.065), ("williamhill", 1.07), ("betsson", 1.06)]:
                pr = [round(1 / (p * margin), 2) for p in probs]
                books.append({"key": bk, "markets": [
                    {"key": "h2h", "outcomes": [{"name": home, "price": pr[0]}, {"name": "Draw", "price": pr[1]},
                                                {"name": away, "price": pr[2]}]},
                    {"key": "totals", "outcomes": [{"name": "Over", "price": round(random.uniform(1.75, 2.05), 2), "point": 2.5},
                                                   {"name": "Under", "price": round(random.uniform(1.8, 2.05), 2), "point": 2.5}]}]})
            evs.append({"home_team": home, "away_team": away,
                        "commence_time": datetime.fromtimestamp(m["kickoff"] / 1000, timezone.utc).isoformat(),
                        "bookmakers": books})
        return evs, {"x-requests-remaining": "480", "x-requests-used": "20", "x-requests-last": "2"}
    if "football-data.org" in url:
        assert headers["X-Auth-Token"] == "test"
        FD_CALLS.append(url)
        lg = next((l for l in CFG["leagues"] if l.get("fd") and f"/competitions/{l['fd']}/" in url), None)
        out = []
        for m in MATCHES:
            if lg and m["league"] == lg["key"]:
                h, a = ({"name": ENG.get(m[s], m[s]), "shortName": ENG.get(m[s], m[s])} for s in ("home", "away"))
                iso = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                out.append({"utcDate": iso(m["kickoff"]), "status": "TIMED", "homeTeam": h, "awayTeam": a, "score": {"fullTime": {"home": None, "away": None}}})
                for n, sc in enumerate(((2, 0), (1, 1), (0, 3))):
                    out.append({"utcDate": iso(m["kickoff"] - (n + 10) * 86400000), "status": "FINISHED", "homeTeam": h, "awayTeam": a,
                                "score": {"duration": "REGULAR", "fullTime": {"home": sc[0], "away": sc[1]}}})
        return {"matches": out}, {}
    if "getUpdates" in url:
        return {"ok": True, "result": []}, {}
    raise AssertionError("неожиданный запрос " + url)


def fake_post(url, payload, timeout=30):
    sent.append(payload)
    return {"ok": True}


if __name__ == "__main__":
    import os
    sys.stdout.reconfigure(encoding="utf-8")
    real_http_json = common.http_json
    CFG = json.loads((common.ROOT / "config.json").read_text(encoding="utf-8"))
    import misli
    misli.http_json = fake_http_json
    MATCHES = misli.fetch(CFG["leagues"], CFG["days_ahead"])
    # временное состояние, чтобы не испортить настоящее
    tmp = Path(tempfile.mkdtemp())
    common.STATE_DIR = tmp
    import footballdata, oddsapi, sources, telegram, run
    real_text, FEED = sources.http_text, []

    def fake_text(url, timeout=25):  # ClubElo со страницей из наших же матчей
        cell = "<tr><td data-live-status-game-id=\"1\"><span data-utc-time='{}'></span></td>{}{}"
        r = '<td><span class="min641">{}</span></td><td><span class="min1081">{}</span></td><td><span class="min1081">{}</span></td></tr>'
        return "".join(cell.format(datetime.fromtimestamp(m["kickoff"] / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), '<td></td><tr style="height: 20px;">'[:9] + r.format(ENG.get(m["home"], m["home"]), "45.0", "25.0"),
                                   '<tr style="height: 20px;">' + r.format(ENG.get(m["away"], m["away"]), "30.0", "1.0")) for m in MATCHES)
    sources.http_text = fake_text
    for mod in (footballdata, oddsapi, telegram):
        mod.http_json = fake_http_json
    telegram.http_post_json = fake_post
    run.STATE_DIR = tmp
    if "--demo" not in sys.argv:
        common.DATA_DIR = run.DATA_DIR = tmp / "data"
    footballdata.time.sleep = lambda s: None
    os.environ.update({"ODDS_API_KEY": "test", "FOOTBALL_DATA_KEY": "test", "TELEGRAM_BOT_TOKEN": "test",
                       "TELEGRAM_CHAT_ID": "1", "APP_URL": "https://example.github.io/betapp/"})
    run.main()
    data = json.loads((common.DATA_DIR / "matches.json").read_text(encoding="utf-8"))
    picks = [m for m in data["matches"] if m.get("pick")]
    with_fair = sum(1 for m in data["matches"] if m.get("has_fair"))
    with_stat = sum(1 for m in data["matches"] if m.get("stat"))
    print(f"\nматчей {len(data['matches'])}, с линией Pinnacle {with_fair}, с формой {with_stat}, ставок {len(picks)}")
    assert with_fair > 30, "сопоставление с The Odds API не сработало"
    assert with_stat > 10, "форма команд не подключилась"
    assert len(FD_CALLS) == footballdata.PER_RUN and all(m["stat"]["away"]["form"] for m in data["matches"] if m.get("stat"))
    assert picks, "нет ни одной ставки"
    p = picks[0]
    print(p["home"], "-", p["away"], p["pick"]["label"], p["pick"]["odds"], f"EV {p['pick']['ev']:.3f}")
    for r in p["pick"]["reasons"]:
        print("  •", r)
    print("\nTelegram сообщений:", len(sent))
    for s in sent[:3]:
        print("---\n" + s.get("text", str(s))[:400])
    days = json.loads((common.DATA_DIR / "stats.json").read_text(encoding="utf-8"))["days"]
    (day,) = days.values()
    assert day["runs"] == 1 and len(day["picks"]) == len(picks) and len(day["compared"]) >= len(picks)
    assert day["best"]["ev"] >= max(m["pick"]["ev"] for m in picks)
    import stats as day_stats
    import copy, model
    old = copy.deepcopy(picks[0])  # тот же матч, но линия старше 3 ч: ни ставки, ни статистики
    sev = {"home": old["home"], "away": old["away"], "books": {"pinnacle": {"h2h": {"1": 2.0, "X": 3.5, "2": 4.0}}}}
    old["markets"] = [{"key": "1x2", "name": "Исход", "line": None, "outcomes": [
        {"key": k, "label": k, "odds": o, "prev": None} for k, o in (("1", 2.3), ("X", 3.3), ("2", 3.6))]}]
    assert model.analyze(copy.deepcopy(old), sev, 2.9 * 3600e3, CFG)["pick"]["outcome"] == "1"
    assert model.analyze(old, sev, 3.1 * 3600e3, CFG)["pick"] is None
    assert day_stats.best_outcome(picks[0], CFG) and not day_stats.best_outcome(old, CFG)
    if "--demo" not in sys.argv:  # второй запуск за день не должен считать те же матчи дважды
        run.main()
        (day2,) = json.loads((common.DATA_DIR / "stats.json").read_text(encoding="utf-8"))["days"].values()
        assert day2["runs"] == 2 and len(set(day2["compared"])) == len(day2["compared"])
    import accuracy
    row = ('<tr style="height: 20px;"><td><span class="min641">{}</span><span class="min1081"></span></td><td>15</td>'
           '<td><span class="min1081">{}</span></td><td><span class="min1081">{}</span></td><td><span class="min1081">99.0</span></td></tr>')
    cell = "<tr><td data-live-status-game-id=\"1\"><span data-utc-time='2026-12-12T10:30Z'></span></td>"
    page = cell + row.format("A &amp; B", "50.0", "30.0").replace('<tr style="height: 20px;">', "") + row.format("Kasimpasa", "20.0", "5.0")
    (elo,) = sources.parse_clubelo(page + page.replace("20.0", "70.0"))  # вторая игра с суммой 150% отброшена
    assert elo["p"] == {"1": 0.5, "X": 0.3, "2": 0.2} and elo["home"] == "A & B"
    assert any(m.get("src_p") for m in data["matches"]), "ClubElo не подключился к матчам"
    def boom(url, timeout=25):
        raise OSError("нет сети")
    sources.http_text = boom
    assert sources.update([dict(picks[0])], {}, data["generated_at"]) == ["ClubElo (рейтинг): OSError"]
    o3 = lambda a, b, c: {"1": a, "X": b, "2": c}
    rows = {"5": {"home": "A", "away": "B", "kickoff": 1, "odds": o3(1.5, 4.0, 6.0), "p": {"pinnacle": o3(0.6, 0.25, 0.15), "claude": o3(0.2, 0.3, 0.5)}, "e": {"a.com": "1", "b.com": "2"}},
            "6": {"home": "C", "away": "D", "kickoff": 2, "odds": o3(2.0, 3.0, 4.0), "p": {"pinnacle": o3(0.5, 0.3, 0.2)}}}
    res = {"5": {"gh": 2, "ga": 0, "status": "FT"}, "6": {"gh": None, "ga": None, "status": "CANC"}}
    accuracy.settle(rows, res, 10)
    accuracy.settle(rows, res, 10)
    acc = accuracy.summary(rows, accuracy.NAMES, 10)
    assert set(rows) == {"5"} and acc["sources"]["pinnacle"]["hit"] == 1 and acc["sources"]["claude"]["hit"] == 0
    assert acc["sources"]["pinnacle"]["brier"] == 0.245 and acc["sources"]["claude"]["vs"] > 0  # 0.4²+0.25²+0.15²
    assert acc["experts"] == {"a.com": {"n": 1, "won": 1, "profit": 0.5}, "b.com": {"n": 1, "won": 0, "profit": -1}}
    assert acc["tactics"]["fav"]["profit"] == 0.5 and acc["tactics"]["claude"]["profit"] == -1
    fc = {}
    m0 = next(m for m in data["matches"] if m.get("has_fair"))
    accuracy.record(fc, [m0], {}, m0["kickoff"] - 1)
    before = json.dumps(fc)
    accuracy.record(fc, [m0], {"matches": {str(m0["id"]): {"p": o3(1, 0, 0)}}}, m0["kickoff"])  # матч начался — не трогаем
    assert json.dumps(fc) == before and "pinnacle" in fc[str(m0["id"])]["p"]
    import coupon
    six = 1797076800000  # 12.12.2026 16:00 по Баку
    def game(i, p, hour=20, **kw):
        outs = [{"key": "1", "odds": round(0.95 / p, 2), "fair_p": p, "ev": -0.05 - i / 1000}, {"key": "X", "odds": 4.0, "fair_p": 0.2, "ev": -0.01},
                {"key": "2", "odds": 4.0, "fair_p": 0.8 - p, "ev": -0.1}]
        return {"id": i, "league": "epl", "home": f"H{i}", "away": f"A{i}", "kickoff": six + (hour - 16) * 3600 * 1000, "mbs": 1, "has_fair": True, "line_old": False,
                "markets": [{"key": "1x2", "outcomes": outs}], **kw}
    gs = [game(i, 0.55) for i in range(10)] + [game(20, 0.55, line_old=True), game(21, 0.55, 17), game(22, 0.55, mbs=6)]
    cp = {"list": []}
    assert coupon.build(cp, gs, six - 1, 4) == [] and coupon.build({"list": []}, gs[:7], six, 4) == []  # рано; мало выбора
    calm, risky = coupon.build(cp, gs, six, 4)
    assert [g["mid"] for g in calm["legs"]] == [0, 1, 2] and [g["mid"] for g in risky["legs"]] == [3, 4, 5, 6, 7]
    assert calm["odds"] == 5.18 and calm["p"] == 0.1664 and coupon.build(cp, gs, six + 1, 4) == []  # 1.73³; второй раз не собираем
    (only,) = coupon.build({"list": []}, gs[:3], six + 3 * 3600 * 1000, 4)  # поздно и мало матчей: один купон
    assert only["kind"] == "calm"
    ko = six + 4 * 3600 * 1000
    over = ko + 111 * 60000
    assert not coupon.playing(cp, ko - 1) and coupon.playing(cp, ko)
    lv = {i: {"gh": 1, "ga": 0, "min": 60} for i in range(8)}
    lv[1] = {"gh": 0, "ga": 0, "min": 60}
    was = coupon.snapshot(cp)
    coupon.track(cp, lv, {}, ko + 1)
    items = coupon.news(cp, was)
    assert [[g["mid"] for g in legs] for _, legs in items] == [[0, 2], [3, 4, 5, 6, 7]]  # 0:0 в начале — не новость
    assert "H0 — A0 1:0 (60′): пока заходит" in coupon.text_news(items, str) and "Готово 0 из 3" in coupon.text_news(items, str)
    assert coupon.news(cp, coupon.snapshot(cp)) == []
    assert [g["state"] for g in calm["legs"]] == ["on", "off", "on"] and calm["legs"][0]["at"] == ko + 1 and not calm["result"]
    coupon.track(cp, {}, {}, over)  # счёт пропал: время последнего ответа не подделываем
    assert calm["legs"][0]["at"] == ko + 1 and len(coupon.due(cp, {0: 1}, over)) == 7 and coupon.due(cp, {}, ko + 1) == []
    fin = {str(i): {"status": "FT", "gh": 2, "ga": 1} for i in range(8)}
    fin["2"] = {"status": "PST", "gh": None, "ga": None}
    fin["5"] = {"status": "FT", "gh": 1, "ga": 1}
    was = coupon.snapshot(cp)
    coupon.track(cp, lv, {"5": fin["5"]}, ko + 2)
    items = coupon.news(cp, was)
    assert len(items) == 1 and "H5 — A5 1:1: не зашёл\nКупон сгорел." in coupon.text_news(items, str)
    was = coupon.snapshot(cp)
    assert len(was) == 1  # о сгоревшем купоне больше не пишем
    assert risky["result"] == "lost" and not coupon.finished_days(cp)  # проиграл, но матчи ещё идут
    coupon.track(cp, lv, fin, ko + 3)
    assert "Купон зашёл! Коэф. 2.99" in coupon.text_news(coupon.news(cp, was), str)
    assert calm["result"] == "won" and calm["final"] == 2.99 and calm["profit"] == 1.99  # отменённый матч = 1
    assert list(coupon.finished_days(cp)) == ["2026-12-12"] and not coupon.playing(cp, ko + 3) and coupon.due(cp, {}, over) == []
    assert coupon.totals(cp) == {"calm": {"n": 1, "won": 1, "profit": 1.99}, "risky": {"n": 1, "won": 0, "profit": -1.0}}
    # живой счёт misli и итоги The Odds API
    misli.http_json = lambda *a, **k: ({"data": {"e": [{"i": 1, "sc": {"s": "SECOND_HALF", "min": 70, "ht": {"r": 2}, "at": {"r": 0}}}, {"i": 2},
                                                       {"i": 3, "sc": {"s": "EXTRA_TIME", "min": 95, "ht": {"r": 2}, "at": {"r": 2}}}]}}, {})
    assert misli.fetch_live() == {1: {"gh": 2, "ga": 0, "min": 70}}
    ev = lambda done, sc: {"home_team": "A", "away_team": "B", "commence_time": "2026-12-12T20:00:00Z", "completed": done, "scores": sc}
    two = [{"name": "B", "score": "1"}, {"name": "A", "score": "3"}]
    oddsapi.http_json = lambda *a, **k: ([ev(True, two), ev(False, two), ev(True, None)], {"x-requests-last": "2", "x-requests-remaining": "400"})
    st = {}
    got = oddsapi.scores("k", "soccer_epl", 0, st)
    assert [(g["gh"], g["ga"]) for g in got] == [(3, 1)] and st["oddsapi"]["remaining"] == 400 and st["oddsapi"]["used_today"] == 2
    for _ in range(9):
        oddsapi.scores("k", "soccer_epl", 0, st)
    assert st["oddsapi"]["scores"]["used"] == oddsapi.SCORES_PER_DAY
    # football-data.org
    def fd(n, h, a, sc, st="FINISHED", **kw):
        return {"utcDate": f"2026-12-{n:02d}T16:00:00Z", "status": st, "homeTeam": {"name": h, "shortName": h}, "awayTeam": {"name": a, "shortName": a},
                "score": {"duration": "REGULAR", "fullTime": {"home": sc[0], "away": sc[1]}, **kw}}
    et = footballdata._match(fd(1, "A", "B", (7, 6), duration="PENALTY_SHOOTOUT", regularTime={"home": 1, "away": 1}))
    assert (et["gh"], et["ga"], et["st"]) == (1, 1, "FT")  # ставка считается по 90 минутам
    tb = footballdata._table([footballdata._match(x) for x in (fd(2, "A", "B", (0, 2)), fd(1, "B", "A", (1, 1)), fd(3, "A", "C", (3, 0)), fd(9, "A", "B", (None, None), "TIMED"))])
    assert tb["A"]["form"] == "DLW" and tb["A"]["pts"] == 4 and tb["A"]["gf"] == 1.3 and [tb[k]["pos"] for k in "ABC"] == [2, 1, 3]
    footballdata.http_json = lambda url, headers=None: ({"matches": [fd(12, "Arsenal", "Everton", (2, 1)), fd(12, "Lille", "Nice", (None, None), "POSTPONED"),
                                                                     fd(12, "Lazio", "Torino", (1, 0), "IN_PLAY")]}, {})
    ko1 = common.iso_to_ms("2026-12-12T16:00:00Z")
    wait = {str(i): {"league": l, "kickoff": ko1, "home": h, "away": a} for i, (l, h, a) in enumerate((("epl", "Arsenal", "Everton"), ("ligue1", "Lille", "Nice"),
                                                                                                       ("seriea", "Lazio", "Torino"), ("turkey", "X", "Y")))}
    got, errs = footballdata.update("k", CFG["leagues"], [], wait, {}, ko1 + 1)
    assert got == {"0": {"gh": 2, "ga": 1, "status": "FT"}, "1": {"gh": None, "ga": None, "status": "PST"}} and not errs
    tries = []
    def deny(url, headers=None):
        tries.append(url)
        raise common.HttpError(403, "нет доступа")
    footballdata.http_json = deny
    fc2 = {}
    for _ in range(2):  # отказ: второй раз сразу не стучимся, но ошибку показываем
        assert footballdata.update("k", CFG["leagues"], [], wait, fc2, ko1 + 1) == ({}, ["HTTP 403"])
    assert len(tries) == 1 and footballdata.update(None, CFG["leagues"], [], wait, {}, ko1) == ({}, [])
    assert "1 раз из 6" in coupon.text_new([calm], 4, str) and "2.99" in coupon.text_done([calm, risky])
    import analyst
    from validate_claude import clean
    noon = data["generated_at"] // 86400000 * 86400000 + 12 * 3600 * 1000  # 16:00 по Баку
    pm = [dict(m, kickoff=noon + (i + 1) * 3600 * 1000) for i, m in enumerate(picks[:2])]
    quiet = dict(pm[0], id=1, league="epl", pick=None)
    d = {"tz": 4, "generated_at": noon, "matches": pm + [quiet]}
    assert [m["id"] for m in analyst.todo(d, {}, noon)] == [m["id"] for m in pm]  # днём только ставки
    assert len(analyst.todo({**d, "generated_at": noon - 5 * 3600 * 1000}, {}, noon - 5 * 3600 * 1000)) == 3  # утром и громкие
    assert analyst.todo(d, {}, noon + 7 * 3600 * 1000) == []  # старые данные
    a, b = str(pm[0]["id"]), str(pm[1]["id"])
    one = analyst.merge({"matches": {a: {"verdict": "skip"}}}, {}, d, noon)
    assert [str(m["id"]) for m in analyst.todo(d, one, noon)] == [b]  # разобранное не повторяем
    two = analyst.merge({"matches": {b: {"verdict": "bet"}}}, one, d, noon + 1)
    assert set(two["matches"]) == {a, b} and two["matches"][a]["at"] == noon and analyst.todo(d, two, noon) == []
    assert clean(two)["matches"][a]["at"] == noon and clean(two)["matches"][a]["for_pick"] == pm[0]["pick"]["key"]
    bad = {"generated_at": float("nan"), "matches": {a: {"verdict": "skip", "points": {"x": 1}, "sources": 5, "confidence": float("inf"),
                                                         "p": {"1": float("nan"), "X": 0.3, "2": 0.3}}}}
    assert clean(bad)["matches"][a]["points"] == [] and clean({"matches": [1]})["matches"] == {}
    ex = clean({"matches": {a: {"verdict": "skip", "experts": [{"name": "X", "pick": "1", "url": "https://www.bbc.com/a"}, {"pick": "2", "url": "https://bbc.com/b"},
                                                              {"pick": "9", "url": "https://c.com"}, {"pick": "1", "url": "javascript:1"}, 7]}}})
    assert [(e["site"], e["pick"]) for e in ex["matches"][a]["experts"]] == [("bbc.com", "1")]
    txt = run.digest(data["matches"], {"matches": {}}, rows, data["generated_at"], 4)
    assert all(len(x) < 600 for x in txt)
    from model import devig
    p, margin = devig([1.55, 4.88, 5.41])  # фаворит дороже, чем при простом делении (0.623), сумма = 1
    assert 0.63 < p[0] < 0.64 and abs(sum(p) - 1) < 1e-9 and 0.03 < margin < 0.04
    t0 = data["generated_at"]
    pair = common.match_events([(t0, "PSJ", "Paris"), (t0, "Olimpik Lion", "Olimpik Marsel"), (t0, "Hoffenhaym", "Bavariya")],
                               [(t0, "Lyon", "Marseille"), (t0, "1899 Hoffenheim", "Bayern München"), (t0, "Paris Saint Germain", "Paris FC")],
                               lambda x: x, lambda x: x)
    assert pair == {0: 2, 1: 0, 2: 1}, pair
    # бюджет The Odds API: выходные получают больше, потраченное не вычитается дважды
    real_dt = oddsapi.datetime
    class Sat(real_dt):
        @classmethod
        def now(cls, tz=None):
            return real_dt(2026, 12, 12, 12, tzinfo=tz)
    oddsapi.datetime = Sat
    st = {"month": "2026-12", "day": "2026-12-12", "remaining": 467, "used_today": 22}
    assert oddsapi._daily_allowance(st) == (23, 467), oddsapi._daily_allowance(st)
    oddsapi.datetime = real_dt
    from model import settle
    assert settle("1x2", "1", None, 2, 1) == "won" and settle("ou", "O", 2.5, 1, 1) == "lost"
    assert settle("dc", "X2", None, 0, 0) == "won" and settle("btts", "Y", None, 1, 0) == "lost"
    assert settle("ou", "U", 2.0, 1, 1) == "void"
    shutil.rmtree(tmp, ignore_errors=True)
    print("\nСАМОПРОВЕРКА ПРОЙДЕНА")
