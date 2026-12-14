/* Value — Telegram Mini App для ставок на misli.az */
"use strict";
let tg = null;
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const H = 3600e3;
const CUR = "₼";
const DEFAULTS = { bank: 100, kellyFrac: 0.25, maxPct: 3, minEv: 2, dayLossLimit: 0, stopAfter: 3, sound: 0.5 };
const S = { data: null, claude: { matches: {} }, results: {}, history: { picks: [] }, stats: { days: {} }, accuracy: {}, coupons: { list: [] }, sec: "tips", cp: "calm", draft: [], live: { m: {} }, reviews: { list: [] }, ai: {}, know: null, guess: {}, tab: "matches", day: null, league: "all",
  settings: { ...DEFAULTS }, bets: [], openId: null, placing: null };

/* ---------- хранилище: облако Telegram (личное) или память браузера ---------- */
let useCloud = false;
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
    const base = await Store.get(["settings", "bets_n", "guess", "draft"]);
    try { S.settings = { ...DEFAULTS, ...JSON.parse(base.settings || "{}") }; } catch (e) { /* по умолчанию */ }
    S.settings.maxPct = Math.min(3, S.settings.maxPct); S.settings.kellyFrac = Math.min(0.25, S.settings.kellyFrac); // смелые варианты убраны
    try { S.guess = JSON.parse(base.guess || "{}") || {}; } catch (e) { S.guess = {}; }
    try { const d = JSON.parse(base.draft || "[]"); S.draft = Array.isArray(d) ? d.filter((x) => x.kickoff > Date.now() - 3 * H) : []; } catch (e) { S.draft = []; }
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
function saveSettings() {
  if (S.loadFailed || S.userLoading) { toast("Настройки ещё не загрузились. Не сохраняю, чтобы не стереть старые"); return Promise.resolve(false); }
  return Store.set("settings", JSON.stringify(S.settings)).then(() => true, () => { toast("Настройки не сохранились"); return false; });
}
function saveGuess(mid, o) {
  if (S.loadFailed || S.userLoading) { toast("Ещё загружаюсь, попробуй через секунду"); return; }
  S.guess[mid] = o;
  const ids = Object.keys(S.guess);
  ids.slice(0, Math.max(0, ids.length - 150)).forEach((k) => delete S.guess[k]);
  Store.set("guess", JSON.stringify(S.guess)).catch(() => toast("Прогноз не сохранился"));
}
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
    return `Дневной лимит проигрыша (${money(S.settings.dayLossLimit)}) достигнут. На сегодня стоп.`;
  const n = S.settings.stopAfter;
  if (n > 0 && sett.length >= n) {
    const last = sett.slice(-n);
    if (last.every((b) => b.status === "lost") && dayKey(last[n - 1].settledAt || 0) === today)
      return `${n} проигрыша подряд. Сделай паузу до завтра — догонять проигрыш самая дорогая ошибка.`;
  }
  return null;
}
/* share: доля банка от ядра. Она уже учитывает неточность шанса и общий лимит, больше неё не советуем */
function stakeFor(p, odds, share) {
  if (S.loadFailed || S.userLoading || stopState()) return 0;
  const k = (p * odds - 1) / (odds - 1);
  if (k <= 0) return 0;
  const frac = Math.min(k * S.settings.kellyFrac, S.settings.maxPct / 100, share == null ? 1 : share * S.settings.kellyFrac / 0.25);
  if (frac <= 0) return 0;
  const bank = bankNow();
  const st = bank * frac;
  return bank >= 100 ? Math.max(1, Math.round(st)) : Math.round(st * 10) / 10;
}
/* зашла ли ставка при таком счёте: true, false или null (возврат). То же самое, что check() в scripts/tips.py */
function check(market, outcome, line, gh, ga) {
  const r = gh > ga ? "1" : ga > gh ? "2" : "X", both = gh > 0 && ga > 0, o = String(outcome);
  const total = market === "hou" ? gh : market === "aou" ? ga : gh + ga, d = gh + line - ga;
  switch (market) {
    case "1x2": return o === r;
    case "dc": return o.includes(r);
    case "dnb": return r === "X" ? null : o === r;
    case "hc": return o === "1" ? d > 0 : d < 0;
    case "ou": case "hou": case "aou": return total === line ? null : (total > line) === (o === "O");
    case "btts": return both === (o === "Y");
    case "rng": { const [lo, hi] = o.split("-"); return +lo <= total && total <= +hi; }
    case "ro": return o[0] === r && (total > line) === (o[1] === "O");
    case "rb": return o[0] === r && both === (o[1] === "Y");
    case "ob": return (total > line) === (o[0] === "O") && both === (o[1] === "Y");
    case "or": return o[0] === r || (total > line) === (o[1] === "O");
    case "hwn": return r === "1" && ga === 0;
    case "awn": return r === "2" && gh === 0;
    default: return undefined;
  }
}
function settle(market, outcome, line, gh, ga) {
  if (gh == null || ga == null) return null;
  const c = check(market, outcome, line, gh, ga);
  return c === undefined ? null : c === null ? "void" : c ? "won" : "lost";
}
const STOP_IC = spr("warn");
const mbsText = (n) => `одиночной нельзя — экспресс от ${n}`;
const claudeOf = (m) => (S.claude.matches || {})[String(m.id)];
/* вердикт Claude показываем, только если он про ту же ставку, что и сейчас */
function claudeChip(m) {
  const c = claudeOf(m);
  if (!c) return "";
  if (livePick(m) && c.for_pick === m.pick.key) {
    if (c.verdict === "bet") return `<span class="chip b">Claude: согласен</span>`;
    if (c.verdict === "against") return `<span class="chip n">Claude: против</span>`;
  }
  return `<span class="chip">есть разбор</span>`;
}

/* ---------- загрузка данных ---------- */
async function getJSON(u, fallback) {
  try { const r = await fetch(u + "?t=" + Date.now(), { cache: "no-store" }); if (!r.ok) throw 0; return await r.json(); }
  catch (e) { return fallback; }
}
const FILES = { data: "matches", claude: "claude", results: "results", history: "history", stats: "stats", accuracy: "accuracy", coupons: "coupons", live: "live", reviews: "reviews", ai: "ai" };
async function loadData() {
  const ks = Object.keys(FILES);
  const got = await Promise.all(ks.map((k) => getJSON(`data/${FILES[k]}.json`, null)));
  ks.forEach((k, i) => { if (got[i]) S[k] = got[i]; }); // нет сети: остаются прежние данные
  S.tried = true; S.offline = !got[ks.indexOf("data")];
  try { localStorage.removeItem("va_cache"); if (S.data) localStorage.setItem("va_cache2", JSON.stringify(Object.fromEntries(ks.map((k) => [k, S[k]])))); } catch (e) { /* место кончилось */ }
  if (!S.know) S.know = await getJSON("knowledge.json", null);
  if (!S.userLoading) autoSettle();
}
function loadCached() {
  try {
    const x = JSON.parse(localStorage.getItem("va_cache2") || "null");
    if (!x || !x.data) return false;
    Object.assign(S, x);
    render();
    return true;
  } catch (e) { try { localStorage.removeItem("va_cache2"); } catch (e2) { /* нет доступа */ } S.data = null; return false; }
}
function autoSettle() {
  let changed = false;
  const byId = Object.fromEntries((S.data ? S.data.matches : []).map((m) => [String(m.id), m]));
  for (const b of S.bets) {
    const c = b.status === "open" && b.cid && S.coupons.list.find((x) => x.id === b.cid);
    if (c && ["won", "lost", "void"].includes(c.result)) {
      if (c.result === "won" && c.final && c.final < c.odds) b.odds = Math.round(b.odds * c.final / c.odds * 100) / 100; // отменённый матч считается с коэффициентом 1
      b.status = c.result; b.settledAt = Date.now(); b.auto = true; changed = true;
    }
    const own = b.status === "open" && b.legs && settleLegs(b);
    if (own) { Object.assign(b, own, { settledAt: Date.now(), auto: true }); changed = true; }
    if (b.status !== "open" || !b.mid) continue;
    const m = byId[String(b.mid)];
    if (m && m.kickoff > Date.now()) {
      const mk = m.markets.find((x) => x.key === b.market && (x.line ?? null) === (b.line ?? null));
      const o = mk && mk.outcomes.find((x) => x.key === b.outcome);
      if (o && o.fair_odds && lineOk(m) && o.fair_odds !== b.closeFair) { b.closeFair = o.fair_odds; changed = true; }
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
const ico = (k) => spr(k, "ico i-" + k);
/* длинное название ставки: главное отдельно, условие возврата отдельно */
function splitLabel(t) {
  const x = /^(.*?)(?: \((.+)\)|, (при ничьей возврат))$/.exec(t);
  return x ? [x[1], x[2] || x[3]] : [t, ""];
}
/* на чьей стороне ставка; null, если она не про победителя */
function tipSide(t) {
  if (["1x2", "dnb", "hc"].includes(t.m)) return t.o;
  if (t.m === "dc") return { "1X": "1", X2: "2" }[t.o] || null;
  if (["ro", "rb", "or"].includes(t.m)) return t.o[0];
  return { hwn: "1", awn: "2" }[t.m] || null;
}
/* совет не на фаворита: объясняем одной фразой, почему это не ошибка */
function againstNote(m, t) {
  const c = chances(m), side = tipSide(t);
  if (!c || !["1", "2"].includes(side) || side === c.fav) return "";
  const team = side === "1" ? m.home : m.away, fav = c.fav === "1" ? m.home : m.away;
  const need = t.m === "hc" ? (side === "1" ? 1 - t.l : 1 + t.l) : null;
  const why = t.m === "dc" || need === 0 ? "ставка зайдёт и при ничьей"
    : t.m === "dnb" ? "при ничьей деньги вернут"
    : need !== null && need < 0 ? `ставка зайдёт, даже если ${team} проиграет в ${-need} ${plural(-need, "гол", "гола", "голов")}`
    : t.m === "or" ? `${team} может и не выиграть: хватит и ${t.o[1] === "U" ? "малого" : "большого"} числа голов`
    : "";
  const even = c.say === "Силы равны", head = even ? "Силы почти равны" : `Фаворит ${fav}`;
  if (even && !why) return "";
  return why ? `${head}, ${even ? "а" : "но"} ${why}.` : `${head}. Эта ставка против него, риск выше.`;
}
const OUTS = ["1", "X", "2"];
const outName = (k) => ({ 1: "П1", X: "X", 2: "П2" }[k]);
const lineAge = (m) => (m.sharp_age_min == null ? Infinity : m.sharp_age_min * 60e3 + Date.now() - S.data.generated_at);
const lineOk = (m) => m.has_fair && lineAge(m) <= 3 * H; // честная цена ещё свежая
const livePick = (m) => !!m.pick && lineOk(m) && m.kickoff > Date.now();
const matchById = (id) => S.data && S.data.matches.find((x) => String(x.id) === String(id));
const main3 = (m) => { const mk = m.markets.find((x) => x.key === "1x2"); return mk && mk.outcomes.length === 3 ? Object.fromEntries(mk.outcomes.map((o) => [o.key, o])) : null; };
function picks(maxH = 36) {
  if (!S.data) return [];
  return S.data.matches.filter((m) => livePick(m) && m.kickoff - Date.now() < maxH * H && m.pick.ev * 100 >= S.settings.minEv)
    .sort((a, b) => b.pick.ev * b.pick.confidence - a.pick.ev * a.pick.confidence);
}
/* шансы для показа: линия Pinnacle, а если её нет, то расчёт по ценам самой misli */
function chances(m) {
  const o = main3(m);
  if (!o) return null;
  const fair = OUTS.every((k) => o[k].fair_p != null);
  const p = Object.fromEntries(OUTS.map((k) => [k, fair ? o[k].fair_p : o[k].misli_p]));
  const d = p["1"] - p["2"], fav = d >= 0 ? "1" : "2", side = fav === "1" ? "хозяева" : "гости";
  const say = Math.abs(d) < 0.08 ? "Силы равны" : (p[fav] >= 0.55 ? "Явный фаворит: " : "Чуть сильнее: ") + side;
  return { o, p, fair, fav, say };
}
const bar3 = (c) => `<div class="b3" aria-hidden="true">${OUTS.map((k) => `<i class="${k === c.fav ? "f" : ""}" style="flex:${(c.p[k] * 100).toFixed(1)}"></i>`).join("")}</div>`;
const FAMS = { res: "Исход", tot: "Голы в матче", team: "Голы команды", btts: "Обе забьют", mix: "Комбо" };
const allTips = (m) => [...(m.tips || []), ...(m.more || [])];
const dailyTips = () => ((S.data && S.data.daily) || []).map(([id, k]) => { const m = matchById(id); return m && m.kickoff > Date.now() ? [m, allTips(m).find((t) => t.k === k)] : []; }).filter((x) => x[1]);
const isGood = (m, t) => livePick(m) && m.pick.key === `${t.m}:${t.o}:${t.l ?? "None"}` && m.pick.ev * 100 >= S.settings.minEv;
/* что Claude думает о совете */
function tipChip(m, t) {
  const c = claudeOf(m);
  if (!c || !c.best) return "";
  return c.best === t.k ? `<span class="chip b">Claude тоже за это</span>` : c.best === "none" ? `<span class="chip n">Claude советует пропустить</span>` : "";
}
/* цвет шанса: от 60% яркий, 50–59% спокойный, ниже 50% янтарный; считаем по тому числу, что на экране */
const lvl = (p) => { const n = Math.round(p * 100); return n >= 60 ? "hi" : n >= 50 ? "mid" : "lo"; };
const betBox = (label, p, odds) => {
  const [main, note] = splitLabel(label), n = Math.round(p * 100);
  return `<div class="bet-label">${esc(main)}${note ? `<small>${esc(note)}</small>` : ""}</div>
    <div class="nums"><div class="chance ${lvl(p)}"><b class="num">${n}%</b><span>шанс</span><i aria-hidden="true"><u style="width:${n}%"></u></i></div>
      <div class="odd"><b class="num">${odds.toFixed(2)}</b><span>коэф.</span></div></div>`;
};
/* ---------- ONIBET AI: вердикт и расчёт по каждой ставке ---------- */
const ST = { strong: "Выгода подтверждена", value: "Ставка выгодная", watch: "Пока понаблюдать", no: "Лучше пропустить" };
const CONF = { low: "низкая", mid: "средняя", high: "высокая" }, LIQ = { low: "редкий, цена грубее", mid: "обычный", high: "самый большой" };
const TIER = { direct: "Pinnacle даёт цену на эту же ставку", market: "по средней цене букмекеров", model: "посчитано по ценам Pinnacle на исход и голы", self: "подтвердить нечем, есть только цены misli" };
const RISK = { low: "низкий", mid: "средний", high: "высокий" }, QUAL = { low: "мало", mid: "средне", high: "хорошо" };
const pct1 = (x) => `${x > 0 ? "+" : ""}${(x * 100).toFixed(1)}%`;
/* BET живёт, пока свежа цена Pinnacle: устарела цена, значит уже не BET */
const isBet = (m, t) => !!(t && t.ai && t.ai.verdict === "BET" && lineOk(m) && m.kickoff > Date.now());
/* табличка решения: BET, NO BET, WATCHLIST; s = маленькая, для списков */
const SIGN = { yes: ["won", "BET!"], no: ["warn", "NO BET"], watch: ["eye", "WATCHLIST"], free: ["star", "FREE PLAY"] };
const bst = (k, s) => `<span class="bst ${k}${s ? " s" : ""}">${spr(SIGN[k][0])}${SIGN[k][1]}</span>`;
const bstOf = (m, t, s) => bst(isBet(m, t) ? "yes" : t.ai.status === "watch" || t.ai.verdict === "BET" ? "watch" : "no", s);
const riskOf = (t) => { const n = { low: 1, mid: 2, high: 3 }[t.ai.risk]; return n ? `<span class="risk ${t.ai.risk}">риск ${RISK[t.ai.risk]}${[1, 2, 3].map((i) => `<i${i <= n ? ' class="f"' : ""}></i>`).join("")}</span>` : ""; };
const foot = (m, t, s) => (t && t.ai ? `<div class="foot">${bstOf(m, t, s)}${riskOf(t)}</div>` : "");
const vdBox = (k, title, text) => `<div class="vd ${k}">${bst(k)}<b>${esc(title)}</b><span class="t">${esc(text)}</span></div>`;
const vd = (bet, text, title, watch) => vdBox(bet ? "yes" : watch ? "watch" : "no", title || (bet ? "Ставка выгодная" : "Лучше пропустить"), text);
const say = (face, title, text) => `<div class="say">${spr(face)}<div><b>${esc(title)}</b><p>${esc(text)}</p></div></div>`;
const pb = (p, c = "") => `<span class="pb ${c}" aria-hidden="true"><u style="width:${Math.round(p * 100)}%"></u></span>`;
const vdOf = (m, t) => { const a = t && t.ai, bet = isBet(m, t); if (!a) return "";
  return a.verdict === "BET" && !bet ? vd(false, "Цена Pinnacle устарела, выгоду нужно проверить заново.", ST.watch, true) : vd(bet, a.why, ST[a.status], a.status === "watch"); };
const betNow = () => (((S.ai || {}).scan || {}).found || []).map((b) => { const m = matchById(b.mid); if (!m) return null;
  const t = allTips(m).find((x) => x.k === b.k) || null, live = lineOk(m) && m.kickoff > Date.now(); return live && (t || livePick(m)) ? [m, t && { ...t, ai: t.ai || { verdict: "BET" } }] : null; }).filter(Boolean);
const couponVd = (p, odds) => { const ev = p * odds - 1; return vdBox("free", "Только для интереса", ev < 0 ? `Наценки перемножились: в среднем ${pct1(ev)} с купона.` : `По расчёту ${pct1(ev)}, но в купоне ошибки расчёта тоже перемножаются. Больше обычной суммы не ставь.`); };
function aiCard(m, t) {
  const a = t.ai, q = (m.ai || {}).quality;
  if (!a) return "";
  const row = (n, v, s) => `<div class="rk"><span>${n}${s ? `<small>${s}</small>` : ""}</span><b class="num">${v}</b></div>`;
  const st = isBet(m, t) ? stakeFor(t.p, t.odds, a.share) : 0;
  return `<details class="fold in" data-k="ai-${esc(t.k)}"><summary>Расчёт ONIBET AI</summary>
    ${row("Шанс", pc(t.p), a.hi - a.lo >= 0.02 ? `по разным источникам от ${pc(a.lo)} до ${pc(a.hi)}` : "источники согласны")}
    ${row("Шанс в цене misli", pc(a.implied), "нужен больший, чтобы была выгода")}
    ${row("Выгода (EV)", `<span class="${a.ev >= 0 ? "pos" : "negc"}">${pct1(a.ev)}</span>`, "в среднем с каждой ставки")}
    ${a.low != null && a.tier !== "self" ? row("Выгода только по рынку", `<span class="${a.low >= 0 ? "pos" : "negc"}">${pct1(a.low)}</span>`, TIER[a.tier] + ", самый осторожный расчёт") : a.tier === "self" ? row("Проверка рынком", "нет", TIER.self) : ""}
    ${a.conf ? row("Точность шанса", CONF[a.conf], `может ошибаться примерно на ${Math.max(1, Math.round(a.sd * 100))} ${plural(Math.max(1, Math.round(a.sd * 100)), "пункт", "пункта", "пунктов")}`) : ""}
    ${q ? row("Данные о матче", q.score != null ? `${q.score}&nbsp;из&nbsp;100` : QUAL[q.level], [q.miss.length ? "не хватает: " + esc(q.miss.join(", ")) : "", ...(q.warn || []).map(esc)].filter(Boolean).join(". ")) : ""}
    ${a.liq ? row("Рынок ставки", LIQ[a.liq]) : ""}
    ${row("Риск", RISK[a.risk], a.ruin ? `шанс потерять половину банка за 300 таких ставок: ${pc(a.ruin)}` : "")}
    ${row("Сколько ставить", st ? `до ${money(st)}` : "0", a.cut ? esc(a.cut) : st ? "чем менее точен шанс, тем меньше сумма. Не больше 3% банка" : isBet(m, t) ? "" : "оснований ставить нет")}
    <div class="alt-h">Против этой ставки</div><ul class="reasons" style="margin:0">${(a.against || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${Object.keys(a.src || {}).length > 1 ? `<div class="alt-h">Шанс по источникам</div>${Object.entries(a.src).map(([n, v]) => row(esc(n), pc(v))).join("")}` : ""}</details>`;
}
/* как менялись цены с тех пор, как матч появился в приложении */
function moveCard(m) {
  const v = (m.ai || {}).move;
  if (!v) return "";
  const ch = OUTS.filter((k) => v.o[k] && Math.abs(v.o[k][1] / v.o[k][0] - 1) >= 0.01);
  const sig = v.sig || [];
  if (!ch.length && !sig.length) return "";
  return `<details class="card fold" data-k="move"><summary><h3>Как менялась цена</h3></summary>${sig.length ? `<ul class="reasons" style="margin:0 0 12px">${sig.map((s) => `<li>${esc(s.text)}</li>`).join("")}</ul>` : ""}<table class="src"><tr><th>misli</th><th>Было</th><th>Стало</th></tr>
    ${OUTS.filter((k) => v.o[k]).map((k) => `<tr><td>${outName(k)}</td><td>${v.o[k][0].toFixed(2)}</td><td>${v.o[k][1].toFixed(2)}</td></tr>`).join("")}</table>
    ${OUTS.every((k) => v.p[k]) ? `<p class="muted" style="margin:10px 0 0">Шанс по Pinnacle: ${OUTS.map((k) => `${outName(k)} ${pc(v.p[k][0])} → ${pc(v.p[k][1])}`).join(", ")}.</p>` : ""}
    <p class="muted" style="margin:10px 0 0">Слежу с ${dmy(v.at)}, ${hm(v.at)}. Почему цена изменилась, по самой цене не узнать: бывает травма, состав, крупная ставка или просто округление.</p></details>`;
}
function tipCard([m, t], best) {
  const a = t.ai || {}, chips = (isBet(m, t) ? `<span class="chip v">выгодно ${a.ev != null ? pct1(a.ev) : ""}</span>` : "") + ((a.against || []).some((x) => x.startsWith("Сайты")) ? `<span class="chip a">сайты против</span>` : "") + (isGood(m, t) ? `<span class="chip v">цена выше обычной</span>` : "") + tipChip(m, t), note = againstNote(m, t);
  return `<button class="pick${best ? " best" : ""}" data-open="${esc(m.id)}" type="button">
    ${best ? `<div class="lvl-h"><span>LEVEL 01</span><span>${spr("star")} СОВЕТ ДНЯ ${spr("star")}</span></div>${levelScene()}` : ""}<div class="meta"><span>${esc(m.league_name)}</span><span class="num">${m.kickoff - Date.now() > 18 * H ? dmy(m.kickoff) + " · " : ""}${hm(m.kickoff)}</span></div>
    <div class="teams">${esc(m.home)} <i>VS</i> ${esc(m.away)}</div>
    ${betBox(t.label, t.p, t.odds)}${foot(m, t)}${note ? `<p class="note">${esc(note)}</p>` : ""}${chips ? `<div class="chips">${chips}</div>` : ""}</button>`;
}
function pickCard(m) {
  const p = m.pick;
  return `<button class="pick" data-open="${esc(m.id)}" type="button">
    <div class="meta"><span>${esc(m.league_name)}</span><span class="num">${dmy(m.kickoff)} · ${hm(m.kickoff)}</span></div>
    <div class="teams">${esc(m.home)} <i>VS</i> ${esc(m.away)}</div>
    ${betBox(p.label, p.p, p.odds)}${foot(m, p)}
    <div class="chips"><span class="chip v">цена выше обычной</span>${claudeChip(m)}${m.mbs > 1 ? `<span class="chip a">${mbsText(m.mbs)}</span>` : ""}</div></button>`;
}
/* счёт, как на игровом автомате: при изменении цифры докручиваются */
let shown = null, scoreT = 0;
function score(to) {
  const el = $("#bankPill");
  const put = (v) => { const t = String(Math.abs(v) >= 100 ? Math.round(v) : Math.round(v * 10) / 10), z = v >= 0 ? "0".repeat(Math.max(0, 5 - t.length)) : ""; el.innerHTML = `<small>Банк</small><em aria-hidden="true">${z}</em>${t} <span class="cur">${CUR}</span>`; };
  if (shown === to && el.querySelector("em")) return;
  const from = shown ?? 0, still = document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches;
  shown = to; clearInterval(scoreT);
  if (still) { put(to); return; }
  let i = 0;
  put(from);
  scoreT = setInterval(() => { i++; put(i >= 10 ? to : from + (to - from) * i / 10); if (i >= 10) clearInterval(scoreT); }, 45);
}
function statusLine() {
  const d = S.data;
  if (S.settings.bankSet) score(bankNow());
  else $("#bankPill").innerHTML = S.userLoading || S.loadFailed ? "<small>Банк</small>…" : `<small class="ins">INSERT COIN</small><span class="coin">Указать банк</span>`;
  $("#clock").textContent = hm(Date.now());
  if (!d) { $("#updated").textContent = S.tried ? "нет связи" : "загрузка…"; $(".dot").className = "dot " + (S.tried ? "bad" : "warn"); return; }
  const age = Date.now() - d.generated_at;
  const dot = $(".dot");
  dot.className = "dot" + (S.offline || !d.status.misli.ok ? " bad" : restNow() ? " rest" : age > 3 * H ? " bad" : age > 75 * 60e3 ? " warn" : "");
  $("#updated").textContent = !S.offline && restNow() ? "отдых до " + hm(restNow().next) : (S.offline ? "нет связи, данные " : "обновлено ") + ago(d.generated_at);
}

/* день отдыха: матчей почти нет, бот проверяет цены реже. Опоздал больше чем на час: значит, это уже не отдых, а сбой */
const restNow = () => { const r = S.data && S.data.rest; return r && Date.now() < r.next + H ? r : null; };
const restWhen = (r) => (dayKey(r.next) === dayKey(Date.now()) ? "в " : "завтра в ") + hm(r.next);

/* ---------- верх экрана: ответ на вопрос «есть ли что ставить» ---------- */
function banners() {
  const stop = stopState();
  let h = "";
  if (S.loadFailed) h += `<div class="banner stop">${STOP_IC}<span>Не удалось загрузить твой журнал из облака Telegram. Чтобы ничего не потерять, запись отключена. Закрой и открой приложение.</span></div>`;
  if (stop) h += `<div class="banner stop">${STOP_IC}<span>${esc(stop)}</span></div>`;
  if (!S.data.status.misli.ok) h += `<div class="banner warn">misli.az сейчас не отвечает. Коэффициенты старые, сверь их на сайте.</div>`;
  return h;
}
function answer() {
  const day = dailyTips(), good = picks().filter((m) => !day.some(([x]) => x === m)).slice(0, 3);
  /* лучший: выгоднее остальных по цене и форме команд, но с шансом не ниже 50% */
  const best = day.filter(([, t]) => lvl(t.p) !== "lo").sort((x, y) => (y[1].rank ?? -9) - (x[1].rank ?? -9))[0];
  const allBtn = `<button class="btn full" data-sec="all" type="button">Смотреть все матчи</button>`;
  const scan = (S.ai || {}).scan, bets = betNow(), ids = new Set(bets.map(([m]) => m.id));
  let h = "";
  if (scan && scan.matches) h += bets.length ? `<div class="h"><b>Выгодные сейчас</b><span>проверено ставок: ${scan.bets}</span></div>` + bets.map(([m, t]) => (t ? tipCard([m, t]) : pickCard(m))).join("")
    : restNow() ? say("oni-sleep", "Сегодня отдых", `${restNow().n ? "Сегодня всего один матч" : "Сегодня матчей нет"}, поэтому цены проверяю реже. Следующая проверка ${restWhen(restNow())}.`)
    : say("oni-sleep", "Выгодных ставок сейчас нет", `Проверил ${scan.bets} ${plural(scan.bets, "ставку", "ставки", "ставок")} в ${scan.matches} ${plural(scan.matches, "матче", "матчах", "матчах")}. Ниже самые подходящие, но по цене они в минусе.`);
  const watch = ((scan || {}).watch || []).filter((b) => { const m = matchById(b.mid); return m && m.kickoff > Date.now(); }).slice(0, 5);
  if (watch.length) h += `<details class="card fold" data-k="watch"><summary><h3>Под наблюдением: ${watch.length}</h3></summary><p class="muted" style="margin:0 0 6px">Похоже на выгоду, но чего-то не хватает. Ставить пока рано.</p>${watch.map((b) => `<button class="alt" data-open="${esc(b.mid)}" type="button"><span>${esc(b.label)}<small>${esc(b.home)} — ${esc(b.away)}, ${dmy(b.kickoff)} ${hm(b.kickoff)}. ${esc(b.why)}</small></span><b class="num">${b.odds.toFixed(2)}</b></button>`).join("")}</details>`;
  h += `<div class="h"><b>Ставки на сегодня</b><span>${day.length ? "лучшее из всех матчей" : ""}</span></div>`;
  if (!day.length && !good.length) return h + `<div class="best-empty"><div class="lvl-h"><span>LEVEL 01</span><span>${spr("lock")} ЗАКРЫТ</span></div>${levelScene(true)}<p>На ближайшие часы подходящих матчей нет. Открой любой матч в списке: внутри есть советы по нему.</p></div>${allBtn}${siteFoot()}`;
  h += good.filter((m) => !ids.has(m.id)).map(pickCard).join("") + (best && !bets.some(([m, t]) => m === best[0] && t && t.k === best[1].k) ? tipCard(best, true) : "") + day.filter((x) => x !== best && !bets.some(([m, t]) => m === x[0] && t && t.k === x[1].k)).map((x) => tipCard(x)).join("");
  return h + `<p class="hint">Нажми на ставку, чтобы увидеть почему. Любая может проиграть: на дистанции misli забирает примерно 5–12 ${CUR} с каждых 100.</p>${allBtn}${siteFoot()}`;
}
/* подвал: счётчик, как на домашних страницах, только считает он проверенные ставки */
function siteFoot() {
  const n = ((S.ai || {}).scan || {}).bets;
  return `${n ? `<div class="counter">Проверено ставок за последнее обновление<div class="digits" role="img" aria-label="${n}">${String(n).padStart(6, "0").split("").map((c) => `<i aria-hidden="true">${c}</i>`).join("")}</div></div>` : ""}
    <div class="badges"><span>${spr("oni")}ONIBET AI</span><span><b>18+</b>с умом</span><span>${spr("coin")}Telegram</span></div>`;
}
const loader = () => `<div class="load" role="status">${spr("oni")}<b>ЗАГРУЗКА</b><i aria-hidden="true"><u></u></i></div>`;
function emptyData() {
  if (!S.tried) return loader();
  return `<div class="empty">${spr("oni-sleep")}<b>Не получилось загрузить матчи</b>Проверь интернет и попробуй ещё раз.<button class="btn pri full" data-retry type="button">Повторить</button></div>`;
}

/* ---------- свой купон ---------- */
const MAX_LEGS = 10;
/* цена и шанс берутся из свежих данных; exact = шанс по честной линии, иначе примерно, по ценам самой misli */
function draftLegs() {
  return S.draft.map((d) => {
    const m = matchById(d.mid), t = m && m.kickoff > Date.now() && allTips(m).find((x) => x.m === d.market && x.o === d.outcome && (x.l ?? null) === (d.line ?? null));
    if (t) return { ...d, m, o: t, p: t.p, exact: !!m.tips_at };
    const mk = m && m.kickoff > Date.now() && m.markets.find((x) => x.key === d.market && (x.line ?? null) === (d.line ?? null));
    const o = mk && mk.outcomes.find((x) => x.key === d.outcome), p = o && (o.fair_p ?? o.misli_p);
    return p ? { ...d, m, o, p, exact: lineOk(m) && o.fair_p != null } : { ...d, gone: true };
  });
}
function saveDraft() { Store.set("draft", JSON.stringify(S.draft)).catch(() => {}); }
function addDraft(m, b) {
  if (S.userLoading) { toast("Ещё загружаюсь, попробуй через секунду"); return; }
  const i = S.draft.findIndex((d) => String(d.mid) === String(m.id)), d = { mid: m.id, home: m.home, away: m.away, kickoff: m.kickoff, market: b.market, line: b.line ?? null, outcome: b.outcome, label: b.label };
  if (i < 0 && S.draft.length >= MAX_LEGS) { sfx("error"); toast(`В купоне уже ${MAX_LEGS} матчей`); return; }
  if (i >= 0) S.draft[i] = d; else S.draft.push(d);
  saveDraft(); closeModal(); render();
  sfx("coin"); toast(i >= 0 ? "Ставка на этот матч заменена" : "Добавлено в купон");
}
function ownCoupon() {
  const all = draftLegs(), legs = all.filter((l) => !l.gone), st = cpStake();
  if (!all.length) return `<div class="inv" aria-hidden="true">${"<i></i>".repeat(MAX_LEGS)}</div><p class="muted">Открой матч, нажми на коэффициент и выбери «Добавить в мой купон». Здесь увидишь шанс, что зайдёт всё, и сколько забирает misli. Так можно проверить и купон друга.</p>`;
  let h = `<div class="inv" role="img" aria-label="Занято мест: ${all.length} из ${MAX_LEGS}">${Array.from({ length: MAX_LEGS }, (_, i) => `<i class="${all[i] && all[i].gone ? "gone" : ""}">${all[i] ? spr("ball") : ""}</i>`).join("")}</div>` + all.map((l) => `<div class="leg own"><span class="leg-t">${esc(l.home)} — ${esc(l.away)}
    <small>${esc(l.label)}${l.gone ? " · уже недоступно, в расчёт не входит" : ` · ${l.o.odds.toFixed(2)} · шанс ${l.exact ? "" : "≈"}${pc(l.p)}`}</small></span>
    <button class="leg-x" data-drm="${esc(l.mid)}" type="button" aria-label="Убрать матч">${ico("lost")}</button></div>`).join("");
  if (legs.length) {
    const odds = legs.reduce((a, l) => a * l.o.odds, 1), p = legs.reduce((a, l) => a * l.p, 1), ev = p * odds - 1;
    const need = Math.max(...legs.map((l) => l.m.mbs || 1)), weak = legs.slice().sort((a, b) => a.p - b.p)[0], n = Math.round(1 / p);
    h += `<div class="cp-sum"><b>Все вместе: <span class="num">${odds.toFixed(2)}</span></b><span>${p > 0.4 ? `Зайдёт примерно ${Math.round(p * 100)} раз из 100` : `Зайдёт примерно 1 раз из ${n}`}</span></div>
      ${legs.length > 1 ? couponVd(p, odds) : ""}<p class="muted">${st ? `Ставишь ${st} ${CUR}, можешь забрать ${money(st * odds)}. ` : ""}${ev < 0 ? `В среднем с каждых 100 ${CUR} на таком купоне теряешь около ${Math.max(1, Math.round(-ev * 100))} ${CUR}.` : "Цены хорошие. Проверь коэффициенты на misli перед ставкой."}</p>`;
    if (legs.length > 1) h += `<p class="muted">Слабое место: ${esc(weak.home)} — ${esc(weak.away)}. Без него шанс вырастет с ${pc(p, p < 0.1 ? 1 : 0)} до ${pc(p / weak.p, p / weak.p < 0.1 ? 1 : 0)}.</p>`;
    if (legs.some((l) => !l.exact)) h += `<p class="muted">≈ значит примерно: этот матч подробно ещё не разобран.</p>`;
    if (need > legs.length) h += `<div class="banner warn" style="margin:10px 0 0">misli не примет: матчей в купоне должно быть минимум ${need}.</div>`;
    h += (st ? "" : `<p class="muted">Сейчас пауза: сегодня лучше не ставить.</p>`) +
      `<div class="btns"><button class="btn pri" data-build="own" type="button">Собрать на misli</button><button class="btn" data-cpbet="own" type="button">Я поставил</button></div>`;
  }
  return h + `<div class="btns"><button class="btn danger full" data-dclear type="button">Очистить купон</button></div>`;
}
/* матчи своего купона в журнале */
function legState(l) {
  const r = S.results[String(l.m)], started = l.t <= Date.now();
  if (r) { const off = ["PST", "CANC", "ABD", "AWD", "WO"].includes(r.status), s = off ? "void" : settle(l.k, l.o, l.l, r.gh, r.ga); if (s) return { s, score: off ? "" : `${r.gh}:${r.ga}` }; }
  const lv = started && Date.now() - (S.live.at || 0) < 25 * 60e3 && (S.live.m || {})[String(l.m)];
  if (lv) return { s: settle(l.k, l.o, l.l, lv.gh, lv.ga) === "won" ? "on" : "off", score: `${lv.gh}:${lv.ga}`, min: lv.min };
  return { s: "wait", started };
}
function betLegs(b) {
  return b.legs.map((l) => {
    const x = legState(l), late = x.started && Date.now() - l.t > 110 * 60e3;
    const [ic, word] = { won: ["won", "зашёл"], lost: ["lost", "не зашёл"], void: ["void", x.score ? "возврат" : "отменён"], on: ["on", "пока заходит"], off: ["off", "пока не заходит"] }[x.s] || ["wait", !x.started ? "не начался" : late ? "жду итог" : "идёт"];
    return `<div class="leg"><span class="leg-i">${ico(ic)}</span><span class="leg-t">${esc(l.h)} — ${esc(l.a)}<small>${esc(l.n)} · ${l.x.toFixed(2)}</small></span>
      <span class="leg-s"><b class="num">${x.score ? esc(x.score) + (x.min ? ` <i>${esc(x.min)}′</i>` : "") : x.started ? "—" : `${dmy(l.t)} ${hm(l.t)}`}</b><small>${word}</small></span></div>`;
  }).join("");
}
/* итог своего купона: один проигрыш сжигает всё, отменённый матч считается с коэффициентом 1 */
function settleLegs(b) {
  const st = b.legs.map((l) => legState(l).s);
  if (st.includes("lost")) return { status: "lost" };
  if (!st.every((s) => s === "won" || s === "void")) return null;
  if (st.every((s) => s === "void")) return { status: "void" };
  return { status: "won", odds: Math.max(1, Math.round(b.legs.reduce((a, l, i) => (st[i] === "void" ? a / l.x : a), b.odds) * 100) / 100) };
}

/* ---------- купон вечера ---------- */
const CP_NAME = { calm: "Спокойный", risky: "Рискованный" };
const cpLive = (g) => ["wait", "on", "off"].includes(g.state);
const plural = (n, a, b, c) => (n % 10 === 1 && n % 100 !== 11 ? a : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? b : c);
const cpStake = () => (S.loadFailed || S.userLoading || stopState() ? 0 : bankNow() >= 50 ? 2 : bankNow() >= 10 ? 1 : 0);
function legRow(g) {
  const started = g.kickoff <= Date.now(), since = Date.now() - g.kickoff;
  const old = ["on", "off"].includes(g.state) && Date.now() - (g.at || 0) > 25 * 60e3; // счёт давно не обновлялся: за живой не выдаём
  const [ic, word] = { won: ["won", "зашёл"], lost: ["lost", "не зашёл"], void: ["void", g.score ? "возврат" : "отменён"], none: ["none", "нет счёта"], on: ["on", "пока заходит"], off: ["off", "пока не заходит"] }[old ? "" : g.state] || ["wait", !started ? "не начался" : since > 110 * 60e3 ? "доигран, жду итог" : old ? "счёт устарел" : "начался, жду счёт"];
  return `<div class="leg"><span class="leg-i">${ico(ic)}</span><span class="leg-t">${esc(g.home)} — ${esc(g.away)}
    <small>${esc(g.label || "Победа " + (g.outcome === "1" ? g.home : g.away))} · ${g.odds.toFixed(2)} · шанс\u00a0${pc(g.p)}</small></span>
    <span class="leg-s"><b class="num">${old ? "—" : g.score && cpLive(g) ? esc(g.score) + (g.min ? ` <i>${esc(g.min)}′</i>` : "") : g.score ? esc(g.score) : hm(g.kickoff)}</b><small>${word}</small></span></div>`;
}
function couponBlock() {
  const all = (S.coupons && S.coupons.list) || [], now = Date.now(), today = dayKey(now);
  const last = all.length ? all[all.length - 1].day : null;
  const fresh = last && (last === today || all.some((c) => c.day === last && now - Math.max(...c.legs.map((g) => g.kickoff)) < 14 * H));
  const list = fresh ? all.filter((c) => c.day === last) : [];
  const hour = loc(now).getUTCHours();
  const wait = last === today ? "" : hour < 16 ? "Сегодняшний соберу после 16:00." : hour < 23 ? "Сегодняшний соберу, как только придут свежие цены на вечерние матчи." : "Сегодня подходящих матчей не хватило.";
  const kinds = list.length ? list.map((x) => x.kind) : ["calm"], cur = S.cp === "own" || kinds.includes(S.cp) ? S.cp : kinds[0];
  const name = (k) => (k === "own" ? `Свой${S.draft.length ? " · " + S.draft.length : ""}` : list.length ? CP_NAME[k] : "Купон вечера");
  const head = `<div class="h"><b>${cur === "own" ? "Мой купон" : "Купон вечера"}</b><span>для интереса</span></div><div class="card cpn">
    <div class="seg wide">${[...kinds, "own"].map((k) => `<button class="${k === cur ? "on" : ""}" data-cp="${k}" type="button">${name(k)}</button>`).join("")}</div>`;
  if (cur === "own") return head + ownCoupon() + `</div>`;
  if (!list.length) return head + `<p class="muted">${wait} Будет два варианта: спокойный на 3 матча и рискованный на 4–5.</p></div>`;
  const c = list.find((x) => x.kind === cur), bet = S.bets.find((b) => b.cid === c.id), st = cpStake();
  const n = Math.max(1, Math.round(1 / c.p)), t = ((S.coupons.totals || {})[c.kind]) || { n: 0 }, hit = c.legs.filter((g) => g.state === "won").length;
  const fin = { won: `Купон зашёл, коэффициент ${(c.final || c.odds).toFixed(2)}`, lost: `Купон не зашёл: угадано ${hit} из ${c.legs.length}${c.legs.some(cpLive) ? ", остальные ещё играют" : ""}`, void: "Это возврат", none: "Счёт так и не пришёл" }[c.result];
  const begun = c.legs[0].kickoff <= now;
  const left = c.legs.some((g) => g.state === "void") ? c.legs.reduce((a, g) => a * (g.state === "void" ? 1 : g.odds), 1) : c.odds; // возврат убирает свой коэффициент из купона
  let h = head + c.legs.map(legRow).join("");
  if (c.result) h += `<div class="cp-sum"><b class="${c.result === "won" ? "pos" : ""}">${fin}</b></div>`;
  else h += `<div class="cp-sum"><b>Все вместе: <span class="num">${left.toFixed(2)}</span></b><span>Заходит примерно 1 раз из ${n}</span></div>${left < c.odds - 0.01 ? `<p class="muted">Возврат: эта ставка не выиграла и не проиграла, её коэффициент считается как 1. Было ${c.odds.toFixed(2)}, стало ${left.toFixed(2)}.</p>` : ""}${begun ? "" : couponVd(c.p, c.odds)}
    <p class="muted">${begun ? "Первый матч уже начался, ставить поздно. " : st ? `Ставишь ${st} ${CUR}, можешь забрать ${money(st * c.odds)}. ` : ""}В среднем с каждых 100 ${CUR} на таких купонах теряешь около ${Math.round((1 - c.p * c.odds) * 100)}\u00a0${CUR}.</p>`;
  if (bet) h += `<p class="muted">В журнале: ${money(bet.stake)} по ${bet.odds.toFixed(2)}.</p>`;
  else if (!c.result) h += (st || begun ? "" : `<p class="muted">Сейчас пауза: сегодня лучше не ставить.</p>`) +
    `<div class="btns">${begun ? "" : `<button class="btn pri" data-build="${esc(c.id)}" type="button">Собрать на misli</button>`}<button class="btn" data-cpbet="${esc(c.id)}" type="button">Я поставил</button></div>`;
  h += `<p class="muted cp-all">${t.n ? `За всё время: ${t.n} ${plural(t.n, "купон", "купона", "купонов")}, зашло ${t.won}. Если ставить по 1 ${CUR}, итог <b class="${t.profit >= 0 ? "pos" : "negc"}">${t.profit > 0 ? "+" : ""}${money(t.profit)}</b>.` : "Счёт за всё время появится после первого сыгранного купона."}${wait ? " " + wait : ""}</p>`;
  return h + `</div>`;
}

/* ---------- вкладка «Матчи» ---------- */
const betIds = () => new Set(betNow().map(([m]) => m.id));
function matchRow(m) {
  const c = chances(m);
  if (!c) return "";
  const t = (m.tips || [])[0];
  const team = (k, n) => `<div class="tl${k === c.fav ? " f" : ""}"><span>${esc(n)}</span><b class="num">${pc(c.p[k])}</b></div>`;
  const tags = [betIds().has(m.id) ? "выгодно" : "", "ничья " + pc(c.p.X), S.guess[m.id] ? "твой прогноз: " + outName(S.guess[m.id]) : "", claudeOf(m) ? "есть разбор" : ""].filter(Boolean);
  return `<button class="row${livePick(m) ? " hot" : ""}" data-open="${esc(m.id)}" type="button">
    <div class="meta"><span class="num">${hm(m.kickoff)}</span><span>${tags.join(" · ")}</span></div>
    ${team("1", m.home)}${team("2", m.away)}${bar3(c)}
    <div class="sum">${t ? `<span>Совет: <b>${esc(t.label)}</b></span><span class="num sum-n"><b class="c-${lvl(t.p)}">${pc(t.p)}</b> ${t.odds.toFixed(2)}</span>` : `<span>${c.say}</span>`}</div>${foot(m, t, true)}</button>`;
}
function viewMatches() {
  if (!S.data) return emptyData();
  const now = Date.now();
  const ms = S.data.matches.filter((m) => m.kickoff > now);
  const days = [];
  for (let i = 0; i < 7; i++) {
    const k = dayKey(now + i * 24 * H);
    const list = ms.filter((m) => dayKey(m.kickoff) === k);
    days.push({ k, ms: now + i * 24 * H, n: list.length, v: list.some(livePick) });
  }
  if (!S.day || !days.find((d) => d.k === S.day)) S.day = (days.find((d) => d.n) || days[0]).k;
  const dayList = ms.filter((m) => dayKey(m.kickoff) === S.day);
  const lgKeys = [...new Set(dayList.map((m) => m.league))];
  if (S.league !== "all" && S.league !== "claude" && S.league !== "bet" && !lgKeys.includes(S.league)) S.league = "all";
  const good = betIds();
  if (S.league === "bet" && !dayList.some((m) => good.has(m.id))) S.league = "all";
  const shown = dayList.filter((m) => S.league === "all" || (S.league === "bet" ? good.has(m.id) : false) || (S.league === "claude" ? claudeOf(m) : m.league === S.league));
  const secs = [["tips", "Советы"], ["coupon", "Купон"], ["all", "Все матчи"]];
  const top = `<div class="secs"><div class="seg wide">${secs.map(([k, n]) => `<button class="${k === S.sec ? "on" : ""}" aria-pressed="${k === S.sec}" data-sec="${k}" type="button">${n}</button>`).join("")}</div></div>` + banners();
  if (S.sec === "tips") return top + answer();
  if (S.sec === "coupon") return top + couponBlock();
  let h = top + `<div class="days">${days.map((d) => {
    const x = loc(d.ms);
    return `<button class="day${d.k === S.day ? " on" : ""}" data-day="${d.k}" type="button"><small>${WD[x.getUTCDay()]}</small><b>${x.getUTCDate()}</b><i>${d.n}${d.v ? '<span class="vdot"></span>' : ""}</i></button>`;
  }).join("")}</div>`;
  const names = Object.fromEntries(S.data.leagues.map((l) => [l.key, l.name]));
  h += `<div class="lgs"><button class="lg${S.league === "all" ? " on" : ""}" data-lg="all" type="button">Все</button>
    ${dayList.some((m) => good.has(m.id)) ? `<button class="lg${S.league === "bet" ? " on" : ""}" data-lg="bet" type="button">С выгодой</button>` : ""}
    ${dayList.some(claudeOf) ? `<button class="lg${S.league === "claude" ? " on" : ""}" data-lg="claude" type="button">С разбором</button>` : ""}
    ${lgKeys.map((k) => `<button class="lg${S.league === k ? " on" : ""}" data-lg="${esc(k)}" type="button">${esc(names[k] || k)}</button>`).join("")}</div>`;
  if (!shown.length) return h + `<div class="empty" style="margin-top:14px">${spr("oni-sleep")}<b>Нет матчей</b>Выбери другой день или лигу.</div>`;
  const groups = {}, rank = Object.fromEntries(S.data.leagues.map((l, i) => [l.key, i]));
  shown.slice().sort((a, b) => rank[a.league] - rank[b.league] || a.kickoff - b.kickoff).forEach((m) => (groups[m.league_name] = groups[m.league_name] || []).push(m));
  for (const [name, list] of Object.entries(groups)) h += `<div class="league-h">${esc(name)}</div>` + list.map(matchRow).join("");
  return h;
}

/* ---------- вкладка «Аналитики» ---------- */
const srcName = (k) => ((S.data && S.data.source_names) || {})[k] || k;
const OLD_SRC = new Set(["apif"]);   // API-Football больше не используем и не показываем
const FEW = 20;                      // меньше стольких матчей сравнивать рано
/* проверка прогнозов: итог, CLV, калибровка, обучение */
function aiStats() {
  const a = S.ai || {}, p = a.perf;
  if (!p) return "";
  const names = { bet: "Выгодные ставки", ...(p.watch ? { watch: "Под наблюдением" } : {}), daily: "Ставки на сегодня", main: "Главный совет матча" }, cell = (x) => (x == null ? "—" : `<span class="${x >= 0 ? "pos" : "negc"}">${pct1(x)}</span>`);
  const total = p.main.n, wait = p.main.wait, cb = (a.calib || {}).bins || [];
  let h = `<div class="h"><b>ONIBET AI</b><span>проверка прогнозов</span></div><div class="card"><table class="src"><tr><th>Ставки</th><th>Зашло</th><th>Итог</th><th>CLV</th></tr>
    ${Object.entries(names).map(([k, n]) => `<tr><td>${n}</td><td>${p[k].n ? `${p[k].won} из ${p[k].n}` : "—"}</td><td>${cell(p[k].yield)}</td><td>${cell(p[k].clv)}</td></tr>`).join("")}</table>
    <p class="muted">${total ? "" : `Счёт начат только что, ждут матча: ${wait}. `}Итог: сколько заработано с каждых 100 поставленных (yield). CLV: насколько наша цена лучше последней цены рынка перед игрой.${total < 100 ? " До 100 ставок это ещё ни о чём не говорит." : ""}</p>
    ${total ? `<p class="muted">Если на каждый главный совет ставить 1% банка, банк изменился бы на ${pct1(p.main.roi)} (ROI).</p>` : ""}</div>`;
  if (cb.length) h += `<details class="card fold" data-k="calib"><summary><h3>Сбываются ли шансы</h3></summary><table class="src"><tr><th>Обещали</th><th>Зашло</th><th>Это</th></tr>
    ${cb.map((b) => `<tr><td>${pc(b.said)}${pb(b.said, "b")}${b.n < 30 ? "" : pb(b.real)}</td><td>${b.won} из ${b.n}</td><td>${b.n < 30 ? "мало" : pc(b.real)}</td></tr>`).join("")}</table>
    <p class="muted">${cb.some((b) => b.ok === false) ? "В одной из групп шансы пока не сбываются, расчёт там неточный." : cb.some((b) => b.ok) ? "Где матчей хватает, шансы сбываются как обещано." : "В каждой группе нужно хотя бы 30 матчей, пока выводы делать рано."}</p></details>`;
  h += deepStats(a);
  if (a.learn) h += `<div class="card"><h3>Обучение</h3><p class="prose" style="margin:0">${esc(a.learn.why)}</p>${a.model && a.model.why ? `<p class="prose" style="margin:10px 0 0">${esc(a.model.why)}</p>` : ""}</div>`;
  return h;
}
/* точность и разрезы: лиги, виды ставок, коэффициенты, версии модели */
function deepStats(a) {
  const g = a.perf.main, d = a.stats || {}, keys = Object.keys(d);
  if (!g.n) return "";
  const lgName = (k) => ((S.data.leagues || []).find((l) => l.key === k) || {}).name || k, band = ["до 1.50", "1.50–1.79", "1.80–2.19", "от 2.20"];
  const parts = [["lg", "По лигам", lgName], ["fam", "По видам ставок", (k) => FAMS[k] || k], ["odds", "По коэффициентам", (k) => band[k]], ["ver", "По версиям расчёта", (k) => k]];
  const row = (n, v, s) => `<div class="rk"><span>${n}<small>${s}</small></span><b class="num">${v}</b></div>`;
  return `<details class="card fold" data-k="deep"><summary><h3>Точность и разрезы</h3></summary>
    ${row("Угадано", pc(g.hit), `средний коэффициент ${g.odds.toFixed(2)}. Само по себе это ни о чём: важно, сколько обещали`)}
    ${row("Ошибка шанса (Брайер)", g.brier == null ? "—" : g.brier.toFixed(3), g.brier_market == null ? "чем меньше, тем лучше" : `у цен букмекеров ${g.brier_market.toFixed(3)}, чем меньше, тем лучше`)}
    ${row("Log loss", g.ll.toFixed(3), "сильнее наказывает за уверенные промахи, 0.693 это монетка")}
    ${row("Ошибка калибровки (ECE)", g.ece == null ? "—" : pc(g.ece, 1), g.ece == null ? "появится после 50 ставок" : "средняя разница между обещанным и вышедшим")}
    ${row("Худшая просадка", `${g.dd.toFixed(1)}`, "в ставках, от лучшего момента")}
    ${parts.map(([p, name, f]) => { const x = keys.filter((k) => k.startsWith(p + ":")).sort((m, n) => d[n].n - d[m].n); return x.length ? `<div class="alt-h">${name}</div>` + x.map((k) => row(esc(f(k.slice(p.length + 1))), `<span class="${d[k].profit >= 0 ? "pos" : "negc"}">${d[k].profit > 0 ? "+" : ""}${d[k].profit.toFixed(1)}</span>`, `зашло ${d[k].won} из ${d[k].n}, обещали ${d[k].exp.toFixed(1)}${d[k].n < 30 ? ", мало ставок" : Math.abs(d[k].z) >= 2.5 ? (d[k].z < 0 ? ", шанс завышаем" : ", шанс занижаем") : ""}`)).join("") : ""; }).join("")}
    <p class="muted">Главный совет каждого матча, по 1 ${CUR} на каждый. До 30 ставок в строке это случайность.</p></details>`;
}
function viewRating() {
  const a = S.accuracy || {}, src = Object.entries(a.sources || {}).filter(([k, s]) => !OLD_SRC.has(k) && s.n), mine = [], later = [];
  for (const [mid, o] of Object.entries(S.guess)) { const r = (a.matches || {})[mid]; if (r) mine.push([r, o]); }
  const sum = (x) => `<b class="num ${x >= 0 ? "pos" : "negc"}">${x > 0 ? "+" : ""}${x.toFixed(1)} ${CUR}</b>`;
  let h = aiStats();
  if ((S.reviews || {}).n) h += reviewBlock();
  else later.push(["Работа над ошибками", "Разбор каждого сыгранного матча: что советовал, что вышло и почему."]);
  if (src.length) {
    src.sort((x, y) => (x[1].vs ?? 9) - (y[1].vs ?? 9));
    const big = src.filter(([, s]) => s.n >= FEW), few = src.filter(([, s]) => s.n < FEW);
    h += `<div class="h"><b>Кто угадывает лучше</b></div><div class="card"><table class="src"><tr><th>Источник</th><th>Угадал</th><th>Матчей</th><th>Ошибка</th></tr>
      ${big.map(([k, s]) => `<tr><td>${esc(srcName(k))}${pb(s.hit)}</td><td>${pc(s.hit)}</td><td>${s.n}</td><td>${s.brier.toFixed(2)}</td></tr>`).join("")}
      ${few.length ? `<tr class="few-h"><td colspan="4">Мало матчей, сравнивать рано</td></tr>${few.map(([k, s]) => `<tr class="few"><td>${esc(srcName(k))}</td><td>${Math.round(s.hit * s.n)} из ${s.n}</td><td>${s.n}</td><td>${s.brier.toFixed(2)}</td></tr>`).join("")}` : ""}</table>
      <p class="muted">Прогнозы записаны до матчей. «Ошибка» показывает, насколько проценты далеки от того, что случилось: чем меньше, тем лучше.${Math.max(...src.map(([, s]) => s.n)) < 100 ? " Пока матчей меньше 100, порядок может быть случайным." : ""}</p></div>`;
  } else later.push(["Кто угадывает лучше", "Точность Pinnacle, misli, Claude и других источников."]);
  if (mine.length) {
    const names = [...new Set(mine.flatMap(([r]) => Object.keys(r.top)))].filter((n) => !OLD_SRC.has(n));
    const line = (name, hit, n, me) => `<div class="rk${me ? " me" : ""}"><span>${esc(name)}</span><b class="num">${hit} из ${n}</b></div>`;
    h += `<div class="h"><b>Ты против остальных</b><span>матчей: ${mine.length}</span></div><div class="card">${line("Ты", mine.filter(([r, o]) => r.r === o).length, mine.length, true)}${names.map((n) => { const x = mine.filter(([r]) => r.top[n]); return line(srcName(n), x.filter(([r]) => r.top[n] === r.r).length, x.length); }).join("")}</div>`;
  } else later.push(["Ты против остальных", "Открой любой матч и выбери, кто выиграет. Денег не нужно."]);
  const tac = Object.values(a.tactics || {});
  if (tac.length) h += `<div class="h"><b>Проверка тактик</b><span>если ставить по 1 ${CUR}</span></div><div class="card">${tac.sort((x, y) => (x.n < FEW) - (y.n < FEW) || y.profit / y.n - x.profit / x.n).map((t) => `<div class="rk"><span>${esc(t.name)}<small>зашло ${t.won} из ${t.n}${t.n < FEW ? ", мало матчей" : ""}</small></span>${sum(t.profit)}</div>`).join("")}
    <p class="muted">Это проверка на прошедших матчах, без настоящих денег. Плюс на паре десятков матчей чаще всего просто удача.</p></div>`;
  else later.push(["Проверка тактик", "Что было бы, если всегда ставить на фаворита или по Claude."]);
  const wait = a.wait || {}, next = Object.entries(wait).filter(([s]) => !(a.experts || {})[s]).sort((x, y) => y[1] - x[1]);
  const ex = Object.entries(a.experts || {}).sort((x, y) => y[1].won / y[1].n - x[1].won / x[1].n || y[1].n - x[1].n);
  if (ex.length || next.length) h += `<div class="h"><b>Эксперты с сайтов</b><span>сайтов: ${ex.length + next.length}</span></div><div class="card">${ex.slice(0, 30).map(([site, e]) => `<div class="rk"><span>${esc(site)}<small>угадал ${e.won} из ${e.n}${wait[site] ? `, ждут итога: ${wait[site]}` : ""}</small></span>${sum(e.profit)}</div>`).join("")}${next.slice(0, 20).map(([site, n]) => `<div class="rk"><span>${esc(site)}<small>ждут итога матча</small></span><b class="num">${n}</b></div>`).join("")}
    <p class="muted">Справа: итог, если ставить по 1 ${CUR} на каждый их прогноз на misli. До 30 матчей это ещё ни о чём не говорит.</p></div>`;
  else later.push(["Эксперты с сайтов", "Счёт каждого сайта, чьи прогнозы собирает приложение."]);
  h += trackRecord();
  if (later.length) h += `<details class="card fold later" data-k="later"${h ? "" : " open"}><summary><h3>Появится после новых матчей</h3></summary>${later.map(([n, t]) => `<div class="rk"><span>${n}<small>${t}</small></span></div>`).join("")}</details>`;
  return h;
}
/* ---------- работа над ошибками ---------- */
function reviewBlock() {
  const r = S.reviews || {}, list = r.list || [], cl = S.claude.reviews || {}, talk = [...(r.lessons || []), ...(S.claude.lessons || [])];
  let h = `<div class="h"><b>Работа над ошибками</b><span>${r.n ? "матчей: " + r.n : ""}</span></div>`;
  const s = r.main;
  h += `<div class="stats"><div class="stat"><small>Зашло</small><b>${s.won} из ${s.n}</b></div><div class="stat"><small>Ждал</small><b>${Math.round(s.exp)}</b></div>
    <div class="stat"><small>По 1 ${CUR}</small><b class="${s.profit >= 0 ? "pos" : "negc"}">${s.profit > 0 ? "+" : ""}${s.profit.toFixed(1)}</b></div></div>
    <p class="hint" style="margin-top:8px">Это главные советы по всем матчам.${s.n < 100 ? " Пока мало матчей, может быть везение." : ""}</p>`;
  if (list.length) h += `<div class="run" role="img" aria-label="Последние матчи: зелёный зашёл, красный не зашёл">${list.slice(0, 40).map((x) => `<i class="${x.tips[0].res}"></i>`).join("")}</div>`;
  h += `<div class="card"><h3>Что понял</h3>${talk.length ? `<ul class="reasons" style="margin:0">${talk.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="muted" style="margin:0">Пока рано. Один матч ничего не доказывает, поэтому выводы начну делать после 20 ставок одного вида.</p>`}</div>`;
  const fam = Object.entries(r.fams || {}).filter(([, x]) => x.n);
  if (fam.length) h += `<details class="card fold" data-k="rfam"><summary><h3>По видам ставок</h3></summary>${fam.map(([f, x]) => `<div class="rk"><span>${FAMS[f]}<small>зашло ${x.won} из ${x.n}, ждал ${Math.round(x.exp)}</small></span><b class="num ${x.profit >= 0 ? "pos" : "negc"}">${x.profit > 0 ? "+" : ""}${x.profit.toFixed(1)} ${CUR}</b></div>`).join("")}</details>`;
  const ic = { won: ico("won"), lost: ico("lost"), void: ico("void") }, n = S.revAll ? list.length : 6;
  h += list.slice(0, n).map((x) => `<details class="card fold rev" data-k="rev-${esc(x.id)}"><summary><span class="rev-t">${ic[x.tips[0].res]} ${esc(x.home)} — ${esc(x.away)} <b class="num">${x.gh}:${x.ga}</b><small>${dmy(x.kickoff)} · ${esc(x.tips[0].label)} · ${x.tips[0].odds.toFixed(2)}</small></span></summary>
    <p class="prose" style="margin:0">${esc(x.text)}</p>${cl[x.id] ? `<p class="prose" style="margin:8px 0 0"><b>Claude:</b> ${esc(cl[x.id].why)}</p>` : ""}
    ${x.tips.slice(1).map((t) => `<p class="muted" style="margin:6px 0 0">${ic[t.res]} ${esc(t.label)} · ${t.odds.toFixed(2)}</p>`).join("")}</details>`).join("");
  if (list.length > n) h += `<button class="btn full" data-revall type="button">Показать ещё ${list.length - n}</button>`;
  return h;
}
function trackRecord() {
  const s = S.history.picks.filter((x) => x.result && x.result !== "void");
  const days = Object.values(S.stats.days || {}).filter((d) => d.compared.length).slice(-7);
  if (!days.length && s.length < 5) return "";
  let h = `<div class="h"><b>Советы приложения</b></div><div class="card">`;
  if (days.length) h += `<div class="rk"><span>Проверено матчей<small>дней: ${days.length}</small></span><b class="num">${new Set(days.flatMap((d) => d.compared)).size}</b></div>
    <div class="rk"><span>Найдено редких хороших цен</span><b class="num">${new Set(days.flatMap((d) => d.picks)).size}</b></div>`;
  if (s.length >= 5) {
    const pr = s.reduce((a, x) => a + (x.profit || 0), 0);
    h += `<div class="rk"><span>Итог, если ставить по 1 ${CUR}<small>зашло ${s.filter((x) => x.result === "won").length} из ${s.length}</small></span><b class="num ${pr >= 0 ? "pos" : "negc"}">${pr > 0 ? "+" : ""}${pr.toFixed(1)} ${CUR}</b></div>`;
  }
  return h + `</div>`;
}

/* ---------- детальная страница матча ---------- */
function form(s) { return `<span class="form">${esc(s || "—").split("").map((c) => `<span class="${c}">${{ W: "В", D: "Н", L: "П" }[c] || c}</span>`).join("")}</span>`; }
/* «что думают»: мнение каждого источника словами */
/* мнения сайтов: собранные скриптом и найденные Claude; один сайт — один голос */
function expertsOf(m) {
  const cl = claudeOf(m), auto = m.exp || {};
  return [...Object.entries(auto).map(([site, pick]) => ({ site, pick, url: "https://" + site })), ...((cl && cl.experts) || []).filter((e) => !auto[e.site])];
}
function opinions(m, c) {
  const rows = [], cl = claudeOf(m);
  const add = (name, p) => {
    if (!p || OUTS.some((k) => p[k] == null)) return;
    const s = OUTS.slice().sort((a, b) => p[b] - p[a]), two = s.slice(0, 2);
    let t = { 1: "победа хозяев", X: "ничья", 2: "победа гостей" }[s[0]];
    if (p[s[0]] - p[s[1]] < 0.04) t = !two.includes("X") ? "силы равны" : two.includes("1") ? "хозяева не проиграют" : "гости не проиграют";
    if (p[s[0]] < 0.36) t = "без явного мнения";
    rows.push(`<div class="rk"><span>${esc(name)}</span><b>${t}</b></div>`);
  };
  const of = (f) => Object.fromEntries(OUTS.map((k) => [k, c.o[k][f]]));
  if (c.fair) add(c.o["1"].src === "Pinnacle" ? "Pinnacle" : "Рынок", c.p);
  if (c.o["1"].src === "Pinnacle") add("Другие букмекеры", of("market_p"));
  for (const [k, p] of Object.entries(m.src_p || {})) add(srcName(k), p);
  if (cl && cl.p) add("Claude", cl.p);
  const ex = expertsOf(m), tally = OUTS.map((k) => [k, ex.filter((e) => e.pick === k).length]).filter(([, n]) => n);
  if (ex.length > 1) rows.push(`<div class="rk"><span>Сайты с прогнозами<small>собрано: ${ex.length}</small></span><b>${tally.map(([k, n]) => `${{ 1: "хозяева", X: "ничья", 2: "гости" }[k]} ${n}`).join(", ")}</b></div>`);
  for (const e of ex) { const u = safeUrl(e.url); rows.push(`<div class="rk"><span>${u ? `<a href="${esc(u)}" data-link="${esc(u)}" rel="noopener noreferrer">${esc(e.site)}</a>` : esc(e.site)}</span><b>${{ 1: "победа хозяев", X: "ничья", 2: "победа гостей" }[e.pick] || "—"}</b></div>`); }
  return rows.length ? `<div class="card"><h3>Что думают</h3>${rows.join("")}</div>` : "";
}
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
  add(o("1").src ? o("1").src : "Букмекеры", (x) => x.fair_p);
  add("Рынок (медиана)", (x) => x.market_p);
  add("misli.az без маржи", (x) => x.misli_p);
  for (const [n, p] of Object.entries(m.src_p || {})) add(srcName(n), (x, k) => p[k]);
  if (c && c.p) add("Claude", (x, k) => c.p[k]);
  const pk = livePick(m) && m.pick.market === "1x2" ? m.pick.outcome : null;
  return `<details class="card fold" data-k="src"><summary><h3>Проценты всех источников</h3></summary><table class="src"><tr><th>Источник</th><th>П1</th><th>X</th><th>П2</th></tr>
    ${rows.map(([n, v]) => `<tr><td>${esc(n)}</td>${v.map((x, i) => `<td${pk === ["1", "X", "2"][i] ? ' style="color:var(--val)"' : ""}>${x == null ? "—" : pc(x)}<div class="bar"><i style="width:${x == null ? 0 : x * 100}%;${pk === ["1", "X", "2"][i] ? "background:var(--val)" : ""}"></i></div></td>`).join("")}</tr>`).join("")}
    </table></details>`;
}
/* misli.az: ссылка открывает нужный матч, а готовую ставку по ссылке сайт не принимает.
   Поэтому пишем, что там нажать, теми же словами и в тех же вкладках, что на сайте. */
const MISLI = "https://www.misli.az/idman-novleri";
const openUrl = (u) => (tg ? tg.openLink(u) : window.open(u, "_blank", "noopener"));
const misliUrl = (id, kickoff) => (/^\d+$/.test(String(id)) && kickoff > Date.now() ? `${MISLI}-canli-merc-teferruati/futbol/${id}` : `${MISLI}/futbol`);
function misliPath(b) {
  const o = String(b.outcome), ln = b.line ?? null, au = (c) => (c === "O" ? "ÜST" : "ALT"), yn = (c) => (c === "Y" ? "Bəli" : "Xeyr");
  const side = { 1: "ESK", 2: "QK", X: "Bərabərlik" };
  const f = {
    "1x2": () => ["Populyar", "Oyun Nəticəsi 1X2", o],
    dc: () => ["Populyar", "Cüt Şans", o],
    dnb: () => ["Populyar", "Bərabərlik Geri Ödəniş", o],
    btts: () => ["Populyar", "Hər İki Komanda Qol Vuracaq", yn(o)],
    ou: () => ["Populyar", "Alt/Üst", `${ln} ${au(o)}`],
    hou: () => ["Qollar", "ESK Alt/Üst", `${ln} ${au(o)}`],
    aou: () => ["Qollar", "QK Alt/Üst", `${ln} ${au(o)}`],
    rng: () => ["Qollar", "Ümumi Qollar (qol aralığı)", o === "6-99" ? "6+" : o],
    hc: () => ["Foralar", `Fora 1X2, строка, где +${Math.abs(ln)} ${ln > 0 ? "слева" : "справа"}`, o],
    ro: () => ["İkili", `Oyun Nəticəsi 1X2 + Alt/Üst ${ln}`, `${o[0]}+${au(o[1])}`],
    rb: () => ["İkili", "Oyun Nəticəsi 1X2 + Hər İki Komanda Qol Vuracaq", `${o[0]} + ${yn(o[1])}`],
    ob: () => ["İkili", `Alt/Üst ${ln} + Hər İki Komanda Qol Vuracaq`, `${o[0] === "O" ? "Üst" : "Alt"} + ${yn(o[1])}`],
    or: () => ["İkili", `${side[o[0]]} və ya ${o[1] === "O" ? "Üst" : "Alt"} ${ln}`, "Bəli"],
    hwn: () => ["İkili", "ESK Qol Buraxmadan Qazanacaq", "Bəli"],
    awn: () => ["İkili", "QK Qol Buraxmadan Qazanacaq", "Bəli"],
  }[b.market];
  return f ? f() : null;
}
const pathHtml = (b) => { const p = misliPath(b); return p ? `${esc(p[0])} → ${esc(p[1])} → <b>${esc(p[2])}</b>` : ""; };
/* купон по шагам: корзина misli сама копит ставки, пока матчи открываются в одном браузере */
function buildStart(cp) {
  const c = cp === "own" ? null : S.coupons.list.find((x) => x.id === cp);
  const legs = cp === "own" ? draftLegs().filter((l) => !l.gone).map((l) => ({ id: l.mid, home: l.home, away: l.away, kickoff: l.kickoff, market: l.market, line: l.line, outcome: l.outcome, label: l.label, odds: l.o.odds }))
    : c ? c.legs.map((g) => ({ id: g.mid, home: g.home, away: g.away, kickoff: g.kickoff, market: g.market || "1x2", line: g.line ?? null, outcome: g.outcome, label: g.label || "Победа " + (g.outcome === "1" ? g.home : g.away), odds: g.odds })) : [];
  if (!legs.length) return;
  S.build = { cp, legs, done: [] };
  buildModal();
}
function buildModal() {
  const { cp, legs, done } = S.build, next = legs.findIndex((l, i) => !done.includes(i) && l.kickoff > Date.now());
  modal(`<h2>Собрать на misli.az</h2><p class="muted m-sub">Открывай матчи по очереди и нажимай нужный коэффициент. Ставки сами копятся в купоне misli. Сумму и «İndi Oyna» нажимаешь ты.</p>
    <div class="steps">${legs.map((l, i) => { const late = l.kickoff <= Date.now(); return `<button class="step${i === next ? " now" : ""}" data-step="${i}" ${late ? "disabled" : ""} type="button"><span class="step-n">${done.includes(i) ? ico("won") : i + 1}</span>
      <span class="step-t">${esc(l.home)} — ${esc(l.away)}<small>${esc(l.label)} · ${l.odds.toFixed(2)}</small><small class="path">${late ? "матч уже начался" : pathHtml(l)}</small></span></button>`; }).join("")}</div>
    <div class="stack">${next >= 0 ? `<button class="btn pri" data-step="${next}" type="button">Открыть матч ${next + 1} из ${legs.length}</button>` : ""}
    <button class="btn${next < 0 ? " pri" : ""}" data-cpbet="${esc(cp)}" type="button">Я поставил, записать</button>
    <button class="btn ghost" data-close type="button">Закрыть</button></div>`);
}
const betAttr = (mk, o) => `data-bet="${esc([mk.key, o.key, mk.line ?? ""].join("|"))}"`;
/* советы по этому матчу: главный крупно, остальные ниже */
function tipsCard(m) {
  const [main, ...rest] = m.tips || [];
  if (!main) return "";
  const place = (t) => `<p class="muted az">На misli: ${pathHtml({ market: t.m, line: t.l, outcome: t.o })}</p>`;
  const bet = isBet(m, main);
  return `<div class="card${bet || !main.ai ? " win" : ""}"><h3>${bet || !main.ai ? "Что ставить" : "Самая подходящая ставка"}</h3>${vdOf(m, main)}
    <button class="verdict tip1" data-tip="${esc(main.k)}" type="button">${betBox(main.label, main.p, main.odds)}</button>
    ${againstNote(m, main) ? `<p class="note">${esc(againstNote(m, main))}</p>` : ""}<p class="prose" style="margin:10px 0 0">${esc(main.why)}</p>${aiCard(m, main)}${place(main)}
    ${isGood(m, main) || tipChip(m, main) ? `<div class="chips">${isGood(m, main) ? `<span class="chip v">цена выше обычной</span>` : ""}${tipChip(m, main)}</div>` : ""}
    ${rest.length ? `<div class="alt-h">Ещё подходит</div>` + rest.map((t) => `<button class="alt" data-tip="${esc(t.k)}" type="button"><span>${esc(t.label)}<small>${FAMS[t.fam]} · шанс ${pc(t.p)}</small></span><b class="num">${t.odds.toFixed(2)}</b></button>
      <details class="fold in alt-w" data-k="why-${esc(t.k)}"><summary>Почему</summary>${againstNote(m, t) ? `<p class="note">${esc(againstNote(m, t))}</p>` : ""}<p class="prose" style="margin:0">${esc(t.why)}</p>${vdOf(m, t)}${place(t)}${tipChip(m, t)}</details>${aiCard(m, t)}`).join("") : ""}
    <p class="muted" style="margin:12px 0 0">Нажми на ставку, чтобы открыть её на misli, добавить в купон или записать.${main.ev < 0 ? ` Если ставить так всегда, в среднем теряешь около ${Math.max(1, Math.round(-main.ev * 100))}\u00a0${CUR} с каждых 100.` : ""}</p>
    <div class="btns"><button class="btn full" data-misli="${esc(m.id)}" type="button">Открыть матч на misli.az</button></div></div>`;
}
function marketsCard(m) {
  const rows = m.more || [];
  if (!rows.length) return `<details class="card fold" data-k="mk"><summary><h3>Ставки misli</h3></summary>${m.markets.map((mk) => `<div class="mk"><div class="mk-h"><span>${esc(mk.name)}</span></div>
    <div class="mk-o">${mk.outcomes.map((o) => `<button class="mo" ${betAttr(mk, o)} type="button"><div class="l">${esc(o.label)}</div><div class="od">${o.odds.toFixed(2)}</div></button>`).join("")}</div></div>`).join("")}</details>`;
  return `<details class="card fold" data-k="mk"><summary><h3>Другие ставки на этот матч</h3></summary>${Object.entries(FAMS).map(([f, name]) => {
    const x = rows.filter((t) => t.fam === f);
    return x.length ? `<div class="alt-h">${name}</div>` + x.map((t) => `<button class="alt" data-tip="${esc(t.k)}" type="button"><span>${esc(t.label)}<small>шанс ${pc(t.p)}</small></span><b class="num">${t.odds.toFixed(2)}</b></button>`).join("") : "";
  }).join("")}<p class="muted">Угловые, карточки и ставки на игроков не разбираю: для них нет бесплатной статистики.</p></details>`;
}
const FACT = { injuries: "Травмы", lineups: "Составы", motivation: "Мотивация", fatigue: "Усталость и календарь", tactics: "Тактика", coach: "Тренер", home_away: "Дома и в гостях" };
function claudeCard(m) {
  const c = claudeOf(m);
  if (!c) return "";
  const same = livePick(m) && c.for_pick === m.pick.key, at = c.at || S.claude.generated_at;
  const head = !same ? "" : c.verdict === "bet" ? "Согласен с этой ставкой" : c.verdict === "against" ? "Против этой ставки" : "Лучше пропустить";
  const pts = c.points || [], src = (c.sources || []).filter((s) => safeUrl(s.url));
  return `<div class="card claude"><h3>Разбор Claude</h3>${head ? `<div class="big2">${head}</div>` : ""}
    ${c.summary ? `<p class="prose" style="margin:0">${esc(c.summary)}</p>` : ""}
    ${Object.keys(c.reject || {}).length ? `<div class="alt-h">Отклонил</div><ul class="reasons" style="margin:0">${Object.entries(c.reject).map(([k, why]) => { const t = allTips(m).find((x) => x.k === k); return `<li>${t ? `<b>${esc(t.label)}.</b> ` : ""}${esc(why)}</li>`; }).join("")}</ul>` : ""}
    ${Object.keys(c.factors || {}).length ? `<details class="fold in" data-k="clf"><summary>Что проверил</summary>${Object.entries(c.factors).map(([k, x]) => `<div class="rk"><span>${FACT[k] || esc(k)}<small>${esc(x)}</small></span></div>`).join("")}${(c.missing || []).length ? `<p class="muted" style="margin:10px 0 0">Не удалось узнать: ${esc(c.missing.join(", "))}.</p>` : ""}</details>` : ""}
    ${pts.length || src.length ? `<details class="fold in" data-k="cl"><summary>Факты и ссылки</summary>
      <ul class="reasons">${pts.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <ul class="src-links">${src.map((s) => `<li>${spr("link")}<a href="${esc(safeUrl(s.url))}" data-link="${esc(safeUrl(s.url))}" rel="noopener noreferrer">${esc(s.title || s.url)}</a></li>`).join("")}</ul></details>` : ""}
    ${at ? `<p class="muted" style="margin:8px 0 0">${dmy(at)}, ${hm(at)}</p>` : ""}</div>`;
}
function detail(m) {
  const p = m.pick;
  let h = `<div class="d-head"><div class="lg-n">${esc(m.league_name)}</div>
    <div class="d-teams"><div class="p1"><small>П1</small>${spr("player")}<b>${esc(m.home)}</b></div><span class="vs">VS<em>${hm(m.kickoff)}</em></span><div class="p2"><small>П2</small>${spr("player", "", { A: "#2E7BFF", a: "#1B3FA0" })}<b>${esc(m.away)}</b></div></div>
    <div class="cd">${dmy(m.kickoff)} · ${rel(m.kickoff)}${m.mbs > 1 ? " · " + mbsText(m.mbs) : ""}</div>
    ${m.home_az && m.home_az !== m.home ? `<div class="muted" style="margin-top:4px">на misli.az: ${esc(m.home_az)} — ${esc(m.away_az)}</div>` : ""}</div>`;
  const c = chances(m), open = m.kickoff > Date.now();
  let odds3 = "";
  if (c) {
    const g = S.guess[m.id];
    odds3 = `<div class="card"><div class="big2">${c.say}</div><div class="p3">${OUTS.map((k) => `<div class="${k === c.fav ? "f" : ""}"><small>${k === "X" ? "Ничья" : k === "1" ? "Хозяева" : "Гости"}</small><b class="num">${pc(c.p[k])}</b></div>`).join("")}</div>${bar3(c)}
      ${c.fair ? "" : `<p class="muted" style="margin:10px 0 0">Проценты посчитаны по ценам самой misli.</p>`}
      ${open || g ? `<div class="guess"><span>Твой прогноз</span>${OUTS.map((k) => `<button class="${g === k ? "on" : ""}" data-guess="${k}" ${open ? "" : "disabled"} type="button">${outName(k)}</button>`).join("")}</div>` : ""}</div>`;
  }
  if (livePick(m) && !(m.tips || []).some((t) => isGood(m, t))) {
    const st = p.ai && p.ai.verdict !== "BET" ? 0 : stakeFor(p.p, p.odds, (p.ai || {}).share), row = { ...p, k: "pick" };
    h += `<div class="card win"><h3>Цена выше обычной</h3>${vdOf(m, row)}${betBox(p.label, p.p, p.odds)}
      <p class="prose" style="margin:10px 0 0">Шанс примерно ${Math.round(p.p * 100)} из 100, а misli платит так, будто он ${Math.round(100 / p.odds)}. Такое бывает редко. Ставка всё равно может проиграть.${st ? ` По твоим настройкам это ${money(st)}.` : ""}</p>${aiCard(m, row)}
      <div class="btns"><button class="btn pri" data-place type="button">Записать ставку</button><button class="btn" data-misli="${esc(m.id)}" type="button">Открыть на misli.az</button></div></div>`;
  }
  h += tipsCard(m) + odds3;
  if (c) h += opinions(m, c);
  h += claudeCard(m) + sourcesTable(m) + moveCard(m) + marketsCard(m);
  if (m.stat) {
    const t = [m.stat.home, m.stat.away], row = (name, f) => `<tr><td>${name}</td>${t.map((x) => `<td>${f(x)}</td>`).join("")}</tr>`;
    h += `<details class="card fold" data-k="form"><summary><h3>Форма и таблица</h3></summary>
      <table class="src"><tr><th></th><th>${esc(m.home)}</th><th>${esc(m.away)}</th></tr>
      ${row("Последние 5 игр", (x) => form(x.form))}${row("Забивает в среднем", (x) => x.gf.toFixed(1))}${row("Пропускает в среднем", (x) => x.ga.toFixed(1))}
      ${row("Место в лиге", (x) => x.pos)}${row("Очки", (x) => `${x.pts} за ${x.pl} игр`)}</table>
      <p class="muted" style="margin:10px 0 0">Голы посчитаны за последние 5 игр, самая свежая игра справа.</p>
      ${(m.h2h || []).length ? `<div class="alt-h">Прошлые встречи</div>${m.h2h.map((r) => `<div class="rk"><span>${esc(r.h)} — ${esc(r.a)}<small>${dmy(r.k)} ${loc(r.k).getUTCFullYear()}</small></span><b class="num">${r.gh}:${r.ga}</b></div>`).join("")}<p class="muted" style="margin:10px 0 0">На шанс не влияют: старые встречи плохо предсказывают новую.</p>` : ""}</details>`;
  }
  if (m.kickoff > Date.now()) h += `<div class="banner info">Составы выходят примерно за час до матча. Посмотри их на misli или в новостях.</div>`;
  return h;
}
function openMatch(id) {
  const m = matchById(id);
  if (!m) return;
  S.openId = String(id);
  $("#sheetBody").innerHTML = detail(m);
  $("#sheet").classList.add("open");
  $("#sheet").scrollTop = 0;
  $("#sheet").setAttribute("aria-hidden", "false");
  render();
  if (tg) { tg.BackButton.show(); tg.HapticFeedback && tg.HapticFeedback.impactOccurred("light"); }
}
function closeSheet() {
  $("#sheet").classList.remove("open");
  $("#sheet").setAttribute("aria-hidden", "true");
  S.openId = null;
  render();
  if (tg) tg.BackButton.hide();
}

/* ---------- вкладка «Мои ставки» ---------- */
function bankChart() {
  const s = settled().slice().sort((a, b) => (a.settledAt || 0) - (b.settledAt || 0));
  if (s.length < 2) return "";
  let v = S.settings.bank;
  const pts = [v, ...s.map((b) => (v += profitOf(b)))];
  const min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1;
  /* столбики вместо плавной линии; длинную историю сжимаем до 60 штук */
  const N = Math.min(60, pts.length), col = Array.from({ length: N }, (_, i) => pts[Math.round(i * (pts.length - 1) / (N - 1))]);
  const bars = col.map((y, i) => { const h = 2 + Math.round((y - min) / span * 22); return `M${i} ${26 - h}h.9v${h}h-.9z`; }).join("");
  const up = pts[pts.length - 1] >= pts[0];
  return `<div class="card"><h3>Как менялся банк</h3><svg class="chart" viewBox="0 0 ${N} 26" preserveAspectRatio="none" shape-rendering="crispEdges" aria-hidden="true"><path fill="${up ? "#39E75F" : "#FF5A5A"}" d="${bars}"/></svg><div class="sum"><span>Было <b class="num">${money(pts[0])}</b></span><span>Стало <b class="num">${money(pts[pts.length - 1])}</b></span></div></div>`;
}
const betButtons = (b) => {
  const id = esc(b.id), res = (k, n) => `<button data-res="${k}" data-id="${id}" type="button">${n}</button>`;
  return `<div class="bet-act">${b.status === "open" ? res("won", "Выиграла") + res("lost", "Проиграла") + res("void", "Возврат") : res("open", "Вернуть в «ждём»")}
    <button data-del="${id}" type="button" aria-label="Удалить ставку">${ico("lost")}</button></div>`;
};
function viewBets() {
  const s = settled().filter((b) => b.status !== "void"), pr = s.reduce((a, b) => a + profitOf(b), 0);
  const stop = stopState();
  let h = stop ? `<div class="banner stop">${STOP_IC}<span>${esc(stop)}</span></div>` : "";
  if (s.length) {
    h += `<div class="stats"><div class="stat"><small>Банк</small><b>${money(bankNow())}</b></div>
      <div class="stat"><small>Итог</small><b class="${pr >= 0 ? "pos" : "negc"}">${pr > 0 ? "+" : ""}${money(pr)}</b></div>
      <div class="stat"><small>Угадано</small><b>${s.filter((b) => b.status === "won").length} из ${s.length}</b></div></div>`;
    const turn = s.reduce((a, b) => a + b.stake, 0), cl = s.filter((b) => b.closeFair).map((b) => b.odds / b.closeFair - 1), avg = cl.length ? cl.reduce((a, x) => a + x, 0) / cl.length : null;
    const r = (n, v, t) => `<div class="rk"><span>${n}<small>${t}</small></span><b class="num ${v >= 0 ? "pos" : "negc"}">${pct1(v)}</b></div>`;
    h += `<details class="card fold" data-k="myroi" style="margin-top:12px"><summary><h3>Мои показатели</h3></summary>${r("Итог с оборота (yield)", pr / turn, `поставлено всего ${money(turn)}`)}${S.settings.bankSet ? r("Рост банка (ROI)", pr / S.settings.bank, `начинал с ${money(S.settings.bank)}`) : ""}
      ${avg == null ? "" : r("CLV", avg, `насколько мои цены лучше последней цены рынка, ставок: ${cl.length}`)}${s.length < 100 ? `<p class="muted">Пока ставок меньше 100, это больше удача, чем умение.</p>` : ""}</details>`;
    h += `<div style="margin-top:12px">${bankChart()}</div>`;
  }
  h += `<div class="h"><b>Мои ставки</b><button class="lg" data-add type="button">+ Своя ставка</button></div>`;
  if (!S.bets.length) return h + `<div class="empty">${spr("disk")}<b>Здесь будут твои ставки</b>Поставил на misli? Открой матч и нажми на коэффициент. Тут увидишь, в плюсе ты или в минусе.<button class="btn full" data-tab="matches" type="button">Открыть матчи</button></div><div class="empties" aria-hidden="true">${[1, 2, 3].map((i) => `<div class="bet"><div class="slot"><span>Слот 0${i}</span><span>пусто</span></div></div>`).join("")}</div>`;
  const list = S.bets.slice().sort((a, b) => (a.status === "open" ? 0 : 1) - (b.status === "open" ? 0 : 1) || b.placedAt - a.placedAt);
  h += list.map((b, i) => `<div class="bet"><div class="slot"><span>Слот ${pad(i + 1)} · ${dmy(b.placedAt)}</span><span class="st ${b.status}">${{ open: "ждём", won: "выигрыш", lost: "проигрыш", void: "возврат" }[b.status]}</span></div><div class="bet-top">${esc(b.home ? b.home + " — " + b.away : b.label)}</div>
    <div class="bet-sub">${b.home ? esc(b.label) + " · " : ""}<span class="num">${b.odds.toFixed(2)}</span> × ${money(b.stake)}${b.score ? " · счёт " + esc(b.score) : ""}${b.status !== "open" ? ` · <b class="${profitOf(b) >= 0 ? "pos" : "negc"}">${profitOf(b) >= 0 ? "+" : ""}${money(profitOf(b))}</b>` : ""}</div>
    ${b.legs ? betLegs(b) : ""}
    ${b.status === "open" && !b.mid && !b.legs && !b.cid ? betButtons(b) : `<details class="fold in" data-k="bet-${esc(b.id)}"><summary>${b.status === "open" ? "Отметить вручную" : "Изменить"}</summary>${betButtons(b)}</details>`}</div>`).join("");
  return h;
}

/* ---------- вкладка «Ещё» ---------- */
function seg(name, opts, cur) {
  return `<div class="seg">${opts.map(([v, l]) => `<button class="${v === cur ? "on" : ""}" data-set="${name}" data-val="${v}" type="button">${l}</button>`).join("")}</div>`;
}
function viewMore() {
  const st = S.settings, d = S.data;
  let h = "";
  h += `<div class="h" style="margin-top:4px"><b>Деньги</b></div><div class="set">
    <div class="set-row"><label>Банк<small>сколько не жалко проиграть</small></label><input type="number" inputmode="decimal" data-num="bank" value="${st.bankSet ? st.bank : ""}" placeholder="100"></div>
    <div class="set-row"><label>Размер ставки</label>${seg("kellyFrac", [[0.125, "маленький"], [0.25, "обычный"]], st.kellyFrac)}</div>
    <div class="set-row"><label>Не больше за раз<small>часть банка</small></label>${seg("maxPct", [[1, "1%"], [2, "2%"], [3, "3%"]], st.maxPct)}</div>
    <div class="set-row"><label>Сколько можно проиграть за день<small>0 значит без лимита</small></label><input type="number" inputmode="decimal" data-num="dayLossLimit" value="${st.dayLossLimit}"></div>
    <div class="set-row"><label>Пауза после проигрышей подряд</label>${seg("stopAfter", [[0, "выкл"], [3, "3"], [5, "5"]], st.stopAfter)}</div></div>
    <div class="h"><b>Звук</b></div><div class="set"><div class="set-row"><label>Звуки игры</label>${seg("sound", [[0, "выкл"], [0.5, "тихо"], [1, "громче"]], st.sound)}</div></div>
    <details class="card fold" data-k="how"><summary><h3>Как это работает</h3></summary><div class="prose">
    <p><b>Советы.</b> Беру все ставки misli на матч, которые можно проверить по счёту: победы, форы, тоталы, голы команд, обе забьют, комбо. Считаю, сколько голов ждать от каждой команды, и выбираю ставки, где шанс хороший, а misli забирает меньше.</p>
    <p><b>Откуда шанс.</b> В основном из цен букмекеров, немного из результатов команд в этом сезоне. Обычно букмекеры точнее, поэтому их вес больше.</p>
    <p><b>Цвет шанса.</b> Зелёный: 60% и больше. Жёлтый: 50–59%. Красный: меньше 50%, такая ставка чаще проигрывает.</p>
    <p><b>Таблички.</b> BET: ставка выгодная. NO BET: лучше пропустить. WATCHLIST: похоже на выгоду, но пока рано. FREE PLAY: только для интереса.</p>
    <p><b>Лучший совет дня.</b> Среди советов с шансом от 50% тот, что выгоднее по цене misli и форме команд. Он тоже может проиграть.</p>
    <p><b>Цена выше обычной.</b> Редкий случай, когда misli платит больше, чем стоит ставка.</p>
    <p><b>Работа над ошибками.</b> После матча сравниваю совет со счётом и понемногу меняю расчёт. Это делает шансы точнее, но не гарантирует плюс.</p>
    <p><b>Сумма.</b> Не больше ${st.maxPct}% банка за раз.</p>
    <p><b>Купон вечера.</b> Беру советы разных видов, где misli забирает меньше. Чем больше матчей в купоне, тем больше общая наценка, поэтому в среднем он в минусе. Счёт обновляется примерно раз в 15 минут.</p>
    <p><b>День отдыха.</b> Если за сутки (с 06:00 до 06:00) меньше двух матчей, бот проверяет цены раз в 6 часов, а не каждые 15 минут. Единственный матч проверит за час до начала и после игры.</p>
    <p><b>Мой купон.</b> Нажми на коэффициент в матче и выбери «Добавить в мой купон». Итоги по Азербайджану, Турции, Лиге Европы и Лиге конференций могут не прийти, тогда отметь результат в журнале сам.</p>
    <p><b>MBS 2.</b> Матч можно поставить только в экспрессе, минимум два события.</p>
    <p><b>Честно.</b> Гарантий прибыли нет. Ставь только то, что готов потерять.</p></div></details>`;
  const lg = (S.ai || {}).leagues || [];
  if (S.know) h += `<details class="card fold" data-k="know"><summary><h3>База знаний</h3></summary>${S.know.sections.map((x, i) => `<details class="fold in" data-k="know-${i}"><summary>${esc(x.t)}</summary><ul class="reasons" style="margin:0">${x.x.map((y) => `<li>${esc(y)}</li>`).join("")}</ul></details>`).join("")}
    ${lg.length ? `<details class="fold in" data-k="know-lg"><summary>Лиги в цифрах</summary><table class="src"><tr><th>Лига</th><th>Голов</th><th>Ничьих</th><th>Наценка</th></tr>${lg.map((l) => `<tr><td>${esc(l.name)}</td><td>${l.goals ? l.goals.toFixed(1) : "—"}</td><td>${l.draw ? pc(l.draw) : "—"}</td><td>${pc(l.margin, 1)}</td></tr>`).join("")}</table>
    <p class="muted">Голы и ничьи: за этот сезон, по сыгранным матчам. Наценка: сколько misli забирает на ставках «кто победит».</p></details>` : ""}</details>`;
  if (d) {
    const s = d.status, oa = s.oddsapi || {}, fd = s.footballdata || {};
    h += `<details class="card fold" data-k="own"><summary><h3>Состояние данных</h3></summary>
      <div class="set-row"><label>misli.az<small>${s.misli.ok ? "работает" : "не отвечает"}</small></label><span class="num">${s.misli.count} матчей</span></div>
      <div class="set-row"><label>The Odds API (Pinnacle)<small>осталось запросов в этом месяце</small></label><span class="num">${oa.remaining ?? "—"}</span></div>
      <div class="set-row"><label>football-data.org<small>результаты и форма команд</small></label><span>${!fd.key ? "нужен ключ" : fd.ok ? "работает" : "не отвечает"}</span></div>
      <div class="set-row"><label>ONIBET AI<small>${(S.ai || {}).scan ? `проверено ставок: ${S.ai.scan.bets}` : "ещё не считал"}</small></label><span class="num">${S.ai && S.ai.at ? hm(S.ai.at) : "—"}</span></div>
      <div class="set-row"><label>Claude<small>последний разбор</small></label><span class="num">${S.claude.generated_at ? dmy(S.claude.generated_at) + " " + hm(S.claude.generated_at) : "—"}</span></div>
      <div class="set-row"><label>Telegram-уведомления</label><span>${s.telegram && s.telegram.configured ? "вкл" : "не настроены"}</span></div></details>`;
    if (d.errors && d.errors.length) h += `<details class="card"><summary class="muted">Технические сообщения (${d.errors.length})</summary><ul class="reasons">${d.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></details>`;
  }
  h += `<div class="btns"><button class="btn full" data-promo type="button">Акции misli: проверить</button></div>
    <p class="muted" style="margin:8px 2px 16px">Бонус может перекрыть наценку, но только при мягких условиях отыгрыша. Сначала прочитай их.</p>`;
  h += `<p class="muted" style="margin:0 2px 16px">Football data provided by the Football-Data.org API</p>`;
  h += `<div class="btns"><button class="btn danger full" data-reset type="button">Удалить все мои ставки</button></div>
    <p class="muted" style="text-align:center;margin-top:16px">18+ · Ставки — это риск. Если игра перестала быть развлечением, сделай паузу.</p>`;
  return h;
}

/* ---------- модальные окна ---------- */
let modalFrom = null;
const modalOpen = () => $("#modal").classList.contains("open");
function modal(html) {
  if (!modalOpen()) modalFrom = document.activeElement;
  $("#modalCard").innerHTML = html;
  $("#modal").classList.add("open"); $("#modal").setAttribute("aria-hidden", "false");
  $("#modalCard").focus({ preventScroll: true });
  if (tg) tg.BackButton.show();
}
function closeModal() {
  if (!modalOpen()) return;
  $("#modal").classList.remove("open"); $("#modal").setAttribute("aria-hidden", "true");
  if (modalFrom && modalFrom.isConnected) modalFrom.focus({ preventScroll: true });
  if (tg && !S.openId) tg.BackButton.hide();
}
/* «Назад» закрывает то, что сверху: сначала окно, потом матч */
function goBack() { if (modalOpen() || S.openId) sfx("back"); if (modalOpen()) closeModal(); else if (S.openId) closeSheet(); }
let toastT = 0, undoFn = null;
function toast(t, undo) {
  const el = $("#toast");
  clearTimeout(toastT); undoFn = undo || null;
  el.innerHTML = `${spr("coin")}<span>${esc(t)}</span>${undo ? '<button data-undo type="button">Вернуть</button>' : ""}`;
  el.classList.toggle("act", !!undo); el.classList.add("on");
  toastT = setTimeout(() => { el.classList.remove("on"); undoFn = null; }, undo ? 6000 : 1800);
}
function setDraft(next, text) {
  const was = S.draft;
  sfx("remove"); S.draft = next; saveDraft(); render();
  toast(text, () => { S.draft = was; saveDraft(); render(); });
}
function placeHead({ m, b }) {
  const [main, note] = splitLabel(b.label);
  return `<h2>${esc(main)}</h2><p class="muted m-sub">${note ? esc(note) + "<br>" : ""}${esc(m.home)} — ${esc(m.away)}</p>`;
}
/* шаг 1: что сделать со ставкой; запись в журнал открывается отдельно */
function placeModal(m, b) {
  S.placing = { m, b };
  if (m.kickoff <= Date.now()) { placeForm(); return; }
  const was = S.draft.find((d) => String(d.mid) === String(m.id)), same = was && was.market === b.market && was.outcome === b.outcome && (was.line ?? null) === (b.line ?? null);
  modal(`${placeHead(S.placing)}
    <div class="m-nums">${b.fairP ? `<span><b class="num c-${lvl(b.fairP)}">${Math.round(b.fairP * 100)}%</b> шанс</span>` : ""}<span><b class="num">${b.odds.toFixed(2)}</b> коэффициент</span></div>
    ${misliPath(b) ? `<p class="note path">На misli нажми: ${pathHtml(b)}</p>` : ""}
    <div class="stack"><button class="btn pri" data-misli="${esc(m.id)}" type="button">Открыть на misli.az</button>
    ${same ? `<button class="btn danger" data-drm="${esc(m.id)}" type="button">Убрать из моего купона</button>` : `<button class="btn" data-draft type="button">${was ? "Заменить ставку в моём купоне" : "Добавить в мой купон"}</button>`}
    <button class="btn" data-record type="button">Уже поставил, записать в журнал</button>
    <button class="btn ghost" data-close type="button">Закрыть</button></div>`);
}
/* шаг 2: запись в журнал */
function placeForm() {
  const { b } = S.placing;
  modal(`${placeHead(S.placing)}
    <div class="two"><div class="field"><label for="fOdds">Коэффициент на misli</label><input class="num" id="fOdds" type="number" step="0.01" inputmode="decimal" value="${b.odds}"></div>
    <div class="field"><label for="fStake">Сумма, ${CUR}</label><input class="num" id="fStake" type="number" step="0.1" inputmode="decimal" value="${b.stake || ""}"></div></div>
    <div class="btns"><button class="btn" data-close type="button">Отмена</button><button class="btn pri" data-save="match" type="button">Записать</button></div>`);
}
function betLabel(m, mk, o) {
  if (mk.key === "1x2") return { 1: "Победа " + m.home, X: "Ничья", 2: "Победа " + m.away }[o.key];
  if (mk.key === "dc") return { "1X": m.home + " не проиграет", X2: m.away + " не проиграет", 12: "Без ничьей" }[o.key];
  if (mk.key === "ou") return `${o.key === "O" ? "Больше" : "Меньше"} ${mk.line} голов`;
  return o.key === "Y" ? "Обе забьют" : "Хотя бы одна не забьёт";
}
function manualModal() {
  modal(`<h2>Своя ставка</h2><div class="field"><label for="fLabel">Что поставил</label><input id="fLabel" placeholder="Например: Карабах П1 + ТБ 2.5"></div>
    <div class="two"><div class="field"><label for="fOdds">Коэффициент</label><input class="num" id="fOdds" type="number" step="0.01" inputmode="decimal"></div>
    <div class="field"><label for="fStake">Сумма, ${CUR}</label><input class="num" id="fStake" type="number" step="0.1" inputmode="decimal"></div></div>
    <div class="btns"><button class="btn" data-close type="button">Отмена</button><button class="btn pri" data-save="manual" type="button">Сохранить</button></div>`);
}

/* ---------- рендер и события ---------- */
const PATHS = { matches: "C:\\ONIBET\\", rating: "C:\\STATS\\", bets: "A:\\SAVE\\", more: "BIOS\\" };
let screenKey = "", bootT = 0;
const TITLES = { matches: "Матчи", rating: "Аналитики", bets: "Журнал", more: "Настройки" };
/* перерисовка не закрывает раскрытые блоки и не сбивает прокрутку лиг */
function paint(el, html) {
  const open = new Set([...el.querySelectorAll("details[open]")].map((d) => d.dataset.k));
  const x = [".lgs", ".days"].map((q) => [q, ($(q, el) || {}).scrollLeft || 0]);
  el.innerHTML = html;
  el.querySelectorAll("details").forEach((d) => { if (open.has(d.dataset.k)) d.open = true; });
  x.forEach(([q, v]) => { const e = $(q, el); if (e && v) e.scrollLeft = v; });
}
const fitTop = () => document.documentElement.style.setProperty("--top-h", $(".top").offsetHeight + "px");
function render() {
  $("#topTitle").textContent = TITLES[S.tab]; $("#path").textContent = PATHS[S.tab];
  document.body.dataset.tab = S.tab;
  if (!S.data && (S.tab === "matches" || S.tab === "rating")) $("#view").innerHTML = emptyData();
  else paint($("#view"), { matches: viewMatches, rating: viewRating, bets: viewBets, more: viewMore }[S.tab]());
  const now = [S.tab, S.sec, S.cp].join(), v = $("#view");
  if (now !== screenKey) { screenKey = now; v.classList.remove("boot"); void v.offsetWidth; v.classList.add("boot"); clearTimeout(bootT); bootT = setTimeout(() => v.classList.remove("boot"), 700); } // переход только при смене раздела
  document.querySelectorAll(".tabs button").forEach((b) => { const on = b.dataset.tab === S.tab; b.classList.toggle("on", on); on ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"); });
  statusLine(); fitTop();
  const bar = $("#cpBar"), k = S.draft.length;
  bar.classList.toggle("on", k > 0 && (!!S.openId || S.tab !== "matches" || S.sec !== "coupon" || S.cp !== "own"));
  bar.classList.toggle("low", !!S.openId);
  bar.innerHTML = `${spr("chest")}Мой купон: ${k} ${plural(k, "матч", "матча", "матчей")}`;
  const m = S.openId && matchById(S.openId);
  if (m) paint($("#sheetBody"), detail(m));
}
document.addEventListener("click", async (e) => {
  const t = e.target.closest("button, a");
  if (!t) return;
  const ds = t.dataset;
  if (ds.tab) { if (S.tab === ds.tab && ds.tab === "matches") S.sec = "tips"; S.tab = ds.tab; $("#view").innerHTML = ""; window.scrollTo(0, 0); render(); return; }
  if (ds.open) { openMatch(ds.open); return; }
  if (ds.day) { S.day = ds.day; render(); return; }
  if (ds.lg) { S.league = ds.lg; render(); return; }
  if (ds.guess) { const m = matchById(S.openId); if (m && m.kickoff > Date.now()) { saveGuess(m.id, ds.guess); render(); } return; }
  if (ds.place !== undefined) {
    const m = matchById(S.openId);
    if (!m || !livePick(m)) { toast("Цена уже изменилась"); render(); return; }
    const p = m.pick;
    placeModal(m, { market: p.market, line: p.line ?? null, outcome: p.outcome, label: p.label, odds: p.odds, fairP: p.p, stake: p.ai && p.ai.verdict !== "BET" ? 0 : stakeFor(p.p, p.odds, (p.ai || {}).share) });
    placeForm();
    return;
  }
  if (ds.bet) {
    const m = matchById(S.openId), [mk, o, line] = ds.bet.split("|");
    const M = m && m.markets.find((x) => x.key === mk && String(x.line ?? "") === line), O = M && M.outcomes.find((x) => x.key === o);
    if (O) placeModal(m, { market: mk, line: M.line ?? null, outcome: o, label: betLabel(m, M, O), odds: O.odds, fairP: lineOk(m) ? O.fair_p : null });
    return;
  }
  if (ds.tip) {
    const m = matchById(S.openId), t = m && allTips(m).find((x) => x.k === ds.tip);
    if (t) placeModal(m, { market: t.m, line: t.l, outcome: t.o, label: t.label, odds: t.odds, fairP: t.p });
    return;
  }
  if (ds.revall !== undefined) { S.revAll = true; render(); return; }
  if (ds.cp) { S.cp = ds.cp; render(); return; }
  if (ds.draft !== undefined) { addDraft(S.placing.m, S.placing.b); return; }
  if (ds.undo !== undefined) { const f = undoFn; undoFn = null; $("#toast").classList.remove("on"); if (f) { sfx("coin"); f(); } return; }
  if (ds.drm) { closeModal(); setDraft(S.draft.filter((d) => String(d.mid) !== ds.drm), "Матч убран из купона"); return; }
  if (ds.dclear !== undefined) { setDraft([], "Купон очищен"); return; }
  if (ds.goown !== undefined) { closeSheet(); S.tab = "matches"; S.sec = "coupon"; S.cp = "own"; render(); window.scrollTo(0, 0); return; }
  if (ds.sec) { S.sec = ds.sec; render(); window.scrollTo(0, 0); return; }
  if (ds.retry !== undefined) { t.disabled = true; t.textContent = "Загружаю…"; await loadData(); render(); return; }
  if (ds.record !== undefined) { placeForm(); return; }
  if (ds.cpbet) {
    const ok = ds.cpbet === "own" && draftLegs().filter((l) => !l.gone);
    const c = ok ? ok.length && { own: ok, legs: ok, odds: Math.round(ok.reduce((a, l) => a * l.o.odds, 1) * 100) / 100 } : S.coupons.list.find((x) => x.id === ds.cpbet);
    if (!c) return;
    S.placing = { c };
    modal(`<h2>Записать купон</h2><p class="muted m-sub">${c.own ? "Мой купон" : CP_NAME[c.kind]}, матчей: ${c.legs.length}. Возьми коэффициент из своего купона на misli. Больше 1–2 ${CUR} лучше не ставить.</p>
      <div class="two"><div class="field"><label for="fOdds">Коэффициент на misli</label><input class="num" id="fOdds" type="number" step="0.01" inputmode="decimal" value="${c.odds}"></div>
      <div class="field"><label for="fStake">Сумма, ${CUR}</label><input class="num" id="fStake" type="number" step="0.1" inputmode="decimal" value="${cpStake() || ""}"></div></div>
      <div class="btns"><button class="btn" data-close type="button">Отмена</button><button class="btn pri" data-save="coupon" type="button">Сохранить</button></div>`);
    return;
  }
  if (ds.promo !== undefined) { const u = "https://www.misli.az/kampaniyalar"; tg ? tg.openLink(u) : window.open(u, "_blank"); return; }
  if (ds.close !== undefined) { closeModal(); return; }
  if (ds.add !== undefined) { manualModal(); return; }
  if (ds.misli !== undefined) { const m = matchById(ds.misli); openUrl(m ? misliUrl(m.id, m.kickoff) : `${MISLI}/futbol`); return; }
  if (ds.build) { buildStart(ds.build); return; }
  if (ds.step) {
    const i = +ds.step, l = S.build.legs[i];
    if (l.kickoff <= Date.now()) { toast("Матч уже начался"); buildModal(); return; }
    openUrl(misliUrl(l.id, l.kickoff));
    if (!S.build.done.includes(i)) S.build.done.push(i);
    buildModal(); return;
  }
  if (ds.link) { e.preventDefault(); const u = safeUrl(ds.link); if (u) { tg ? tg.openLink(u) : window.open(u, "_blank", "noopener"); } return; }
  if (ds.save) {
    const odds = parseFloat($("#fOdds").value), stake = parseFloat($("#fStake").value);
    if (!(odds > 1) || !(stake > 0)) { sfx("error"); toast("Проверь коэффициент и сумму"); return; }
    const id = Date.now().toString(36);
    if (ds.save === "manual") {
      const label = $("#fLabel").value.trim() || "Своя ставка";
      S.bets.push({ id, label, odds, stake, status: "open", placedAt: Date.now() });
    } else if (ds.save === "coupon") {
      const c = S.placing.c;
      if (c.own) {
        S.bets.push({ id, label: `Мой купон, матчей ${c.own.length}`, odds, stake, status: "open", placedAt: Date.now(),
          legs: c.own.map((l) => ({ m: l.mid, h: l.home, a: l.away, t: l.kickoff, k: l.market, l: l.line, o: l.outcome, n: l.label, x: l.o.odds })) });
      } else {
      if (S.bets.some((x) => x.cid === c.id)) { closeModal(); return; }
      S.bets.push({ id, cid: c.id, label: `Купон ${dmy(c.at)}: ${CP_NAME[c.kind].toLowerCase()}, матчей ${c.legs.length}`, odds, stake, status: "open", placedAt: Date.now() });
      }
    } else {
      const { m, b } = S.placing;
      S.bets.push({ id, mid: m.id, home: m.home, away: m.away, league: m.league_name, kickoff: m.kickoff, market: b.market, line: b.line,
        outcome: b.outcome, label: b.label, odds, stake, fairP: b.fairP, status: "open", placedAt: Date.now() });
    }
    closeModal(); render();
    const own = ds.save === "coupon" && S.placing.c.own;
    if (await saveBets()) { if (own) { S.draft = []; saveDraft(); render(); } sfx("save"); toast("Ставка записана"); tg && tg.HapticFeedback && tg.HapticFeedback.notificationOccurred("success"); }
    else { S.bets = S.bets.filter((x) => x.id !== id); render(); }
    return;
  }
  if (ds.res) {
    const b = S.bets.find((x) => x.id === ds.id);
    if (b) { b.status = ds.res; b.settledAt = ds.res === "open" ? null : Date.now(); b.auto = false; sfx({ won: "win", lost: "lose" }[ds.res] || "tap"); await saveBets(); render(); }
    return;
  }
  if (ds.del) {
    const ok = await confirmAsk("Удалить эту ставку из журнала?");
    if (ok) { sfx("remove"); S.bets = S.bets.filter((x) => x.id !== ds.del); await saveBets(); render(); }
    return;
  }
  if (ds.set) { S.settings[ds.set] = parseFloat(ds.val); render(); if (await saveSettings()) toast("Сохранено"); return; }
  if (ds.reset !== undefined) {
    const ok = await confirmAsk("Удалить все ставки из журнала? Это нельзя отменить.");
    if (ok) { sfx("remove"); S.bets = []; await saveBets(); render(); toast("Журнал очищен"); }
  }
});
document.addEventListener("change", async (e) => {
  const k = e.target.dataset && e.target.dataset.num;
  if (!k) return;
  const v = parseFloat(e.target.value);
  S.settings[k] = isFinite(v) && v >= 0 ? v : DEFAULTS[k];
  if (k === "bank" && isFinite(v) && v > 0) S.settings.bankSet = true;
  render();
  if (await saveSettings()) toast("Сохранено");
});
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
$("#sheetBack").addEventListener("click", () => { sfx("back"); closeSheet(); });
document.addEventListener("click", clickSound);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") goBack(); });
$("#bankPill").addEventListener("click", () => { S.tab = S.settings.bankSet ? "bets" : "more"; $("#view").innerHTML = ""; render(); window.scrollTo(0, 0); });
function confirmAsk(text) {
  if (tg && tg.showConfirm && tg.isVersionAtLeast("6.2")) return new Promise((r) => tg.showConfirm(text, r));
  return Promise.resolve(window.confirm(text));
}

async function init() {
  if (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) tg = window.Telegram.WebApp;
  useCloud = !!(tg && tg.CloudStorage && tg.isVersionAtLeast && tg.isVersionAtLeast("6.9"));
  if (tg) {
    tg.ready(); tg.expand();
    try { tg.setHeaderColor("#05070F"); tg.setBackgroundColor("#05070F"); } catch (e) { /* старый клиент */ }
    tg.BackButton.onClick(goBack);
  }
  const user = loadUser().then(() => { S.userLoading = false; });
  await loadData();
  render();
  await user;
  autoSettle();
  render();
  const refresh = async () => {
    if (document.hidden) return;
    await loadData();
    const a = document.activeElement;
    if (!(a && a.tagName === "INPUT")) render(); // не стираем то, что печатают
  };
  setInterval(refresh, 5 * 60e3);
  document.addEventListener("visibilitychange", () => { if (S.data && Date.now() - S.data.generated_at > 5 * 60e3) refresh(); });
  setInterval(() => { if (!document.hidden) statusLine(); }, 60e3);
}
// сразу, не дожидаясь скрипта Telegram: прошлые данные из памяти телефона
S.userLoading = true;
if (!loadCached()) $("#view").innerHTML = loader();
if (document.fonts) document.fonts.ready.then(fitTop);
document.querySelectorAll("[data-spr]").forEach((e) => { e.outerHTML = spr(e.dataset.spr); });
document.addEventListener("DOMContentLoaded", init);
