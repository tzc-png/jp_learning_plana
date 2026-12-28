/* 普拉娜の日语小课堂 —— 前端逻辑（原生 JS，无构建链） */
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));

const VOICE_LABELS = {
  alona_jp: "阿罗娜", ibuki: "伊吹", alice: "爱丽丝",
  yuzu: "柚子", seiya: "圣娅", plana: "普拉娜",
};
const CHARACTERS = {
  alona: { ext: "png" }, ibuki: { ext: "png" }, alice: { ext: "png" },
  yuzu: { ext: "jpg" }, seiya: { ext: "png" }, plana: { ext: "png" },
};
const DEFAULT_VOICE = "plana";
const MASCOT = (name) => `/static/assets/plana/${name}.png`;
const avatarPath = (key, emotion = "neutral") =>
  `/static/assets/${key}/${emotion}.${(CHARACTERS[key] && CHARACTERS[key].ext) || "png"}`;
function lineEmotion(ja) {
  const s = (ja || "").trim();
  if (/[！!]/.test(s)) return "delighted";
  if (/[？?]/.test(s)) return "puzzled";
  return "neutral";
}
const ICON_SOUND = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><path d="M15.5 8.5a5 5 0 0 1 0 7"></path><path d="M18.5 5.5a9 9 0 0 1 0 13"></path></svg>';

const state = {
  voice: localStorage.getItem("jp_voice_v2") || "",
  defaultLevel: localStorage.getItem("jp_default_level") || "N5",
  autoPlay: localStorage.getItem("jp_auto_play") !== "0",
  freeShuffle: localStorage.getItem("jp_free_shuffle") !== "0",
  sessDebounce: (() => {
    const raw = localStorage.getItem("jp_sess_debounce_ms");
    const v = raw == null ? NaN : Number(raw);
    return Number.isFinite(v) && v >= 0 ? v : 350;
  })(),
  kanaScript: "hiragana",
  vocabLevel: localStorage.getItem("jp_default_level") || "N5", vocabPage: 0, vocabLimit: 40, vocabQ: "",
  grammarLevel: localStorage.getItem("jp_default_level") || "N5", grammarQ: "",
  libLoaded: false,
  lessonLevel: "ALL",
  lessonSource: "self",
};

const dailyCounts = { quiz: 8, grammar_quiz: 8, dictation: 8, new_vocab: 10, new_grammar: 5 };
async function refreshDailyCounts() {
  try {
    const s = await api("/api/settings");
    dailyCounts.quiz = s.daily_quiz || 8;
    dailyCounts.grammar_quiz = s.daily_grammar_quiz || 8;
    dailyCounts.dictation = s.daily_dictation || 8;
    dailyCounts.new_vocab = s.daily_new || 10;
    dailyCounts.new_grammar = s.daily_new_grammar || 5;
  } catch {}
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function furigana(s) {
  return esc(s).replace(/\{([^|{}]+)\|([^|{}]+)\}/g, "<ruby>$1<rt>$2</rt></ruby>");
}
async function api(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
function errMsg(e) {
  try {
    const j = JSON.parse(e.message);
    if (j && j.detail) return String(j.detail);
  } catch {}
  return e.message;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.remove("show"), 1800);
}
function shuffle(arr) {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// ── 音频（全局单实例，服务端按 音色+文本 缓存） ──────────────────────────
const audioEl = new Audio();
let activeBtn = null;
function speak(text, btn, voiceOverride) {
  if (!text) return;
  const voice = voiceOverride || state.voice || $("#voice-select").value || DEFAULT_VOICE;
  if (activeBtn) activeBtn.classList.remove("playing");
  if (btn) { btn.classList.add("playing"); activeBtn = btn; }
  audioEl.src = `/api/audio?text=${encodeURIComponent(text)}&voice=${encodeURIComponent(voice)}`;
  audioEl.play().catch(() => {});
}
audioEl.addEventListener("ended", () => { if (activeBtn) activeBtn.classList.remove("playing"); activeBtn = null; });
audioEl.addEventListener("error", () => {
  if (activeBtn) activeBtn.classList.remove("playing");
  activeBtn = null;
  toast("语音合成失败，请确认 TTS 服务已启动");
});
function audioBtn(text, cls = "", voice = "") {
  return `<button class="audio-btn ${cls}" title="朗读" data-speak="${esc(text)}"${voice ? ` data-voice="${esc(voice)}"` : ""}>${ICON_SOUND}</button>`;
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-speak]");
  if (btn) { e.stopPropagation(); speak(btn.dataset.speak, btn, btn.dataset.voice || ""); }
});

// ── 学习进度（服务端持久化 + localStorage 缓存） ───────────────────────────
const PKEY = "jp_progress_v2";
const DEF_PROG = { xp: 0, streak: 0, lastDate: "", lessons: {}, dailyDate: "", dailyDone: false, mistakes: [], answered: 0, correct: 0 };
let prog = loadProg();
function loadProg() {
  try {
    const p = { ...DEF_PROG, ...JSON.parse(localStorage.getItem(PKEY) || "{}") };
    if (!p.lessons || typeof p.lessons !== "object") p.lessons = {};
    if (!Array.isArray(p.mistakes)) p.mistakes = [];
    return p;
  } catch { return { ...DEF_PROG, lessons: {}, mistakes: [] }; }
}
function saveProg() { localStorage.setItem(PKEY, JSON.stringify(prog)); renderChips(); }
async function postProgress(path, body) {
  try {
    const r = await api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      keepalive: true,
    });
    return r;
  } catch { return null; }
}
async function syncProgress() {
  let server = null;
  try { server = await api("/api/progress"); } catch { return; }
  const serverEmpty = !(server.xp || server.answered || Object.keys(server.lessons || {}).length || (server.mistakes || []).length);
  const local = (() => { try { return JSON.parse(localStorage.getItem(PKEY) || "null"); } catch { return null; } })();
  const localHasData = !!(local && (local.xp || local.answered || Object.keys(local.lessons || {}).length || (local.mistakes || []).length));
  if (serverEmpty && localHasData) {
    const imported = await postProgress("/api/progress/import", { data: local });
    if (imported) server = imported;
  }
  prog = { ...DEF_PROG, ...server, lessons: server.lessons || {}, mistakes: server.mistakes || [] };
  localStorage.setItem(PKEY, JSON.stringify(prog));
  renderChips();
  renderMistakes();
}
function todayStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function yesterdayStr() {
  const d = new Date(Date.now() - 86400000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function touchStreak() {
  const today = todayStr();
  if (prog.lastDate === today) return;
  prog.streak = prog.lastDate === yesterdayStr() ? (prog.streak || 0) + 1 : 1;
  prog.lastDate = today;
  saveProg();
}
function addXp(n) {
  prog.xp = (prog.xp || 0) + n;
  saveProg();
  postProgress("/api/progress/xp", { delta: n });
}
function recordAnswer(ok, mistake) {
  prog.answered = (prog.answered || 0) + 1;
  if (ok) prog.correct = (prog.correct || 0) + 1;
  else if (mistake) addMistake(mistake);
  touchStreak();
  saveProg();
  postProgress("/api/progress/answer", { ok: !!ok, mistake: (!ok && mistake) ? mistake : null }).then(r => {
    if (r && typeof r.streak === "number") {
      prog.streak = r.streak;
      if (r.lastDate) prog.lastDate = r.lastDate;
      renderChips();
      localStorage.setItem(PKEY, JSON.stringify(prog));
    }
  });
}
function addMistake(m) {
  if (!m || !m.key) return;
  if (!prog.mistakes.some(x => x.key === m.key)) {
    prog.mistakes.unshift(m);
    prog.mistakes = prog.mistakes.slice(0, 60);
  }
}
function renderChips() {
  $("#chip-xp").textContent = `XP ${prog.xp || 0}`;
  $("#chip-streak").textContent = `${prog.streak || 0} 天`;
}

// ── 音色 ──────────────────────────────────────────────────────────────────
async function initVoices() {
  let voices = {};
  try { voices = await api("/api/voices"); } catch { voices = {}; }
  const names = Object.keys(voices);
  const html = names.map(n => `<option value="${esc(n)}">${esc(VOICE_LABELS[n] || n)}</option>`).join("");
  const sel = $("#voice-select");
  sel.innerHTML = html || '<option value="">（TTS 未启动）</option>';
  const sel2 = $("#speak-voice");
  sel2.innerHTML = html || '<option value="">（TTS 未启动）</option>';
  if (names.length) {
    const want = names.includes(state.voice) ? state.voice : (names.includes(DEFAULT_VOICE) ? DEFAULT_VOICE : names[0]);
    state.voice = want; sel.value = want; sel2.value = want;
  }
  sel.addEventListener("change", () => {
    state.voice = sel.value; localStorage.setItem("jp_voice_v2", state.voice);
    sel2.value = state.voice;
    toast(`已切换音色：${VOICE_LABELS[state.voice] || state.voice}`);
  });
  sel2.addEventListener("change", () => {
    state.voice = sel2.value; localStorage.setItem("jp_voice_v2", state.voice); sel.value = state.voice;
  });
}

// ── 标签切换 ──────────────────────────────────────────────────────────────
const loaders = {
  home: loadHome, lessons: loadLessons, flashcard: loadVocabTab,
  dictation: loadDictation, grammar: loadGrammarTab,
  library: loadLibrary, speak: loadSpeak, settings: loadSettings, chat: loadChat, stages: loadStages,
};
function switchTab(name) {
  $$("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === `view-${name}`));
  history.replaceState(null, "", `#${name}`);
  if (loaders[name]) loaders[name]();
}
$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) switchTab(b.dataset.tab);
});
document.addEventListener("click", (e) => {
  const g = e.target.closest("[data-goto]");
  if (!g) return;
  if (g.dataset.lib) openLibraryTab(g.dataset.lib);
  else switchTab(g.dataset.goto);
});

// ── 首页 ──────────────────────────────────────────────────────────────────
const GREETINGS = [
  "……先生，今天也要一起学日语吗？阿罗娜又来捣乱了，请多关照。",
  "欢迎回来，先生。今天先从哪个小游戏开始？别告诉我是来摸鱼的。",
  "先生的复习进度我都有记录。……嗯，比阿罗娜靠谱多了。",
  "学习之前先深呼吸。好的，现在假装自己不是日语废柴。",
  "每天三题，坚持下来就能去秋叶原假装很懂了。",
];

function renderMistakes() {
  const panel = $("#mistake-panel");
  const list = $("#mistake-list");
  if (!prog.mistakes.length) { panel.classList.add("hidden"); return; }
  panel.classList.remove("hidden");
  list.innerHTML = prog.mistakes.map((m, i) => `
    <div class="mistake-item">
      <span class="w jp">${esc(m.title || "")}</span>
      <span>${esc(m.detail || "")}</span>
      <button class="rm" title="移除" data-rm="${i}">&times;</button>
    </div>`).join("");
  $$("#mistake-list .rm").forEach(b => b.addEventListener("click", async () => {
    const m = prog.mistakes[Number(b.dataset.rm)];
    prog.mistakes.splice(Number(b.dataset.rm), 1);
    saveProg(); renderMistakes();
    if (m && m.key) { try { await api(`/api/progress/mistake?key=${encodeURIComponent(m.key)}`, { method: "DELETE" }); } catch {} }
  }));
}
$("#clear-mistakes").addEventListener("click", async () => {
  prog.mistakes = []; saveProg(); renderMistakes();
  try { await api("/api/progress/mistakes/clear", { method: "POST" }); } catch {}
});

// ── 每日日常（首页清单） ───────────────────────────────────────────────────
let dailyPending = Promise.resolve();
function markDaily(task, cur, total) {
  const body = { task };
  if (cur != null && total != null) { body.cur = cur; body.total = total; }
  dailyPending = api("/api/daily/done", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    keepalive: true,
  }).catch(() => {});
}
function markDailyProgress(task, cur, total) {
  dailyPending = api("/api/daily/progress", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ task, cur, total }),
    keepalive: true,
  }).catch(() => {});
}
let dailyDone = {};
async function ensureDailyStatus(level) {
  try {
    const tasks = (await api(`/api/daily/today?level=${encodeURIComponent(level || state.defaultLevel)}`)).tasks || [];
    const m = {};
    tasks.forEach(t => { m[t.task] = t.done; });
    dailyDone = m;
  } catch {}
}
function isDailyDone(task) { return !!dailyDone[task]; }
// 今日学习会话落盘：刷新/重进后接着上次的题号做（按天失效）
// localStorage 作本地缓存，同时同步一份到服务端（清站点数据 / 无痕 / 换浏览器后也能恢复当天会话）
const sessMem = {};            // 服务端/最近一次保存的存档：name -> { d, v, ts }
const sessPutPending = {};     // 还没同步到服务端的存档
const sessPutTimers = {};
function sessValid(w) { return !!(w && w.d === todayStr()); }
function sessLocalGet(name) {
  try {
    const o = JSON.parse(localStorage.getItem(`jp_sess_${name}`) || "null");
    return sessValid(o) ? o : null;
  } catch { return null; }
}
function sessLocalSet(name, w) {
  try { localStorage.setItem(`jp_sess_${name}`, JSON.stringify(w)); } catch {}
}
function sessPick(a, b) {
  // 两个有效存档里选一个：优先带逐题作答（answers）的，其次取修改时间更新的
  const aa = Array.isArray(a.v && a.v.answers), ba = Array.isArray(b.v && b.v.answers);
  if (aa !== ba) return aa ? a : b;
  return (b.ts || 0) > (a.ts || 0) ? b : a;
}
function sessDebounceMs() {
  const v = state.sessDebounce;
  return Number.isFinite(v) && v >= 0 ? v : 350;
}
function sessSave(name, data) {
  const w = { d: todayStr(), v: data, ts: Date.now() };
  sessMem[name] = w;
  sessLocalSet(name, w);
  sessPutPending[name] = w;
  clearTimeout(sessPutTimers[name]);
  sessPutTimers[name] = setTimeout(() => sessFlush(name), sessDebounceMs());
}
function sessFlush(name, urgent = false) {
  const w = sessPutPending[name];
  if (!w) return;
  delete sessPutPending[name];
  clearTimeout(sessPutTimers[name]);
  try {
    const body = JSON.stringify({ name, session: w });
    const opts = { method: "PUT", headers: { "Content-Type": "application/json" }, body };
    if (urgent && body.length < 60000) opts.keepalive = true;
    api("/api/session", opts).catch(() => {});
  } catch {}
}
function sessLoad(name) {
  const local = sessLocalGet(name);
  const srv = sessValid(sessMem[name]) ? sessMem[name] : null;
  let w = null;
  if (local && srv) w = sessPick(local, srv);
  else w = local || srv;
  if (!w) return null;
  if (w !== local) sessLocalSet(name, w);          // 本地缺失/落后时用服务端存档回填
  if (!srv || (w.ts || 0) > (srv.ts || 0)) sessMem[name] = w;
  return w.v;
}
function sessClear(name) {
  delete sessMem[name];
  delete sessPutPending[name];
  clearTimeout(sessPutTimers[name]);
  try { localStorage.removeItem(`jp_sess_${name}`); } catch {}
  try { api(`/api/session?name=${encodeURIComponent(name)}`, { method: "DELETE" }).catch(() => {}); } catch {}
}
async function sessLoadServer() {
  try {
    const r = await api("/api/sessions");
    const sv = (r && r.sessions) || {};
    Object.keys(sv).forEach(name => {
      const w = sv[name];
      if (w === null) {
        // 服务端已清除（再来一轮 / 重置 / 取消）：同步清掉本地缓存
        delete sessMem[name];
        delete sessPutPending[name];
        clearTimeout(sessPutTimers[name]);
        try { localStorage.removeItem(`jp_sess_${name}`); } catch {}
        return;
      }
      if (!sessValid(w)) return;
      const local = sessLocalGet(name);
      const best = local ? sessPick(local, w) : w;
      sessMem[name] = best;
      if (best !== local) sessLocalSet(name, best);
      else if ((local.ts || 0) > (w.ts || 0)) scheduleSessPut(name, local);  // 本地较新（上次没传成功）→ 补传
    });
    // 本地有、服务端没有的今日存档也补传一次
    try {
      Object.keys(localStorage).filter(k => k.startsWith("jp_sess_")).forEach(k => {
        const name = k.slice("jp_sess_".length);
        if (name in sv) return;
        const local = sessLocalGet(name);
        if (!local) return;
        sessMem[name] = local;
        if (!sessPutPending[name]) scheduleSessPut(name, local);
      });
    } catch {}
  } catch {}
}
function scheduleSessPut(name, w) {
  sessPutPending[name] = w;
  clearTimeout(sessPutTimers[name]);
  sessPutTimers[name] = setTimeout(() => sessFlush(name), Math.min(100, sessDebounceMs()));
}
function sessFlushPending(urgent) {
  Object.keys(sessPutPending).forEach(n => sessFlush(n, urgent));
}
window.addEventListener("pagehide", () => sessFlushPending(true));
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") sessFlushPending(true);
});
// 已作答条目数（answers 是按题号稀疏存放的数组；用于每日进度与结果）
function answeredCount(answers) { return (answers || []).filter(Boolean).length; }
// 今日会话存档是否“已全部作答”（只有这种存档才允许从“今日学习完成”页回看）
function sessionComplete(sv) {
  return !!(sv && Array.isArray(sv.items) && sv.items.length && Array.isArray(sv.answers) && answeredCount(sv.answers) >= sv.items.length);
}
// 从今日会话存档得到可用于只读回看的作答数组：
// 新存档用真实的 answers（需全部作答）；旧版存档（没有 answers）若已完成，则合成只读占位
function reviewAnswers(sv) {
  if (sessionComplete(sv)) return sv.answers;
  if (sv && Array.isArray(sv.items) && sv.items.length && !Array.isArray(sv.answers) && (sv.idx || 0) >= sv.items.length) {
    return sv.items.map(() => ({ legacy: true }));
  }
  return null;
}
function renderDoneResult(areaSel, progressSel, type, level, again, reviewItems, prev) {
  $(progressSel).textContent = "";
  const area = $(areaSel);
  area.innerHTML = `<div class="result-card">
    <img src="${MASCOT("delighted")}" alt="">
    <h3>今日学习完成！</h3>
    <p>这一项今天已经完成。可以回顾今日内容，或再来一轮巩固。</p>
    <div class="result-actions">
      ${prev ? `<button class="ghost" id="done-prev">上一题</button>` : ""}
      <button class="ghost" id="done-review">回顾今日</button>
      <button class="primary" id="done-again">再来一轮</button>
    </div>
  </div>`;
  if (prev) $("#done-prev", area).onclick = prev;
  $("#done-review", area).onclick = () => openReview(type, level, reviewItems);
  $("#done-again", area).onclick = again;
}
function renderHomeDaily(tasks) {
  const box = $("#home-daily");
  if (!box) return;
  if (!tasks || !tasks.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="daily-head"><span class="daily-title">今日日常</span><span class="hint">点一下直接去做</span></div>
    <div class="daily-list">${tasks.map(x => {
      const p = x.progress;
      const prog = p ? `<span class="daily-progress">${p.cur}/${p.total}</span>` : "";
      return `<button class="daily-item ${x.done ? "done" : "todo"}" data-daily-task="${x.task}">
        <span class="daily-mark">${x.done ? "✓" : "✗"}</span><span>${esc(x.label)}</span>${prog}
      </button>`;
    }).join("")}</div>`;
  $$("#home-daily .daily-item").forEach(b => b.addEventListener("click", () => gotoDailyTask(b.dataset.dailyTask)));
}
function gotoDailyTask(task, level) {
  const lv = level || state.defaultLevel;
  if (task === "vocab_card" || task === "vocab_review") {
    flash.level = lv; vocabSub = "today"; flash.mode = "study"; flash.items = []; vocabTool = "card"; switchTab("flashcard");
  } else if (task === "vocab_quiz") {
    quizState.level = lv; vocabSub = "today"; quizState.mode = "today"; quizState.daily = false; quizState.items = []; vocabTool = "quiz"; switchTab("flashcard");
  } else if (task === "grammar_card" || task === "grammar_review") {
    gramState.level = lv; gramState.tool = "card"; gramState.sub = "today"; switchTab("grammar");
  } else if (task === "grammar_quiz") {
    gramState.level = lv; gramState.tool = "quiz"; gramState.sub = "today"; switchTab("grammar");
  } else if (task === "dictation") {
    dictState.level = lv; dictState.mode = "today"; dictState.items = []; switchTab("dictation");
  }
}

async function loadHome() {
  const hour = new Date().getHours();
  const prefix = hour < 6 ? "凌晨好，先生。熬夜学日语也不是不行……" : hour < 12 ? "早上好，先生。" : hour < 18 ? "下午好，先生。" : "晚上好，先生。";
  $("#home-greeting").textContent = `${prefix}${GREETINGS[Math.floor(Math.random() * GREETINGS.length)]}`;
  $("#home-mascot").src = MASCOT(["cheerful", "neutral", "expectant", "like"][Math.floor(Math.random() * 4)]);

  let s = { streak: 0, total_reviews: 0, correct_rate: 0, learning: 0, review: 0, relearning: 0, grammar_learning: 0, grammar_review: 0, grammar_relearning: 0 };
  try { s = await api("/api/progress/stats"); } catch {}
  let t = { new_today: 0, daily_new: 10, new_pool: 0, review_due: 0, grammar_today: 0, grammar_daily_new: 5, grammar_review_due: 0, grammar_pool: 0 };
  try { t = await api(`/api/study/today?level=${state.defaultLevel}`); } catch {}

  $("#home-stats").innerHTML = `
    <div class="stat-card"><div class="num">${s.streak || 0} 天</div><div class="lbl">连续打卡</div></div>
    <div class="stat-card"><div class="num">${s.total_reviews || 0}</div><div class="lbl">累计复习</div></div>
    <div class="stat-card"><div class="num">${s.correct_rate ? s.correct_rate + "%" : "—"}</div><div class="lbl">复习正确率</div></div>
    <div class="stat-card"><div class="num">${(s.learning || 0) + (s.review || 0) + (s.relearning || 0)}</div><div class="lbl">学习中单词</div></div>
    <div class="stat-card"><div class="num">${(s.grammar_learning || 0) + (s.grammar_review || 0) + (s.grammar_relearning || 0)}</div><div class="lbl">学习中语法</div></div>`;


  await dailyPending;
  let dailyTasks = [];
  try { dailyTasks = (await api(`/api/daily/today?level=${state.defaultLevel}`)).tasks || []; } catch {}
  renderHomeDaily(dailyTasks);

  const modes = [
    { tab: "lessons", icon: "剧", cls: "pink", t: "小剧场", d: "搞笑情景学语法" },
    { tab: "flashcard", icon: "卡", cls: "purple", t: "单词", d: "单词卡认读 + 单词测验（每题 4 选 1）" },
    { tab: "grammar", icon: "法", cls: "green", t: "语法", d: "语法卡 + 语法选择测验" },
    { tab: "dictation", icon: "听", cls: "sun", t: "听写时间", d: "听发音写假名或罗马音" },
    { tab: "chat", icon: "话", cls: "sky", t: "对话学习", d: "和角色用日语聊天" },
    { tab: "stages", icon: "阶", cls: "sun", t: "学习阶段", d: "N5→N1 晋级考核" },
    { tab: "library", icon: "典", cls: "purple", t: "资料库", d: "单词表・语法・课本・五十音・词典・口语" },
    { tab: "speak", icon: "声", cls: "sky", t: "朗读测试", d: "角色音色读日语" },
  ];
  $("#mode-grid").innerHTML = modes.map(m => `
    <button class="mode-card ${m.soon ? "soon" : ""}" ${m.tab ? `data-goto="${m.tab}"${m.lib ? ` data-lib="${m.lib}"` : ""}` : "disabled"}>
      ${m.badge ? `<span class="badge">${esc(m.badge)}</span>` : (m.soon ? `<span class="badge">装修中</span>` : "")}
      <span class="mode-icon ${m.cls}">${esc(m.icon)}</span>
      <span><span class="t">${esc(m.t)}</span><br><span class="d">${esc(m.d)}</span></span>
    </button>`).join("");
  renderMistakes();
}

// ── 小剧场 ────────────────────────────────────────────────────────────────
async function loadLessons() {
  if (!$("#lesson-player").classList.contains("hidden")) return;
  await renderLessonList();
}
async function renderLessonList() {
  $("#lesson-list-wrap").classList.remove("hidden");
  $("#lesson-player").classList.add("hidden");
  const all = await api("/api/lessons");
  let list;
  if (state.lessonSource === "book") {
    list = all.filter(l => String(l.source || "").startsWith("book")).sort((a, b) => (a.order_no || 0) - (b.order_no || 0));
    $("#lesson-level").classList.add("hidden");
    $("#lesson-desc").textContent = "书中剧场：改编自《超好笑！我是日语学习书》各章情景，全部为 N5 入门内容。";
  } else {
    const self = all.filter(l => !String(l.source || "").startsWith("book"));
    list = state.lessonLevel === "ALL" ? self : self.filter(l => l.level === state.lessonLevel);
    $("#lesson-level").classList.remove("hidden");
    $("#lesson-desc").textContent = "自编剧场：原创小品，按 JLPT 等级分类。";
  }
  $("#lesson-count").textContent = `共 ${list.length} 课`;
  if (!list.length) { $("#lesson-list").innerHTML = `<div class="empty">这个分类下暂时还没有课程</div>`; return; }
  $("#lesson-list").innerHTML = list.map((l, i) => `
    <button class="lesson-card" data-slug="${esc(l.slug)}" data-ask-ref="lesson:${esc(l.slug)}" data-ask="${esc(`小剧场《${l.title}》（等级 ${l.level || "N5"}，主题：${l.topic || ""}）`)}">
      ${prog.lessons && prog.lessons[l.slug] ? `<span class="done-badge">已通关</span>` : ""}
      <div class="lesson-no">LESSON ${String(i + 1).padStart(2, "0")} <span class="pos-tag lv">${esc(l.level || "N5")}</span>${String(l.source || "").startsWith("book") ? ' <span class="pos-tag lv">书本情景改编</span>' : ""} · ${esc(l.topic || "")}</div>
      <h3>${esc(l.title)}</h3>
      <div class="ls">${esc(l.subtitle || "")}</div>
    </button>`).join("");
  $$("#lesson-list .lesson-card").forEach(c => c.addEventListener("click", () => openLesson(c.dataset.slug)));
}
$("#lesson-source").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.lessonSource = b.dataset.source;
  $$("#lesson-source button").forEach(x => x.classList.toggle("active", x === b));
  renderLessonList();
});
$("#lesson-level").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.lessonLevel = b.dataset.level;
  $$("#lesson-level button").forEach(x => x.classList.toggle("active", x === b));
  renderLessonList();
});

async function openLesson(slug) {
  $$("#tabs button").forEach(b => b.classList.toggle("active", b.dataset.tab === "lessons"));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-lessons"));
  history.replaceState(null, "", "#lessons");
  $("#lesson-list-wrap").classList.add("hidden");
  const player = $("#lesson-player");
  player.classList.remove("hidden");
  player.innerHTML = `<div class="empty">正在加载小剧场……</div>`;

  let lesson;
  try { lesson = await api(`/api/lessons/${encodeURIComponent(slug)}`); }
  catch (e) { player.innerHTML = `<div class="empty">加载失败：${esc(e.message)}</div>`; return; }
  const c = lesson.content || {};
  const linesHtml = (c.lines || []).map(ln => {
    const key = ln.speaker_key || (ln.speaker === "alona" ? "alona" : "plana");
    const isPlana = key === "plana";
    const avatar = `<div class="d-avatar ${key}"><img src="${avatarPath(key, lineEmotion(ln.ja))}" alt=""></div>`;
    const nameZh = ln.name_zh || (isPlana ? "普拉娜" : "阿罗娜");
    const nameJa = ln.name_ja || (isPlana ? "プラナ" : "アロナ");
    return `<div class="d-line ${isPlana ? "plana" : "alona"}" data-ask="${esc(`小剧场《${lesson.title}》台词：${nameZh}：${ln.ja || ""}${ln.zh ? `（${ln.zh}）` : ""}`)}">
      ${avatar}
      <div class="d-bubble">
        <div class="d-speaker">${esc(nameZh)} <span class="d-speaker-ja">${esc(nameJa)}</span></div>
        <div class="ja"><span>${esc(ln.ja || "")}</span>${audioBtn(ln.ja || "", "", ln.voice || "")}</div>
        <div class="zh">${esc(ln.zh || "")}</div>
      </div>
    </div>`;
  }).join("");

  const vocabHtml = (c.vocab || []).map(v => `
    <div class="lesson-vocab" data-ask="${esc(`小剧场《${lesson.title}》词汇：${v.word || ""}（${v.reading || ""}）＝ ${v.meaning || v.meaning_zh || ""}${v.mnemonic ? `（记忆法：${v.mnemonic}）` : ""}`)}">
      <div class="vh">
        <span class="w jp">${esc(v.word)}</span>
        <span class="r jp">${esc(v.reading || "")}</span>
        <span style="margin-left:auto">${audioBtn(v.word || "")}</span>
      </div>
      <div class="m">${esc(v.meaning || v.meaning_zh || "")}</div>
      ${v.mnemonic ? `<div class="mn">记忆法：${esc(v.mnemonic)}</div>` : ""}
    </div>`).join("");

  // 语法板块：兼容「书本=数组」与「自编=单对象」两种结构
  const grammarList = Array.isArray(c.grammar)
    ? c.grammar
    : (c.grammar && Object.keys(c.grammar).length ? [c.grammar] : []);
  const grammarHtml = grammarList.map(g => {
    const title = g.title || (g.pattern ? g.pattern : "语法点");
    const pattern = g.pattern || "";
    const expl = g.explanation || [g.formation, g.tip].filter(Boolean).join("；") || "";
    const examples = g.examples || [];
    const gctx = `小剧场《${lesson.title}》语法：${title}${pattern ? `（${pattern}）` : ""}${expl ? `\n讲解：${expl}` : ""}${examples.length ? `\n例句：${examples.slice(0, 2).map(e => `${e.ja || ""}${e.zh ? `（${e.zh}）` : ""}`).join("；")}` : ""}`;
    return `<div class="grammar-point" data-ask="${esc(gctx)}">
      <div class="gp-head">
        <span class="gp-title">${esc(title)}</span>
        ${pattern ? `<span class="gp-pattern jp">${esc(pattern)}</span>` : ""}
      </div>
      ${expl ? `<div class="gp-expl">${esc(expl)}</div>` : ""}
      ${examples.length ? `<div class="gp-examples">${examples.map(e => `
        <div class="example">
          <div class="ex-main">
            <div class="ex-ja jp">${esc(e.ja)}</div>
            ${e.zh ? `<div class="ex-zh">${esc(e.zh)}</div>` : ""}
          </div>
          ${audioBtn(e.ja || "")}
        </div>`).join("")}</div>` : ""}
    </div>`;
  }).join("");

  const done = !!(prog.lessons || {})[slug];
  player.innerHTML = `
    <div class="lesson-head">
      <button class="ghost small" id="lesson-back">← 返回目录</button>
      <h2>${esc(lesson.title)}</h2>
      <span class="pos-tag">${esc(lesson.level || "N5")}</span>
    </div>
    <p class="lesson-sub">${esc(lesson.subtitle || "")}</p>
    ${c.scene ? `<div class="scene-box"><b>场景：</b>${esc(c.scene)}</div>` : ""}

    ${c.key_sentence ? `<div class="key-sentence-box">
      <b>核心句型</b>
      <span class="ks-ja jp">${esc(c.key_sentence)}</span>
      ${c.key_sentence_zh ? `<span class="ks-zh">${esc(c.key_sentence_zh)}</span>` : ""}
      ${audioBtn(c.key_sentence || "")}
    </div>` : ""}

    <div class="dialogue">${linesHtml}</div>

    <div class="lesson-section">
      <h3>语法板块 <span class="tag">${grammarList.length} 个语法点</span></h3>
      ${grammarHtml}
    </div>

    <div class="lesson-section">
      <h3>本课词汇 <span class="tag">${(c.vocab || []).length} 词 · 点喇叭听读音</span></h3>
      <div class="lesson-vocab-grid">${vocabHtml}</div>
    </div>

    <div class="lesson-section">
      <h3>课后小测 <span class="tag">答完就通关</span></h3>
      <div id="lesson-quiz"></div>
    </div>

    <div class="lesson-section" id="lesson-next-wrap" style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap">
      <button class="ghost" id="lesson-back2">← 返回小剧场</button>
      <button class="ghost" id="lesson-next-btn">下一课 →</button>
    </div>`;

  $("#lesson-back").addEventListener("click", renderLessonList);
  $("#lesson-back2").addEventListener("click", renderLessonList);
  $("#lesson-next-btn").addEventListener("click", async () => {
    const list = await api("/api/lessons");
    const idx = list.findIndex(l => l.slug === slug);
    const next = list[(idx + 1) % list.length];
    if (next) openLesson(next.slug);
  });

  renderLessonQuiz(c.quiz || [], slug, done);
}

function renderLessonQuiz(questions, slug, alreadyDone) {
  const wrap = $("#lesson-quiz");
  let idx = 0, correct = 0;
  const all = questions.slice();
  if (!all.length) { wrap.innerHTML = `<div class="hint">本课没有小测，直接算通关吧。</div>`; completeLesson(slug); return; }

  function render() {
    if (idx >= all.length) {
      const ratio = correct / all.length;
      const img = ratio >= 0.67 ? "delighted" : ratio >= 0.34 ? "cheerful" : "sheepish";
      wrap.innerHTML = `<div class="result-card">
        <img src="${MASCOT(img)}" alt="">
        <h3>${ratio === 1 ? "全对！先生有点东西。" : ratio >= 0.67 ? "不错嘛，普拉娜认可你了。" : "……再来一遍会更好。"}</h3>
        <p>答对 ${correct} / ${all.length} 题</p>
        <p>小剧场通关 +15 XP</p>
      </div>`;
      return;
    }
    const q = all[idx];
    wrap.innerHTML = `<div class="panel" data-ask="${esc(`小剧场小测题：${q.q}（选项：${q.choices.join(" / ")}；答案：${q.choices[q.answer]}）${q.explain ? `\n解析：${q.explain}` : ""}`)}">
      <div class="quiz-progress">第 ${idx + 1} / ${all.length} 题</div>
      <p class="quiz-q">${esc(q.q)}</p>
      <div class="choices-grid">${q.choices.map((ch, i) => `<button class="choice" data-i="${i}">${esc(ch)}</button>`).join("")}</div>
      <div class="feedback hidden" id="lq-fb"></div>
    </div>`;
    $$("#lesson-quiz .choice").forEach(btn => btn.addEventListener("click", () => {
      const chosen = Number(btn.dataset.i);
      const ok = chosen === q.answer;
      if (ok) correct++;
      recordAnswer(ok, ok ? null : { key: "lesson:" + slug + ":" + q.q, title: q.choices[q.answer], detail: q.q });
      $$("#lesson-quiz .choice").forEach((b, i) => {
        b.disabled = true;
        if (i === q.answer) b.classList.add("correct");
        else if (i === chosen) b.classList.add("wrong");
        else b.classList.add("dim");
      });
      const fb = $("#lq-fb");
      fb.className = `feedback ${ok ? "right" : "wrong"}`;
      fb.innerHTML = `<img src="${MASCOT(ok ? "delighted" : "puzzled")}" alt="">
        <div class="fb-text"><b>${ok ? "正确！" : "答错了……"}</b> ${esc(q.explain || "")}</div>`;
      const nextWrap = document.createElement("div");
      nextWrap.className = "quiz-next";
      nextWrap.innerHTML = `<button class="primary">${idx + 1 >= all.length ? "查看结果" : "下一题 →"}</button>`;
      nextWrap.querySelector("button").addEventListener("click", () => { idx++; if (idx >= all.length) completeLesson(slug); render(); });
      fb.parentElement.appendChild(nextWrap);
    }));
  }
  render();
}

function completeLesson(slug) {
  const wasDone = !!(prog.lessons || {})[slug];
  prog.lessons = prog.lessons || {};
  prog.lessons[slug] = true;
  if (!wasDone) addXp(15);
  touchStreak(); saveProg();
  postProgress("/api/progress/lesson", { slug });
}

// ── 单词卡 ──────────────────────────────────────────────────────────────
// ── 单词（单词卡 + 单词测验） ─────────────────────────────────────────────
let vocabTool = "card";
let vocabSub = "today";
function applyVocabToolUI() {
  $$("#vocab-tool button").forEach(x => x.classList.toggle("active", x.dataset.tool === vocabTool));
  const cardPane = $("#vocab-card-pane"), quizPane = $("#vocab-quiz-pane");
  if (cardPane) cardPane.classList.toggle("active", vocabTool === "card");
  if (quizPane) quizPane.classList.toggle("active", vocabTool === "quiz");
  const lv = vocabTool === "quiz" ? quizState.level : flash.level;
  $$("#word-level button").forEach(x => x.classList.toggle("active", x.dataset.level === lv));
  flash.mode = vocabSub === "today" ? "study" : "free";
  quizState.mode = vocabSub === "today" ? "today" : "random";
  $$("#word-sub button").forEach(b => {
    b.textContent = b.dataset.sub === "today" ? "今日学习" : "自由练习";
    b.classList.toggle("active", b.dataset.sub === vocabSub);
  });
  const fp = $("#flash-progress-text"), qp = $("#quiz-progress-text");
  if (fp) fp.classList.toggle("hidden", vocabTool !== "card");
  if (qp) qp.classList.toggle("hidden", vocabTool !== "quiz");
}
function loadVocabTab() {
  applyVocabToolUI();
  if (vocabTool === "quiz") return loadQuiz();
  return loadFlash();
}
function openVocabQuiz() {
  vocabTool = "quiz";
  applyVocabToolUI();
  switchTab("flashcard");
}
$("#vocab-tool").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  vocabTool = b.dataset.tool;
  loadVocabTab();
});
$("#word-level").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const lv = b.dataset.level;
  flash.level = lv;
  quizState.level = lv;
  applyVocabToolUI();
  if (vocabTool === "quiz") loadQuiz();
  else loadFlash();
});
$("#word-sub").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  vocabSub = b.dataset.sub === "today" ? "today" : "free";
  applyVocabToolUI();
  if (vocabTool === "quiz") loadQuiz();
  else loadFlash();
});

const flash = { items: [], idx: 0, know: 0, forgot: 0, flipped: false, level: state.defaultLevel, mode: "study", cache: {}, loading: false, answers: [] };

async function postReview(cardId, rating) {
  await api("/api/study/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ card_id: cardId, rating }),
    keepalive: true,
  });
}

function flashCacheKey() { return `${flash.mode}|${flash.level}`; }
async function loadFlash(restart = false) {
  if (flash.loading) return;
  const key = flashCacheKey();
  if (restart || (flash.mode === "free" && state.freeShuffle)) delete flash.cache[key];
  if (restart) sessClear(`flash|${key}`);
  const cached = flash.cache[key];
  if (!restart && cached) {
    flash.items = cached.items; flash.idx = cached.idx; flash.know = cached.know; flash.forgot = cached.forgot; flash.flipped = false;
    flash.answers = cached.answers || [];
    applyVocabToolUI();
    renderFlash();
    return;
  }
  flash.loading = true;
  try {
    applyVocabToolUI();
    $("#flash-area").innerHTML = `<div class="empty">正在加载……</div>`;
    let items;
    if (flash.mode === "study") {
      await ensureDailyStatus(flash.level);
      const skipReview = !restart && isDailyDone("vocab_review");
      const skipNew = !restart && isDailyDone("vocab_card");
      if (skipReview && skipNew) {
        const sv = sessLoad(`flash|${key}`);
        const rvAns = reviewAnswers(sv);
        let prev;
        if (rvAns) {
          prev = () => {
            flash.items = sv.items; flash.know = sv.know === undefined ? 0 : sv.know; flash.forgot = sv.forgot === undefined ? 0 : sv.forgot; flash.flipped = false;
            flash.answers = rvAns;
            flash.idx = sv.items.length - 1;
            flash.cache[key] = { items: flash.items, idx: flash.idx, know: flash.know, forgot: flash.forgot, answers: flash.answers };
            renderFlash();
          };
        } else {
          prev = async () => {
            try {
              const data = await api(`/api/today/items?type=vocab&level=${encodeURIComponent(flash.level)}`);
              const its = data.items || [];
              if (!its.length) { toast("今天还没有可回看的单词"); return; }
              flash.items = its; flash.answers = its.map(() => ({ legacy: true }));
              flash.know = null; flash.forgot = null; flash.flipped = false;
              flash.idx = its.length - 1;
              flash.cache[key] = { items: flash.items, idx: flash.idx, know: flash.know, forgot: flash.forgot, answers: flash.answers };
              renderFlash();
            } catch (e) { toast(`回看加载失败：${errMsg(e)}`); }
          };
        }
        renderDoneResult("#flash-area", "#flash-progress-text", "vocab", flash.level, () => loadFlash(true), null, prev);
        return;
      }
      if (!restart) {
        const saved = sessLoad(`flash|${key}`);
        if (saved && saved.items && saved.items.length && Array.isArray(saved.answers)) {
          flash.items = saved.items; flash.idx = saved.idx || 0; flash.know = saved.know || 0; flash.forgot = saved.forgot || 0; flash.flipped = false;
          flash.answers = saved.answers;
          flash.cache[key] = { items: flash.items, idx: flash.idx, know: flash.know, forgot: flash.forgot, answers: flash.answers };
          renderFlash();
          return;
        }
      }
      const review = skipReview ? { items: [] } : await api(`/api/study/cards?mode=review&level=${flash.level}&limit=20`);
      const newc = skipNew ? { items: [] } : await api(`/api/study/cards?mode=new&level=${flash.level}&limit=${dailyCounts.new_vocab}`);
      items = [...review.items, ...newc.items];
    } else {
      const data = await api(`/api/flashcards?level=${flash.level}&count=20`);
      items = data.items;
    }
    flash.items = items; flash.idx = 0; flash.know = 0; flash.forgot = 0; flash.flipped = false; flash.answers = [];
    flash.cache[key] = { items, idx: 0, know: 0, forgot: 0, answers: flash.answers };
    renderFlash();
  } catch (e) {
    $("#flash-area").innerHTML = `<div class="empty">加载失败：${esc(errMsg(e))}</div>`;
  } finally {
    flash.loading = false;
  }
}

function renderFlash() {
  const area = $("#flash-area");
  flash.cache[flashCacheKey()] = { items: flash.items, idx: flash.idx, know: flash.know, forgot: flash.forgot, answers: flash.answers };
  if (flash.mode === "study") sessSave(`flash|${flashCacheKey()}`, flash.cache[flashCacheKey()]);
  const rvTotal = flash.items.filter(x => x.kind === "review").length;
  const rvDone = flash.items.filter((x, i) => x.kind === "review" && flash.answers[i]).length;
  const newTotal = flash.items.length - rvTotal;
  const newDone = flash.items.filter((x, i) => x.kind === "new" && flash.answers[i]).length;
  const unknownScore = flash.mode === "study" && flash.know == null;
  if (flash.mode === "study" && !unknownScore) {
    markDailyProgress("vocab_review", rvDone, rvTotal);
    markDailyProgress("vocab_card", newDone, newTotal);
    if (rvTotal > 0 && rvDone >= rvTotal) markDaily("vocab_review", rvTotal, rvTotal);
  }
  if (flash.idx >= flash.items.length) {
    if (flash.mode === "study" && !unknownScore) {
      if (newTotal > 0 || newDone > 0) markDaily("vocab_card", newTotal, newTotal);
      if (rvTotal > 0) markDaily("vocab_review", rvTotal, rvTotal);
    }
    const prevBtn = flash.items.length ? `<button class="ghost" id="flash-prev">上一题</button>` : "";
    if (flash.mode === "free") {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>${flash.items.length === 0 ? "这里还没有卡片" : "这一批看完了"}</h3>
        <p>${flash.items.length === 0 ? "换一个等级试试。" : "换一批新词继续练习吧。"}</p>
        <div class="result-actions">${prevBtn}<button class="primary" id="flash-again">再来一轮</button></div>
      </div>`;
      $("#flash-again").onclick = () => loadFlash(true);
      $("#flash-progress-text").textContent = "";
      if (flash.items.length) $("#flash-prev").onclick = () => { flash.idx = flash.items.length - 1; renderFlash(); };
      return;
    }
    if (flash.items.length === 0) {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("delighted")}" alt="">
        <h3>${flash.mode === "study" ? "今日学习完成！" : "这里还没有卡片"}</h3>
        <p>${flash.mode === "study" ? "新词学完、复习也做完了。休息一下，明天再来～" : "换一个等级试试。"}</p>
        <div class="result-actions"><button class="primary" id="flash-again">再来一轮</button></div>
      </div>`;
      $("#flash-again").onclick = () => loadFlash(true);
      $("#flash-progress-text").textContent = "";
      return;
    }
    if (unknownScore) {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>今日单词回看完毕</h3>
        <p>这一轮没有保存当时的作答，只回看了单词。</p>
        <div class="result-actions">
          ${prevBtn}
          <button class="ghost" id="flash-review">回顾今日</button>
          <button class="primary" id="flash-again">再来一轮</button>
        </div>
      </div>`;
      $("#flash-again").onclick = () => loadFlash(true);
      $("#flash-review").onclick = () => openReview("vocab", flash.level);
      if (flash.items.length) $("#flash-prev").onclick = () => { flash.idx = flash.items.length - 1; renderFlash(); };
      $("#flash-progress-text").textContent = "";
      return;
    }
    const acc = Math.round((flash.know / flash.items.length) * 100);
    const img = acc >= 70 ? "delighted" : acc >= 40 ? "cheerful" : "sheepish";
    area.innerHTML = `<div class="result-card">
      <img src="${MASCOT(img)}" alt="">
      <h3>${acc >= 70 ? "记性不错，先生！" : acc >= 40 ? "还行，勉强及格。" : "……卡片都替你感到难过。"}</h3>
      <p>记住了 ${flash.know} / ${flash.items.length} 张（${acc}%）</p>
      <div class="result-actions">
        ${prevBtn}
        <button class="ghost" id="flash-to-quiz">去单词测验检验一下</button>
        <button class="ghost" id="flash-review">回顾今日</button>
        <button class="primary" id="flash-again">再来一轮</button>
      </div>
    </div>`;
    $("#flash-again").onclick = () => loadFlash(true);
    $("#flash-to-quiz").onclick = () => openVocabQuiz();
    $("#flash-review").onclick = () => openReview("vocab", flash.level);
    $("#flash-prev").onclick = () => { flash.idx = flash.items.length - 1; renderFlash(); };
    $("#flash-progress-text").textContent = "";
    return;
  }
  const v = flash.items[flash.idx];
  const ex = (v.examples || [])[0];
  const a = flash.answers[flash.idx] || null;
  $("#flash-progress-text").textContent = flash.mode === "study"
    ? `${flash.idx + 1} / ${flash.items.length} · ${unknownScore ? "回看" : `记住 ${flash.know}`}`
    : `第 ${flash.idx + 1} 个`;
  area.innerHTML = `<div class="flash-wrap">
    <div class="flash-progressbar"><i style="width:${(flash.idx / flash.items.length) * 100}%"></i></div>
    <div class="flashcard" id="flashcard">
      <div class="flash-inner">
        <div class="flash-face flash-front">
          ${flash.mode === "study" && v.kind ? `<div class="card-kind ${v.kind}">${v.kind === "review" ? "复习卡" : "新卡"}</div>` : ""}
          <div class="w jp">${esc(v.word)}</div>
          <div class="r jp">${esc(v.reading || "")}</div>
          <div style="margin-top:10px">${audioBtn(v.word || "", "big")}</div>
          <div class="tip">点击卡片翻面</div>
        </div>
        <div class="flash-face flash-back">
          <div class="m">${esc(v.meanings_zh || "")}</div>
          <div class="meta">
            ${v.pos_zh ? `<span class="pos-tag">${esc(v.pos_zh)}</span>` : ""}
            ${v.pitch ? `<span class="pitch">音调 ${esc(v.pitch)}</span>` : ""}
            <span class="reading jp">${esc(v.reading || "")}</span>
          </div>
          ${ex ? `<div class="ex">
            <div class="ja">${furigana(ex.furigana || ex.ja || "")} ${audioBtn(ex.ja || "")}</div>
            ${ex.zh ? `<div class="zh">${esc(ex.zh)}</div>` : ""}
          </div>` : ""}
        </div>
      </div>
    </div>
    <div class="flash-actions">
      ${a ? `<span class="hint">${a.legacy ? "回看中（未保存当时作答，不重复记录）" : `已记录：${a.rating === 3 ? "记住了" : "忘了"}（回看中，不重复记录）`}</span>`
          : `<button class="btn-forgot" id="flash-forgot">忘了</button>
             <button class="btn-know" id="flash-know">记住了</button>`}
    </div>
    <div class="quiz-next">
      ${flash.idx > 0 ? `<button class="ghost small" id="flash-prev" style="margin-right:auto">← 上一题</button>` : ""}
      ${a ? `<button class="primary" id="flash-next">${flash.idx + 1 >= flash.items.length ? "查看结果" : "下一题 →"}</button>` : ""}
    </div>
  </div>`;
  const card = $("#flashcard");
  card.addEventListener("click", (e) => { if (e.target.closest("[data-speak]")) return; card.classList.toggle("flipped"); flash.flipped = true; });
  const prev = $("#flash-prev");
  if (prev) prev.addEventListener("click", () => { flash.idx--; renderFlash(); });
  const next = $("#flash-next");
  if (next) next.addEventListener("click", () => { flash.idx++; renderFlash(); });
  if ($("#flash-forgot")) $("#flash-forgot").addEventListener("click", async () => {
    if (flash.answers[flash.idx]) return;
    flash.answers[flash.idx] = { rating: 1 };
    flash.forgot++;
    flash.idx++; renderFlash();
    if (flash.mode === "study" && v.card_id) {
      try { await postReview(v.card_id, 1); } catch {}
    }
  });
  if ($("#flash-know")) $("#flash-know").addEventListener("click", async () => {
    if (flash.answers[flash.idx]) return;
    flash.answers[flash.idx] = { rating: 3 };
    flash.know++;
    flash.idx++; renderFlash();
    if (flash.mode === "study" && v.card_id) {
      try { await postReview(v.card_id, 3); } catch {}
      if (v.kind === "new") addXp(2);
    }
  });
}
// ── 选择测验 ──────────────────────────────────────────────────────────────
const quizState = { items: [], idx: 0, correct: 0, level: state.defaultLevel, daily: false, mode: "today", answered: false, starting: false, cache: {}, answers: [] };
function quizCacheKey() { return `${quizState.mode}|${quizState.level}|${quizState.daily ? 1 : 0}`; }

async function loadQuiz(force = false) {
  if (quizState.starting) return;
  applyVocabToolUI();
  const fresh = force || (quizState.mode === "random" && state.freeShuffle);
  if (quizState.mode === "today" && !force) {
    await ensureDailyStatus(quizState.level);
    if (isDailyDone("vocab_quiz")) {
      const sv = sessLoad(`quiz|${quizCacheKey()}`);
      const rvItems = sv && sv.items ? sv.items.map(q => ({ word: q.word, reading: q.reading, meanings_zh: q.meaning_zh })) : null;
      const rvAns = reviewAnswers(sv);
      let prev;
      if (rvAns) {
        prev = () => {
          quizState.items = sv.items; quizState.idx = sv.items.length - 1; quizState.correct = sv.correct === undefined ? 0 : sv.correct; quizState.answered = false;
          quizState.answers = rvAns;
          quizState.mode = "today";
          quizState.cache[quizCacheKey()] = { items: quizState.items, idx: quizState.idx, correct: quizState.correct, answers: quizState.answers };
          renderQuizQuestion();
        };
      } else {
        prev = async () => {
          try {
            const cnt = dailyCounts.quiz || 8;
            const data = await api(`/api/quiz?level=${encodeURIComponent(quizState.level)}&count=${cnt}&mode=today`);
            const its = data.items || [];
            if (!its.length) { toast("今天还没有可回看的单词"); return; }
            quizState.items = its; quizState.answers = its.map(() => ({ legacy: true }));
            quizState.correct = null; quizState.answered = false; quizState.mode = "today";
            quizState.idx = its.length - 1;
            quizState.cache[quizCacheKey()] = { items: quizState.items, idx: quizState.idx, correct: quizState.correct, answers: quizState.answers };
            renderQuizQuestion();
          } catch (e) { toast(`回看加载失败：${errMsg(e)}`); }
        };
      }
      renderDoneResult("#quiz-area", "#quiz-progress-text", "vocab", quizState.level, () => loadQuiz(true), rvItems, prev);
      return;
    }
  }
  const count = quizState.mode === "today" ? dailyCounts.quiz : 8;
  await startQuiz({ level: quizState.level, count, daily: quizState.daily, mode: quizState.mode, fresh });
}

async function startQuiz({ level, count, daily, mode = "today", fresh = false }) {
  quizState.starting = true;
  vocabTool = "quiz";
  quizState.level = level; quizState.daily = daily; quizState.mode = mode;
  vocabSub = mode === "today" ? "today" : "free";
  applyVocabToolUI();
  const key = quizCacheKey();
  if (fresh) { delete quizState.cache[key]; sessClear(`quiz|${key}`); }
  if (!fresh && quizState.cache[key]) {
    const c = quizState.cache[key];
    quizState.items = c.items; quizState.idx = c.idx; quizState.correct = c.correct; quizState.answered = false;
    quizState.answers = c.answers || [];
    quizState.starting = false;
    if (quizState.idx >= quizState.items.length) renderQuizResult(); else renderQuizQuestion();
    return;
  }
  if (!fresh && mode === "today") {
    const saved = sessLoad(`quiz|${key}`);
    if (saved && saved.items && saved.items.length && Array.isArray(saved.answers)) {
      quizState.items = saved.items; quizState.idx = saved.idx || 0; quizState.correct = saved.correct || 0; quizState.answered = false;
      quizState.answers = saved.answers;
      quizState.cache[key] = { items: quizState.items, idx: quizState.idx, correct: quizState.correct, answers: quizState.answers };
      quizState.starting = false;
      if (quizState.idx >= quizState.items.length) renderQuizResult(); else renderQuizQuestion();
      return;
    }
  }
  quizState.items = []; quizState.idx = 0; quizState.correct = 0; quizState.answered = false; quizState.answers = [];
  $("#quiz-area").innerHTML = `<div class="empty">正在出题……</div>`;
  try {
    const data = await api(`/api/quiz?level=${encodeURIComponent(level)}&count=${count}&mode=${encodeURIComponent(mode)}`);
    quizState.items = data.items || [];
    if (!quizState.items.length && mode === "today") {
      quizState.starting = false;
      $("#quiz-progress-text").textContent = "";
      $("#quiz-area").innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>还没有学过的今日单词</h3>
        <p>先去「单词卡」把今天的单词学过一遍，再来做单词测验吧。</p>
        <div class="result-actions"><button class="primary" id="quiz-go-study">去单词卡</button></div>
      </div>`;
      $("#quiz-go-study").onclick = () => gotoDailyTask("vocab_card", quizState.level);
      return;
    }
    if (!quizState.items.length) throw new Error("题库生成失败");
  } catch (e) {
    quizState.starting = false;
    $("#quiz-area").innerHTML = `<div class="empty">出题失败：${esc(e.message)}</div>`;
    return;
  }
  quizState.starting = false;
  quizState.cache[key] = { items: quizState.items, idx: 0, correct: 0, answers: quizState.answers };
  renderQuizQuestion();
}

function renderQuizQuestion() {
  const area = $("#quiz-area");
  quizState.cache[quizCacheKey()] = { items: quizState.items, idx: quizState.idx, correct: quizState.correct, answers: quizState.answers };
  if (quizState.mode === "today") sessSave(`quiz|${quizCacheKey()}`, quizState.cache[quizCacheKey()]);
  if (quizState.idx >= quizState.items.length) { renderQuizResult(); return; }
  const q = quizState.items[quizState.idx];
  const ans = quizState.answers[quizState.idx] || null;
  quizState.answered = !!ans;
  if (quizState.mode === "today" && !quizState.daily && quizState.correct != null) markDailyProgress("vocab_quiz", answeredCount(quizState.answers), quizState.items.length);
  $("#quiz-progress-text").textContent = quizState.mode === "today"
    ? `第 ${quizState.idx + 1} / ${quizState.items.length} 题${quizState.correct == null ? " · 回看" : ` · 答对 ${quizState.correct}`}`
    : `第 ${quizState.idx + 1} 题`;
  const isLast = quizState.idx + 1 >= quizState.items.length;
  area.innerHTML = `<div class="game-card">
    <div class="flash-progressbar"><i style="width:${(quizState.idx / quizState.items.length) * 100}%"></i></div>
    <div class="panel">
      <div class="quiz-progress">问题 ${quizState.idx + 1}${quizState.mode === "today" ? ` / ${quizState.items.length}` : ""}</div>
      <p class="quiz-q jp">${esc(q.q)} ${q.audio ? audioBtn(q.audio) : ""}</p>
      <div class="choices-grid">${q.choices.map((c, i) => {
        let cls = /[ぁ-んァ-ヶ]/.test(c) ? "jp" : "";
        if (ans) {
          if (i === q.answer) cls += " correct";
          else if (i === ans.chosen) cls += " wrong";
          else cls += " dim";
        }
        return `<button class="choice ${cls}" data-i="${i}" ${ans ? "disabled" : ""}>${esc(c)}</button>`;
      }).join("")}</div>
      ${ans ? quizFeedback(q, ans) : `<div class="feedback hidden" id="q-fb"></div>`}
      <div class="quiz-next">
        ${quizState.idx > 0 ? `<button class="ghost small" id="quiz-prev" style="margin-right:auto">← 上一题</button>` : ""}
        ${ans ? `<button class="primary" id="quiz-next">${isLast ? "查看结果" : "下一题 →"}</button>` : ""}
      </div>
    </div>
  </div>`;
  const prev = $("#quiz-prev");
  if (prev) prev.addEventListener("click", () => { quizState.idx--; renderQuizQuestion(); });
  const next = $("#quiz-next");
  if (next) next.addEventListener("click", () => { quizState.idx++; renderQuizQuestion(); });
  if (!ans) {
    $$("#quiz-area .choice").forEach(btn => btn.addEventListener("click", async () => {
      if (quizState.answered) return;
      quizState.answered = true;
      const chosen = Number(btn.dataset.i);
      const ok = chosen === q.answer;
      quizState.answers[quizState.idx] = { chosen };
      if (ok) quizState.correct++;
      renderQuizQuestion();
      if (quizState.mode === "today") {
        if (q.card_id) { try { await postReview(q.card_id, ok ? 3 : 1); } catch {} }
        recordAnswer(ok, ok ? null : { key: "quiz:" + q.word, title: q.word, detail: q.meaning_zh || "" });
        if (ok) addXp(5);
      }
    }));
  }
}

function quizFeedback(q, ans) {
  const legacy = ans.legacy === true || ans.chosen == null;
  const ok = !legacy && ans.chosen === q.answer;
  const wordLine = `<b>${esc(q.word)}</b>（${esc(q.reading || "")}）＝ ${esc(q.meaning_zh || "")}`;
  const explain = legacy
    ? `正确答案是 <b>${esc(q.choices[q.answer])}</b>。${wordLine}`
    : ok
      ? `答对啦！${wordLine}`
      : `你选了 <b>${esc(q.choices[ans.chosen])}</b>，正确答案是 <b>${esc(q.choices[q.answer])}</b>。${wordLine}`;
  return `<div class="feedback ${legacy || ok ? "right" : "wrong"}">
    <img src="${MASCOT(legacy || ok ? "delighted" : "puzzled")}" alt="">
    <div class="fb-text">${legacy ? "" : (ok ? "正确！" : "就差一点……")} ${explain}</div>
  </div>`;
}

function renderQuizResult() {
  quizState.cache[quizCacheKey()] = { items: quizState.items, idx: quizState.items.length, correct: quizState.correct, answers: quizState.answers };
  if (quizState.mode === "today") sessSave(`quiz|${quizCacheKey()}`, quizState.cache[quizCacheKey()]);
  const total = quizState.items.length;
  if (quizState.mode === "today" && !quizState.daily && quizState.correct != null) markDaily("vocab_quiz", total, total);
  const prevBtn = total ? `<button class="ghost" id="quiz-prev">上一题</button>` : "";
  if (quizState.mode === "random") {
    $("#quiz-progress-text").textContent = "";
    $("#quiz-area").innerHTML = `<div class="result-card">
      <img src="${MASCOT("cheerful")}" alt="">
      <h3>这一轮做完了</h3>
      <p>换一批新题继续练手吧。</p>
      <div class="result-actions">${prevBtn}<button class="primary" id="quiz-again">再来一轮</button></div>
    </div>`;
    $("#quiz-again").onclick = () => startQuiz({ level: quizState.level, count: 8, daily: false, mode: "random", fresh: true });
    if (total) $("#quiz-prev").onclick = () => { quizState.idx = total - 1; renderQuizQuestion(); };
    return;
  }
  if (quizState.correct == null) {
    $("#quiz-progress-text").textContent = "";
    $("#quiz-area").innerHTML = `<div class="result-card">
      <img src="${MASCOT("cheerful")}" alt="">
      <h3>今日单词测验回看完毕</h3>
      <p>这一轮没有保存当时的作答，只回看了题目和正确答案。</p>
      <p>共 ${total} 题</p>
      <div class="result-actions">
        ${prevBtn}
        <button class="ghost" id="quiz-review">回顾今日</button>
        <button class="ghost" id="quiz-home">回小课堂</button>
        <button class="primary" id="quiz-again">再来一轮</button>
      </div>
    </div>`;
    $("#quiz-again").onclick = () => startQuiz({ level: quizState.level, count: quizState.mode === "today" ? dailyCounts.quiz : 8, daily: quizState.daily, mode: quizState.mode, fresh: true });
    $("#quiz-review").onclick = () => openReview("vocab", quizState.level, quizState.items.map(q => ({ word: q.word, reading: q.reading, meanings_zh: q.meaning_zh })));
    $("#quiz-home").onclick = () => switchTab("home");
    if (total) $("#quiz-prev").onclick = () => { quizState.idx = total - 1; renderQuizQuestion(); };
    return;
  }
  const correct = quizState.correct;
  const ratio = total ? correct / total : 0;
  const img = ratio >= 0.8 ? "delighted" : ratio >= 0.5 ? "cheerful" : "sheepish";
  if (quizState.daily) {
    prog.dailyDate = todayStr(); prog.dailyDone = true; saveProg();
    addXp(10);
    postProgress("/api/progress/daily", { done: true });
  }
  $("#quiz-progress-text").textContent = "";
  $("#quiz-area").innerHTML = `<div class="result-card">
    <img src="${MASCOT(img)}" alt="">
    <h3>${ratio >= 0.8 ? "漂亮！先生今天状态在线。" : ratio >= 0.5 ? "还行，再接再厉。" : "……普拉娜建议回去翻翻单词卡。"}</h3>
    <p>答对 ${correct} / ${total} 题${quizState.daily ? "（每日挑战完成）" : ""}</p>
    <p>获得经验 +${correct * 5 + (quizState.daily ? 10 : 0)} XP</p>
    <div class="result-actions">
      ${prevBtn}
      <button class="ghost" id="quiz-review">回顾今日</button>
      <button class="ghost" id="quiz-home">回小课堂</button>
      <button class="primary" id="quiz-again">${quizState.daily ? "随机再来一轮" : "再来一轮"}</button>
    </div>
  </div>`;
  $("#quiz-again").onclick = () => startQuiz({ level: quizState.level, count: quizState.mode === "today" ? dailyCounts.quiz : 8, daily: quizState.daily, mode: quizState.mode, fresh: true });
  $("#quiz-review").onclick = () => openReview("vocab", quizState.level, quizState.items.map(q => ({ word: q.word, reading: q.reading, meanings_zh: q.meaning_zh })));
  $("#quiz-home").onclick = () => switchTab("home");
  if (total) $("#quiz-prev").onclick = () => { quizState.idx = total - 1; renderQuizQuestion(); };
}

// ── 听写 ──────────────────────────────────────────────────────────────────
const dictState = { items: [], idx: 0, correct: 0, level: state.defaultLevel, mode: "today", answered: false, cache: {}, loading: false, answers: [] };
function dictCacheKey() { return `${dictState.mode}|${dictState.level}`; }

function kataToHira(s) {
  return s.replace(/[ァ-ヶ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0x60));
}
function normDictation(s) {
  return kataToHira(String(s || "").trim().toLowerCase().replace(/[\s・。、,.]/g, ""));
}
async function loadDictation(restart = false) {
  if (dictState.loading) return;
  $$("#dict-level button").forEach(x => x.classList.toggle("active", x.dataset.level === dictState.level));
  $$("#dict-mode button").forEach(x => x.classList.toggle("active", x.dataset.mode === dictState.mode));
  const key = dictCacheKey();
  if (restart || (dictState.mode === "random" && state.freeShuffle)) delete dictState.cache[key];
  if (restart) sessClear(`dict|${key}`);
  const cached = dictState.cache[key];
  if (!restart && cached) {
    dictState.items = cached.items; dictState.idx = cached.idx; dictState.correct = cached.correct; dictState.answered = false;
    dictState.answers = cached.answers || [];
    renderDictation();
    return;
  }
  if (dictState.mode === "today" && !restart) {
    await ensureDailyStatus(dictState.level);
    if (isDailyDone("dictation")) {
      const sv = sessLoad(`dict|${key}`);
      const rvAns = reviewAnswers(sv);
      let prev;
      if (rvAns) {
        prev = () => {
          dictState.items = sv.items; dictState.correct = sv.correct === undefined ? 0 : sv.correct; dictState.answered = false;
          dictState.answers = rvAns;
          dictState.idx = sv.items.length - 1;
          dictState.cache[key] = { items: dictState.items, idx: dictState.idx, correct: dictState.correct, answers: dictState.answers };
          renderDictation();
        };
      } else {
        prev = async () => {
          try {
            const cnt = dailyCounts.dictation || 8;
            const data = await api(`/api/dictation?level=${encodeURIComponent(dictState.level)}&count=${cnt}&mode=today`);
            const its = data.items || [];
            if (!its.length) { toast("今天还没有可回看的听写词"); return; }
            dictState.items = its; dictState.answers = its.map(() => ({ legacy: true }));
            dictState.correct = null; dictState.answered = false;
            dictState.idx = its.length - 1;
            dictState.cache[key] = { items: dictState.items, idx: dictState.idx, correct: dictState.correct, answers: dictState.answers };
            renderDictation();
          } catch (e) { toast(`回看加载失败：${errMsg(e)}`); }
        };
      }
      renderDoneResult("#dict-area", "#dict-progress-text", "vocab", dictState.level, () => loadDictation(true), sv ? dictReviewItems(sv.items, sv.answers) : null, prev);
      return;
    }
    const saved = sessLoad(`dict|${key}`);
    if (saved && saved.items && saved.items.length && Array.isArray(saved.answers)) {
      dictState.items = saved.items; dictState.idx = saved.idx || 0; dictState.correct = saved.correct || 0; dictState.answered = false;
      dictState.answers = saved.answers;
      dictState.cache[key] = { items: dictState.items, idx: dictState.idx, correct: dictState.correct, answers: dictState.answers };
      renderDictation();
      return;
    }
  }
  dictState.loading = true;
  try {
    $("#dict-area").innerHTML = `<div class="empty">准备听写题目……</div>`;
    const dcount = dictState.mode === "today" ? dailyCounts.dictation : 8;
    const data = await api(`/api/dictation?level=${dictState.level}&count=${dcount}&mode=${encodeURIComponent(dictState.mode)}`);
    dictState.items = data.items; dictState.idx = 0; dictState.correct = 0; dictState.answered = false; dictState.answers = [];
    if (dictState.items.length) dictState.cache[key] = { items: dictState.items, idx: 0, correct: 0, answers: dictState.answers };
    renderDictation();
  } catch (e) {
    $("#dict-area").innerHTML = `<div class="empty">加载失败：${esc(errMsg(e))}</div>`;
  } finally {
    dictState.loading = false;
  }
}
$("#dict-mode").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  dictState.mode = b.dataset.mode;
  $$("#dict-mode button").forEach(x => x.classList.toggle("active", x === b));
  loadDictation();
});
$("#dict-level").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  dictState.level = b.dataset.level;
  $$("#dict-level button").forEach(x => x.classList.toggle("active", x === b));
  loadDictation();
});

function dictFeedbackHTML(it, ok, legacy) {
  const good = !!legacy || !!ok;
  const verdict = legacy ? "未保存这题对错 · 答案："
    : (ok ? "✓ 答对了！" : "✗ 答错了！正确答案是：");
  return `<div class="feedback ${good ? "right" : "wrong"}" style="justify-content:center"><img src="${MASCOT(good ? "delighted" : "puzzled")}" alt=""></div>
      <div class="dict-verdict ${legacy ? "unknown" : (ok ? "ok" : "bad")}">${verdict}</div>
      <span class="ans jp">${esc(it.word)}（${esc(it.reading)}）${it.romaji ? " · " + esc(it.romaji) : ""} · ${esc(it.meanings_zh || "")}</span>`;
}
// 听写回顾列表带上每题对错（旧记录未保存对错时不标）
function dictReviewItems(items, answers) {
  return (items || []).map((it, i) => {
    const a = (answers || [])[i];
    return a && !a.legacy ? { ...it, ok: !!a.ok } : it;
  });
}

function renderDictation() {
  const area = $("#dict-area");
  if (dictState.items.length) dictState.cache[dictCacheKey()] = { items: dictState.items, idx: dictState.idx, correct: dictState.correct, answers: dictState.answers };
  if (dictState.mode === "today" && dictState.items.length) sessSave(`dict|${dictCacheKey()}`, dictState.cache[dictCacheKey()]);
  if (!dictState.items.length) {
    $("#dict-progress-text").textContent = "";
    if (dictState.mode === "today") {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>还没有可听写的词</h3>
        <p>先去「单词卡」把今天的单词学过一遍，再来听写吧。</p>
        <div class="result-actions"><button class="primary" id="dict-go-study">去单词卡</button></div>
      </div>`;
      $("#dict-go-study").onclick = () => gotoDailyTask("vocab_card", dictState.level);
    } else {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>这里还没有题目</h3>
        <p>换一个等级试试。</p>
      </div>`;
    }
    return;
  }
  if (dictState.idx >= dictState.items.length) {
    if (dictState.mode === "today" && dictState.correct != null) markDaily("dictation", dictState.items.length, dictState.items.length);
    const prevBtn = dictState.items.length ? `<button class="ghost" id="dict-prev">上一题</button>` : "";
    if (dictState.mode === "random") {
      $("#dict-progress-text").textContent = "";
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>这一组听完了</h3>
        <p>换一组新词继续练耳朵吧。</p>
        <div class="result-actions">${prevBtn}<button class="primary" id="dict-again">再来一轮</button></div>
      </div>`;
      $("#dict-again").onclick = () => loadDictation(true);
      if (dictState.items.length) $("#dict-prev").onclick = () => { dictState.idx = dictState.items.length - 1; renderDictation(); };
      return;
    }
    if (dictState.correct == null) {
      $("#dict-progress-text").textContent = "";
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>今日听写回看完毕</h3>
        <p>这一轮没有保存每题的对错，只回看了答案。</p>
        <p>共 ${dictState.items.length} 题</p>
        <div class="result-actions">
          ${prevBtn}
          <button class="ghost" id="dict-review">回顾今日</button>
          <button class="ghost" id="dict-home">回小课堂</button>
          <button class="primary" id="dict-again">再来一轮</button>
        </div>
      </div>`;
      $("#dict-again").onclick = () => loadDictation(true);
      $("#dict-review").onclick = () => openReview("vocab", dictState.level, dictReviewItems(dictState.items, dictState.answers));
      $("#dict-home").onclick = () => switchTab("home");
      if (dictState.items.length) $("#dict-prev").onclick = () => { dictState.idx = dictState.items.length - 1; renderDictation(); };
      return;
    }
    const ratio = dictState.items.length ? dictState.correct / dictState.items.length : 0;
    const img = ratio >= 0.75 ? "delighted" : ratio >= 0.4 ? "cheerful" : "sheepish";
    $("#dict-progress-text").textContent = "";
    area.innerHTML = `<div class="result-card">
      <img src="${MASCOT(img)}" alt="">
      <h3>${ratio >= 0.75 ? "耳朵真灵，先生！" : ratio >= 0.4 ? "听懂了，但手有点跟不上。" : "……多听几遍角色配音吧。"}</h3>
      <p>听对 ${dictState.correct} / ${dictState.items.length} 题</p>
      <div class="result-actions">
        ${prevBtn}
        <button class="ghost" id="dict-review">回顾今日</button>
        <button class="ghost" id="dict-home">回小课堂</button>
        <button class="primary" id="dict-again">再来一轮</button>
      </div>
    </div>`;
    $("#dict-again").onclick = () => loadDictation(true);
    $("#dict-review").onclick = () => openReview("vocab", dictState.level, dictReviewItems(dictState.items, dictState.answers));
    $("#dict-home").onclick = () => switchTab("home");
    if (dictState.items.length) $("#dict-prev").onclick = () => { dictState.idx = dictState.items.length - 1; renderDictation(); };
    return;
  }
  const it = dictState.items[dictState.idx];
  const ans = dictState.answers[dictState.idx] || null;
  dictState.answered = !!ans;
  if (dictState.mode === "today" && dictState.correct != null) markDailyProgress("dictation", answeredCount(dictState.answers), dictState.items.length);
  $("#dict-progress-text").textContent = dictState.mode === "today"
    ? `第 ${dictState.idx + 1} / ${dictState.items.length} 题${dictState.correct == null ? " · 回看" : ` · 听对 ${dictState.correct}`}`
    : `第 ${dictState.idx + 1} 题`;
  const isLast = dictState.idx + 1 >= dictState.items.length;
  area.innerHTML = `<div class="dict-card">
    <div class="hint-zh">提示：${esc(it.meanings_zh || "")}</div>
    <div class="dict-actions">
      <button class="audio-btn big" id="dict-play" data-speak="${esc(it.reading)}">${ICON_SOUND}</button>
      <button class="ghost small" id="dict-replay">再听一次</button>
    </div>
    <div class="dict-input-row">
      <input id="dict-input" type="text" autocomplete="off" placeholder="听到的假名（或罗马音、汉字写法）" value="${esc(ans ? (ans.value || "") : "")}" ${ans ? "disabled" : ""}>
      <button class="primary" id="dict-submit" ${ans ? "disabled" : ""}>检查</button>
      <button class="ghost" id="dict-skip" ${ans ? "disabled" : ""}>不会</button>
    </div>
    <div id="dict-feedback" class="dict-result ${ans ? (ans.legacy ? "unknown" : (ans.ok ? "ok" : "bad")) : ""}">${ans ? dictFeedbackHTML(it, ans.ok, ans.legacy === true) : ""}</div>
    <div class="quiz-next">
      ${dictState.idx > 0 ? `<button class="ghost small" id="dict-prev" style="margin-right:auto">← 上一题</button>` : ""}
      ${ans ? `<button class="primary" id="dict-next">${isLast ? "查看结果" : "下一题 →"}</button>` : ""}
    </div>
  </div>`;
  const prev = $("#dict-prev");
  if (prev) prev.addEventListener("click", () => { dictState.idx--; renderDictation(); });
  const next = $("#dict-next");
  if (next) next.addEventListener("click", () => { dictState.idx++; renderDictation(); });
  if (state.autoPlay && !ans) {
    setTimeout(() => { const b = $("#dict-play"); if (b) speak(it.reading, b); }, 250);
  }
  const input = $("#dict-input");
  if (!ans) input.focus();
  const check = async (skip) => {
    if (dictState.answered) return;
    dictState.answered = true;
    const val = normDictation(input.value);
    const reading = normDictation(it.reading);
    const romaji = normDictation(it.romaji || "");
    const wordForm = normDictation(it.word);
    const ok = !!(skip ? false : (val && (val === reading || val === wordForm || (romaji && val === romaji))));
    dictState.answers[dictState.idx] = { value: input.value, ok };
    if (ok) dictState.correct++;
    renderDictation();
    if (dictState.mode === "today") {
      if (it.card_id) { try { await postReview(it.card_id, ok ? 3 : 1); } catch {} }
      recordAnswer(ok, ok ? null : { key: "dict:" + it.word, title: it.word, detail: `${it.reading} · ${it.meanings_zh || ""}` });
      if (ok) addXp(6);
    }
  };
  if (!ans) {
    $("#dict-submit").addEventListener("click", () => check(false));
    $("#dict-skip").addEventListener("click", () => check(true));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") check(false); });
  }
}

// ── 五十音 ────────────────────────────────────────────────────────────────
let kanaCache = null;
async function loadKana() {
  if (!kanaCache) kanaCache = await api("/api/kana");
  const script = state.kanaScript;
  const cats = [["basic", "清音"], ["dakuten", "浊音"], ["handakuten", "半浊音"], ["yoon", "拗音"]];
  $("#kana-content").innerHTML = cats.map(([cat, label]) => {
    const items = kanaCache.filter(k => k.category === cat);
    if (!items.length) return "";
    return `<div class="kana-section"><h3>${label}（${items.length}）</h3><div class="kana-grid">${
      items.map(k => {
        const ch = script === "katakana" ? k.katakana : k.hiragana;
        return `<div class="kana-cell"><div class="k">${esc(ch)}</div><div class="r">${esc(k.romaji)}</div></div>`;
      }).join("")
    }</div></div>`;
  }).join("");
}
$("#kana-script").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.kanaScript = b.dataset.script;
  $$("#kana-script button").forEach(x => x.classList.toggle("active", x === b));
  loadKana();
});

// ── 资料库（单词表 / 语法 / 课本 / 五十音 / 词典 / 口语） ────────────────────
const libLoaders = { vocab: loadVocab, grammar: loadGrammar, textbook: loadTextbook, kana: loadKana, dict: () => {}, phrases: loadPhrases };
let libBound = false;
let libPending = null;
function activateLibTab(lib) {
  $$("#lib-tabs button").forEach(x => x.classList.toggle("active", x.dataset.lib === lib));
  $$(".lib-pane").forEach(p => p.classList.toggle("active", p.id === `lib-${lib}`));
  if (libLoaders[lib]) libLoaders[lib]();
}
function openLibraryTab(lib) {
  libPending = lib;
  switchTab("library");
}
function loadLibrary() {
  if (state.libLoaded) {
    if (libPending) {
      const lib = libPending;
      libPending = null;
      activateLibTab(lib);
      return;
    }
    const active = $("#lib-tabs button.active");
    if (active && libLoaders[active.dataset.lib]) libLoaders[active.dataset.lib]();
    return;
  }
  state.libLoaded = true;
  if (!libBound) {
    libBound = true;
    $("#lib-tabs").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) activateLibTab(b.dataset.lib);
    });
  }
  const initial = libPending || ($("#lib-tabs button.active") && $("#lib-tabs button.active").dataset.lib) || "vocab";
  libPending = null;
  activateLibTab(initial);
}

function renderVocabCard(v) {
  const exHtml = (v.examples || []).map(ex => `
    <div class="example">
      <div class="ex-main">
        <div class="ex-ja jp">${furigana(ex.furigana || ex.ja || "")}</div>
        ${ex.zh ? `<div class="ex-zh">${esc(ex.zh)}</div>` : ""}
        ${ex.en ? `<div class="ex-en">${esc(ex.en)}</div>` : ""}
      </div>
      ${audioBtn(ex.ja || "")}
    </div>`).join("");
  return `<div class="card" data-ask="${esc(vocabAskContext(v))}">
    <div class="card-head">
      <span class="word jp">${esc(v.word)}</span>
      <span class="reading jp">${esc(v.reading || "")}</span>
      ${v.pitch !== "" && v.pitch != null ? `<span class="pitch">音调 ${esc(v.pitch)}</span>` : ""}
      ${v.pos_zh ? `<span class="pos-tag">${esc(v.pos_zh)}</span>` : ""}
      ${audioBtn(v.word || "", "push")}
    </div>
    <div class="meaning">${esc(v.meanings_zh || "")}</div>
    ${exHtml ? `<button class="expand-btn">例句（${(v.examples || []).length}）</button><div class="examples">${exHtml}</div>` : ""}
  </div>`;
}

async function loadVocab() {
  $$("#vocab-level button").forEach(x => x.classList.toggle("active", x.dataset.level === state.vocabLevel));
  const params = new URLSearchParams({
    level: state.vocabLevel, q: state.vocabQ,
    limit: state.vocabLimit, offset: state.vocabPage * state.vocabLimit,
  });
  const data = await api(`/api/vocab?${params}`);
  $("#vocab-count").textContent = `共 ${data.total} 个`;
  if (!data.items.length) { $("#vocab-list").innerHTML = `<div class="empty">没有找到匹配的单词</div>`; $("#vocab-pager").innerHTML = ""; return; }
  $("#vocab-list").innerHTML = data.items.map(renderVocabCard).join("");
  $$("#vocab-list .expand-btn").forEach(btn => btn.addEventListener("click", () => {
    const card = btn.closest(".card");
    card.classList.toggle("open");
    btn.textContent = card.classList.contains("open") ? "收起例句" : `例句（${card.querySelectorAll(".example").length}）`;
  }));
  const totalPages = Math.ceil(data.total / state.vocabLimit);
  $("#vocab-pager").innerHTML = totalPages <= 1 ? "" : `
    <button id="vocab-prev" ${state.vocabPage <= 0 ? "disabled" : ""}>上一页</button>
    <span class="hint">${state.vocabPage + 1} / ${totalPages}</span>
    <button id="vocab-next" ${state.vocabPage >= totalPages - 1 ? "disabled" : ""}>下一页</button>`;
  const prev = $("#vocab-prev"), next = $("#vocab-next");
  if (prev) prev.onclick = () => { state.vocabPage--; loadVocab(); };
  if (next) next.onclick = () => { state.vocabPage++; loadVocab(); };
}
$("#vocab-level").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.vocabLevel = b.dataset.level; state.vocabPage = 0;
  $$("#vocab-level button").forEach(x => x.classList.toggle("active", x === b));
  loadVocab();
});
let vocabTimer = null;
$("#vocab-search").addEventListener("input", (e) => {
  clearTimeout(vocabTimer);
  vocabTimer = setTimeout(() => { state.vocabQ = e.target.value.trim(); state.vocabPage = 0; loadVocab(); }, 250);
});

async function loadGrammar() {
  $$("#lib-grammar-level button").forEach(x => x.classList.toggle("active", x.dataset.level === state.grammarLevel));
  const params = new URLSearchParams({ level: state.grammarLevel, q: state.grammarQ, limit: 300 });
  const data = await api(`/api/grammar?${params}`);
  $("#grammar-count").textContent = `共 ${data.total} 条`;
  if (!data.items.length) { $("#grammar-list").innerHTML = `<div class="empty">没有找到匹配的语法点</div>`; return; }
  $("#grammar-list").innerHTML = data.items.map(g => {
    const exHtml = (g.examples || []).map(ex => `
      <div class="example">
        <div class="ex-main">
          <div class="ex-ja jp">${furigana(ex.furigana || ex.ja || "")}</div>
          ${ex.zh ? `<div class="ex-zh">${esc(ex.zh)}</div>` : ""}
          ${ex.en ? `<div class="ex-en">${esc(ex.en)}</div>` : ""}
        </div>
        ${audioBtn(ex.ja || "")}
      </div>`).join("");
    return `<div class="card" data-ask="${esc(grammarAskContext(g))}">
      <div class="card-head">
        <span class="grammar-pattern jp">${esc(g.pattern)}</span>
        ${g.romaji ? `<span class="reading">${esc(g.romaji)}</span>` : ""}
        <span class="pos-tag">${esc(g.level)}</span>
        ${audioBtn((g.examples || []).map(x => x.ja || "").join(" "), "push")}
      </div>
      <div class="grammar-meaning">${esc(g.meaning_zh || g.meaning_en || "")}</div>
      ${g.formation ? `<div class="grammar-formation">接续：${esc(g.formation)}</div>` : ""}
      ${g.explanation_zh ? `<div class="grammar-expl">${esc(g.explanation_zh)}</div>` : ""}
      ${exHtml ? `<div class="examples" style="display:block">${exHtml}</div>` : ""}
      ${(g.notes || []).length ? `<div class="gram-notes">${g.notes.map(n => `<a href="/static/assets/grammar_notes/${encodeURIComponent(n.file)}" target="_blank" title="${esc(n.title)}"><img src="/static/assets/grammar_notes/${encodeURIComponent(n.file)}" alt="${esc(n.title)}" loading="lazy"></a>`).join("")}</div>` : ""}
    </div>`;
  }).join("");
}
$("#lib-grammar-level").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.grammarLevel = b.dataset.level;
  $$("#lib-grammar-level button").forEach(x => x.classList.toggle("active", x === b));
  loadGrammar();
});
let grammarTimer = null;
$("#grammar-search").addEventListener("input", (e) => {
  clearTimeout(grammarTimer);
  grammarTimer = setTimeout(() => { state.grammarQ = e.target.value.trim(); loadGrammar(); }, 250);
});

const SOURCE_LABELS = { moji: "MOJi辞書", shindai: "新時代日漢辭典", rihankan: "日汉双解词典" };

// ── 课本（《新日本语教程》） ────────────────────────────────────────────────
const tbState = { books: [], book: localStorage.getItem("jp_tb_book") || "", loaded: false };
async function loadTextbook() {
  if (tbState.loaded) {
    if (!tbState.books.some(b => b.book === tbState.book)) {
      const prefer = tbState.books.find(b => b.level === state.defaultLevel);
      tbState.book = (prefer || tbState.books[0] || {}).book || "";
    }
    renderTextbookBooks();
    if (tbState.book) loadTextbookLessons(tbState.book);
    return;
  }
  tbState.loaded = true;
  $("#textbook-book").innerHTML = `<span class="hint">正在读取课本目录……</span>`;
  let data;
  try { data = await api("/api/textbook/books"); }
  catch (e) { $("#textbook-book").innerHTML = `<span class="hint">读取失败：${esc(errMsg(e))}</span>`; return; }
  tbState.books = data.books || [];
  if (!tbState.books.length) {
    $("#textbook-book").innerHTML = "";
    $("#textbook-count").textContent = "";
    $("#textbook-lesson").innerHTML = `<div class="empty">课本还在整理中（OCR 进行中）</div>`;
    return;
  }
  if (!tbState.books.some(b => b.book === tbState.book)) {
    const prefer = tbState.books.find(b => b.level === state.defaultLevel);
    tbState.book = (prefer || tbState.books[0]).book;
  }
  renderTextbookBooks();
  loadTextbookLessons(tbState.book);
}
function renderTextbookBooks() {
  $("#textbook-book").innerHTML = tbState.books.map(b =>
    `<button data-book="${b.book}" class="${b.book === tbState.book ? "active" : ""}">${esc(b.level)} ${esc(b.title.replace("新日本语教程 ", ""))}</button>`).join("");
  $$("#textbook-book button").forEach(btn => btn.addEventListener("click", () => {
    tbState.book = btn.dataset.book;
    localStorage.setItem("jp_tb_book", tbState.book);
    renderTextbookBooks();
    loadTextbookLessons(tbState.book);
  }));
}
async function loadTextbookLessons(book) {
  const b = tbState.books.find(x => x.book === book);
  if (!b) return;
  $("#textbook-count").textContent = `共 ${b.lessons.length} 课`;
  $("#textbook-lesson").innerHTML = b.lessons.map(l => `
    <div class="card tb-lesson" data-no="${l.lesson_no}" data-ask-ref="textbook:${book}:${l.lesson_no}" data-ask="${esc(`课本《${l.title || ""}》第 ${l.lesson_no} 课（${b.level}）`)}">
      <div class="card-head">
        <span class="lesson-no">第 ${l.lesson_no} 課</span>
        <span class="jp" style="font-size:16px;font-weight:700">${esc(l.title || "（未整理）")}</span>
        <span class="hint" style="margin-left:auto">${l.has_content ? "点击查看" : "整理中"}</span>
      </div>
      <div class="tb-content"></div>
    </div>`).join("");
  $$("#textbook-lesson .tb-lesson").forEach(card => card.addEventListener("click", async (e) => {
    if (e.target.closest("[data-speak], a")) return; // 点朗读/链接不折叠
    const no = card.dataset.no;
    const box = card.querySelector(".tb-content");
    if (card.classList.contains("open")) { card.classList.remove("open"); box.innerHTML = ""; return; }
    if (!box.innerHTML) {
      box.innerHTML = `<div class="empty">加载中……</div>`;
      try {
        const d = await api(`/api/textbook/lesson?book=${encodeURIComponent(book)}&no=${no}`);
        box.innerHTML = renderTextbookLesson(d);
      } catch (e) { box.innerHTML = `<div class="empty">${esc(errMsg(e))}</div>`; card.classList.add("open"); return; }
    }
    card.classList.add("open");
  }));
}
function renderTextbookLesson(d) {
  const c = d.content || {};
  const ks = (c.key_sentences || []).map(x => `<div class="example"><div class="ex-main"><div class="ex-ja jp">${esc(x.ja || "")}</div>${x.zh ? `<div class="ex-zh">${esc(x.zh)}</div>` : ""}</div>${audioBtn(x.ja || "")}</div>`).join("");
  const gr = (c.grammar || []).map(g => `<div class="grammar-point"><div class="gp-head"><span class="gp-title jp">${esc(g.pattern || "")}</span></div>${g.explanation ? `<div class="gp-expl">${esc(g.explanation)}</div>` : ""}${(g.examples || []).map(e => `<div class="example"><div class="ex-main"><div class="ex-ja jp">${esc(e.ja || "")}</div>${e.zh ? `<div class="ex-zh">${esc(e.zh)}</div>` : ""}</div>${audioBtn(e.ja || "")}</div>`).join("")}</div>`).join("");
  const vo = (c.vocab || []).map(v => `<div class="lesson-vocab"><span class="word jp">${esc(v.word || "")}</span> <span class="reading jp">${esc(v.reading || "")}</span> ${v.pos ? `<span class="pos-tag">${esc(v.pos)}</span>` : ""} <span>${esc(v.meaning || "")}</span> ${audioBtn(v.word || "")}</div>`).join("");
  const dg = (c.dialogue || []).map(x => `<div class="d-line"><div class="d-bubble"><div class="d-speaker">${esc(x.speaker || "")}</div><div class="ja">${esc(x.ja || "")} ${audioBtn(x.ja || "")}</div>${x.zh ? `<div class="ex-zh">${esc(x.zh)}</div>` : ""}</div></div>`).join("");
  return `
    ${ks ? `<div class="lesson-section"><h4>基本句型</h4>${ks}</div>` : ""}
    ${gr ? `<div class="lesson-section"><h4>句型・语法</h4>${gr}</div>` : ""}
    ${vo ? `<div class="lesson-section"><h4>生词（${(c.vocab || []).length}）</h4><div class="lesson-vocab-grid">${vo}</div></div>` : ""}
    ${dg ? `<div class="lesson-section"><h4>会话</h4><div class="dialogue">${dg}</div></div>` : ""}
  `;
}
async function doDictSearch() {
  const q = $("#dict-search").value.trim();
  if (!q) { $("#dict-result").innerHTML = ""; return; }
  try {
    const data = await api(`/api/dict?q=${encodeURIComponent(q)}&limit=20`);
    if (!data.items.length) { $("#dict-result").innerHTML = `<div class="empty">未找到「${esc(q)}」</div>`; return; }
    $("#dict-result").innerHTML = `<div class="card">` + data.items.map(d => `
      <div class="dict-entry" data-ask="${esc(`词典：${d.headword}（${d.reading || ""}）${d.pitch ? ` · 音调 ${d.pitch}` : ""}\n${(d.content_text || "").slice(0, 800)}`)}">
        <div class="card-head">
          <span class="word jp">${esc(d.headword)}</span>
          ${d.reading && d.reading !== d.headword ? `<span class="reading jp">${esc(d.reading)}</span>` : ""}
          ${d.pitch ? `<span class="pitch">音调 ${esc(d.pitch)}</span>` : ""}
          <span class="dict-source ${esc(d.source)}">${esc(SOURCE_LABELS[d.source] || d.source)}</span>
          ${audioBtn(d.headword, "push")}
        </div>
        <div class="dict-text">${esc(d.content_text)}</div>
      </div>`).join("") + `</div>`;
  } catch (e) {
    $("#dict-result").innerHTML = `<div class="empty">查询失败：${esc(e.message)}</div>`;
  }
}
let dictTimer = null;
$("#dict-search").addEventListener("input", () => {
  clearTimeout(dictTimer);
  dictTimer = setTimeout(doDictSearch, 300);
});

async function loadPhrases() {
  const q = $("#phrase-search").value.trim();
  const data = await api(`/api/phrases?q=${encodeURIComponent(q)}`);
  if (!data.length) { $("#phrase-list").innerHTML = `<div class="empty">没有找到</div>`; return; }
  $("#phrase-list").innerHTML = data.map(p => `
    <div class="card" data-ask="${esc(`口语：${p.ja}（${p.zh || ""}）`)}">
      <div class="card-head">
        <span class="word jp">${esc(p.ja)}</span>
        ${audioBtn(p.ja, "push")}
      </div>
      <div class="meaning">${esc(p.zh || "")}</div>
    </div>`).join("");
}
let phraseTimer = null;
$("#phrase-search").addEventListener("input", () => {
  clearTimeout(phraseTimer);
  phraseTimer = setTimeout(loadPhrases, 250);
});

// ── 朗读 & 缓存 ────────────────────────────────────────────────────────────
function fmtBytes(n) {
  if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${n} B`;
}
async function loadSpeak() { await refreshCacheInfo(); }
async function refreshCacheInfo() {
  const el = $("#cache-info");
  try {
    const c = await api("/api/cache");
    el.textContent = `共 ${c.files} 个文件，占用 ${fmtBytes(c.bytes)}（目录：data/audio/tts）`;
  } catch (e) {
    el.textContent = `读取失败：${e.message}`;
  }
}
$("#cache-clear").addEventListener("click", async () => {
  if (!confirm("只清理本程序生成的日语朗读音频缓存，确定吗？")) return;
  try {
    const r = await api("/api/cache/clear", { method: "POST" });
    toast(`已清理 ${r.removed} 个文件，释放 ${fmtBytes(r.freed)}`);
    refreshCacheInfo();
  } catch (e) {
    toast(`清理失败：${e.message}`);
  }
});

// ── 角色对话 ──────────────────────────────────────────────────────────────
const CHAT_CHARS = {
  alona: { zh: "阿罗娜", ja: "アロナ" }, plana: { zh: "普拉娜", ja: "プラナ" },
  ibuki: { zh: "伊吹", ja: "イブキ" }, alice: { zh: "爱丽丝", ja: "アリス" },
  yuzu: { zh: "柚子", ja: "ユズ" }, seiya: { zh: "圣娅", ja: "セイア" },
};
const CHAT_VOICES = {
  alona: "alona_jp", plana: "plana", ibuki: "ibuki", alice: "alice", yuzu: "yuzu", seiya: "seiya",
};
const chatState = {
  character: localStorage.getItem("jp_chat_char") || "plana",
  level: localStorage.getItem("jp_chat_level") || state.defaultLevel,
  messages: [], sending: false, bound: false,
};
function chatJa(text) {
  const ja = String(text || "")
    .split("\n")
    .filter(l => !/^(中文|纠正)[:：]/.test(l.trim()))
    .join(" ")
    .trim()
    // 去掉给学习者看的假名注音「今日（きょう）」，避免 TTS 把汉字和读音各读一遍
    .replace(/（[ぁ-んァ-ヶー・]*）/g, "")
    .replace(/\([ぁ-んァ-ヶー・]*\)/g, "");
  return ja || String(text || "").trim();
}
function renderChatChars() {
  $("#chat-chars").innerHTML = Object.entries(CHAT_CHARS).map(([k, v]) => `
    <button class="chat-char ${k === chatState.character ? "active" : ""}" data-char="${k}">
      <img src="${avatarPath(k, "neutral")}" alt=""><span>${esc(v.zh)}</span>
    </button>`).join("");
  $$("#chat-chars .chat-char").forEach(b => b.addEventListener("click", () => {
    if (chatState.sending || b.dataset.char === chatState.character) return;
    chatState.character = b.dataset.char;
    localStorage.setItem("jp_chat_char", chatState.character);
    loadChat();
  }));
}
async function loadChat() {
  if (!CHAT_CHARS[chatState.character]) chatState.character = "plana";
  if (!chatState.bound) {
    chatState.bound = true;
    $("#chat-level").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      chatState.level = b.dataset.level;
      localStorage.setItem("jp_chat_level", chatState.level);
      $$("#chat-level button").forEach(x => x.classList.toggle("active", x === b));
      toast(`对话难度：${chatState.level}`);
    });
    $("#chat-send").addEventListener("click", sendChat);
    $("#chat-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendChat(); }
    });
    $("#chat-clear").addEventListener("click", async () => {
      const name = CHAT_CHARS[chatState.character].zh;
      if (!confirm(`确定删除和「${name}」的全部聊天记录吗？`)) return;
      try {
        await api(`/api/chat?character=${encodeURIComponent(chatState.character)}`, { method: "DELETE" });
        chatState.messages = [];
        renderChat();
        toast("聊天记录已删除");
      } catch (e) { toast(`删除失败：${errMsg(e)}`); }
    });
  }
  renderChatChars();
  $$("#chat-level button").forEach(x => x.classList.toggle("active", x.dataset.level === chatState.level));
  $("#chat-log").innerHTML = `<div class="empty">正在读取聊天记录……</div>`;
  try {
    const data = await api(`/api/chat?character=${encodeURIComponent(chatState.character)}`);
    chatState.messages = data.messages || [];
  } catch (e) {
    chatState.messages = [];
    toast(`读取聊天记录失败：${errMsg(e)}`);
  }
  renderChat();
}
function renderChat() {
  const log = $("#chat-log");
  const c = CHAT_CHARS[chatState.character];
  if (!chatState.messages.length) {
    log.innerHTML = `<div class="chat-empty">
      <img src="${avatarPath(chatState.character, "cheerful")}" alt="">
      <p>和 <b>${esc(c.zh)}（${esc(c.ja)}）</b> 打个招呼吧～<br>
      <span class="hint">当前语法难度 ${esc(chatState.level)}。可以试试「こんにちは」或者用中文问语法问题。</span></p>
    </div>`;
    return;
  }
  log.innerHTML = chatState.messages.map(m => {
    if (m.role === "user") {
      return `<div class="chat-msg user"><div class="chat-bubble">${esc(m.content).replace(/\n/g, "<br>")}</div></div>`;
    }
    return `<div class="chat-msg bot">
      <img class="chat-avatar" src="${avatarPath(chatState.character, "neutral")}" alt="">
      <div class="chat-bubble">${esc(m.content).replace(/\n/g, "<br>")}
        <div class="chat-audio">${audioBtn(chatJa(m.content), "small", CHAT_VOICES[chatState.character])}</div>
      </div>
    </div>`;
  }).join("");
  log.scrollTop = log.scrollHeight;
}
async function sendChat() {
  if (chatState.sending) return;
  const input = $("#chat-input");
  const text = input.value.trim();
  if (!text) return;
  chatState.sending = true;
  $("#chat-send").disabled = true;
  input.value = "";
  chatState.messages.push({ id: -1, role: "user", content: text });
  renderChat();
  const log = $("#chat-log");
  const pending = document.createElement("div");
  pending.className = "chat-msg bot chat-pending";
  pending.innerHTML = `<img class="chat-avatar" src="${avatarPath(chatState.character, "neutral")}" alt=""><div class="chat-bubble">……思考中</div>`;
  log.appendChild(pending);
  log.scrollTop = log.scrollHeight;
  try {
    const r = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ character: chatState.character, level: chatState.level, message: text }),
    });
    chatState.messages.push({ id: r.id, role: "assistant", content: r.reply });
  } catch (e) {
    chatState.messages.pop();
    input.value = text;
    renderChat();
    toast(`发送失败：${errMsg(e)}`);
    chatState.sending = false;
    $("#chat-send").disabled = false;
    return;
  }
  chatState.sending = false;
  $("#chat-send").disabled = false;
  renderChat();
}

// ── 学习阶段 ──────────────────────────────────────────────────────────────
const stageState = { exam: null, entryTranslations: [] };

async function loadStages() {
  if (stageState.exam) return;
  $("#stage-exam").classList.add("hidden");
  $("#stage-list").classList.remove("hidden");
  $("#entry-test-card").classList.remove("hidden");
  $("#stage-list").innerHTML = `<div class="empty">正在读取阶段进度……</div>`;
  let data;
  try { data = await api("/api/stages"); }
  catch (e) { $("#stage-list").innerHTML = `<div class="empty">读取失败：${esc(errMsg(e))}</div>`; return; }
  renderStages(data.stages || []);
}
function renderStages(list) {
  $("#stage-list").innerHTML = list.map(st => {
    const pctW = Math.min(100, Math.round(st.words_learned / st.words * 100));
    const gReq = st.grammar || 0;
    const pctG = gReq ? Math.min(100, Math.round((st.grammar_learned || 0) / gReq * 100)) : 100;
    let status, btn;
    if (st.passed) {
      status = `<span class="stage-badge passed">已通过${st.score != null ? " · " + st.score + "%" : ""}</span>`;
      btn = `<button class="ghost small" data-exam="${st.level}">再考一次</button>`;
    } else if (!st.unlocked) {
      status = `<span class="stage-badge locked">未解锁</span>`;
      btn = `<button class="ghost small" disabled>先通过上一阶段</button>`;
    } else if (!st.exam_ready) {
      const lackW = Math.max(0, st.words - st.words_learned);
      const lackG = Math.max(0, gReq - (st.grammar_learned || 0));
      const parts = [];
      if (lackW) parts.push(`还需学 ${lackW} 词`);
      if (lackG) parts.push(`还需学 ${lackG} 个语法`);
      status = `<span class="stage-badge locked">${parts.join("、")}</span>`;
      btn = `<button class="ghost small" disabled>学满后可考核</button>`;
    } else {
      status = `<span class="stage-badge ready">可参加晋级考核</span>`;
      btn = `<button class="primary small" data-exam="${st.level}">开始晋级考核</button>`;
    }
    return `<div class="stage-card ${st.passed ? "done" : ""} ${!st.unlocked ? "locked" : ""}">
      <div class="stage-head">
        <div>
          <div class="stage-title">${esc(st.title)}</div>
          <div class="hint">${esc(st.desc)}</div>
          <div class="hint">要求来源：${esc(st.requirement_source || "")}</div>
        </div>
        ${status}
      </div>
      <div class="stage-bar"><i style="width:${pctW}%"></i></div>
      <div class="stage-bar gram"><i style="width:${pctG}%"></i></div>
      <div class="stage-meta">
        <span>单词 ${st.words_learned} / ${st.words}</span>
        <span>语法 ${st.grammar_learned || 0} / ${gReq}</span>
        <span>考核 ${st.exam_count} 题 · 正确率 ${Math.round(st.pass_ratio * 100)}% 通过</span>
        ${btn}
      </div>
    </div>`;
  }).join("");
  $$("#stage-list [data-exam]").forEach(b => b.addEventListener("click", () => startExam(b.dataset.exam)));
}
async function startExam(level) {
  $("#stage-list").classList.add("hidden");
  $("#entry-test-card").classList.add("hidden");
  const wrap = $("#stage-exam");
  wrap.classList.remove("hidden");
  wrap.innerHTML = `<div class="empty">正在生成考核题目……</div>`;
  let data;
  try { data = await api(`/api/stages/exam?level=${encodeURIComponent(level)}`); }
  catch (e) {
    wrap.innerHTML = `<div class="result-card"><img src="${MASCOT("puzzled")}" alt=""><h3>无法开始考核</h3><p>${esc(errMsg(e))}</p>
      <div class="result-actions"><button class="ghost" id="exam-back">返回阶段列表</button></div></div>`;
    $("#exam-back").onclick = backToStages;
    return;
  }
  stageState.exam = { level, title: `${level} 晋级考核`, items: data.items || [], idx: 0, correct: 0, answered: false };
  renderExamQuestion();
}
async function startEntryTest() {
  $("#stage-list").classList.add("hidden");
  $("#entry-test-card").classList.add("hidden");
  const wrap = $("#stage-exam");
  wrap.classList.remove("hidden");
  wrap.innerHTML = `<div class="empty">正在读取入门测试……</div>`;
  let data;
  try { data = await api("/api/entry-test"); }
  catch (e) {
    wrap.innerHTML = `<div class="result-card"><img src="${MASCOT("puzzled")}" alt=""><h3>读取失败</h3><p>${esc(errMsg(e))}</p>
      <div class="result-actions"><button class="ghost" id="exam-back">返回阶段列表</button></div></div>`;
    $("#exam-back").onclick = backToStages;
    return;
  }
  const all = data.items || [];
  const choices = all.filter(x => x.kind === "choice").map(x => ({
    q: x.q, choices: x.choices, answer: x.answer, explanation: x.explanation,
    section_label: x.section_label, passage: "", audio: "",
  }));
  stageState.entryTranslations = all.filter(x => x.kind === "translate");
  if (!choices.length) {
    wrap.innerHTML = `<div class="result-card"><img src="${MASCOT("puzzled")}" alt=""><h3>题库为空</h3>
      <div class="result-actions"><button class="ghost" id="exam-back">返回阶段列表</button></div></div>`;
    $("#exam-back").onclick = backToStages;
    return;
  }
  stageState.exam = { level: "入门", title: "入门测试", items: choices, idx: 0, correct: 0, answered: false, isEntry: true };
  renderExamQuestion();
}
function backToStages() {
  stageState.exam = null;
  $("#stage-exam").classList.add("hidden");
  $("#stage-list").classList.remove("hidden");
  $("#entry-test-card").classList.remove("hidden");
  loadStages();
}
function renderExamQuestion() {
  const ex = stageState.exam;
  const wrap = $("#stage-exam");
  if (!ex) return;
  if (!ex.items.length) {
    wrap.innerHTML = `<div class="result-card"><img src="${MASCOT("puzzled")}" alt=""><h3>题目生成失败</h3>
      <div class="result-actions"><button class="ghost" id="exam-back">返回阶段列表</button></div></div>`;
    $("#exam-back").onclick = backToStages;
    return;
  }
  if (ex.idx >= ex.items.length) { submitExam(); return; }
  const q = ex.items[ex.idx];
  ex.answered = false;
  wrap.innerHTML = `<div class="game-card">
    <div class="flash-progressbar"><i style="width:${(ex.idx / ex.items.length) * 100}%"></i></div>
    <div class="panel">
      <div class="quiz-progress">${esc(ex.title || `${ex.level} 晋级考核`)} · 第 ${ex.idx + 1} / ${ex.items.length} 题 · 答对 ${ex.correct}${q.section_label ? ` · <span class="exam-section">${esc(q.section_label)}</span>` : ""}</div>
      ${q.passage ? `<div class="exam-passage jp">${esc(q.passage).replace(/\n/g, "<br>")}</div>` : ""}
      <p class="quiz-q jp">${esc(q.q).replace(/\n/g, "<br>")} ${q.audio ? audioBtn(q.audio) : ""}</p>
      <div class="choices-grid">${q.choices.map((c, i) => `<button class="choice ${/[ぁ-んァ-ヶ]/.test(c) ? "jp" : ""}" data-i="${i}">${esc(c)}</button>`).join("")}</div>
      <div class="feedback hidden" id="exam-fb"></div>
    </div>
  </div>`;
  $$("#stage-exam .choice").forEach(btn => btn.addEventListener("click", () => {
    if (ex.answered) return;
    ex.answered = true;
    const chosen = Number(btn.dataset.i);
    const ok = chosen === q.answer;
    if (ok) ex.correct++;
    $$("#stage-exam .choice").forEach((b, i) => {
      b.disabled = true;
      if (i === q.answer) b.classList.add("correct");
      else if (i === chosen) b.classList.add("wrong");
      else b.classList.add("dim");
    });
    const fb = $("#exam-fb");
    fb.className = `feedback ${ok ? "right" : "wrong"}`;
    const explain = q.meaning_zh
      ? `<b>${esc(q.word)}</b>（${esc(q.reading || "")}）＝ ${esc(q.meaning_zh)}`
      : (q.explanation ? esc(q.explanation) : "");
    fb.innerHTML = `<img src="${MASCOT(ok ? "delighted" : "puzzled")}" alt="">
      <div class="fb-text">${ok ? "正确！" : `正确答案是 <b>${esc(q.choices[q.answer])}</b>。`} ${explain}</div>`;
    const nextWrap = document.createElement("div");
    nextWrap.className = "quiz-next";
    nextWrap.innerHTML = `<button class="primary">${ex.idx + 1 >= ex.items.length ? (ex.isEntry ? "查看结果" : "提交考核") : "下一题 →"}</button>`;
    nextWrap.querySelector("button").addEventListener("click", () => { ex.idx++; renderExamQuestion(); });
    fb.parentElement.appendChild(nextWrap);
  }));
}
async function submitExam() {
  const ex = stageState.exam;
  if (!ex) return;
  const wrap = $("#stage-exam");
  if (ex.isEntry) {
    const total = ex.items.length;
    const score = Math.round((ex.correct / total) * 1000) / 10;
    const transHtml = (stageState.entryTranslations || []).map(t => `
      <div class="entry-trans"><div class="q">${t.ord}. ${esc(t.q)}</div><div class="a">${esc(t.answer_text || "")}</div></div>`).join("");
    stageState.exam = null;
    wrap.innerHTML = `<div class="result-card">
      <img src="${MASCOT(score >= 80 ? "delighted" : score >= 60 ? "cheerful" : "sheepish")}" alt="">
      <h3>入门测试完成</h3>
      <p>选择题答对 ${ex.correct} / ${total}（正确率 ${score}%）</p>
      <div class="entry-trans-wrap"><h4>翻译题参考答案</h4>${transHtml}</div>
      <div class="result-actions"><button class="primary" id="exam-back">返回阶段列表</button></div>
    </div>`;
    $("#exam-back").onclick = backToStages;
    return;
  }
  wrap.innerHTML = `<div class="empty">正在判分……</div>`;
  let r;
  try {
    r = await api("/api/stages/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ level: ex.level, correct: ex.correct, total: ex.items.length }),
    });
  } catch (e) {
    wrap.innerHTML = `<div class="result-card"><img src="${MASCOT("puzzled")}" alt=""><h3>提交失败</h3><p>${esc(errMsg(e))}</p>
      <div class="result-actions"><button class="ghost" id="exam-back">返回阶段列表</button></div></div>`;
    $("#exam-back").onclick = backToStages;
    return;
  }
  stageState.exam = null;
  const passed = r.passed;
  wrap.innerHTML = `<div class="result-card">
    <img src="${MASCOT(passed ? "delighted" : "sheepish")}" alt="">
    <h3>${passed ? `${esc(ex.level)} 晋级考核通过！` : "还差一点……"}</h3>
    <p>正确率 ${r.score}%（${r.correct}/${r.total}），通过线 ${r.pass_score}%</p>
    <p>${passed ? "下一阶段已解锁，继续加油！" : "回去再复习一下单词卡，然后来重考吧。"}</p>
    <div class="result-actions">
      <button class="primary" id="exam-back">返回阶段列表</button>
      ${passed ? "" : `<button class="ghost" id="exam-retry">马上重考</button>`}
    </div>
  </div>`;
  $("#exam-back").onclick = backToStages;
  if ($("#exam-retry")) $("#exam-retry").onclick = () => startExam(ex.level);
  if (passed) addXp(50);
}
$("#entry-test-start").addEventListener("click", () => startEntryTest());

// ── 语法（语法卡 + 语法测验） ─────────────────────────────────────────────
const gramState = { tool: "card", sub: "today", level: state.defaultLevel };
const gramCard = { items: [], idx: 0, known: 0, forgot: 0, cache: {}, loading: false, answers: [] };
const gramQuiz = { items: [], idx: 0, correct: 0, answered: false, cache: {}, loading: false, answers: [] };

function grammarSubLabels() {
  $$("#grammar-sub button").forEach((b, i) => {
    b.textContent = ["今日学习", "自由练习"][i];
    b.classList.toggle("active", b.dataset.sub === gramState.sub);
  });
}
async function loadGrammarTab() {
  $$("#grammar-tool button").forEach(x => x.classList.toggle("active", x.dataset.tool === gramState.tool));
  $$("#grammar-level button").forEach(x => x.classList.toggle("active", x.dataset.level === gramState.level));
  grammarSubLabels();
  if (gramState.tool === "card") await startGrammarCards();
  else await startGrammarQuiz();
}
$("#grammar-tool").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  gramState.tool = b.dataset.tool;
  loadGrammarTab();
});
$("#grammar-level").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  gramState.level = b.dataset.level;
  loadGrammarTab();
});
$("#grammar-sub").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  gramState.sub = b.dataset.sub;
  loadGrammarTab();
});

async function startGrammarCards(force = false) {
  if (gramCard.loading) return;
  const key = `${gramState.sub}|${gramState.level}`;
  if (force || (gramState.sub === "free" && state.freeShuffle)) delete gramCard.cache[key];
  if (force) sessClear(`gramcard|${key}`);
  const cached = gramCard.cache[key];
  if (!force && cached) {
    gramCard.items = cached.items; gramCard.idx = cached.idx; gramCard.known = cached.known; gramCard.forgot = cached.forgot;
    gramCard.answers = cached.answers || [];
    renderGrammarCard();
    return;
  }
  let skipReview = false, skipNew = false;
  if (gramState.sub === "today" && !force) {
    await ensureDailyStatus(gramState.level);
    skipReview = isDailyDone("grammar_review");
    skipNew = isDailyDone("grammar_card");
    if (skipReview && skipNew) {
      const sv = sessLoad(`gramcard|${key}`);
      const rvAns = reviewAnswers(sv);
      let prev;
      if (rvAns) {
        prev = () => {
          gramCard.items = sv.items; gramCard.known = sv.known === undefined ? 0 : sv.known; gramCard.forgot = sv.forgot === undefined ? 0 : sv.forgot;
          gramCard.answers = rvAns;
          gramCard.idx = sv.items.length - 1;
          gramCard.cache[key] = { items: gramCard.items, idx: gramCard.idx, known: gramCard.known, forgot: gramCard.forgot, answers: gramCard.answers };
          renderGrammarCard();
        };
      } else {
        prev = async () => {
          try {
            const data = await api(`/api/today/items?type=grammar&level=${encodeURIComponent(gramState.level)}`);
            const its = data.items || [];
            if (!its.length) { toast("今天还没有可回看的语法"); return; }
            gramCard.items = its; gramCard.answers = its.map(() => ({ legacy: true }));
            gramCard.known = null; gramCard.forgot = null;
            gramCard.idx = its.length - 1;
            gramCard.cache[key] = { items: gramCard.items, idx: gramCard.idx, known: gramCard.known, forgot: gramCard.forgot, answers: gramCard.answers };
            renderGrammarCard();
          } catch (e) { toast(`回看加载失败：${errMsg(e)}`); }
        };
      }
      renderDoneResult("#grammar-area", "#grammar-progress-text", "grammar", gramState.level, () => startGrammarCards(true), null, prev);
      return;
    }
    const saved = sessLoad(`gramcard|${key}`);
    if (saved && saved.items && saved.items.length && Array.isArray(saved.answers)) {
      gramCard.items = saved.items; gramCard.idx = saved.idx || 0; gramCard.known = saved.known || 0; gramCard.forgot = saved.forgot || 0;
      gramCard.answers = saved.answers;
      gramCard.cache[key] = { items: gramCard.items, idx: gramCard.idx, known: gramCard.known, forgot: gramCard.forgot, answers: gramCard.answers };
      renderGrammarCard();
      return;
    }
  }
  gramCard.loading = true;
  gramCard.items = []; gramCard.idx = 0; gramCard.known = 0; gramCard.forgot = 0; gramCard.answers = [];
  $("#grammar-area").innerHTML = `<div class="empty">正在加载语法卡片……</div>`;
  $("#grammar-progress-text").textContent = "";
  let items = [];
  try {
    if (gramState.sub === "today") {
      const review = skipReview ? { items: [] } : await api(`/api/study/cards?type=grammar&mode=review&level=${gramState.level}&limit=20`);
      const newc = skipNew ? { items: [] } : await api(`/api/study/cards?type=grammar&mode=new&level=${gramState.level}&limit=${dailyCounts.new_grammar}`);
      items = [...review.items, ...newc.items];
    } else {
      const data = await api(`/api/grammar/practice?level=${gramState.level}&count=20`);
      items = data.items || [];
    }
  } catch (e) {
    $("#grammar-area").innerHTML = `<div class="empty">加载失败：${esc(errMsg(e))}</div>`;
    gramCard.loading = false;
    return;
  }
  gramCard.items = items; gramCard.idx = 0; gramCard.known = 0; gramCard.forgot = 0; gramCard.answers = [];
  if (items.length) gramCard.cache[key] = { items, idx: 0, known: 0, forgot: 0, answers: gramCard.answers };
  gramCard.loading = false;
  renderGrammarCard();
}
function renderGrammarCard() {
  const area = $("#grammar-area");
  if (gramCard.items.length) gramCard.cache[`${gramState.sub}|${gramState.level}`] = { items: gramCard.items, idx: gramCard.idx, known: gramCard.known, forgot: gramCard.forgot, answers: gramCard.answers };
  if (gramState.sub === "today" && gramCard.items.length) sessSave(`gramcard|${gramState.sub}|${gramState.level}`, gramCard.cache[`${gramState.sub}|${gramState.level}`]);
  const rvTotal = gramCard.items.filter(x => x.kind === "review").length;
  const rvDone = gramCard.items.filter((x, i) => x.kind === "review" && gramCard.answers[i]).length;
  const newTotal = gramCard.items.length - rvTotal;
  const newDone = gramCard.items.filter((x, i) => x.kind === "new" && gramCard.answers[i]).length;
  const unknownScore = gramState.sub === "today" && gramCard.known == null;
  if (gramState.sub === "today" && !unknownScore) {
    markDailyProgress("grammar_review", rvDone, rvTotal);
    markDailyProgress("grammar_card", newDone, newTotal);
    if (rvTotal > 0 && rvDone >= rvTotal) markDaily("grammar_review", rvTotal, rvTotal);
  }
  if (gramCard.idx >= gramCard.items.length) {
    if (gramState.sub === "today" && !unknownScore) {
      if (newTotal > 0 || newDone > 0) markDaily("grammar_card", newTotal, newTotal);
      if (rvTotal > 0) markDaily("grammar_review", rvTotal, rvTotal);
    }
    const prevBtn = gramCard.items.length ? `<button class="ghost" id="gram-prev">上一题</button>` : "";
    if (gramState.sub === "free") {
      $("#grammar-progress-text").textContent = "";
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>${gramCard.items.length === 0 ? "这里还没有语法卡" : "这一批看完了"}</h3>
        <p>${gramCard.items.length === 0 ? "换一个等级试试。" : "换一批语法点继续练习吧。"}</p>
        <div class="result-actions">${prevBtn}<button class="primary" id="gram-card-again">再来一轮</button></div>
      </div>`;
      $("#gram-card-again").onclick = () => startGrammarCards(true);
      if (gramCard.items.length) $("#gram-prev").onclick = () => { gramCard.idx = gramCard.items.length - 1; renderGrammarCard(); };
      return;
    }
    $("#grammar-progress-text").textContent = "";
    if (!gramCard.items.length) {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>${gramState.sub === "today" ? "今日语法学习完成！" : "这里还没有语法卡"}</h3>
        <p>${gramState.sub === "today" ? "语法新卡学完、复习也做完了。" : "换一个等级试试。"}</p>
        <div class="result-actions"><button class="primary" id="gram-card-again">再来一轮</button></div>
      </div>`;
      $("#gram-card-again").onclick = () => startGrammarCards(true);
      return;
    }
    if (unknownScore) {
      area.innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>今日语法回看完毕</h3>
        <p>这一轮没有保存当时的作答，只回看了语法点。</p>
        <div class="result-actions">
          ${prevBtn}
          <button class="ghost" id="gram-card-review">回顾今日</button>
          <button class="primary" id="gram-card-again">再来一轮</button>
        </div>
      </div>`;
      $("#gram-card-again").onclick = () => startGrammarCards(true);
      $("#gram-card-review").onclick = () => openReview("grammar", gramState.level);
      if (gramCard.items.length) $("#gram-prev").onclick = () => { gramCard.idx = gramCard.items.length - 1; renderGrammarCard(); };
      return;
    }
    const acc = Math.round((gramCard.known / gramCard.items.length) * 100);
    area.innerHTML = `<div class="result-card">
      <img src="${MASCOT(acc >= 70 ? "delighted" : acc >= 40 ? "cheerful" : "sheepish")}" alt="">
      <h3>${acc >= 70 ? "语法也记得不错！" : acc >= 40 ? "还行，再接再厉。" : "……语法还是多翻翻吧。"}</h3>
      <p>记住了 ${gramCard.known} / ${gramCard.items.length} 个语法点（${acc}%）</p>
      <div class="result-actions">
        ${prevBtn}
        <button class="ghost" id="gram-card-quiz">去语法测验</button>
        <button class="ghost" id="gram-card-review">回顾今日</button>
        <button class="primary" id="gram-card-again">再来一轮</button>
      </div>
    </div>`;
    $("#gram-card-again").onclick = () => startGrammarCards(true);
    $("#gram-card-quiz").onclick = () => { gramState.tool = "quiz"; loadGrammarTab(); };
    $("#gram-card-review").onclick = () => openReview("grammar", gramState.level);
    $("#gram-prev").onclick = () => { gramCard.idx = gramCard.items.length - 1; renderGrammarCard(); };
    return;
  }
  const g = gramCard.items[gramCard.idx];
  const exs = g.examples || [];
  const ex = exs[0];
  const a = gramCard.answers[gramCard.idx] || null;
  $("#grammar-progress-text").textContent = gramState.sub === "today"
    ? `${gramCard.idx + 1} / ${gramCard.items.length} · ${unknownScore ? "回看" : `记住 ${gramCard.known}`}`
    : `第 ${gramCard.idx + 1} 个`;
  area.innerHTML = `<div class="flash-wrap">
    <div class="flash-progressbar"><i style="width:${(gramCard.idx / gramCard.items.length) * 100}%"></i></div>
    <div class="flashcard" id="gram-card-el">
      <div class="flash-inner">
        <div class="flash-face flash-front">
          ${gramState.sub === "today" && g.kind ? `<div class="card-kind ${g.kind}">${g.kind === "review" ? "复习卡" : "新卡"}</div>` : ""}
          <div class="w jp">${esc(g.pattern)}</div>
          ${ex ? `<div class="gram-front-ex jp">${furigana(ex.furigana || ex.ja || "")}</div>
          <div style="margin-top:10px">${audioBtn(ex.ja || "", "big")}</div>` : ""}
          <div class="tip">点击卡片翻面</div>
        </div>
        <div class="flash-face flash-back">
          <div class="m">${esc(g.meaning_zh || g.meaning_en || "")}</div>
          <div class="meta">
            <span class="pos-tag">${esc(g.level || "")}</span>
            ${g.romaji ? `<span class="reading">${esc(g.romaji)}</span>` : ""}
          </div>
          ${g.formation ? `<div class="gram-formation">接续：${esc(g.formation)}</div>` : ""}
          ${g.explanation_zh ? `<div class="gram-expl">${esc(g.explanation_zh)}</div>` : ""}
          ${exs.map(e => `<div class="ex">
            <div class="ja">${furigana(e.furigana || e.ja || "")} ${audioBtn(e.ja || "")}</div>
            ${e.zh ? `<div class="zh">${esc(e.zh)}</div>` : ""}
          </div>`).join("")}
        </div>
      </div>
    </div>
    <div class="flash-actions">
      ${a ? `<span class="hint">${a.legacy ? "回看中（未保存当时作答，不重复记录）" : `已记录：${a.rating === 3 ? "记住了" : "忘了"}（回看中，不重复记录）`}</span>`
          : `<button class="btn-forgot" id="gram-forgot">忘了</button>
             <button class="btn-know" id="gram-know">记住了</button>`}
    </div>
    <div class="quiz-next">
      ${gramCard.idx > 0 ? `<button class="ghost small" id="gram-prev" style="margin-right:auto">← 上一题</button>` : ""}
      ${a ? `<button class="primary" id="gram-next">${gramCard.idx + 1 >= gramCard.items.length ? "查看结果" : "下一题 →"}</button>` : ""}
    </div>
  </div>`;
  const card = $("#gram-card-el");
  card.addEventListener("click", (e) => { if (e.target.closest("[data-speak]")) return; card.classList.toggle("flipped"); });
  const prev = $("#gram-prev");
  if (prev) prev.addEventListener("click", () => { gramCard.idx--; renderGrammarCard(); });
  const next = $("#gram-next");
  if (next) next.addEventListener("click", () => { gramCard.idx++; renderGrammarCard(); });
  if ($("#gram-forgot")) $("#gram-forgot").addEventListener("click", async () => {
    if (gramCard.answers[gramCard.idx]) return;
    gramCard.answers[gramCard.idx] = { rating: 1 };
    gramCard.forgot++;
    gramCard.idx++; renderGrammarCard();
    if (gramState.sub === "today" && g.card_id) {
      try { await postReview(g.card_id, 1); } catch {}
    }
  });
  if ($("#gram-know")) $("#gram-know").addEventListener("click", async () => {
    if (gramCard.answers[gramCard.idx]) return;
    gramCard.answers[gramCard.idx] = { rating: 3 };
    gramCard.known++;
    gramCard.idx++; renderGrammarCard();
    if (gramState.sub === "today" && g.card_id) {
      try { await postReview(g.card_id, 3); } catch {}
      if (g.kind === "new") addXp(2);
    }
  });
}

async function startGrammarQuiz(force = false) {
  if (gramQuiz.loading) return;
  const key = `${gramState.sub}|${gramState.level}`;
  if (force || (gramState.sub === "free" && state.freeShuffle)) delete gramQuiz.cache[key];
  if (force) sessClear(`gramquiz|${key}`);
  if (!force && gramQuiz.cache[key]) {
    const c = gramQuiz.cache[key];
    gramQuiz.items = c.items; gramQuiz.idx = c.idx; gramQuiz.correct = c.correct; gramQuiz.answered = false;
    gramQuiz.answers = c.answers || [];
    if (gramQuiz.idx >= gramQuiz.items.length) renderGrammarQuizResult(); else renderGrammarQuiz();
    return;
  }
  if (gramState.sub === "today" && !force) {
    await ensureDailyStatus(gramState.level);
    if (isDailyDone("grammar_quiz")) {
      const sv = sessLoad(`gramquiz|${key}`);
      const rvItems = sv && sv.items ? grammarQuizReviewItems(sv.items) : null;
      const rvAns = reviewAnswers(sv);
      let prev;
      if (rvAns) {
        prev = () => {
          gramQuiz.items = sv.items; gramQuiz.correct = sv.correct === undefined ? 0 : sv.correct; gramQuiz.answered = false;
          gramQuiz.answers = rvAns;
          gramQuiz.idx = sv.items.length - 1;
          gramQuiz.cache[key] = { items: gramQuiz.items, idx: gramQuiz.idx, correct: gramQuiz.correct, answers: gramQuiz.answers };
          renderGrammarQuiz();
        };
      } else {
        prev = async () => {
          try {
            const cnt = dailyCounts.grammar_quiz || 5;
            const data = await api(`/api/grammar/quiz?level=${encodeURIComponent(gramState.level)}&count=${cnt}&mode=today`);
            const its = data.items || [];
            if (!its.length) { toast("今天还没有可回看的语法题"); return; }
            gramQuiz.items = its; gramQuiz.answers = its.map(() => ({ legacy: true }));
            gramQuiz.correct = null; gramQuiz.answered = false;
            gramQuiz.idx = its.length - 1;
            gramQuiz.cache[key] = { items: gramQuiz.items, idx: gramQuiz.idx, correct: gramQuiz.correct, answers: gramQuiz.answers };
            renderGrammarQuiz();
          } catch (e) { toast(`回看加载失败：${errMsg(e)}`); }
        };
      }
      renderDoneResult("#grammar-area", "#grammar-progress-text", "grammar", gramState.level, () => startGrammarQuiz(true), rvItems, prev);
      return;
    }
    const saved = sessLoad(`gramquiz|${key}`);
    if (saved && saved.items && saved.items.length && Array.isArray(saved.answers)) {
      gramQuiz.items = saved.items; gramQuiz.idx = saved.idx || 0; gramQuiz.correct = saved.correct || 0; gramQuiz.answered = false;
      gramQuiz.answers = saved.answers;
      gramQuiz.cache[key] = { items: gramQuiz.items, idx: gramQuiz.idx, correct: gramQuiz.correct, answers: gramQuiz.answers };
      if (gramQuiz.idx >= gramQuiz.items.length) renderGrammarQuizResult(); else renderGrammarQuiz();
      return;
    }
  }
  gramQuiz.loading = true;
  gramQuiz.items = []; gramQuiz.idx = 0; gramQuiz.correct = 0; gramQuiz.answered = false; gramQuiz.answers = [];
  $("#grammar-area").innerHTML = `<div class="empty">正在出题……</div>`;
  $("#grammar-progress-text").textContent = "";
  const mode = gramState.sub === "today" ? "today" : "random";
  let data;
  try {
    const gqcount = gramState.sub === "today" ? dailyCounts.grammar_quiz : 8;
    data = await api(`/api/grammar/quiz?level=${encodeURIComponent(gramState.level)}&count=${gqcount}&mode=${mode}`);
  } catch (e) {
    $("#grammar-area").innerHTML = `<div class="empty">出题失败：${esc(errMsg(e))}</div>`;
    gramQuiz.loading = false;
    return;
  }
  gramQuiz.items = data.items || [];
  if (gramQuiz.items.length) gramQuiz.cache[key] = { items: gramQuiz.items, idx: 0, correct: 0, answers: gramQuiz.answers };
  if (!gramQuiz.items.length) {
    gramQuiz.loading = false;
    if (gramState.sub === "today") {
      $("#grammar-area").innerHTML = `<div class="result-card">
        <img src="${MASCOT("cheerful")}" alt="">
        <h3>还没有学过的今日语法</h3>
        <p>先去「语法卡」把今天的新语法学过一遍，再来做语法测验吧。</p>
        <div class="result-actions"><button class="primary" id="gq-go-study">去语法卡</button></div>
      </div>`;
      $("#gq-go-study").onclick = () => gotoDailyTask("grammar_card", gramState.level);
    } else {
      $("#grammar-area").innerHTML = `<div class="empty">题库暂时没有这个等级的语法题</div>`;
    }
    return;
  }
  gramQuiz.loading = false;
  renderGrammarQuiz();
}
function renderGrammarQuiz() {
  const area = $("#grammar-area");
  if (gramQuiz.items.length) gramQuiz.cache[`${gramState.sub}|${gramState.level}`] = { items: gramQuiz.items, idx: gramQuiz.idx, correct: gramQuiz.correct, answers: gramQuiz.answers };
  if (gramState.sub === "today" && gramQuiz.items.length) sessSave(`gramquiz|${gramState.sub}|${gramState.level}`, gramQuiz.cache[`${gramState.sub}|${gramState.level}`]);
  if (gramQuiz.idx >= gramQuiz.items.length) { renderGrammarQuizResult(); return; }
  const q = gramQuiz.items[gramQuiz.idx];
  const ans = gramQuiz.answers[gramQuiz.idx] || null;
  gramQuiz.answered = !!ans;
  if (gramState.sub === "today" && gramQuiz.correct != null) markDailyProgress("grammar_quiz", answeredCount(gramQuiz.answers), gramQuiz.items.length);
  $("#grammar-progress-text").textContent = gramState.sub === "today"
    ? `第 ${gramQuiz.idx + 1} / ${gramQuiz.items.length} 题${gramQuiz.correct == null ? " · 回看" : ` · 答对 ${gramQuiz.correct}`}`
    : `第 ${gramQuiz.idx + 1} 题`;
  const isLast = gramQuiz.idx + 1 >= gramQuiz.items.length;
  area.innerHTML = `<div class="game-card">
    <div class="flash-progressbar"><i style="width:${(gramQuiz.idx / gramQuiz.items.length) * 100}%"></i></div>
    <div class="panel">
      <div class="quiz-progress">语法测验 · 第 ${gramQuiz.idx + 1}${gramState.sub === "today" ? ` / ${gramQuiz.items.length}` : ""} 题${q.section_label ? ` · <span class="exam-section">${esc(q.section_label)}</span>` : ""}</div>
      ${q.passage ? `<div class="exam-passage jp">${esc(q.passage).replace(/\n/g, "<br>")}</div>` : ""}
      <p class="quiz-q jp">${esc(q.q).replace(/\n/g, "<br>")} ${q.audio ? audioBtn(q.audio) : ""}</p>
      <div class="choices-grid">${q.choices.map((c, i) => {
        let cls = /[ぁ-んァ-ヶ]/.test(c) ? "jp" : "";
        if (ans) {
          if (i === q.answer) cls += " correct";
          else if (i === ans.chosen) cls += " wrong";
          else cls += " dim";
        }
        return `<button class="choice ${cls}" data-i="${i}" ${ans ? "disabled" : ""}>${esc(c)}</button>`;
      }).join("")}</div>
      ${ans ? gramQuizFeedback(q, ans) : `<div class="feedback hidden" id="gq-fb"></div>`}
      <div class="quiz-next">
        ${gramQuiz.idx > 0 ? `<button class="ghost small" id="gq-prev" style="margin-right:auto">← 上一题</button>` : ""}
        ${ans ? `<button class="primary" id="gq-next">${isLast ? "查看结果" : "下一题 →"}</button>` : ""}
      </div>
    </div>
  </div>`;
  const prev = $("#gq-prev");
  if (prev) prev.addEventListener("click", () => { gramQuiz.idx--; renderGrammarQuiz(); });
  const next = $("#gq-next");
  if (next) next.addEventListener("click", () => { gramQuiz.idx++; renderGrammarQuiz(); });
  if (!ans) {
    $$("#grammar-area .choice").forEach(btn => btn.addEventListener("click", async () => {
      if (gramQuiz.answered) return;
      gramQuiz.answered = true;
      const chosen = Number(btn.dataset.i);
      const ok = chosen === q.answer;
      gramQuiz.answers[gramQuiz.idx] = { chosen };
      if (ok) gramQuiz.correct++;
      renderGrammarQuiz();
      if (gramState.sub === "today") {
        if (q.card_id) { try { await postReview(q.card_id, ok ? 3 : 1); } catch {} }
        recordAnswer(ok, ok ? null : { key: "grammar:" + (q.q || "").slice(0, 40), title: q.choices[q.answer], detail: q.explanation || q.q || "" });
        if (ok) addXp(5);
      }
    }));
  }
}
function gramQuizFeedback(q, ans) {
  const legacy = ans.legacy === true || ans.chosen == null;
  const ok = !legacy && ans.chosen === q.answer;
  const head = ok ? "正确！"
    : legacy ? `正确答案是 <b>${esc(q.choices[q.answer])}</b>。`
      : `你选了 <b>${esc(q.choices[ans.chosen])}</b>，正确答案是 <b>${esc(q.choices[q.answer])}</b>。`;
  return `<div class="feedback ${legacy || ok ? "right" : "wrong"}">
    <img src="${MASCOT(legacy || ok ? "delighted" : "puzzled")}" alt="">
    <div class="fb-text">${head} ${q.explanation ? esc(q.explanation) : ""}</div>
  </div>`;
}
function grammarQuizReviewItems(items) {
  return (items || []).map(q => ({
    pattern: q.pattern || q.q || "",
    meaning_zh: q.meaning_zh || q.explanation || "",
  }));
}
function renderGrammarQuizResult() {
  if (gramQuiz.items.length) gramQuiz.cache[`${gramState.sub}|${gramState.level}`] = { items: gramQuiz.items, idx: gramQuiz.items.length, correct: gramQuiz.correct, answers: gramQuiz.answers };
  if (gramState.sub === "today" && gramQuiz.items.length) sessSave(`gramquiz|${gramState.sub}|${gramState.level}`, gramQuiz.cache[`${gramState.sub}|${gramState.level}`]);
  const total = gramQuiz.items.length;
  if (gramState.sub === "today" && gramQuiz.correct != null) markDaily("grammar_quiz", total, total);
  const prevBtn = total ? `<button class="ghost" id="gq-prev">上一题</button>` : "";
  if (gramState.sub === "free") {
    $("#grammar-progress-text").textContent = "";
    $("#grammar-area").innerHTML = `<div class="result-card">
      <img src="${MASCOT("cheerful")}" alt="">
      <h3>这一轮做完了</h3>
      <p>换一批语法题继续练手吧。</p>
      <div class="result-actions">${prevBtn}<button class="primary" id="gq-again">再来一轮</button></div>
    </div>`;
    $("#gq-again").onclick = () => startGrammarQuiz(true);
    if (total) $("#gq-prev").onclick = () => { gramQuiz.idx = total - 1; renderGrammarQuiz(); };
    return;
  }
  if (gramQuiz.correct == null) {
    $("#grammar-progress-text").textContent = "";
    $("#grammar-area").innerHTML = `<div class="result-card">
      <img src="${MASCOT("cheerful")}" alt="">
      <h3>今日语法测验回看完毕</h3>
      <p>这一轮没有保存当时的作答，只回看了题目和正确答案。</p>
      <p>共 ${total} 题</p>
      <div class="result-actions">
        ${prevBtn}
        <button class="ghost" id="gq-review">回顾今日</button>
        <button class="ghost" id="gq-cards">去语法卡</button>
        <button class="primary" id="gq-again">再来一轮</button>
      </div>
    </div>`;
    $("#gq-again").onclick = () => startGrammarQuiz(true);
    $("#gq-review").onclick = () => openReview("grammar", gramState.level, grammarQuizReviewItems(gramQuiz.items));
    $("#gq-cards").onclick = () => { gramState.tool = "card"; loadGrammarTab(); };
    if (total) $("#gq-prev").onclick = () => { gramQuiz.idx = total - 1; renderGrammarQuiz(); };
    return;
  }
  const ratio = total ? gramQuiz.correct / total : 0;
  $("#grammar-progress-text").textContent = "";
  $("#grammar-area").innerHTML = `<div class="result-card">
    <img src="${MASCOT(ratio >= 0.8 ? "delighted" : ratio >= 0.5 ? "cheerful" : "sheepish")}" alt="">
    <h3>${ratio >= 0.8 ? "语法掌握得不错！" : ratio >= 0.5 ? "还行，再接再厉。" : "……语法卡再翻一翻吧。"}</h3>
    <p>答对 ${gramQuiz.correct} / ${total} 题</p>
    <div class="result-actions">
      ${prevBtn}
      <button class="ghost" id="gq-review">回顾今日</button>
      <button class="ghost" id="gq-cards">去语法卡</button>
      <button class="primary" id="gq-again">再来一轮</button>
    </div>
  </div>`;
  $("#gq-again").onclick = () => startGrammarQuiz(true);
  $("#gq-review").onclick = () => openReview("grammar", gramState.level, grammarQuizReviewItems(gramQuiz.items));
  $("#gq-cards").onclick = () => { gramState.tool = "card"; loadGrammarTab(); };
  if (total) $("#gq-prev").onclick = () => { gramQuiz.idx = total - 1; renderGrammarQuiz(); };
}

// ── 设置页 ─────────────────────────────────────────────────────────────────
let settingsBound = false;
async function loadSettings() {
  if (!settingsBound) {
    settingsBound = true;
    $("#settings-voice").addEventListener("change", () => {
      state.voice = $("#settings-voice").value;
      localStorage.setItem("jp_voice_v2", state.voice);
      $("#voice-select").value = state.voice;
      $("#speak-voice").value = state.voice;
      toast(`默认音色已设为 ${VOICE_LABELS[state.voice] || state.voice}`);
    });
    $("#settings-level").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      state.defaultLevel = b.dataset.level;
      localStorage.setItem("jp_default_level", state.defaultLevel);
      $$("#settings-level button").forEach(x => x.classList.toggle("active", x === b));
      flash.level = state.defaultLevel; flash.items = []; flash.idx = 0; flash.know = 0; flash.forgot = 0; flash.answers = [];
      quizState.level = state.defaultLevel; quizState.items = []; quizState.answers = [];
      dictState.level = state.defaultLevel; dictState.items = []; dictState.answers = [];
      gramState.level = state.defaultLevel;
      state.vocabLevel = state.defaultLevel;
      state.grammarLevel = state.defaultLevel;
      $$("#vocab-level button").forEach(x => x.classList.toggle("active", x.dataset.level === state.vocabLevel));
      $$("#lib-grammar-level button").forEach(x => x.classList.toggle("active", x.dataset.level === state.grammarLevel));
      tbState.book = ""; // 课本下次打开时按新的默认等级选册
      applyVocabToolUI();
      toast(`默认等级已设为 ${state.defaultLevel}`);
    });
    $("#progress-reset").addEventListener("click", async () => {
      if (!confirm("确定重置所有学习进度（卡片、复习记录、打卡）吗？此操作不可撤销。")) return;
      try {
        await api("/api/study/reset", { method: "POST" });
        localStorage.removeItem(PKEY);
        Object.keys(localStorage).filter(k => k.startsWith("jp_sess_")).forEach(k => localStorage.removeItem(k));
        Object.keys(sessMem).forEach(k => delete sessMem[k]);
        Object.keys(sessPutPending).forEach(k => { delete sessPutPending[k]; clearTimeout(sessPutTimers[k]); });
        prog = loadProg();
        flash.cache = {}; quizState.cache = {}; dictState.cache = {}; gramCard.cache = {}; gramQuiz.cache = {};
        flash.items = []; quizState.items = []; dictState.items = []; gramCard.items = []; gramQuiz.items = [];
        flash.answers = []; quizState.answers = []; dictState.answers = []; gramCard.answers = []; gramQuiz.answers = [];
        saveProg();
        renderMistakes();
        renderChips();
        toast("学习进度已重置");
      } catch (e) {
        toast(`重置失败：${errMsg(e)}`);
      }
    });
    $("#settings-autoplay").addEventListener("change", () => {
      state.autoPlay = $("#settings-autoplay").checked;
      localStorage.setItem("jp_auto_play", state.autoPlay ? "1" : "0");
      toast(state.autoPlay ? "已开启自动朗读" : "已关闭自动朗读");
    });
    $("#settings-free-shuffle").addEventListener("change", () => {
      state.freeShuffle = $("#settings-free-shuffle").checked;
      localStorage.setItem("jp_free_shuffle", state.freeShuffle ? "1" : "0");
      toast(state.freeShuffle ? "自由练习将每次重新随机" : "自由练习将保留当前批次");
    });
    $("#settings-sess-debounce").addEventListener("change", () => {
      const v = Number($("#settings-sess-debounce").value);
      state.sessDebounce = Number.isFinite(v) && v >= 0 ? v : 350;
      localStorage.setItem("jp_sess_debounce_ms", String(state.sessDebounce));
      toast(state.sessDebounce === 0 ? "会话将立即备份到服务端" : `会话备份延迟已设为 ${state.sessDebounce} 毫秒`);
    });
    $("#settings-daily-new-save").addEventListener("click", async () => {
      const raw = Number($("#settings-daily-new").value);
      if (!Number.isFinite(raw) || raw < 1 || raw > 50) { toast("请输入 1–50 之间的数字"); return; }
      try {
        const r = await api("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ daily_new: Math.round(raw) }),
        });
        $("#settings-daily-new").value = r.daily_new;
        dailyCounts.new_vocab = r.daily_new;
        toast(`每日新词上限已设为 ${r.daily_new} 个/等级`);
      } catch (e) { toast(`保存失败：${errMsg(e)}`); }
    });
    $("#settings-daily-grammar-save").addEventListener("click", async () => {
      const raw = Number($("#settings-daily-grammar").value);
      if (!Number.isFinite(raw) || raw < 1 || raw > 30) { toast("请输入 1–30 之间的数字"); return; }
      try {
        const r = await api("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ daily_new_grammar: Math.round(raw) }),
        });
        $("#settings-daily-grammar").value = r.daily_new_grammar;
        dailyCounts.new_grammar = r.daily_new_grammar;
        toast(`每日新语法上限已设为 ${r.daily_new_grammar} 个/等级`);
      } catch (e) { toast(`保存失败：${errMsg(e)}`); }
    });
    const bindDailyCount = (inputSel, btnSel, key, label, lo, hi) => {
      $(btnSel).addEventListener("click", async () => {
        const raw = Number($(inputSel).value);
        if (!Number.isFinite(raw) || raw < lo || raw > hi) { toast(`请输入 ${lo}–${hi} 之间的数字`); return; }
        try {
          const r = await api("/api/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ [key]: Math.round(raw) }),
          });
          $(inputSel).value = r[key];
          dailyCounts.quiz = r.daily_quiz ?? dailyCounts.quiz;
          dailyCounts.grammar_quiz = r.daily_grammar_quiz ?? dailyCounts.grammar_quiz;
          dailyCounts.dictation = r.daily_dictation ?? dailyCounts.dictation;
          toast(`${label}已设为 ${r[key]} 题/天`);
        } catch (e) { toast(`保存失败：${errMsg(e)}`); }
      });
    };
    bindDailyCount("#settings-daily-quiz", "#settings-daily-quiz-save", "daily_quiz", "每日单词测验题数", 1, 30);
    bindDailyCount("#settings-daily-grammar-quiz", "#settings-daily-grammar-quiz-save", "daily_grammar_quiz", "每日语法测验题数", 1, 30);
    bindDailyCount("#settings-daily-dictation", "#settings-daily-dictation-save", "daily_dictation", "每日听写题数", 1, 30);
    $("#settings-chat-context-save").addEventListener("click", async () => {
      const raw = Number($("#settings-chat-context").value);
      if (!Number.isFinite(raw) || raw < 1 || raw > 50) { toast("请输入 1–50 之间的数字"); return; }
      try {
        const r = await api("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ chat_context: Math.round(raw) }),
        });
        $("#settings-chat-context").value = r.chat_context;
        toast(`对话上下文已设为 ${r.chat_context} 轮`);
      } catch (e) { toast(`保存失败：${errMsg(e)}`); }
    });
  }
  let names = [];
  try { names = Object.keys(await api("/api/voices")); } catch {}
  $("#settings-voice").innerHTML = names.map(n => `<option value="${esc(n)}">${esc(VOICE_LABELS[n] || n)}</option>`).join("")
    || '<option value="">（TTS 未启动）</option>';
  $("#settings-voice").value = state.voice || DEFAULT_VOICE;
  $$("#settings-level button").forEach(b => b.classList.toggle("active", b.dataset.level === state.defaultLevel));
  $("#settings-autoplay").checked = state.autoPlay;
  $("#settings-free-shuffle").checked = state.freeShuffle;
  const debSel = $("#settings-sess-debounce");
  const curDeb = sessDebounceMs();
  if (!Array.from(debSel.options).some(o => Number(o.value) === curDeb)) {
    const o = document.createElement("option");
    o.value = String(curDeb);
    o.textContent = `${curDeb} 毫秒`;
    debSel.appendChild(o);
  }
  debSel.value = String(curDeb);
  try {
    const s = await api("/api/settings");
    $("#settings-daily-new").value = s.daily_new;
    $("#settings-daily-grammar").value = s.daily_new_grammar;
    $("#settings-daily-quiz").value = s.daily_quiz;
    $("#settings-daily-grammar-quiz").value = s.daily_grammar_quiz;
    $("#settings-daily-dictation").value = s.daily_dictation;
    $("#settings-chat-context").value = s.chat_context;
    dailyCounts.quiz = s.daily_quiz || 8;
    dailyCounts.grammar_quiz = s.daily_grammar_quiz || 8;
    dailyCounts.dictation = s.daily_dictation || 8;
    dailyCounts.new_vocab = s.daily_new || 10;
    dailyCounts.new_grammar = s.daily_new_grammar || 5;
  } catch {}
  await refreshCacheInfo();
}

$("#speak-btn").addEventListener("click", async () => {
  const text = $("#speak-text").value.trim();
  if (!text) return;
  const voice = $("#speak-voice").value;
  const status = $("#speak-status");
  const btn = $("#speak-btn");
  btn.disabled = true;
  status.textContent = "合成中…（首次加载该音色需要几秒，之后有缓存）";
  try {
    const r = await fetch(`/api/audio?text=${encodeURIComponent(text)}&voice=${encodeURIComponent(voice)}`);
    if (!r.ok) throw new Error(await r.text());
    const blob = await r.blob();
    const a = $("#speak-audio");
    a.src = URL.createObjectURL(blob);
    await a.play().catch(() => {});
    status.textContent = "完成";
  } catch (e) {
    status.textContent = `失败：${e.message}`;
  } finally {
    btn.disabled = false;
  }
});

// ── 全局提问 ──────────────────────────────────────────────────────────────
function vocabAskContext(v) {
  const parts = [`单词：${v.word}（${v.reading || ""}）＝ ${v.meanings_zh || ""}`];
  if (v.pos_zh) parts.push(`词性：${v.pos_zh}`);
  const exs = (v.examples || []).slice(0, 3).map((e, i) => `  ${i + 1}. ${e.ja || ""}${e.zh ? `（${e.zh}）` : ""}`);
  if (exs.length) parts.push(`例句：\n${exs.join("\n")}`);
  return parts.join("\n");
}
function grammarAskContext(g) {
  const parts = [`语法：${g.pattern}（${g.meaning_zh || g.meaning_en || ""}）`];
  if (g.formation) parts.push(`接续：${g.formation}`);
  if (g.explanation_zh) parts.push(`讲解：${g.explanation_zh}`);
  const exs = (g.examples || []).slice(0, 3).map((e, i) => `  ${i + 1}. ${e.ja || ""}${e.zh ? `（${e.zh}）` : ""}`);
  if (exs.length) parts.push(`例句：\n${exs.join("\n")}`);
  return parts.join("\n");
}
function activeTab() {
  return document.querySelector("#tabs button.active")?.dataset.tab || "home";
}
function captureAskContext() {
  const tab = activeTab();
  const out = [];
  const push = (s) => { if (s && String(s).trim()) out.push(String(s).trim()); };
  if (tab === "flashcard") {
    if (vocabTool === "card") {
      push(`模块：单词（单词卡）`);
      push(`等级：${flash.level || ""}`);
      const v = flash.items && flash.items[flash.idx];
      if (v) {
        push(`当前单词：${v.word}（${v.reading || ""}）＝ ${v.meanings_zh || ""}`);
        if (v.pos_zh) push(`词性：${v.pos_zh}`);
        if (v.pitch) push(`音调：${v.pitch}`);
        const exs = (v.examples || []).slice(0, 3).map((e, i) => `  ${i + 1}. ${e.ja || ""}${e.zh ? `（${e.zh}）` : ""}`);
        if (exs.length) push(`例句：\n${exs.join("\n")}`);
      }
    } else {
      push(`模块：单词（单词测验）`);
      push(`等级：${quizState.level || ""}`);
      const q = quizState.items && quizState.items[quizState.idx];
      if (q) {
        push(`题目：${q.q}`);
        if (q.choices) push(`选项：${q.choices.join(" / ")}`);
        if (q.choices && q.choices[q.answer] != null) push(`正确答案：${q.choices[q.answer]}`);
        if (q.meaning_zh) push(`相关词义：${q.meaning_zh}`);
      }
    }
  } else if (tab === "grammar") {
    if (gramState.tool === "card") {
      push(`模块：语法（语法卡）`);
      push(`等级：${gramState.level || ""}`);
      const g = gramCard.items && gramCard.items[gramCard.idx];
      if (g) {
        push(`语法点：${g.pattern || ""}`);
        if (g.meaning_zh) push(`含义：${g.meaning_zh}`);
        if (g.formation) push(`接续：${g.formation}`);
        if (g.explanation_zh) push(`讲解：${g.explanation_zh}`);
        const exs = (g.examples || []).slice(0, 3).map((e, i) => `  ${i + 1}. ${e.ja || ""}${e.zh ? `（${e.zh}）` : ""}`);
        if (exs.length) push(`例句：\n${exs.join("\n")}`);
      }
    } else {
      push(`模块：语法（语法测验）`);
      push(`等级：${gramState.level || ""}`);
      const q = gramQuiz.items && gramQuiz.items[gramQuiz.idx];
      if (q) {
        push(`题目：${q.q}`);
        if (q.choices) push(`选项：${q.choices.join(" / ")}`);
        if (q.choices && q.choices[q.answer] != null) push(`正确答案：${q.choices[q.answer]}`);
        if (q.explanation) push(`解析：${q.explanation}`);
      }
    }
  } else if (tab === "dictation") {
    push(`模块：听写`);
    push(`等级：${dictState.level || ""}`);
    const it = dictState.items && dictState.items[dictState.idx];
    if (it) push(`当前词：${it.word}（${it.reading || ""}）＝ ${it.meanings_zh || ""}`);
  } else if (tab === "chat") {
    push(`模块：对话（角色 ${CHAT_CHARS[chatState.character]?.zh || ""}，难度 ${chatState.level || ""}）`);
    (chatState.messages || []).slice(-4).forEach(m =>
      push(`${m.role === "user" ? "我" : "对方"}：${m.content}`));
  } else if (tab === "lessons") {
    push(`模块：小剧场`);
  } else if (tab === "library") {
    push(`模块：资料库（等级 ${state.defaultLevel || ""}）`);
  } else if (tab === "stages") {
    push(`模块：学习阶段`);
  } else if (tab === "speak") {
    push(`模块：朗读`);
  } else if (tab === "settings") {
    push(`模块：设置`);
  } else {
    push(`模块：小课堂`);
  }
  return out.join("\n");
}
let askSelecting = false;
let askRef = "";
function openAsk() {
  askRef = "";
  $("#ask-context").textContent = captureAskContext() || "（当前页面没有可捕获的上下文）";
  $("#ask-answer").classList.add("hidden");
  $("#ask-answer").innerHTML = "";
  $("#ask-overlay").classList.remove("hidden");
  setTimeout(() => $("#ask-input").focus(), 0);
}
function closeAsk() {
  $("#ask-overlay").classList.add("hidden");
}
function startAskSelection() {
  closeAsk();
  askSelecting = true;
  document.body.classList.add("ask-selecting");
  $("#ask-select-hint").classList.remove("hidden");
}
function cancelAskSelection() {
  askSelecting = false;
  document.body.classList.remove("ask-selecting");
  $("#ask-select-hint").classList.add("hidden");
}
function finishAskSelection(context, ref) {
  cancelAskSelection();
  if (!context) return;
  askRef = ref || "";
  $("#ask-context").textContent = askRef ? `${context}\n（提问时会附带该课完整内容）` : context;
  $("#ask-answer").classList.add("hidden");
  $("#ask-answer").innerHTML = "";
  $("#ask-overlay").classList.remove("hidden");
  setTimeout(() => $("#ask-input").focus(), 0);
}
async function submitAsk() {
  const question = $("#ask-input").value.trim();
  if (!question) { toast("请先输入问题"); return; }
  const context = $("#ask-context").textContent;
  const btn = $("#ask-submit");
  const ans = $("#ask-answer");
  btn.disabled = true;
  ans.classList.remove("hidden");
  ans.innerHTML = `<div class="empty">正在思考……</div>`;
  try {
    const r = await api("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ context, question, ref: askRef }),
    });
    ans.innerHTML = `<div class="ask-answer-text">${esc(r.answer).replace(/\n/g, "<br>")}</div>`;
  } catch (e) {
    ans.innerHTML = `<div class="empty">提问失败：${esc(errMsg(e))}</div>`;
  } finally {
    btn.disabled = false;
  }
}
$("#ask-fab").addEventListener("click", openAsk);
$("#ask-close").addEventListener("click", closeAsk);
$("#ask-overlay").addEventListener("click", (e) => { if (e.target === $("#ask-overlay")) closeAsk(); });
$("#ask-submit").addEventListener("click", submitAsk);
$("#ask-manual").addEventListener("click", startAskSelection);
$("#ask-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submitAsk(); }
});
document.addEventListener("click", (e) => {
  if (!askSelecting) return;
  const el = e.target.closest("[data-ask]");
  if (el) { e.preventDefault(); e.stopPropagation(); finishAskSelection(el.dataset.ask, el.dataset.askRef || ""); }
}, true);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (askSelecting) cancelAskSelection();
    else if (!$("#ask-overlay").classList.contains("hidden")) closeAsk();
    else if (!$("#review-overlay").classList.contains("hidden")) closeReview();
  }
});

// ── 今日回顾 ──────────────────────────────────────────────────────────────
async function openReview(type, level, sessionItems) {
  const body = $("#review-body");
  body.innerHTML = `<div class="empty">正在读取今日内容……</div>`;
  $("#review-overlay").classList.remove("hidden");
  const lv = level || state.defaultLevel;
  try {
    let items = Array.isArray(sessionItems) ? sessionItems : null;
    if (!items) {
      const data = await api(`/api/today/items?type=${encodeURIComponent(type)}&level=${encodeURIComponent(lv)}`);
      items = data.items || [];
    }
    if (!items.length) {
      body.innerHTML = `<div class="review-empty">今天还没有学习这个模块的内容。</div>`;
      return;
    }
    if (type === "grammar") {
      body.innerHTML = items.map(g => `
        <div class="review-item">
          <div class="ri-main"><span class="jp">${esc(g.pattern || "")}</span></div>
          <div class="ri-meaning">${esc(g.meaning_zh || g.meaning_en || "")}${g.romaji ? ` · ${esc(g.romaji)}` : ""}</div>
        </div>`).join("");
    } else {
      body.innerHTML = items.map(v => {
        const mark = v.ok === true ? `<span class="ri-mark ok">✓ 对</span>` : v.ok === false ? `<span class="ri-mark bad">✗ 错</span>` : "";
        return `
        <div class="review-item">
          <div class="ri-main">${mark}<span class="jp">${esc(v.word || "")}</span><span class="ri-reading">${esc(v.reading || "")}</span></div>
          <div class="ri-meaning">${esc(v.meanings_zh || "")}</div>
        </div>`;
      }).join("");
    }
  } catch (e) {
    body.innerHTML = `<div class="review-empty">读取失败：${esc(errMsg(e))}</div>`;
  }
}
function closeReview() {
  $("#review-overlay").classList.add("hidden");
}
$("#review-close").addEventListener("click", closeReview);
$("#review-overlay").addEventListener("click", (e) => { if (e.target === $("#review-overlay")) closeReview(); });

// ── 启动 ──────────────────────────────────────────────────────────────────
(async function init() {
  renderChips();
  await sessLoadServer();
  await syncProgress();
  await refreshDailyCounts();
  await initVoices();
  const hash = location.hash.replace("#", "");
  if (hash === "kana") openLibraryTab("kana");
  else if (hash === "quiz") openVocabQuiz();
  else if (hash && loaders[hash]) switchTab(hash);
  else loadHome();
})();
