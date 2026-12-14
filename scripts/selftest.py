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
                for n, sc in enumerate(((2, 0), (1, 1), (0, 3)) * 3):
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
    import footballdata, oddsapi, opinions, sources, telegram, run
    real_text, FEED = sources.http_text, []

    def fake_text(url, timeout=25):  # ClubElo со страницей из наших же матчей
        cell = "<tr><td data-live-status-game-id=\"1\"><span data-utc-time='{}'></span></td>{}{}"
        r = '<td><span class="min641">{}</span></td><td><span class="min1081">{}</span></td><td><span class="min1081">{}</span></td></tr>'
        return "".join(cell.format(datetime.fromtimestamp(m["kickoff"] / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), '<td></td><tr style="height: 20px;">'[:9] + r.format(ENG.get(m["home"], m["home"]), "45.0", "25.0"),
                                   '<tr style="height: 20px;">' + r.format(ENG.get(m["away"], m["away"]), "30.0", "1.0")) for m in MATCHES)
    sources.http_text = fake_text

    def fake_site(url, timeout=25):  # работает один сайт из семи, остальные лежат
        if "mybets" not in url:
            raise OSError("нет сети")
        e = lambda t: ENG.get(t, t)
        return "".join(f"<div class='event-fixtures'><span class='homespan'>{e(m['home'])}</span><span class='awayspan'>{e(m['away'])}</span><div class='tipdiv'><span>1</span>" for m in MATCHES)
    opinions.fetch = fake_site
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
    assert with_fair > 0.3 * len(data["matches"]), "сопоставление с The Odds API не сработало"
    assert with_stat > 10, "форма команд не подключилась"
    assert sum("season=" not in u for u in FD_CALLS) == footballdata.PER_RUN and all(m["stat"]["away"]["form"] for m in data["matches"] if m.get("stat"))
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
    import opinions as op
    assert any(m.get("exp") == {"mybets.today": "1"} for m in data["matches"]), "мнения сайтов не подключились"
    assert data["status"]["opinions"]["adibet.com"] == {"n": 0, "err": "OSError"}
    td = "<td><font><span>{}</span></font></td>"
    tip = '<a data-trans="tips.our.tip.card %h%">{} Prediction</a> <p class="x">{}</p>'
    pages = {
        "zulubet.com": ('<tr><td><span class="m3"><a href="https://www.zulubet.com/match-1.html">Real Madrid - Osasuna</a><table><tr><td>57%</td></tr></table><b>1</b></td></tr>'
                        '<tr><span class="m3"><a href="https://www.zulubet.com/match-2.html">Napoli - AC Milan</a><b>X2</b>', [["Real Madrid", "Osasuna", "1"]]),
        "statarea.com": ("<div class='cmatch'><div class='type3'>2</div><div class='teams'><a>Lyon</a> - <a>Marseille</a></div>"
                         "<div class='cmatch'><div class='type3'>2</div><div class='teams'><a>Logrones</a> - <a>Osasuna B</a></div>", [["Lyon", "Marseille", "2"]]),
        "adibet.com": ("<tr>" + td.format("Porto - Estrela") + td.format("1") + td.format("O 2.5") + "</tr><tr>" + td.format("Lugano - Thun") + td.format("GG") + td.format("1") + "</tr>", [["Porto", "Estrela", "1"]]),
        "footballpredictions.com": ('<article class="fp-hub-card"><span class="fp-hub-card-name">Brighton &amp; Hove</span><span class="fp-hub-card-name">Everton</span><strong class="bd-s">1-1</strong>', [["Brighton & Hove", "Everton", "X"]]),
        "scorepredictor.net": ("<tr><h4>Viking</h4><h4>0</h4><h4>1</h4><h4>HamKam</h4><h4>2</h4></tr><tr><h4>A</h4><h4>0</h4><h4>1</h4><h4>D</h4><h4>1</h4></tr>", [["Viking", "HamKam", "2"]]),
        "sportytrader.com": (tip.format("Napoli vs AC Milan", "AC Milan wins") + tip.format("Espanyol vs Celta", "Espanyol or Draw") + tip.format("Pyramids vs Zamalek", "Draw") + tip.format("Lyon vs Nice", "Under 2.5 goals"),
                             [["Napoli", "AC Milan", "2"], ["Pyramids", "Zamalek", "X"]]),
    }
    for site, (page, want) in pages.items():
        assert op.parse(site, page) == want, (site, op.parse(site, page))
    assert op.find({"home": "Real Madrid", "away": "CA Osasuna"}, [["Osasuna", "Real Madrid", "2"], ["Real Madrid", "Osasuna", "1"]]) == "1"
    assert op.find({"home": "Real Madrid", "away": "CA Osasuna"}, [["Real Madrid", "Barcelona", "1"]]) is None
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
    assert accuracy.summary({"7": {"e": {"a.com": "1"}}}, {}, 10)["wait"] == {"a.com": 1} and acc["wait"] == {}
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
        t = {"k": "1x2:1:", "m": "1x2", "l": None, "o": "1", "label": f"Победа H{i}", "az": "", "odds": round(0.95 / p, 2), "p": p, "ev": -0.05 - i / 1000,
             "fam": ("res", "tot", "btts")[i % 3]}
        return {"id": i, "league": "epl", "home": f"H{i}", "away": f"A{i}", "kickoff": six + (hour - 16) * 3600 * 1000, "mbs": 1, "has_fair": True, "tips_at": 1, "tips": [t], **kw}
    gs = [game(i, 0.55) for i in range(10)] + [game(20, 0.55, tips_at=None), game(21, 0.55, 17), game(22, 0.55, mbs=6)]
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
    assert len(items) == 1 and "H5 — A5 1:1: не зашёл\n     Победа H5\nКупон сгорел." in coupon.text_news(items, str)
    was = coupon.snapshot(cp)
    assert len(was) == 1  # о сгоревшем купоне больше не пишем
    assert risky["result"] == "lost" and not coupon.finished_days(cp)  # проиграл, но матчи ещё идут
    coupon.track(cp, lv, fin, ko + 3)
    # ровно 3 гола при «меньше 3»: это возврат со счётом, а не отменённый матч
    for st, word in (("FT", "X — Y 3:0: возврат"), ("CANC", "X — Y: матч отменён")):
        leg = {"mid": 1, "home": "X", "away": "Y", "kickoff": 0, "market": "ou", "line": 3, "outcome": "U", "label": "м3", "odds": 1.65, "state": "on", "score": "2:0", "min": 80}
        vs = {"list": [{"id": "v", "kind": "calm", "odds": 3, "result": None, "legs": [leg, {**leg, "mid": 2, "state": "wait", "score": None}]}]}
        wv = coupon.snapshot(vs)
        coupon.track(vs, {}, {"1": {"status": st, "gh": 3, "ga": 0}}, 1)
        assert word in coupon.text_news(coupon.news(vs, wv), str)
    assert "Купон зашёл! Коэф. 2.99" in coupon.text_news(coupon.news(cp, was), str)
    assert calm["result"] == "won" and calm["final"] == 2.99 and calm["profit"] == 1.99  # отменённый матч = 1
    assert list(coupon.finished_days(cp)) == ["2026-12-12"] and not coupon.playing(cp, ko + 3) and coupon.due(cp, {}, over) == []
    assert coupon.totals(cp) == {"calm": {"n": 1, "won": 1, "profit": 1.99}, "risky": {"n": 1, "won": 0, "profit": -1.0}}
    same = [dict(g, tips=[dict(g["tips"][0], fam="res")]) for g in gs]
    assert len(coupon.build({"list": []}, same, six, 4)) == 2  # все ставки одного вида: купон всё равно собирается
    mixed = coupon._choose([(g, g["tips"][0]) for g in same[:4] + gs[4:6]], "calm", set())
    assert len({o["fam"] for _, o in mixed}) > 1  # но если есть выбор, одного вида не больше двух
    # разбор матча по всем ставкам misli
    import tips, review
    real = misli.http_json
    misli.http_json = lambda url, h=None, timeout=30: ({"data": {"m": [
        {"st": 1, "t": 1, "s": 1, "n": "ON", "o": [{"on": 1, "n": "H", "od": 1.8}, {"on": 2, "n": "X", "od": 3.6}, {"on": 3, "n": "A", "od": 4.2}]},
        {"st": 1, "t": 2, "s": 1, "n": "чужая", "o": [{"on": 1, "n": "?", "od": 9}]}, {"st": 89, "t": 2, "s": 0, "n": "закрыта", "o": [{"on": 1, "n": "?", "od": 9}]},
        {"st": 604, "t": 2, "s": 1, "ov": "1,5", "n": "QK A/Ü 1,5", "o": [{"on": 1, "n": "ALT 1,5", "od": 1.5}, {"on": 2, "n": "ÜST 1,5", "od": 1}]},
        {"st": 5052, "t": 2, "s": 1, "n": "игрок", "o": [{"on": 1, "n": "?", "od": 2}]}]}}, {})
    assert misli.fetch_full(1) == [("1x2", None, "1", 1.8, "ON → H"), ("1x2", None, "X", 3.6, "ON → X"), ("1x2", None, "2", 4.2, "ON → A"),
                                   ("aou", 1.5, "U", 1.5, "QK A/Ü 1,5 → ALT 1,5")]
    misli.http_json = real
    ck = tips.check
    assert ck("hc", "1", -1.0, 2, 0) and not ck("hc", "1", -1.0, 1, 0) and ck("hc", "2", 1.0, 0, 2) and not ck("hc", "2", 1.0, 0, 1) and ck("hc", "2", -2.0, 1, 0)
    assert ck("dnb", "1", None, 1, 1) is None and ck("ou", "O", 3.0, 2, 1) is None and ck("aou", "O", 1.5, 0, 2) and not ck("hou", "U", 0.5, 1, 0)
    assert ck("ro", "1O", 2.5, 2, 1) and not ck("ro", "1O", 2.5, 2, 0) and ck("or", "XU", 2.5, 2, 0) and not ck("or", "XU", 2.5, 3, 0)
    assert ck("rb", "2N", None, 0, 1) and ck("ob", "UY", 2.5, 1, 1) and ck("rng", "6-99", None, 4, 3) and ck("hwn", "Y", None, 1, 0) and not ck("awn", "Y", None, 1, 2)
    assert tips.label("hc", "1", -1.0, "H", "A") == "H победит минимум в 2 гола" and tips.label("hc", "2", -2.0, "H", "A") == "A не проиграет в 2 гола и больше"
    assert tips.label("hc", "2", -1.0, "H", "A") == "A не проиграет" == tips.label("dc", "X2", None, "H", "A") and tips.label("aou", "U", 1.5, "H", "A") == "A забьёт не больше 1"
    g = tips.grid(1.7, 1.1, -0.05)
    assert abs(sum(map(sum, g)) - 1) < 1e-9 and tips.chance(g, "dnb", "1", None)[1] > 0.2
    p3 = [tips.chance(g, "1x2", o, None)[0] for o in "1X2"]
    back = tips.fit(p3, {x: tips.chance(g, "ou", "O", x)[0] for x in (1.5, 2.5, 3.5)}, tips.chance(g, "btts", "Y", None)[0])
    assert abs(back[0] - 1.7) < 0.05 and abs(back[1] - 1.1) < 0.05, back   # из шансов восстановили те же голы
    assert tips.blend([2.0, 1.0, 0], [9.0, 1.0], 0.2)[0] == 2.0 * 1.35 ** 0.2 and tips.blend([2.0, 1.0, 0], None, 0.2) == [2.0, 1.0]
    adv = [m for m in data["matches"] if m.get("tips")]
    assert len(adv) > 30 and any(m["goals"]["st"] for m in adv) and any(m["tips_at"] for m in adv), "советы не собрались"
    assert all(len({t["fam"] for t in m["tips"]}) == len(m["tips"]) and t["ev"] <= tips.MAX_EV and 1.4 <= t["odds"] <= 2.6 for m in adv for t in m["tips"])
    fams = [next(t for m in adv if m["id"] == i for t in m["tips"] if t["k"] == k)["fam"] for i, k in data["daily"]]
    t0 = data["generated_at"]   # ночью матчей на ближайшие 18 часов может не быть
    near = [m for m in adv if 10 * 60000 < m["kickoff"] - t0 < 18 * 3600 * 1000 and m.get("mbs", 1) == 1 and m.get("tips_at")]
    assert bool(fams) == bool(near) and all(fams.count(f) <= 2 for f in fams)
    stat = {"home": {"last": [[2, 1], [0, 0]], "form": "WD", "pos": 1}, "away": {"last": [[3, 0], [1, 1], [0, 2]], "form": "WDL", "pos": 2}}
    assert tips.past("1x2", "2", None, stat) == [(0, 2, 0), (1, 3, 0)] and tips.past("ou", "O", 2.0, stat) == [(1, 2, 0), (1, 3, 2)] and tips.support(None) == 0.5
    assert "в 0 из 2 последних игр H и в 1 из 3 игр A. Это немного" in tips.why("1x2", "2", None, {"home": "H", "away": "A", "stat": stat}, [1, 1])
    # ONIBET AI: формулы, вердикты, история, калибровка, обучение
    from onibet_ai import arena, decision, engine, football, learning, market, performance, quality, risk, strength, value
    assert value.implied(2.0) == 0.5 and abs(value.expected(0.55, 0, 2.0) - 0.1) < 1e-9 and abs(value.expected(0.4, 0.25, 2.0) - 0.05) < 1e-9
    for pr in ([1.49, 4.79, 5.8], [1.1, 9, 21], [1.9, 1.95], [2.1, 2.1]):     # все методы снятия наценки дают сумму 1 и сохраняют порядок
        for ps in value.fair_range(pr):
            assert abs(sum(ps) - 1) < 1e-9 and sorted(range(len(pr)), key=lambda i: pr[i]) == sorted(range(len(pr)), key=lambda i: -ps[i]) and all(0 < x < 1 for x in ps)
    assert all(abs(x - y) < 1e-6 for x, y in zip(value.power([1.49, 4.79, 5.8]), model.devig([1.49, 4.79, 5.8])[0]))
    assert value.shin([1.1, 9, 21])[2] < value.proportional([1.1, 9, 21])[2]     # аутсайдеру достаётся меньше, чем при простом делении
    # решение: все условия и их порядок
    ok = dict(ev=0.05, ev_low=0.03, tier="direct", fresh=True, price_ok=True, quality="high", broken=False, veto=False, mbs=1, min_ev=0.02, sd=0.01, p=0.55, odds=1.95, against_move=False)
    D = lambda **kw: decision.decide({**ok, **kw})[0]
    assert D() == "strong" and D(tier="model") == D(tier="market") == D(quality="mid") == D(sd=0.06) == D(ev_low=0.01) == "value"
    assert {D(fresh=False), D(price_ok=False), D(tier="self"), D(quality="low"), D(mbs=2), D(against_move=True)} == {"watch"}
    assert {D(ev=-0.05), D(ev=0.01), D(ev=0.2), D(ev_low=-0.01), D(ev_low=None), D(veto=True), D(veto="нет нападающего"), D(broken=True)} == {"no"}
    assert D(ev=0.2, fresh=False) == "no" and D(p=0.9, odds=1.05, ev=-0.055) == "no"      # высокий шанс при плохой цене не выгода
    assert [decision.verdict(x) for x in ("strong", "value", "watch", "no")] == ["BET", "BET", "NO BET", "NO BET"]
    # риск: Келли, неточность шанса, общий лимит, одна ставка на матч, разорение
    assert risk.share(0.5, 1.9) == 0 and risk.share(0.55, 2.0) == 0.025 and risk.share(0.9, 2.0) == risk.MAX_SHARE
    assert risk.share(0.55, 2.0) > risk.share(0.55, 2.0, 0.02) > risk.share(0.55, 2.0, 0.06) > 0 and risk.spread(0.5, [], [0.5]) == 0.06
    assert risk.spread(0.5, [0.5], [0.5]) == risk.SD_FLOOR < risk.spread(0.5, [0.5], [0.4]) < risk.spread(0.5, [0.45, 0.55], [0.4])
    assert risk.level(0.65, "high", "high", "high") == "low" and risk.level(0.5, "mid", "mid", "mid") == "mid" and risk.level(0.35, "mid", "mid", "mid") == "high"
    C = lambda mid, lg="epl", fam="res", sh=0.03, day=1: {"mid": mid, "league": lg, "fam": fam, "day": day, "share": sh}
    got = risk.portfolio([C("1"), C("1", fam="tot"), C("2"), C("3", "laliga", "tot"), C("4", "seriea", "btts"), C("5", "seriea", "btts", day=2)], [])
    assert [c["share"] for c in got] == [0.03, 0.0, 0.02, 0.03, 0.0, 0.03] and "зависят" in got[1]["cut"] and "день" in got[4]["cut"]
    assert risk.portfolio([C("1", sh=0.02)], [C("1", sh=0.01)])[0]["share"] == 0 and risk.portfolio([C("9")], [C(str(i), f"l{i}", f"f{i}", 0.04) for i in range(2)])[0]["share"] == 0
    assert risk.ruin(0.55, 1.95, 0.0) == 0 and risk.ruin(0.55, 2.0, 0.01) < risk.ruin(0.45, 2.0, 0.03) <= 1 and risk.ruin(0.5, 2.0, 0.03) == risk.ruin(0.5, 2.0, 0.03)
    # проверка прогнозов: числа
    assert performance.brier([(0.5, True), (0.5, False)]) == 0.25 and abs(performance.log_loss([(0.5, True)]) - 0.6931) < 1e-3 and performance.drawdown([1, -1, -1, 1, -1, -1, 5]) == 3
    assert performance.ece([(0.6, True)] * 6) is None and performance.ece([(0.6, i % 10 < 6) for i in range(100)]) < 0.05 and abs(performance.ece([(0.6, False)] * 100) - 0.6) < 1e-9
    # сила команд: сильный сильнее, будущее не видно, неизвестная команда без оценки
    rnd, hrows = random.Random(3), []
    power_of = {f"T{i}": 0.6 + i * 0.1 for i in range(10)}
    pois = lambda mu: next(k for k in range(12) if rnd.random() < 0.28 * mu + 0.12 or k == 11) if mu <= 0 else sum(rnd.random() < mu / 20 for _ in range(20))
    for d in range(60):
        order = list(power_of)
        rnd.shuffle(order)
        hrows += [[(d + 1) * 4 * 86400, h, a, pois(1.5 * power_of[h] / power_of[a]), pois(1.2 * power_of[a] / power_of[h])] for h, a in zip(order[::2], order[1::2])]
    cut = 45 * 4 * 86400 + 1
    fit1, fit2 = strength.fit(hrows, cut), strength.fit([r for r in hrows if r[0] < cut - 3 * 3600], cut)
    assert fit1 == fit2 and strength.fit([r if r[0] < cut - 3 * 3600 else [*r[:3], 9, 9] for r in hrows], cut) == fit1     # матчи после cut ничего не меняют
    assert strength.goals(fit1, "T9", "T0")[0] > 1.8 > strength.goals(fit1, "T0", "T9")[0] and strength.goals(fit1, "T9", "???") is None and strength.fit(hrows[:20], cut) is None
    for f in (arena.old_model, arena.flat, arena.elo()):
        x = [f(rows, cut)("T9", "T0") for rows in (hrows, [r for r in hrows if r[0] < cut - 3 * 3600])]
        assert x[0] == x[1], "модель видит будущее"
    reg = arena.review({"epl": hrows}, {}, cut * 1000)
    assert reg["active"] == arena.START and "at" not in reg and arena.brief(reg)["key"].endswith(arena.START)            # мало матчей: ничего не меняем
    assert arena.review({"epl": hrows}, {"active": "нет такой"}, cut * 1000)["active"] == arena.START and arena.review({}, {}, 1, "old")["active"] == "old"
    need, arena.NEED = arena.NEED, 100
    reg = arena.review({"epl": hrows}, {"active": "old"}, 61 * 4 * 86400 * 1000)
    arena.NEED = need
    assert reg["n"] >= 100 and set(reg["table"]) == set(arena.MODELS) and reg["table"]["old"]["gain"] == 0
    assert (reg["active"] != "old") == any(v["z"] >= arena.Z and v["gain"] > 0 for v in reg["table"].values()) and len(reg["log"]) == (reg["active"] != "old")
    # тоталы Pinnacle: целые, половинные и четвертные линии
    gr = tips.grid(1.7, 1.1, -0.05)
    tot = [sum(gr[i][k - i] for i in range(max(0, k - 9), min(9, k) + 1)) for k in range(19)]
    assert tips.over(tot, 2.5) > tips.over(tot, 2.75) > tips.over(tot, 3.5) and abs(tips.over(tot, 3.0) - sum(tot[4:]) / (1 - tot[3])) < 1e-9
    back = tips.fit(p3, {2.75: tips.over(tot, 2.75)}, None)
    assert abs(back[0] - 1.7) < 0.08 and abs(back[1] - 1.1) < 0.08, back
    gm = {"markets": [{"key": "1x2", "outcomes": [{"key": k, "odds": o, "fair_p": p} for k, o, p in (("1", 2.1, 0.5), ("X", 3.5, 0.28), ("2", 4.5, 0.22))]}],
          "goals": {"mk": [1.7, 1.1, 0.0], "st": [1.2, 1.4], "p": [1.6, 1.15]}, "src_p": {"clubelo": {"1": 0.46, "X": 0.27, "2": 0.27}}}
    vv = football.views(gm, "1x2", "1", None)
    assert vv["Цены букмекеров"] == 0.5 and vv["ClubElo"] == 0.46 and vv["Сила команд"] < 0.4
    assert football.views(gm, "dnb", "1", None)["ClubElo"] == round(0.46 / 0.73, 4) and "ClubElo" not in football.views(gm, "ou", "O", 2.5)
    assert [football.side(*x) for x in (("dc", "X2"), ("ou", "O"), ("1x2", "X"), ("rb", "1Y"), ("awn", "Y"))] == ["2", None, None, "1", "2"]
    gm.update(id=7, league="epl", league_name="L", home="H", away="A", kickoff=100 * 3600 * 1000, has_fair=True, line_old=False, sharp_age_min=10, tips_at=80 * 3600 * 1000, stat=None,
              exp={"a": "2", "b": "2", "c": "1"}, more=[], pick=None,
              tips=[{"k": "1x2:1:", "m": "1x2", "l": None, "o": "1", "label": "Победа H", "odds": 2.1, "p": 0.5, "ev": 0.05, "fam": "res"}])
    st_ai, t1 = {}, 80 * 3600 * 1000
    args = lambda res, ms, t: engine.update(ms, {}, st_ai, res, {}, {"on": False, "n": 0, "why": ""}, [(m, m["tips"][0]) for m in ms], {}, {"min_ev": 0.02}, t)
    rep = args({}, [gm], t1)
    card = gm["tips"][0]["ai"]
    assert card["verdict"] == "BET" and card["implied"] == 0.4762 and card["hi"] == 0.5 and rep["scan"]["found"][0]["k"] == "1x2:1:" and card["share"] > 0
    assert any("2 из 3 ждут победу соперника" in x for x in card["against"]) and gm["ai"]["quality"]["n"] == 4 and card["status"] == "value" and card["tier"] == "market"
    later = json.loads(json.dumps(gm))
    for o, p in zip(later["markets"][0]["outcomes"], (0.55, 0.26, 0.19)):
        o.update(fair_p=p, src="Pinnacle")
    later["tips"][0]["odds"], later["tips_at"] = 1.95, t1 + 19 * 3600 * 1000
    args({}, [later], t1 + 19 * 3600 * 1000)   # цена сдвинулась в нашу сторону: запись не меняется, растёт CLV
    led = st_ai["ledger"]["7:daily"]
    assert led["odds"] == 2.1 and abs(performance.clv(led) - (0.55 * 2.1 - 1)) < 1e-9 and st_ai["odds"]["7"]["o"]["1"] == 2.1
    assert performance.clv({**led, "close": [0.55, 0, led["kickoff"] - 4 * 3600 * 1000]}) is None   # старая цена для CLV не годится
    perf = args({"7": {"status": "FT", "gh": 2, "ga": 0}}, [], gm["kickoff"] + 3 * 3600 * 1000)["perf"]
    assert perf["daily"]["yield"] == 1.1 and perf["daily"]["roi"] == 0.011 and perf["daily"]["clv"] == 0.155 and perf["bet"]["won"] == 1
    assert led["last"] == 1.95 and perf["daily"]["after"] > 0.07 and led["ver"] and led["tier"] == "market"
    # старые файлы версии 1.0: без новых полей всё читается
    old_row = {k: v for k, v in led.items() if k not in ("st", "ver", "sd", "tier", "share", "q", "last", "res")} | {"kind": "main", "mid": "70", "kickoff": 90 * 3600 * 1000}
    st10 = {"odds": {"7": {"at": 1, "kickoff": 1, "o": {"1": 2.2, "X": 3.5, "2": 4.5}, "p": {}}}, "ledger": {"70:main": old_row, "70:bet": {**old_row, "kind": "bet"}}}
    rep10 = engine.update([json.loads(json.dumps(gm))], {}, st10, {"70": {"status": "FT", "gh": 2, "ga": 0}}, {}, {"on": False, "n": 0, "why": ""}, [], {}, {"min_ev": 0.02}, t1)
    assert rep10["perf"]["main"]["n"] == 1 and "ver:1.0" in rep10["stats"] and st10["odds"]["7"]["o"]["1"] == 2.2 and st10["odds"]["7"]["h"]
    # Claude: нет разбора, весь матч против, один совет отклонён; шанс при этом не меняется
    def with_claude(note, **kw):
        x = {**json.loads(json.dumps(gm)), **kw}
        engine.update([x], {"matches": {"7": note}} if note else {}, {}, {}, {}, {"on": False, "n": 0, "why": ""}, [], {}, {"min_ev": 0.02}, t1)
        return x["tips"][0]
    assert with_claude(None)["ai"]["status"] == "value" and with_claude({"best": "none"})["ai"]["status"] == "no"
    no = with_claude({"reject": {"1x2:1:": "главный нападающий выбыл"}})
    assert no["ai"]["status"] == "no" and "нападающий" in no["ai"]["why"] and no["p"] == 0.5 and with_claude({"reject": {"ou:O:2.5": "другая ставка, не эта"}})["ai"]["status"] == "value"
    # устаревшие цены: выгоде не верим
    assert with_claude(None, tips_at=t1 - 2 * 3600 * 1000)["ai"]["status"] == "watch" and with_claude(None, line_old=True)["ai"]["verdict"] == "NO BET"
    stale = json.loads(json.dumps(dict(gm, line_old=True)))
    assert football.market_range(stale, "1x2", "1", None)[0] == "self"                  # старую линию Pinnacle не выдаём за рынок
    sharp = json.loads(json.dumps(dict(gm, sharp={"src": "Pinnacle", "q": [1.9, 3.6, 4.4], "ou": {"2.5": [1.9, 1.95]}})))
    assert [football.market_range(sharp, *x)[0] for x in (("1x2", "1", None), ("dnb", "1", None), ("ou", "O", 2.5), ("ou", "O", 3.5), ("hc", "1", -1.0))] == ["direct", "direct", "direct", "self", "self"]
    sharp["goals"]["sharp"] = True
    assert football.market_range(sharp, "hc", "1", -1.0)[0] == "model" and len(football.market_range(sharp, "1x2", "1", None)[1]) == 3
    # рынок: история цен, резкий и необычный сдвиг, обычный шум молчит
    def line(p, t, o=(2.1, 3.5, 4.5), store=None):
        x = json.loads(json.dumps(gm))
        for y, q, od in zip(x["markets"][0]["outcomes"], p, o):
            y.update(fair_p=q, misli_p=q, src="Pinnacle", odds=od)
        return x, market.track(x, store, t)
    so = {}
    line((0.50, 0.28, 0.22), t1, store=so)
    x, rec = line((0.505, 0.277, 0.218), t1 + 3600000, store=so)
    assert len(rec["h"]) == 2 and market.signals(x, rec, 0.06) == [] and rec["p"]["1"] == 0.5
    x, rec = line((0.57, 0.24, 0.19), t1 + 2 * 3600000, (2.4, 3.4, 4.0), so)
    assert {z["t"] for z in market.signals(x, rec, 0.06)} == {"unusual", "apart"} and {z["t"] for z in market.signals(x, rec, 0.2)} == {"fast", "apart"}
    for i in range(50):
        line((0.5 + i / 1000, 0.28, 0.22 - i / 1000), t1 + (3 + i) * 3600000, store=so)
    assert len(so["7"]["h"]) == market.KEEP and so["7"]["h"][0][2][0] == 0.5               # первая цена не теряется
    # качество данных
    q1, q2 = quality.assess(gm, None, t1), quality.assess(dict(gm, has_fair=False, tips_at=None), None, t1)
    assert q1["score"] > q2["score"] and q2["level"] == "low" and quality.assess(gm, {"at": t1, "checked": {"injuries": True, "news": True}}, t1)["score"] == q1["score"] + 25
    broken = json.loads(json.dumps(gm))
    broken["markets"][0]["outcomes"][0]["odds"] = 500
    assert quality.assess(broken, None, t1)["broken"]
    # слабые места: одна неудача не повод, 60 промахов подряд повод
    bad = lambda n, w: {"ledger": {str(i): {"kind": "main", "league": "epl", "m": "ou", "odds": 1.9, "p": 0.55, "kickoff": i, "res": "won" if i % 10 < w else "lost"} for i in range(n)}}
    assert performance.weak(bad(10, 0)) == {} and performance.weak(bad(60, 5)) == {} and set(performance.weak(bad(60, 2))) == {"lg:epl", "fam:tot"}
    neg = dict(gm, id=8, kickoff=200 * 3600 * 1000, tips=[{**gm["tips"][0], "odds": 1.8, "ev": -0.1}])
    assert args({}, [neg], 190 * 3600 * 1000)["scan"]["found"] == [] and neg["tips"][0]["ai"]["verdict"] == "NO BET" and neg["tips"][0]["ai"]["share"] == 0
    assert args({}, [dict(neg, sport="chess")], 190 * 3600 * 1000)["scan"]["matches"] == 0   # незнакомый спорт не считаем
    a95, b95 = performance.wilson(5, 10)
    assert 0.23 < a95 < 0.24 and 0.76 < b95 < 0.77
    def played(n, hit, p=0.5, pr=None):   # n матчей, из каждых десяти зашло hit
        t = lambda i: {"m": "ou", "o": "O", "l": 2.5, "fam": "tot", "p": p, "odds": 1.9, "res": "won" if i % 10 < hit else "lost", **({"pr": pr} if pr else {})}
        return {"rows": {str(i): {"kickoff": i, "gh": 1, "ga": 1, "goals": {"mk": [1, 1, 0], "st": None, "p": [1, 1]}, "tips": [t(i)]} for i in range(n)}}
    cb = performance.calibration(played(40, 8))
    assert cb["bins"][0]["real"] == 0.8 and cb["bins"][0]["ok"] is False and performance.calibration(played(40, 5))["bins"][0]["ok"] is True and performance.calibration(played(20, 8))["bins"][0]["ok"] is None
    assert not learning.validated(played(50, 8))["on"]                     # мало матчей
    good = learning.validated(played(200, 8))
    assert good["on"] and good["k"]["tot"] == 1.1                          # ошибка устойчивая: поправка помогла на новых матчах
    noise = played(200, 5)
    for i in range(140):
        noise["rows"][str(i)]["tips"][0]["res"] = "won" if i % 10 < 8 else "lost"   # удача в первой части, во второй её нет
    assert not learning.validated(noise)["on"] and learning.validated(noise)["k"]["tot"] == 1.0
    import review as rv0
    assert rv0.learn(played(60, 5, p=0.55, pr=0.5))["k"]["tot"] == 1.0      # учимся от шанса до поправки
    ai = json.loads((common.DATA_DIR / "ai.json").read_text(encoding="utf-8"))
    assert ai["scan"]["matches"] > 30 and ai["scan"]["bets"] > ai["scan"]["matches"] and ai["perf"]["main"]["wait"] > 0, ai["scan"]
    assert not [e for e in data["errors"] if "ONIBET" in e], data["errors"]
    tt = [t for m in data["matches"] for t in m.get("tips") or []]
    assert tt and all(t["ai"]["status"] in ("strong", "value", "watch", "no") and t["ai"]["lo"] <= t["p"] <= t["ai"]["hi"] and t["ai"]["against"] for t in tt)
    assert all(t["ev"] >= CFG["min_ev"] for t in tt if t["ai"]["verdict"] == "BET")
    assert "Выгодных цен сейчас нет" in run.fmt_scan({"scan": {"matches": 3, "bets": 90, "found": []}}, 4) and "выгода +5.0%" in run.fmt_scan(rep, 4) and run.fmt_scan({}, 4) is None
    # работа над ошибками
    def advice(p=0.55, res=None, k="ou:O:2.5", goals=(1.6, 1.2), st=None):
        t = {"k": k, "m": "ou", "l": 2.5, "o": "O", "label": "Больше 2.5 голов", "odds": 1.8, "p": p, "fam": "tot"}
        return {"id": 1, "league_name": "L", "home": "H", "away": "A", "kickoff": 1000, "tips": [t], "goals": {"mk": [*goals, 0], "st": st, "p": list(goals)}}
    rv = {}
    review.record(rv, [advice()], 10)
    review.record(rv, [advice(p=0.9)], 1000)  # матч начался: совет уже не меняем
    review.settle(rv, {"1": {"status": "FT", "gh": 1, "ga": 1}}, 2000)
    r1 = rv["rows"]["1"]
    assert r1["tips"][0]["res"] == "lost" and r1["tips"][0]["p"] == 0.55 and "Не хватило одного гола" in r1["text"]
    assert review.learn(rv)["w"] == 0.2 and 0.98 < review.learn(rv)["k"]["tot"] < 1 and review.lessons(rv, review.learn(rv)) == []
    review.record(rv, [dict(advice(), id=2)], 10)
    review.settle(rv, {"2": {"status": "PST", "gh": None, "ga": None}}, 2000)
    assert "2" not in rv["rows"]
    many = {"rows": {}}
    review.record(many, [dict(advice(st=[2.6, 1.9]), id=i) for i in range(60)], 10)
    review.settle(many, {str(i): {"status": "FT", "gh": 0 if i % 3 else 3, "ga": 0} for i in range(60)}, 2000)
    ln = review.learn(many)  # голов мало, статистика ждала много: вес вниз, шанс на тоталы вниз
    assert ln["w"] < 0.2 and ln["k"]["tot"] < 0.95 and len(review.lessons(many, ln)) == 2, (ln, review.lessons(many, ln))
    sm = review.summary(many, ln, 2000)
    assert sm["main"]["n"] == 60 and sm["main"]["won"] == 20 and len(sm["list"]) == 40 and "20 из 60" in review.text_day(many, 2000, str)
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
    # день отдыха: сутки с 06:00 до 06:00 по Баку, меньше двух матчей
    import rest
    HH, rc = 3600 * 1000, {**CFG, "rest_min_matches": 2, "rest_every_hours": 6}
    six = rest.day_start(1797300000000, 4)      # 06:00 по Баку
    kn = lambda *hs: {str(i): {"kickoff": six + int(h * HH)} for i, h in enumerate(hs)}
    assert common.local_dt(six, 4).strftime("%H:%M") == "06:00" and rest.day_start(six, 4) == six and rest.day_start(six - 1, 4) == six - 24 * HH
    at8 = six + 2 * HH
    assert rest.plan(kn(14, 18.75), {}, False, at8, rc) is None                    # два матча, второй в 00:45: обычный день
    z = rest.plan(kn(14, 26), {}, False, at8, rc)
    assert z["n"] == 1 and z["next"] == six + 4 * HH                               # сначала утренняя подборка в 10:00
    assert rest.plan(kn(14), {}, False, six + 12.5 * HH, rc)["next"] == six + 13 * HH   # потом за час до матча
    assert rest.plan(kn(14), {}, False, six + 13 * HH, rc)["next"] == six + 16.5 * HH   # и после него
    assert rest.plan(kn(30, 31), {}, False, six + 20 * HH, rc)["next"] == six + 24 * HH # завтра матчи: встаём в 06:00
    assert rest.plan(kn(), {}, False, six + 5 * HH, rc)["next"] == six + 11 * HH and rest.plan(kn(), {}, True, at8, rc) is None
    assert rest.plan(kn(-2), {}, False, six + HH, rc) is None and rest.plan(kn(-2), {"0": {}}, False, six + HH, rc)["n"] == 0
    assert rest.plan(kn(), {}, False, at8, {**rc, "rest_min_matches": 0}) is None  # выключено
    pv = {"rest": z, "status": {"misli": {"ok": True}}}
    assert rest.asleep(pv, kn(14), {}, at8 + HH, rc) and not rest.asleep(pv, kn(14), {}, z["next"], rc)
    assert not rest.asleep(pv, kn(14, 15), {}, at8 + HH, rc) and not rest.asleep({**pv, "status": {"misli": {"ok": False}}}, kn(14), {}, at8 + HH, rc)
    assert not rest.asleep({}, kn(), {}, at8, rc) and not rest.asleep({**pv, "rest": {**z, "day": "2020-01-01"}}, kn(14), {}, at8 + HH, rc)
    import telegram
    keep_http, tb = telegram.http_json, telegram.Bot("t", "7", None)
    inbox = [{"update_id": 5, "message": {"chat": {"id": 9}, "text": "/today"}}]
    telegram.http_json = lambda u: ({"result": inbox}, {})
    assert not tb.asked({})                       # чужая команда не будит
    inbox.append({"update_id": 6, "message": {"chat": {"id": 7}, "text": "/today"}})
    assert tb.asked({}) and not telegram.Bot(None, "7", None).asked({})
    telegram.http_json = keep_http
    import analyst
    from validate_claude import clean
    noon = data["generated_at"] // 86400000 * 86400000 + 12 * 3600 * 1000  # 16:00 по Баку
    pm = [dict(m, kickoff=noon + (i + 1) * 3600 * 1000) for i, m in enumerate(picks[:2])]
    quiet = dict(pm[0], id=1, league="epl", pick=None, tips=[])
    d = {"tz": 4, "generated_at": noon, "matches": pm + [quiet]}
    assert [m["id"] for m in analyst.todo(d, {}, noon)] == [m["id"] for m in pm]  # днём только ставки
    assert len(analyst.todo({**d, "generated_at": noon - 5 * 3600 * 1000}, {}, noon - 5 * 3600 * 1000)) == 3  # утром и громкие
    assert analyst.todo({**d, "matches": [quiet], "generated_at": noon - 5 * 3600 * 1000, "rest": {"n": 0}}, {}, noon - 5 * 3600 * 1000) == []  # в день отдыха Claude тоже отдыхает
    assert analyst.todo(d, {}, noon + 7 * 3600 * 1000) == []  # старые данные
    a, b = str(pm[0]["id"]), str(pm[1]["id"])
    one = analyst.merge({"matches": {a: {"verdict": "skip"}}}, {}, d, noon)
    assert [str(m["id"]) for m in analyst.todo(d, one, noon)] == [b]  # разобранное не повторяем
    two = analyst.merge({"matches": {b: {"verdict": "bet"}}}, one, d, noon + 1)
    assert set(two["matches"]) == {a, b} and two["matches"][a]["at"] == noon and analyst.todo(d, two, noon) == []
    dd = {**d, "daily": [[1, "x"]], "matches": pm + [dict(quiet, kickoff=noon + 2 * 3600 * 1000)]}
    assert [m["id"] for m in analyst.todo(dd, two, noon)] == [1] and analyst.todo(dd, {"matches": {**two["matches"], "1": {"at": noon - 3600 * 1000}}}, noon) == []
    # ставка под наблюдением без pick: Claude обязан попробовать её опровергнуть, но не чаще раза в 12 часов
    hot = dict(quiet, tips=[{"k": "ou:O:2.5", "label": "Больше 2.5 голов", "odds": 2.0, "p": 0.52, "ev": 0.04, "ai": {"status": "watch", "why": "причина", "src": {}, "against": ["довод"]}}])
    hd = {"tz": 4, "generated_at": noon, "matches": [hot]}
    assert [c["k"] for c in analyst.candidates(hot)] == ["ou:O:2.5"] and analyst.candidates(quiet) == []
    assert len(analyst.todo(hd, {}, noon)) == 1 and analyst.todo(hd, {"matches": {"1": {"at": noon - 3600 * 1000}}}, noon) == []
    rj = clean({"matches": {"1": {"verdict": "skip", "reject": {"ou:O:2.5": "оба нападающих хозяев не играют", "hc:1:-1": "коротко", "<b>": "ключ с мусором, длинная причина"},
                                  "factors": {"fatigue": "играли 3 дня назад", "hack": "x", "coach": 5}, "missing": ["состав гостей"]}}})["matches"]["1"]
    assert rj["reject"] == {"ou:O:2.5": "оба нападающих хозяев не играют"} and rj["factors"] == {"fatigue": "играли 3 дня назад"} and rj["missing"] == ["состав гостей"]
    cc = clean({"matches": {a: {"verdict": "skip", "against": ["довод", 5, {}], "checked": {"injuries": True, "lineups": "yes"}}}})["matches"][a]
    assert cc["against"] == ["довод", "5"] and cc["checked"] == {"injuries": True, "lineups": False, "news": False}
    assert clean(two)["matches"][a]["at"] == noon and clean(two)["matches"][a]["for_pick"] == pm[0]["pick"]["key"]
    miss = {"list": [{"id": 5, "kickoff": noon - 20 * 3600 * 1000, "tips": [{"res": "lost"}]}, {"id": 6, "kickoff": noon - 20 * 3600 * 1000, "tips": [{"res": "won"}]}]}
    am = noon - 5 * 3600 * 1000
    assert [r["id"] for r in analyst.misses(miss, {}, d, am)] == [5] and analyst.misses(miss, {}, d, noon) == [] and analyst.misses(miss, {"reviews": {"5": {}}}, d, am) == []
    three = analyst.merge({"matches": {}, "reviews": {"5": {"why": "Красная карточка"}, "99": {"why": "нет такого"}}, "lessons": ["раз"]}, {}, d, am, {"5"})
    four = clean(analyst.merge({"matches": {}}, three, d, am + 1, {"5"}))
    assert four["reviews"] == {"5": {"why": "Красная карточка", "at": am}} and four["lessons"] == ["раз"]
    assert clean({"matches": {}, "reviews": {"x": {"why": "a"}, "1": 5}, "lessons": [1, "", "ок"]})["lessons"] == ["ок"]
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
