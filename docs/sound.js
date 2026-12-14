/* Звуки ONIBET: синтезируются на лету, как в игровой приставке. Файлов и загрузок нет.
   Нота: [частота, начало, длина, громкость, волна]. Ноты взяты из одной гаммы (до-мажорная пентатоника), поэтому вместе не режут слух. */
"use strict";
const N = { G3: 196, C4: 261.6, D4: 293.7, E4: 329.6, G4: 392, A4: 440, C5: 523.3, D5: 587.3, E5: 659.3, G5: 784, A5: 880, C6: 1046.5, D6: 1174.7, E6: 1318.5, G6: 1568 };
const SFX = {
  tap: [[N.E5, 0, 0.05, 0.5]],
  tab: [[N.C5, 0, 0.05, 0.55], [N.G5, 0.05, 0.08, 0.5]],
  open: [[N.C5, 0, 0.06, 0.5], [N.E5, 0.055, 0.06, 0.5], [N.A5, 0.11, 0.12, 0.5]],
  back: [[N.G5, 0, 0.06, 0.45], [N.C5, 0.055, 0.1, 0.5]],
  unfold: [[N.A4, 0, 0.04, 0.5], [N.D5, 0.04, 0.06, 0.45]],
  fold: [[N.D5, 0, 0.04, 0.45], [N.A4, 0.04, 0.06, 0.5]],
  coin: [[N.A5, 0, 0.06, 0.45], [N.D6, 0.06, 0.06, 0.45], [N.G6, 0.12, 0.26, 0.4]],
  save: [[N.C5, 0, 0.09, 0.5], [N.E5, 0.09, 0.09, 0.5], [N.G5, 0.18, 0.09, 0.5], [N.C6, 0.27, 0.32, 0.5], [N.C4, 0, 0.18, 0.6, "triangle"], [N.G3, 0.18, 0.09, 0.6, "triangle"], [N.C4, 0.27, 0.32, 0.6, "triangle"]],
  win: [[N.G4, 0, 0.09, 0.5], [N.C5, 0.09, 0.09, 0.5], [N.E5, 0.18, 0.09, 0.5], [N.G5, 0.27, 0.14, 0.5], [N.E5, 0.41, 0.08, 0.45], [N.A5, 0.49, 0.1, 0.5], [N.C6, 0.59, 0.42, 0.5], [N.C4, 0, 0.27, 0.6, "triangle"], [N.A4, 0.27, 0.32, 0.5, "triangle"], [N.C4, 0.59, 0.42, 0.6, "triangle"]],
  lose: [[N.E5, 0, 0.12, 0.45, "triangle"], [N.D5, 0.12, 0.12, 0.45, "triangle"], [N.A4, 0.24, 0.3, 0.5, "triangle"]],
  remove: [[N.D5, 0, 0.05, 0.45], [N.A4, 0.05, 0.05, 0.45], [N.D4, 0.1, 0.1, 0.5]],
  error: [[N.D4, 0, 0.08, 0.5], [N.D4, 0.12, 0.12, 0.5]],
};
/* строим звук в любом контексте: так его можно проверить и без колонок */
function voice(ctx, name, level) {
  const out = ctx.createGain(), soft = ctx.createBiquadFilter(), t0 = ctx.currentTime + 0.005;
  soft.type = "lowpass"; soft.frequency.value = 3200; // убираем резкий верх
  out.gain.value = 0.22 * level;
  soft.connect(out); out.connect(ctx.destination);
  for (const [f, at, len, vol, wave] of SFX[name]) {
    const o = ctx.createOscillator(), g = ctx.createGain(), a = t0 + at;
    o.type = wave || "square"; o.frequency.value = f;
    g.gain.setValueAtTime(0, a);
    g.gain.linearRampToValueAtTime(vol, a + 0.004);             // без щелчка в начале
    g.gain.setTargetAtTime(0, a + len * 0.4, len * 0.3);         // и с мягким хвостом
    o.connect(g); g.connect(soft);
    o.start(a); o.stop(a + len * 2.6);
  }
}
let actx = null;
function sfx(name) {
  const level = S.settings.sound;
  if (!(level > 0) || document.hidden) return;
  try {
    const A = window.AudioContext || window.webkitAudioContext;
    if (!A) return;
    if (!actx) {
      try { if (navigator.audioSession) navigator.audioSession.type = "ambient"; } catch (e) { /* не глушим чужую музыку, где это умеют */ }
      actx = new A();
    }
    if (actx.state === "running") voice(actx, name, level);
    else actx.resume().then(() => voice(actx, name, level), () => {});
  } catch (e) { /* без звука всё работает как раньше */ }
}
/* обычные нажатия. Звуки с результатом (монета, запись, ошибка) вызывает само действие */
const QUIET = ["draft", "save", "res", "del", "reset", "drm", "dclear", "undo"];
function clickSound(e) {
  const sum = e.target.closest("summary");
  if (sum) { sfx(sum.parentElement.open ? "fold" : "unfold"); return; }
  const b = e.target.closest("button, a");
  if (!b || b.id === "sheetBack") return;
  const d = b.dataset;
  if (QUIET.some((k) => d[k] !== undefined)) return;
  sfx(d.tab || d.sec || d.goown !== undefined || b.id === "bankPill" ? "tab" : d.close !== undefined ? "back" : d.open || d.tip || d.bet || d.build || d.misli !== undefined ? "open" : "tap");
}
