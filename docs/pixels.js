/* Пиксельная графика ONIBET. Всё нарисовано здесь: одна буква = один пиксель, точка = пусто. C берёт цвет текста. */
"use strict";
const PAL = { K: "#05070F", G: "#39E75F", g: "#12803A", Y: "#FFD23F", y: "#B27A00", B: "#2E7BFF", b: "#1B3FA0", R: "#FF4D4D", r: "#A3182A", W: "#F4EBD0", w: "#A9B0C6",
  D: "#2A3566", N: "#B5651D", n: "#6E3A10", H: "#5A3418", S: "#F2B98A", A: "#39E75F", a: "#12803A", C: "currentColor" };
const ONI_TOP = ["..YY........YY..", "..YYK......KYY..", ".KYYKKKKKKKKYYK.", ".KYYRRRRRRRRYYK.", "KRRRRRRRRRRRRRRK"];
const ONI_LOW = ["KRRRRRRRRRRRRRRK", "KRRKKKKKKKKKKRRK", "KrRKWKKKKKKWKRrK", ".KrRWKRRRRKWRrK.", "..KrrrrrrrrrrK..", "...KKKKKKKKKK..."];
const ONI_BODY = ["...KRRRRRRRRK...", "..KRRKRRRRKRRK..", "..KRRKYKYYKRRK..", "...KKYYKYYKKK...", "....KRRKKRRK....", "....KKKK.KKKK..."];
const FACE = {
  calm: ["KRKKRRRRRRRRKKRK", "KRRKKRRRRRRKKRRK", "KRWWWKRRRRKWWWRK", "KRWKWRRRRRRWKWRK", "KRWWWRRrrRRWWWRK"],
  sleep: ["KRRRRRRRRRRRRRRK", "KRRRRRRRRRRRRRRK", "KRKRRKRRRRKRRKRK", "KRRKKRRRRRRKKRRK", "KRRRRRRrrRRRRRRK"],
  happy: ["KRRRRRRRRRRRRRRK", "KRRKKRRRRRRKKRRK", "KRKRRKRRRRKRRKRK", "KRKRRKRRRRKRRKRK", "KRRRRRRrrRRRRRRK"],
};
const SPR = {
  oni: [...ONI_TOP, ...FACE.calm, ...ONI_LOW], "oni-sleep": [...ONI_TOP, ...FACE.sleep, ...ONI_LOW], "oni-happy": [...ONI_TOP, ...FACE.happy, ...ONI_LOW],
  hero: [...ONI_TOP, ...FACE.happy, ...ONI_LOW, ...ONI_BODY], "hero-sleep": [...ONI_TOP, ...FACE.sleep, ...ONI_LOW, ...ONI_BODY],
  trophy: ["..KKKKKKKKKK..", "KKKYYYYYYYYKKK", "KYKYWYYYYYyKYK", "KYKYWYYYYYyKYK", "KYYYWYYYYYyYYK", ".KKYWYYYYYyKK.", "..KKYYYYYyKK..", "...KKYYYyKK...", ".....KYyK.....", ".....KYyK.....", "....KYYYyK....", "..KKKKKKKKKK..", "..KBBBBBBBBK..", "..KKKKKKKKKK.."],
  coin: ["..KKKK..", ".KYYYYK.", "KYWYYYyK", "KYWYyYyK", "KYWYyYyK", "KYWYyYyK", "KYWYyYyK", "KYYYYYyK", ".KyyyyK.", "..KKKK.."],
  gem: [".....Y.....", ".....Y.....", "....YYY....", "....YWY....", "YYYYWYYYYYY", ".YYYWYYYYY.", "..YYYYYYY..", "..YYYYYYY..", ".YYYY.YYYY.", ".YYY...YYY.", ".y.......y."],
  chest: [".KKKKKKKKKKKK.", "KYNNNNNNNNNNYK", "KYNNNNNNNNNNYK", "KYNNNNNNNNNNYK", "KKKKKKWWKKKKKK", "KYYYYKWWKYYYYK", "KYNNNNKKNNNNYK", "KYNNNNNNNNNNYK", "KYNNNNNNNNNNYK", "KYYYYYYYYYYYYK", ".KKKKKKKKKKKK."],
  player: ["....KKKK....", "...KHHHHK...", "...KHHHHK...", "...KHSKSK...", "...KSSSSK...", "..KKAAAAKK..", ".KAAAWWAAAK.", ".KAaAWWAaAK.", ".KSKAAAAKSK.", "..KKAAAAKK..", "...KWWWWK...", "...KWWWWK...", "...KSKKSK...", "..KAAKKAAK..", "..KKKKKKKK.."],
  ball: ["....CCCC....", "..CC.CC.CC..", ".C...CC...C.", ".C..CCCC..C.", "CC.CCCCCC.CC", "CCCCCCCCCCCC", "C..CCCCCC..C", "C...CCCC...C", ".C..C..C..C.", ".CCC....CCC.", "..CC....CC..", "....CCCC...."],
  bars: ["............", ".........CC.", ".........CC.", ".....CC..CC.", ".....CC..CC.", ".....CC..CC.", ".CC..CC..CC.", ".CC..CC..CC.", ".CC..CC..CC.", ".CC..CC..CC.", "............", "CCCCCCCCCCCC"],
  disk: ["CCCCCCCCCCC.", "CC.CCCC..CCC", "CC.CCCC..CCC", "CC.CCCC..CCC", "CC.......CCC", "CCCCCCCCCCCC", "CCCCCCCCCCCC", "CC........CC", "CC.CCCCCC.CC", "CC........CC", "CC.CCCCCC.CC", "CC........CC"],
  gear: [".....CC.....", ".CC.CCCC.CC.", ".CCCCCCCCCC.", "..CCCCCCCC..", ".CCC....CCC.", "CCCC....CCCC", "CCCC....CCCC", ".CCC....CCC.", "..CCCCCCCC..", ".CCCCCCCCCC.", ".CC.CCCC.CC.", ".....CC....."],
  won: ["..........CC", ".........CCC", "........CCC.", "CC.....CCC..", "CCC...CCC...", ".CCC.CCC....", "..CCCCC.....", "...CCC......", "....C......."],
  lost: ["CC......CC", "CCC....CCC", ".CCC..CCC.", "..CCCCCC..", "...CCCC...", "...CCCC...", "..CCCCCC..", ".CCC..CCC.", "CCC....CCC", "CC......CC"],
  void: ["...CC......", "..CCC......", ".CCCCCCCC..", "CCCCCCCCCC.", ".CCCCCCCCCC", "..CCC...CCC", "...CC...CCC", ".......CCCC", "..CCCCCCCC.", "..CCCCCCC.."],
  on: ["....CC....", "...CCCC...", "..CCCCCC..", ".CCCCCCCC.", "CCCCCCCCCC", "...CCCC...", "...CCCC...", "...CCCC...", "...CCCC..."],
  off: ["...CCCC...", "...CCCC...", "...CCCC...", "...CCCC...", "CCCCCCCCCC", ".CCCCCCCC.", "..CCCCCC..", "...CCCC...", "....CC...."],
  eye: ["...CCCCCC...", ".CCC....CCC.", "CC...CC...CC", "C...CCCC...C", "CC..CCCC..CC", ".CCC.CC.CCC.", "...CCCCCC..."],
  wait: ["CCCCCCCCC", ".C.....C.", ".C.CCC.C.", ".CC.C.CC.", "..CC.CC..", "...C.C...", "..C.C.C..", ".C..C..C.", ".C.CCC.C.", ".CCCCCCC.", "CCCCCCCCC"],
  none: ["..........", "..........", "..........", "CCCCCCCCCC", "CCCCCCCCCC", "..........", "..........", ".........."],
  back: ["....CC", "..CCCC", "CCCCCC", "CCCCCC", "..CCCC", "....CC"],
  star: [".....C.....", ".....C.....", "....CCC....", "....CCC....", "CCCCCCCCCCC", ".CCCCCCCCC.", "..CCCCCCC..", "..CCCCCCC..", ".CCCC.CCCC.", ".CCC...CCC.", ".C.......C."],
  warn: ["....CC....", "...CCCC...", "...C..C...", "..CC..CC..", "..CC..CC..", ".CCC..CCC.", ".CCCCCCCC.", "CCCC..CCCC", "CCCCCCCCCC"],
  lock: ["..CCCCC..", ".CC...CC.", ".C.....C.", "CCCCCCCCC", "CCCCCCCCC", "CCCC.CCCC", "CCCC.CCCC", "CCCCCCCCC", "CCCCCCCCC"],
  link: ["..CCCCCC", "......CC", ".....CCC", "....CC.C", "...CC..C", "..CC...C", ".CC.....", "CC......"],
};
/* строки -> пути SVG: соседние пиксели одного цвета сливаются в полоску */
function pathsOf(rows, pal = {}, dx = 0, dy = 0) {
  const by = {};
  rows.forEach((r, y) => { for (let x = 0; x < r.length;) { const c = r[x]; let n = 1; while (r[x + n] === c) n++; if (c !== ".") by[c] = (by[c] || "") + `M${x + dx} ${y + dy}h${n}v1h-${n}z`; x += n; } });
  return Object.entries(by).map(([c, d]) => `<path fill="${pal[c] || PAL[c]}" d="${d}"/>`).join("");
}
const memo = {};
function spr(name, cls = "", pal) {
  const k = name + "|" + cls + "|" + (pal ? JSON.stringify(pal) : "");
  if (memo[k]) return memo[k];
  const r = SPR[name] || SPR.none;
  return (memo[k] = `<svg class="px ${cls}" viewBox="0 0 ${r[0].length} ${r.length}" shape-rendering="crispEdges" aria-hidden="true">${pathsOf(r, pal)}</svg>`);
}
/* сцена «уровня»: земля, облако, парящие монеты, кубок. asleep: уровень закрыт, герой спит */
function levelScene(asleep) {
  const box = (x, y, w, h, c) => `<path fill="${c}" d="M${x} ${y}h${w}v${h}h-${w}z"/>`;
  let s = "";
  [[8, 6], [31, 13], [52, 4], [83, 9], [104, 3], [121, 14], [147, 6], [67, 16]].forEach(([x, y], i) => { s += box(x, y, 1, 1, i % 3 ? "#7C88B8" : "#F4EBD0"); });
  s += box(0, 33, 22, 8, "#16204A") + box(5, 29, 12, 4, "#16204A") + box(112, 31, 40, 10, "#16204A") + box(120, 26, 22, 5, "#16204A") + box(60, 35, 30, 6, "#16204A");
  s += box(0, 41, 160, 3, asleep ? "#4A5680" : "#39E75F") + box(0, 44, 160, 8, asleep ? "#2A3566" : "#8A4A14");
  for (let x = 0; x < 160; x += 8) s += box(x + (x % 16 ? 2 : 5), 44, 2, 1, asleep ? "#4A5680" : "#39E75F") + box(x, 48, 1, 4, "#05070F") + box(x + 4, 44, 1, 4, "#05070F");
  s += box(0, 48, 160, 1, "#05070F");
  for (let i = 0; i < 3; i++) s += box(58 + i * 10, 22, 9, 7, asleep ? "#2A3566" : "#FFD23F") + box(59 + i * 10, 23, 7, 5, asleep ? "#16204A" : "#B27A00") + box(62 + i * 10, 24, 1, 3, asleep ? "#4A5680" : "#F4EBD0");
  s += pathsOf(SPR[asleep ? "hero-sleep" : "hero"], {}, 24, 19);
  if (asleep) s += `<g class="zz">${pathsOf(["CCC", "..C", ".C.", "CCC"], { C: "#A9B0C6" }, 43, 14)}${pathsOf(["CCCC", "..C.", ".C..", "CCCC"], { C: "#F4EBD0" }, 48, 7)}</g>`;
  else for (let i = 0; i < 3; i++) s += `<g class="cn c${i}">${pathsOf(SPR.coin, {}, 58 + i * 10, 10)}</g>`;
  s += box(119, 36, 20, 5, asleep ? "#2A3566" : "#2E7BFF") + box(119, 36, 20, 1, asleep ? "#4A5680" : "#F4EBD0");
  s += asleep ? pathsOf(SPR.lock, { C: "#A9B0C6" }, 124, 26) : pathsOf(SPR.trophy, {}, 122, 22);
  return `<svg class="scene" viewBox="0 0 160 52" preserveAspectRatio="xMidYMax slice" shape-rendering="crispEdges" aria-hidden="true">${s}</svg>`;
}
