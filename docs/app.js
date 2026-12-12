/* Value — Telegram Mini App для ставок на misli.az */
"use strict";
const tg = window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData !== undefined ? window.Telegram.WebApp : null;
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const H = 3600e3;
const CUR = "₼";
const DEFAULTS = { bank: 100, kellyFrac: 0.25, maxPct: 3, minEv: 2, dayLossLimit: 0, stopAfter: 3, notifyNote: true };
const S = { data: null, claude: { matches: {} }, results: {}, history: { picks: [] }, stats: { days: {} }, tab: "today", day: null, league: "all",
  settings: { ...DEFAULTS }, bets: [], openMatch: null };

/* ---------- хранилище: облако Telegram (личное) или память браузера ---------- */
const useCloud = !!(tg && tg.CloudStorage && tg.isVersionAtLeast && tg.isVersionAtLeast("6.9"));
const Store = {
  get(keys) {
    if (!useCloud) return Promise.resolve(Object.fromEntries(keys.map((k) => [k, localStorage.getItem("va_" + k)])));
    return new Promise((res, rej) => tg.CloudStorage.getItems(keys, (err, v) => (err ? rej(err) : res(v || {}))));
  },
  set(k, v) {
    if (!useCloud) { localStorage.setItem("va_" + k, v); return Promise.resolve(); }
    return new Promise((res, rej) => tg.CloudStorage.setItem(k, v, (err) => (err ? rej(err) : res())));
  },
  remove(keys) {
    if (!keys.length) return Promise.resolve();
    if (!useCloud) { keys.forEach((k) => localStorage.removeItem("va_" + k)); return Promise.resolve(); }
    return new Promise((res) => tg.CloudStorage.removeItems(keys, () => res()));
  },
};
let oldChunks = 0;
async function loadUser() {
  try {
    const base = await Store.get(["settings", "bets_n"]);
    try { S.settings = { ...DEFAULTS, ...JSON.parse(base.settings || "{}") }; } catch (e) { /* по умолчанию */ }
    const n = parseInt(base.bets_n || "0", 10) || 0;
    oldChunks = n;
    if (n) {
      const keys = Array.from({ length: n }, (_, i) => "bets_" + i);
      const parts = await Store.get(keys);
      S.bets = [];
      for (const k of keys) {
        if (!parts[k]) throw new Error("нет части журнала " + k);
        S.bets.push(...JSON.parse(parts[k]));
      }
    }
  } catch (e) {
    S.loadFailed = true; // не перезаписываем журнал, пока не прочитали его целиком
  }
}
const saveSettings = () => Store.set("settings", JSON.stringify(S.settings)).catch(() => toast("Настройки не сохранились"));
async function writeBets() {
  if (S.loadFailed) { toast("Журнал не загрузился — сохранение отключено. Перезапусти приложение."); return false; }
  if (S.userLoading) { toast("Журнал ещё загружается — попробуй через секунду"); return false; }
  const chunks = [];
  let cur = [];
  for (const b of S.bets) {
    cur.push(b);
    if (JSON.stringify(cur).length > 3800) { cur.pop(); chunks.push(cur); cur = [b]; }
  }
  if (cur.length) chunks.push(cur);
  try {
    for (let i = 0; i < chunks.length; i++) await Store.set("bets_" + i, JSON.stringify(chunks[i]));
    await Store.set("bets_n", String(chunks.length));
    const extra = [];
    for (let i = chunks.length; i < oldChunks; i++) extra.push("bets_" + i);
    await Store.remove(extra);
    oldChunks = chunks.length;
    return true;
  } catch (e) {
    toast("Не сохранилось — проверь интернет");
    return false;
  }
}
let saveQ = Promise.resolve(true);
const saveBets = () => (saveQ = saveQ.then(writeBets, writeBets)); // строго по очереди
const safeUrl = (u) => { try { const x = new URL(u); return x.protocol === "https:" ? x.href : null; } catch (e) { return null; } };

/* ---------- время (по Баку) ---------- */
const tz = () => (S.data ? S.data.tz : 4);
const loc = (ms) => new Date(ms + tz() * H);
const pad = (n) => String(n).padStart(2, "0");
const hm = (ms) => { const d = loc(ms); return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()); };
const dayKey = (ms) => loc(ms).toISOString().slice(0, 10);
const WD = ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"];
const MON = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const dmy = (ms) => { const d = loc(ms); return d.getUTCDate() + " " + MON[d.getUTCMonth()]; };
function rel(ms) {
  const d = ms - Date.now();
  if (d < 0) return "уже начался";
  const h = Math.floor(d / H), m = Math.floor((d % H) / 60000);
  return "через " + (h ? h + " ч " : "") + m + " мин";
}
function ago(ms) {
  const m = Math.round((Date.now() - ms) / 60000);
  if (m < 1) return "только что";
  if (m < 60) return m + " мин назад";
  return Math.floor(m / 60) + " ч " + (m % 60) + " мин назад";
}

/* ---------- математика ставок ---------- */
const pc = (x, d = 0) => (x * 100).toFixed(d) + "%";
const money = (x) => (Math.abs(x) >= 100 ? Math.round(x) : Math.round(x * 10) / 10) + " " + CUR;
function settled() { return S.bets.filter((b) => b.status !== "open"); }
function profitOf(b) { return b.status === "won" ? b.stake * (b.odds - 1) : b.status === "lost" ? -b.stake : 0; }
function bankNow() { return S.settings.bank + settled().reduce((a, b) => a + profitOf(b), 0); }
function stopState() {
  const today = dayKey(Date.now());
  const sett = settled().filter((b) => b.status !== "void").sort((a, b) => (a.settledAt || 0) - (b.settledAt || 0));
  const todayNet = sett.filter((b) => dayKey(b.settledAt || b.placedAt) === today).reduce((a, b) => a + profitOf(b), 0);
  if (S.settings.dayLossLimit > 0 && -todayNet >= S.settings.dayLossLimit)
    return `Дневной лимит проигрыша (${money(S.settings.dayLossLimit)}) достигнут. На сегодня всё — завтра будет новый день.`;
  const n = S.settings.stopAfter;
  if (n > 0 && sett.length >= n) {
    const last = sett.slice(-n);
    if (last.every((b) => b.status === "lost") && dayKey(last[n - 1].settledAt || 0) === today)
      return `${n} проигрыша подряд. Сделай паузу до завтра — догонять проигрыш самая дорогая ошибка.`;
  }
  return null;
}
function stakeFor(p, odds) {
  if (stopState()) return 0;
  const k = (p * odds - 1) / (odds - 1);
  if (k <= 0) return 0;
  const frac = Math.min(k * S.settings.kellyFrac, S.settings.maxPct / 100);
  const bank = bankNow();
  const st = bank * frac;
  return bank >= 100 ? Math.max(1, Math.round(st)) : Math.round(st * 10) / 10;
}
function settle(market, outcome, line, gh, ga) {
  if (gh == null || ga == null) return null;
  const r = gh > ga ? "1" : ga > gh ? "2" : "X";
  if (market === "1x2") return outcome === r ? "won" : "lost";
  if (market === "dc") return outcome.includes(r) ? "won" : "lost";
  if (market === "ou") { const t = gh + ga; if (t === line) return "void"; return (t > line) === (outcome === "O") ? "won" : "lost"; }
  if (market === "btts") return ((gh > 0 && ga > 0) === (outcome === "Y")) ? "won" : "lost";
  return null;
}
const stars = (c) => `<span class="stars">${"★".repeat(c)}<em>${"★".repeat(3 - c)}</em></span>`;
const STOP_IC = '<svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M7.5 12h9"/></svg>';
const mbsText = (n) => `одиночной нельзя — экспресс от ${n}`;
const claudeOf = (m) => (S.claude.matches || {})[String(m.id)];
function claudeChip(m) {
  const c = claudeOf(m);
  if (!c) return "";
  if (c.verdict === "bet") return `<span class="chip b">Claude: за</span>`;
  if (c.verdict === "against") return `<span class="chip n">Claude: против</span>`;
  return `<span class="chip a">Claude: пропустить</span>`;
}

/* ---------- загрузка данных ---------- */
async function getJSON(u, fallback) {
  try { const r = await fetch(u + "?t=" + Date.now(), { cache: "no-store" }); if (!r.ok) throw 0; return await r.json(); }
  catch (e) { return fallback; }
}
async function loadData() {
  const [d, c, r, h, st] = await Promise.all([getJSON("data/matches.json", null), getJSON("data/claude.json", { matches: {} }),
    getJSON("data/results.json", {}), getJSON("data/history.json", { picks: [] }), getJSON("data/stats.json", { days: {} })]);
  if (d) S.data = d;
  S.claude = c || { matches: {} }; S.results = r || {}; S.history = h || { picks: [] }; S.stats = st || { days: {} };
  try { if (d) localStorage.setItem("va_cache", JSON.stringify({ d, c, r, h, st })); } catch (e) { /* место кончилось */ }
  if (!S.userLoading) autoSettle();
}
function loadCached() {
  try {
    const x = JSON.parse(localStorage.getItem("va_cache") || "null");
    if (x && x.d) { S.data = x.d; S.claude = x.c || { matches: {} }; S.results = x.r || {}; S.history = x.h || { picks: [] }; S.stats = x.st || { days: {} }; return true; }
  } catch (e) { /* нет кэша */ }
  return false;
}
function autoSettle() {
  let changed = false;
  const byId = Object.fromEntries((S.data ? S.data.matches : []).map((m) => [String(m.id), m]));
  for (const b of S.bets) {
    if (b.status !== "open" || !b.mid) continue;
    const m = byId[String(b.mid)];
    if (m && m.kickoff > Date.now()) {
      const mk = m.markets.find((x) => x.key === b.market && (x.line ?? null) === (b.line ?? null));
      const o = mk && mk.outcomes.find((x) => x.key === b.outcome);
      if (o && o.odds !== b.closeOdds) { b.closeOdds = o.odds; changed = true; }
    }
    const r = S.results[String(b.mid)];
    if (r) {
      const res = ["PST", "CANC", "ABD", "AWD", "WO"].includes(r.status) ? "void" : settle(b.market, b.outcome, b.line, r.gh, r.ga);
      if (res) { b.status = res; b.score = `${r.gh}:${r.ga}`; b.settledAt = Date.now(); b.auto = true; changed = true; }
    }
  }
  if (changed) saveBets();
}

/* ---------- общие куски ---------- */
function picks(maxH = 36) {
  if (!S.data) return [];
  const now = Date.now();
  return S.data.matches.filter((m) => m.pick && m.kickoff > now && m.kickoff - now < maxH * H && m.pick.ev * 100 >= S.settings.minEv)
    .sort((a, b) => score(b) - score(a));
}
function score(m) {
  const c = claudeOf(m);
  const bonus = c ? (c.verdict === "bet" ? 1.25 : 0.7) : 1;
  return m.pick.ev * m.pick.confidence * bonus;
}
function pickCard(m) {
  const p = m.pick;
  const st = stakeFor(p.p, p.odds);
  const lu = m.apif && m.apif.lineups;
  return `<button class="pick c${p.confidence}" data-open="${esc(m.id)}" type="button">
    <div class="meta"><span>${esc(m.league_name)}</span><span class="num">${dmy(m.kickoff)} · ${hm(m.kickoff)}</span></div>
    <div class="teams">${esc(m.home)}<i>—</i>${esc(m.away)}</div>
    <div class="bet-row"><div class="bet-label">${esc(p.label)}<small>${esc(p.market_name)}</small></div>
      <div class="odd-col"><div class="odd-box">${p.odds.toFixed(2)}</div><div class="stake-s num${st ? "" : " off"}">${st ? money(st) : "пауза"}</div></div></div>
    <div class="chips"><span class="chip v">+${(p.ev * 100).toFixed(1)}% перевес</span>${claudeChip(m)}<span class="chip">уверенность ${stars(p.confidence)}</span>
      ${m.mbs > 1 ? `<span class="chip a">${mbsText(m.mbs)}</span>` : ""}
      ${lu ? `<span class="chip v">составы ✓</span>` : ""}</div>
  </button>`;
}
function statusLine() {
  const d = S.data;
  if (!d) { $("#updated").textContent = "нет данных"; return; }
  const age = Date.now() - d.generated_at;
  const dot = $(".dot");
  dot.className = "dot" + (!d.status.misli.ok || age > 3 * H ? " bad" : age > 75 * 60e3 ? " warn" : "");
  $("#updated").textContent = "обновлено " + ago(d.generated_at);
  $("#bankPill").textContent = money(bankNow());
}

/* ---------- вкладка «Сегодня» ---------- */
function viewToday() {
  if (!S.data) return emptyData();
  const stop = stopState();
  const list = picks();
  let h = "";
  if (S.loadFailed) h += `<div class="banner stop">${STOP_IC}<span>Не удалось загрузить твой журнал ставок из облака Telegram. Чтобы ничего не потерять, запись отключена — закрой и открой приложение.</span></div>`;
  if (stop) h += `<div class="banner stop">${STOP_IC}<span>${esc(stop)}</span></div>`;
  if (!S.settings.bankSet) h += `<button class="banner warn bank-ask" data-tab="more" type="button"><b>Укажи свой банк →</b><br>Это сумма, которую готов выделить на ставки. От неё зависит размер каждой ставки. Пока считаю от 100 ${CUR}.</button>`;
  if (!S.data.status.misli.ok) h += `<div class="banner warn">misli.az сейчас не отвечает — показываю последние сохранённые коэффициенты. Перед ставкой сверь их на сайте.</div>`;
  h += `<div class="h"><b>Лучшие ставки</b><span>ближайшие 36 часов</span></div>
    <p class="hint">Перевес — на сколько % misli платит больше честной цены. Под коэффициентом — сколько ставить. ★ — уверенность в расчёте (из 3).</p>`;
  h += list.length ? list.slice(0, 12).map(pickCard).join("") :
    `<div class="empty"><b>Value-ставок пока нет</b>Это нормально. Ставить без перевеса — значит дарить букмекеру маржу. Загляни позже или включи уведомления в боте.</div>`;

  const combo = list.filter((m) => m.pick.p >= 0.4).slice(0, 3);
  if (combo.length >= 2) {
    const odds = combo.reduce((a, m) => a * m.pick.odds, 1), p = combo.reduce((a, m) => a * m.pick.p, 1);
    const ev = p * odds - 1, st = stakeFor(p, odds);
    h += `<div class="h"><b>Экспресс из value</b><span>если матч нельзя одиночной</span></div><div class="combo">
      ${combo.map((m) => `<div class="combo-row"><span>${esc(m.home)} — ${esc(m.away)}<br><small class="muted">${esc(m.pick.label)}</small></span><b class="num">${m.pick.odds.toFixed(2)}</b></div>`).join("")}
      <div class="combo-total"><span>Итого <span class="num">${odds.toFixed(2)}</span> · шанс ${pc(p)}</span><span class="chip v">+${(ev * 100).toFixed(1)}%</span></div>
      <p class="muted" style="margin:8px 0 0">Экспресс рискованнее одиночных: проигрыш любого события = проигрыш всего купона. Ставка ${st ? money(st) : "—"}.</p></div>`;
  }

  const now = Date.now(), today = dayKey(now);
  const top = S.data.matches.filter((m) => dayKey(m.kickoff) === today && m.kickoff > now && ["epl", "laliga", "seriea", "bundesliga", "ligue1", "ucl", "uel", "azerbaijan"].includes(m.league)).slice(0, 8);
  if (top.length) h += `<div class="h"><b>Главные матчи дня</b><span>${top.length}</span></div>` + top.map(matchRow).join("");
  h += weekStats() + trackRecord();
  return h;
}
function weekStats() {
  const days = S.stats.days || {}, now = Date.now(), rows = [];
  for (let i = 0; i < 7; i++) { const t = now - i * 24 * H; rows.push([t, days[dayKey(t)]]); }
  const have = rows.filter(([, d]) => d && d.compared.length);
  const head = '<div class="h"><b>Как часто бывают ставки</b><span>последние 7 дней</span></div>';
  if (!have.length) return head + '<div class="banner info">Начинаю считать. Первые цифры появятся после ближайшего обновления.</div>';
  const n = new Set(have.flatMap(([, d]) => d.picks)).size;
  const best = Math.max(...have.map(([, d]) => d.best.ev));
  const sg = (x) => (x > 0 ? "+" : "") + pc(x, 1), cl = (x) => (x > 0 ? "pos" : "negc");
  return head + `<div class="stats"><div class="stat"><small>Ставок</small><b>${n}</b></div>
    <div class="stat"><small>Лучший</small><b class="${cl(best)}">${sg(best)}</b></div>
    <div class="stat"><small>Дней</small><b>${have.length} из 7</b></div></div>
    <div class="card wk">${rows.filter(([t, d]) => d || dayKey(t) > Object.keys(days).sort()[0]).map(([t, d]) => !d || !d.compared.length
      ? `<div class="wk-r"><b>${dmy(t)}</b><span class="muted">сравнений не было</span><i></i></div>`
      : `<div class="wk-r"><b>${dmy(t)}</b><span>${esc(d.best.home)} — ${esc(d.best.away)}<small>${esc(d.best.label)} · ${d.best.odds.toFixed(2)} · матчей: ${d.compared.length} · ставок: ${d.picks.length}</small></span><i class="${cl(d.best.ev)}">${sg(d.best.ev)}</i></div>`).join("")}</div>
    <p class="muted">Справа — лучший перевес за день. Минус значит, что даже лучший коэффициент misli был хуже честного. Ставкой считаю перевес от ${pc(S.data.settings.min_ev)}.${have.length < 7 ? " Выводы делай, когда наберётся 7 дней." : ""}</p>`;
}
function trackRecord() {
  const s = S.history.picks.filter((x) => x.result && x.result !== "void");
  if (s.length < 5) return `<div class="h"><b>Точность приложения</b></div><div class="banner info">Пока мало рассчитанных рекомендаций (${s.length}). Статистика появится после первых 5 — всё честно, ничего не прячем.</div>`;
  const pr = s.reduce((a, x) => a + (x.profit || 0), 0), won = s.filter((x) => x.result === "won").length;
  const clv = s.filter((x) => x.odds_close).map((x) => x.odds_first / x.odds_close - 1);
  const avgClv = clv.length ? clv.reduce((a, b) => a + b, 0) / clv.length : 0;
  return `<div class="h"><b>Точность приложения</b><span>если ставить по 1 ${CUR} на каждую из ${s.length}</span></div>
    <div class="stats"><div class="stat"><small>Прибыль</small><b class="${pr >= 0 ? "pos" : "negc"}">${pr >= 0 ? "+" : ""}${pr.toFixed(1)}</b></div>
    <div class="stat"><small>ROI</small><b class="${pr >= 0 ? "pos" : "negc"}">${pc(pr / s.length, 1)}</b></div>
    <div class="stat"><small>Зашло</small><b>${pc(won / s.length)}</b></div></div>
    <p class="muted">Лучше закрытия (CLV) — брали ли мы коэффициент выше, чем он был перед стартом: <b class="${avgClv >= 0 ? "pos" : "negc"}">${avgClv >= 0 ? "+" : ""}${pc(avgClv, 1)}</b>. Плюсовой CLV на дистанции — главный признак, что метод работает.</p>`;
}
function emptyData() {
  return `<div class="empty"><b>Данных пока нет</b>Первое обновление появится в течение 30 минут после запуска (см. инструкцию, шаг 4).</div>`;
}

/* ---------- вкладка «Матчи» ---------- */
function matchRow(m) {
  const mk = m.markets.find((x) => x.key === "1x2");
  const cells = mk ? mk.outcomes.map((o) => {
    const v = !m.line_old && o.ev != null && o.ev * 100 >= S.settings.minEv && o.ev <= 0.3;
    return `<div class="o${v ? " v" : ""}">${o.odds.toFixed(2)}<small>${o.key === "X" ? "X" : o.key === "1" ? "П1" : "П2"}${v ? " +" + Math.round(o.ev * 100) + "%" : ""}</small></div>`;
  }).join("") : "";
  return `<button class="row" data-open="${esc(m.id)}" type="button"><div class="t">${hm(m.kickoff)}</div>
    <div class="tm"><span>${esc(m.home)}</span><span>${esc(m.away)}</span></div><div class="odds3">${cells}</div></button>`;
}
function viewMatches() {
  if (!S.data) return emptyData();
  const now = Date.now();
  const ms = S.data.matches.filter((m) => m.kickoff > now);
  const days = [];
  for (let i = 0; i < 7; i++) {
    const k = dayKey(now + i * 24 * H);
    const list = ms.filter((m) => dayKey(m.kickoff) === k);
    days.push({ k, ms: now + i * 24 * H, n: list.length, v: list.some((m) => m.pick) });
  }
  if (!S.day || !days.find((d) => d.k === S.day)) S.day = (days.find((d) => d.n) || days[0]).k;
  const dayList = ms.filter((m) => dayKey(m.kickoff) === S.day);
  const lgKeys = [...new Set(dayList.map((m) => m.league))];
  if (S.league !== "all" && S.league !== "value" && !lgKeys.includes(S.league)) S.league = "all";
  const shown = dayList.filter((m) => S.league === "all" || (S.league === "value" ? m.pick : m.league === S.league));
  let h = `<div class="days">${days.map((d) => {
    const x = loc(d.ms);
    return `<button class="day${d.k === S.day ? " on" : ""}" data-day="${d.k}" type="button"><small>${WD[x.getUTCDay()]}</small><b>${x.getUTCDate()}</b><i>${d.n}${d.v ? '<span class="vdot"></span>' : ""}</i></button>`;
  }).join("")}</div>`;
  const names = Object.fromEntries(S.data.leagues.map((l) => [l.key, l.name]));
  h += `<div class="lgs"><button class="lg${S.league === "all" ? " on" : ""}" data-lg="all" type="button">Все</button>
    <button class="lg${S.league === "value" ? " on" : ""}" data-lg="value" type="button">Только value</button>
    ${lgKeys.map((k) => `<button class="lg${S.league === k ? " on" : ""}" data-lg="${esc(k)}" type="button">${esc(names[k] || k)}</button>`).join("")}</div>`;
  if (!shown.length) return h + `<div class="empty" style="margin-top:14px"><b>Нет матчей</b>Выбери другой день или лигу.</div>`;
  const groups = {};
  shown.forEach((m) => (groups[m.league_name] = groups[m.league_name] || []).push(m));
  for (const [name, list] of Object.entries(groups)) h += `<div class="league-h">${esc(name)}</div>` + list.map(matchRow).join("");
  return h;
}

/* ---------- детальная страница матча ---------- */
function form(s) { return `<span class="form">${esc(s || "—").split("").map((c) => `<span class="${c}">${c}</span>`).join("")}</span>`; }
function sourcesTable(m) {
  const mk = m.markets.find((x) => x.key === "1x2");
  if (!mk) return "";
  const c = claudeOf(m);
  const rows = [];
  const o = (k) => mk.outcomes.find((x) => x.key === k) || {};
  const add = (name, getter) => {
    const vals = ["1", "X", "2"].map((k) => getter(o(k), k));
    if (vals.some((v) => v != null)) rows.push([name, vals]);
  };
  add(o("1").src ? "Честная · " + o("1").src : "Честная линия", (x) => x.fair_p);
  add("Рынок (медиана)", (x) => x.market_p);
  add("misli.az без маржи", (x) => x.misli_p);
  add("Модель API-Football", (x) => x.apif_p);
  if (c && c.p) add("Claude", (x, k) => c.p[k]);
  const pk = m.pick && m.pick.market === "1x2" ? m.pick.outcome : null;
  return `<details class="card fold"><summary><h3>Какой шанс даёт каждый источник</h3></summary><table class="src"><tr><th>Источник</th><th>П1</th><th>X</th><th>П2</th></tr>
    ${rows.map(([n, v]) => `<tr><td>${esc(n)}</td>${v.map((x, i) => `<td${pk === ["1", "X", "2"][i] ? ' style="color:var(--val)"' : ""}>${x == null ? "—" : pc(x)}<div class="bar"><i style="width:${x == null ? 0 : x * 100}%;${pk === ["1", "X", "2"][i] ? "background:var(--val)" : ""}"></i></div></td>`).join("")}</tr>`).join("")}
    </table><p class="muted" style="margin:10px 0 0">Наценка misli на этот рынок: ${pc(mk.margin || 0, 1)}. Чем она больше, тем реже бывает выгодная ставка.</p></details>`;
}
function marketsCard(m) {
  return `<details class="card fold"><summary><h3>Все рынки misli.az — подробный расчёт</h3></summary>${m.markets.map((mk) => `<div class="mk"><div class="mk-h"><span>${esc(mk.name)}</span><span>наценка ${pc(mk.margin || 0, 1)}</span></div>
    <div class="mk-o">${mk.outcomes.map((o) => {
      const cls = o.ev == null || m.line_old ? "" : o.ev * 100 >= S.settings.minEv && o.ev <= 0.3 ? " v" : o.ev < 0 ? " ng" : "";
      return `<div class="mo${cls}"><div class="l">${esc(o.label)}</div><div class="od">${o.odds.toFixed(2)}</div>
        <div class="ev">${o.ev == null ? "нет линии" : "честный " + o.fair_odds.toFixed(2) + " · " + (o.ev >= 0 ? "+" : "") + (o.ev * 100).toFixed(1) + "%"}</div></div>`;
    }).join("")}</div></div>`).join("")}</details>`;
}
function claudeCard(m) {
  const c = claudeOf(m);
  if (!c) return `<div class="card claude"><h3>Мнение Claude</h3><p class="muted" style="margin:0">Разбора пока нет. Утром Claude разбирает до 5 громких матчей, а с 14:00 до 23:00 раз в час — новые ставки.</p></div>`;
  const v = { bet: "Ставить", against: "Против", skip: "Пропустить" }[c.verdict] || c.verdict;
  return `<div class="card claude"><h3>Мнение Claude${c.model ? " · " + esc(c.model) : ""}</h3>
    <div class="verdict"><div class="big">${esc(v)}${c.pick ? ": " + esc(c.pick) : ""}</div>${c.confidence ? stars(Math.max(1, Math.min(3, c.confidence))) : ""}</div>
    ${c.summary ? `<p class="prose" style="margin:10px 0 0">${esc(c.summary)}</p>` : ""}
    ${c.points && c.points.length ? `<ul class="reasons">${c.points.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${c.sources && c.sources.length ? `<ul class="src-links">${c.sources.map((s) => { const u = safeUrl(s.url); return u ? `<li>↗ <a href="${esc(u)}" data-link="${esc(u)}" rel="noopener noreferrer">${esc(s.title || u)}</a></li>` : `<li class="muted">${esc(s.title || "")}</li>`; }).join("")}</ul>` : ""}
    ${c.at || S.claude.generated_at ? `<p class="muted" style="margin:8px 0 0">Разбор от ${dmy(c.at || S.claude.generated_at)} ${hm(c.at || S.claude.generated_at)}</p>` : ""}</div>`;
}
function detail(m) {
  const p = m.pick;
  const a = m.apif || {};
  const pr = a.pred;
  let h = `<div class="d-head"><div class="lg-n">${esc(m.league_name)}</div>
    <div class="d-teams"><b>${esc(m.home)}</b><span class="vs">${hm(m.kickoff)}</span><b>${esc(m.away)}</b></div>
    <div class="cd">${dmy(m.kickoff)} · ${rel(m.kickoff)}${m.mbs > 1 ? " · " + mbsText(m.mbs) : ""}</div>
    ${m.home_az && m.home_az !== m.home ? `<div class="muted" style="margin-top:4px">на misli.az: ${esc(m.home_az)} — ${esc(m.away_az)}</div>` : ""}</div>`;
  if (p) {
    const st = stakeFor(p.p, p.odds);
    h += `<div class="card"><h3>Рекомендация</h3><div class="verdict"><div class="big">${esc(p.label)}</div><div class="odd-box">${p.odds.toFixed(2)}</div></div>
      <div class="chips"><span class="chip v">+${(p.ev * 100).toFixed(1)}% перевес</span><span class="chip">шанс ${pc(p.p)}</span><span class="chip">${stars(p.confidence)}</span>${claudeChip(m)}</div>
      <ul class="reasons">${p.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      <div class="stake"><div><small>Сколько ставить (осторожный расчёт, не больше ${S.settings.maxPct}% банка)</small><b>${st ? money(st) : "0 — пауза"}</b></div>
        <div style="text-align:right"><small>если зайдёт</small><b class="pos">+${money(st * (p.odds - 1))}</b></div></div>
      <div class="btns"><button class="btn pri" data-place="${esc(m.id)}" type="button">Я поставил</button><button class="btn" data-misli type="button">Открыть misli.az</button></div></div>`;
  } else {
    h += `<div class="banner info">${m.has_fair && m.line_old ? `Честную линию проверяли ${Math.floor(m.sharp_age_min / 60)} ч назад — по ней ставку не советую, перевес может быть ложным. Свежая линия обычно приходит за 2 часа до матча.` : m.has_fair ? "Сейчас misli не даёт коэффициент выше честного — value нет. Лучше пропустить или дождаться движения линии." : "По этой лиге нет линии Pinnacle, поэтому перевес не считаем. Ниже — коэффициенты и мнение моделей."}</div>`;
  }
  h += claudeCard(m) + sourcesTable(m) + marketsCard(m);
  if (pr) {
    h += `<div class="card"><h3>Форма и статистика</h3>
      <table class="src"><tr><th></th><th>${esc(m.home)}</th><th>${esc(m.away)}</th></tr>
      <tr><td>Форма</td><td>${form(pr.form && pr.form.home)}</td><td>${form(pr.form && pr.form.away)}</td></tr>
      ${pr.last5 ? `<tr><td>Голы за/пропущ. (5 игр)</td><td>${esc(pr.last5.home.gf ?? "—")} / ${esc(pr.last5.home.ga ?? "—")}</td><td>${esc(pr.last5.away.gf ?? "—")} / ${esc(pr.last5.away.ga ?? "—")}</td></tr>` : ""}
      ${Object.entries(pr.comparison || {}).slice(0, 5).map(([k, v]) => `<tr><td>${esc({ form: "Сила формы", att: "Атака", def: "Защита", poisson_distribution: "Пуассон", h2h: "Личные встречи", goals: "Голы", total: "Итого" }[k] || k)}</td><td>${esc(v.home)}</td><td>${esc(v.away)}</td></tr>`).join("")}
      </table>${pr.advice ? `<p class="muted" style="margin:10px 0 0">Совет API-Football: «${esc(pr.advice)}»</p>` : ""}
      ${pr.h2h && pr.h2h.length ? `<p class="muted" style="margin:8px 0 0">Личные встречи: ${pr.h2h.map((x) => `${esc(x.home)} ${esc(x.gh)}:${esc(x.ga)} ${esc(x.away)}`).join(" · ")}</p>` : ""}</div>`;
  }
  if (a.injuries && a.injuries.length) {
    h += `<div class="card"><h3>Травмы и дисквалификации</h3><ul class="reasons">${a.injuries.map((i) => `<li><b>${esc(i.player)}</b> · ${esc(i.team)} — ${esc(i.reason || i.type || "")}</li>`).join("")}</ul></div>`;
  }
  if (a.lineups) {
    h += `<div class="card"><h3>Составы ✓</h3><div class="lineups">${a.lineups.map((t) => `<div><h4>${esc(t.team)}</h4><small>${esc(t.formation || "")}${t.coach ? " · " + esc(t.coach) : ""}</small>
      <ol>${t.xi.map((p) => `<li>${esc(p.n)}</li>`).join("")}</ol></div>`).join("")}</div></div>`;
  } else if (a.fid) {
    h += `<div class="banner info">Составы появятся примерно за час до матча — пришлю уведомление, если по матчу есть рекомендация.</div>`;
  }
  return h;
}
function openMatch(id) {
  const m = S.data && S.data.matches.find((x) => String(x.id) === String(id));
  if (!m) return;
  S.openMatch = m;
  $("#sheetBody").innerHTML = detail(m);
  $("#sheet").classList.add("open");
  $("#sheet").scrollTop = 0;
  $("#sheet").setAttribute("aria-hidden", "false");
  if (tg) { tg.BackButton.show(); tg.HapticFeedback && tg.HapticFeedback.impactOccurred("light"); }
}
function closeSheet() {
  $("#sheet").classList.remove("open");
  $("#sheet").setAttribute("aria-hidden", "true");
  S.openMatch = null;
  if (tg) tg.BackButton.hide();
}

/* ---------- вкладка «Мои ставки» ---------- */
function bankChart() {
  const s = settled().slice().sort((a, b) => (a.settledAt || 0) - (b.settledAt || 0));
  if (s.length < 2) return "";
  let v = S.settings.bank;
  const pts = [v, ...s.map((b) => (v += profitOf(b)))];
  const min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1;
  const W = 600, Hh = 120;
  const d = pts.map((y, i) => `${(i / (pts.length - 1)) * W},${Hh - 8 - ((y - min) / span) * (Hh - 16)}`).join(" ");
  const up = pts[pts.length - 1] >= pts[0];
  return `<div class="card"><h3>Банк</h3><svg class="chart" viewBox="0 0 ${W} ${Hh}" preserveAspectRatio="none">
    <polyline points="${d}" fill="none" stroke="${up ? "#D4FF3A" : "#FF6B5E"}" stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg></div>`;
}
function viewBets() {
  const s = settled().filter((b) => b.status !== "void");
  const staked = s.reduce((a, b) => a + b.stake, 0), pr = s.reduce((a, b) => a + profitOf(b), 0);
  const won = s.filter((b) => b.status === "won").length;
  const clv = S.bets.filter((b) => b.closeOdds && b.mid).map((b) => b.odds / b.closeOdds - 1);
  let h = `<div class="stats"><div class="stat"><small>Банк</small><b>${money(bankNow())}</b></div>
    <div class="stat"><small>Прибыль</small><b class="${pr >= 0 ? "pos" : "negc"}">${pr >= 0 ? "+" : ""}${money(pr)}</b></div>
    <div class="stat"><small>Доходность</small><b class="${pr >= 0 ? "pos" : "negc"}">${staked ? pc(pr / staked, 1) : "—"}</b></div></div>
    <div class="stats" style="margin-top:8px"><div class="stat"><small>Ставок</small><b>${S.bets.length}</b></div>
    <div class="stat"><small>Зашло</small><b>${s.length ? pc(won / s.length) : "—"}</b></div>
    <div class="stat"><small>Лучше закрытия</small><b class="${clv.length && clv.reduce((a, b) => a + b, 0) >= 0 ? "pos" : "negc"}">${clv.length ? pc(clv.reduce((a, b) => a + b, 0) / clv.length, 1) : "—"}</b></div></div>`;
  h += `<p class="hint" style="margin-top:8px">Доходность — прибыль на каждый поставленный манат. «Лучше закрытия» — насколько твой коэффициент был выше, чем перед стартом матча. Плюс здесь значит, что метод работает, даже если по деньгам пока минус.</p>`;
  const stop = stopState();
  if (stop) h += `<div class="banner stop" style="margin-top:12px">${STOP_IC}<span>${esc(stop)}</span></div>`;
  h += `<div style="margin-top:12px">${bankChart()}</div>`;
  h += `<div class="h"><b>Журнал</b><button class="lg" data-add type="button">+ Добавить вручную</button></div>`;
  if (!S.bets.length) return h + `<div class="empty"><b>Ставок пока нет</b>Нажми «Я поставил» в рекомендации — ставка попадёт сюда и рассчитается сама после матча.</div>`;
  const list = S.bets.slice().sort((a, b) => (a.status === "open" ? 0 : 1) - (b.status === "open" ? 0 : 1) || b.placedAt - a.placedAt);
  h += list.map((b) => `<div class="bet"><div class="bet-top"><span>${esc(b.home ? b.home + " — " + b.away : b.label)}</span><span class="st ${b.status}">${{ open: "ждём", won: "выигрыш", lost: "проигрыш", void: "возврат" }[b.status]}</span></div>
    <div class="bet-sub">${b.home ? esc(b.label) + " · " : ""}<span class="num">${b.odds.toFixed(2)}</span> × ${money(b.stake)}${b.score ? " · счёт " + esc(b.score) : ""}${b.status !== "open" ? ` · <b class="${profitOf(b) >= 0 ? "pos" : "negc"}">${profitOf(b) >= 0 ? "+" : ""}${money(profitOf(b))}</b>` : ""}${b.closeOdds && b.status === "open" ? ` · сейчас ${b.closeOdds.toFixed(2)}` : ""}</div>
    ${b.status === "open" ? `<div class="bet-act"><button data-res="won" data-id="${esc(b.id)}" type="button">Выиграла</button><button data-res="lost" data-id="${esc(b.id)}" type="button">Проиграла</button><button data-res="void" data-id="${esc(b.id)}" type="button">Возврат</button><button data-del="${esc(b.id)}" type="button">✕</button></div>`
      : `<div class="bet-act"><button data-res="open" data-id="${esc(b.id)}" type="button">Вернуть в «ждём»</button><button data-del="${esc(b.id)}" type="button">Удалить</button></div>`}</div>`).join("");
  return h;
}

/* ---------- вкладка «Ещё» ---------- */
function seg(name, opts, cur) {
  return `<div class="seg">${opts.map(([v, l]) => `<button class="${v === cur ? "on" : ""}" data-set="${name}" data-val="${v}" type="button">${l}</button>`).join("")}</div>`;
}
function viewMore() {
  const st = S.settings, d = S.data;
  let h = "";
  h += `<div class="h" style="margin-top:4px"><b>Как это работает</b></div><div class="card prose">
    <p><b>Мы не угадываем победителя — мы ищем ошибку в цене.</b> Pinnacle — букмекер с самой точной линией в мире: его коэффициенты почти без наценки и быстро учитывают всё, что знают профессионалы. Убираем из них маржу и получаем «честную» вероятность.</p>
    <p>Если misli.az даёт коэффициент выше честного — это <b>value</b>. Например: честно 2.00, misli 2.20 → перевес +10%. Отдельная ставка может проиграть, но на дистанции такие ставки окупаются.</p>
    <p><b>Размер ставки</b> считается по формуле Келли (классическая формула размера ставки) с запасом прочности: чем больше перевес и шанс, тем больше ставка, но никогда не больше ${st.maxPct}% банка.</p>
    <p><b>Источники:</b> коэффициенты misli.az (каждые 30 мин), Pinnacle и рынок 30+ букмекеров (The Odds API), составы, травмы, форма и прогнозы (API-Football), разбор новостей и экспертов (Claude).</p>
    <p><b>MBS</b> — минимальное число событий в купоне на misli. Если у матча MBS 2, его можно поставить только в экспрессе вместе с другим матчем.</p>
    <p><b>Честно:</b> гарантий нет. Даже при перевесе бывают серии проигрышей. Ставь только то, что готов потерять.</p></div>`;
  h += `<div class="h"><b>Банк и размер ставки</b></div><div class="set">
    <div class="set-row"><label>Стартовый банк<small>сумма, которую не жалко потерять</small></label><input type="number" inputmode="decimal" data-num="bank" value="${st.bankSet ? st.bank : ""}" placeholder="100"></div>
    <div class="set-row"><label>Насколько смело ставить<small>⅛ — очень осторожно, ¼ — обычно, ½ — смело</small></label>${seg("kellyFrac", [[0.125, "⅛"], [0.25, "¼"], [0.5, "½"]], st.kellyFrac)}</div>
    <div class="set-row"><label>Максимум на ставку<small>% от банка</small></label>${seg("maxPct", [[1, "1%"], [2, "2%"], [3, "3%"], [5, "5%"]], st.maxPct)}</div>
    <div class="set-row"><label>Показывать перевес от</label>${seg("minEv", [[2, "2%"], [3, "3%"], [5, "5%"]], st.minEv)}</div></div>
    <div class="h"><b>Лимиты</b><span>чтобы не отыгрываться на эмоциях</span></div><div class="set">
    <div class="set-row"><label>Дневной лимит проигрыша<small>0 — без лимита</small></label><input type="number" inputmode="decimal" data-num="dayLossLimit" value="${st.dayLossLimit}"></div>
    <div class="set-row"><label>Стоп после проигрышей подряд</label>${seg("stopAfter", [[0, "выкл"], [3, "3"], [4, "4"], [5, "5"]], st.stopAfter)}</div></div>`;
  if (d) {
    const s = d.status, oa = s.oddsapi || {}, ap = s.apif || {};
    h += `<div class="h"><b>Источники данных</b></div><div class="set">
      <div class="set-row"><label>misli.az<small>${s.misli.ok ? "работает" : "не отвечает"}</small></label><span class="num">${s.misli.count} матчей</span></div>
      <div class="set-row"><label>The Odds API (Pinnacle)<small>осталось запросов в этом месяце</small></label><span class="num">${oa.remaining ?? "—"}</span></div>
      <div class="set-row"><label>API-Football<small>запросов сегодня</small></label><span class="num">${ap.used_today ?? 0}/${ap.limit ?? 90}</span></div>
      <div class="set-row"><label>Claude<small>последний разбор</small></label><span class="num">${S.claude.generated_at ? dmy(S.claude.generated_at) + " " + hm(S.claude.generated_at) : "—"}</span></div>
      <div class="set-row"><label>Telegram-уведомления</label><span>${s.telegram && s.telegram.configured ? "вкл" : "не настроены"}</span></div></div>`;
    if (d.errors && d.errors.length) h += `<details class="card"><summary class="muted">Технические сообщения (${d.errors.length})</summary><ul class="reasons">${d.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></details>`;
  }
  h += `<div class="btns"><button class="btn danger full" data-reset type="button">Удалить все мои ставки</button></div>
    <p class="muted" style="text-align:center;margin-top:16px">18+ · Ставки — это риск. Если игра перестала быть развлечением, сделай паузу.</p>`;
  return h;
}

/* ---------- модальные окна ---------- */
function modal(html) { $("#modalCard").innerHTML = html; $("#modal").classList.add("open"); $("#modal").setAttribute("aria-hidden", "false"); }
function closeModal() { $("#modal").classList.remove("open"); $("#modal").setAttribute("aria-hidden", "true"); }
function toast(t) { const el = $("#toast"); el.textContent = t; el.classList.add("on"); setTimeout(() => el.classList.remove("on"), 1800); }
function placeModal(m) {
  const p = m.pick;
  modal(`<h2>Записать ставку</h2><p class="muted" style="margin:-6px 0 12px">${esc(m.home)} — ${esc(m.away)} · ${esc(p.label)}</p>
    <div class="two"><div class="field"><label>Коэффициент на misli</label><input class="num" id="fOdds" type="number" step="0.01" inputmode="decimal" value="${p.odds}"></div>
    <div class="field"><label>Сумма, ${CUR}</label><input class="num" id="fStake" type="number" step="0.1" inputmode="decimal" value="${stakeFor(p.p, p.odds) || ""}"></div></div>
    <div class="btns"><button class="btn" data-close type="button">Отмена</button><button class="btn pri" data-save="${esc(m.id)}" type="button">Сохранить</button></div>`);
}
function manualModal() {
  modal(`<h2>Своя ставка</h2><div class="field"><label>Что поставил</label><input id="fLabel" placeholder="Например: Карабах П1 + ТБ 2.5"></div>
    <div class="two"><div class="field"><label>Коэффициент</label><input class="num" id="fOdds" type="number" step="0.01" inputmode="decimal"></div>
    <div class="field"><label>Сумма, ${CUR}</label><input class="num" id="fStake" type="number" step="0.1" inputmode="decimal"></div></div>
    <div class="btns"><button class="btn" data-close type="button">Отмена</button><button class="btn pri" data-save="manual" type="button">Сохранить</button></div>`);
}

/* ---------- рендер и события ---------- */
const TITLES = { today: "Сегодня", matches: "Матчи", bets: "Мои ставки", more: "Настройки" };
function render() {
  $("#topTitle").textContent = S.tab === "today" ? "Сегодня, " + dmy(Date.now()) : TITLES[S.tab];
  const v = { today: viewToday, matches: viewMatches, bets: viewBets, more: viewMore }[S.tab]();
  $("#view").innerHTML = v;
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === S.tab));
  statusLine();
  if (S.openMatch) $("#sheetBody").innerHTML = detail(S.openMatch);
}
document.addEventListener("click", async (e) => {
  const t = e.target.closest("button, a");
  if (!t) return;
  const ds = t.dataset;
  if (ds.tab) { S.tab = ds.tab; window.scrollTo(0, 0); render(); return; }
  if (ds.open) { openMatch(ds.open); return; }
  if (ds.day) { S.day = ds.day; render(); return; }
  if (ds.lg) { S.league = ds.lg; render(); return; }
  if (ds.place) { placeModal(S.openMatch); return; }
  if (ds.close !== undefined) { closeModal(); return; }
  if (ds.add !== undefined) { manualModal(); return; }
  if (ds.misli !== undefined) { const u = "https://www.misli.az/idman-novleri/futbol"; tg ? tg.openLink(u) : window.open(u, "_blank"); return; }
  if (ds.link) { e.preventDefault(); const u = safeUrl(ds.link); if (u) { tg ? tg.openLink(u) : window.open(u, "_blank", "noopener"); } return; }
  if (ds.save) {
    const odds = parseFloat($("#fOdds").value), stake = parseFloat($("#fStake").value);
    if (!(odds > 1) || !(stake > 0)) { toast("Проверь коэффициент и сумму"); return; }
    const id = Date.now().toString(36);
    if (ds.save === "manual") {
      const label = $("#fLabel").value.trim() || "Своя ставка";
      S.bets.push({ id, label, odds, stake, status: "open", placedAt: Date.now() });
    } else {
      const m = S.openMatch, p = m.pick;
      S.bets.push({ id, mid: m.id, home: m.home, away: m.away, league: m.league_name, kickoff: m.kickoff, market: p.market, line: p.line ?? null,
        outcome: p.outcome, label: p.label, odds, stake, fairP: p.p, status: "open", placedAt: Date.now() });
    }
    const ok = await saveBets(); closeModal(); if (ok) toast("Ставка записана"); tg && tg.HapticFeedback && tg.HapticFeedback.notificationOccurred("success"); render(); return;
  }
  if (ds.res) {
    const b = S.bets.find((x) => x.id === ds.id);
    if (b) { b.status = ds.res; b.settledAt = ds.res === "open" ? null : Date.now(); b.auto = false; await saveBets(); render(); }
    return;
  }
  if (ds.del) {
    const ok = await confirmAsk("Удалить эту ставку из журнала?");
    if (ok) { S.bets = S.bets.filter((x) => x.id !== ds.del); await saveBets(); render(); }
    return;
  }
  if (ds.set) { S.settings[ds.set] = parseFloat(ds.val); await saveSettings(); render(); return; }
  if (ds.reset !== undefined) {
    const ok = await confirmAsk("Удалить все ставки из журнала? Это нельзя отменить.");
    if (ok) { S.bets = []; await saveBets(); render(); toast("Журнал очищен"); }
  }
});
document.addEventListener("change", async (e) => {
  const k = e.target.dataset && e.target.dataset.num;
  if (!k) return;
  const v = parseFloat(e.target.value);
  S.settings[k] = isFinite(v) && v >= 0 ? v : DEFAULTS[k];
  if (k === "bank" && isFinite(v) && v > 0) S.settings.bankSet = true;
  await saveSettings(); render();
});
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
$("#sheetBack").addEventListener("click", closeSheet);
$("#bankPill").addEventListener("click", () => { S.tab = "bets"; render(); });
function confirmAsk(text) {
  if (tg && tg.showConfirm && tg.isVersionAtLeast("6.2")) return new Promise((r) => tg.showConfirm(text, r));
  return Promise.resolve(window.confirm(text));
}

async function init() {
  if (tg) {
    tg.ready(); tg.expand();
    try { tg.setHeaderColor("#0E1014"); tg.setBackgroundColor("#0E1014"); } catch (e) { /* старый клиент */ }
    tg.BackButton.onClick(closeSheet);
  }
  // 1) мгновенно: прошлые данные из памяти телефона
  if (loadCached()) render(); else $("#view").innerHTML = '<div class="skel"></div><div class="skel"></div>';
  // 2) параллельно: свежие данные и журнал из облака Telegram
  S.userLoading = true;
  const user = loadUser().then(() => { S.userLoading = false; });
  await loadData();
  render();
  await user;
  autoSettle();
  render();
  setInterval(async () => { await loadData(); if (!document.hidden) render(); }, 5 * 60e3);
  setInterval(() => { if (!document.hidden) statusLine(); }, 60e3);
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
