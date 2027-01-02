/* ==========================================================================
   RF4 조과 기록기 — PC판 대시보드 로직

   · 로컬 서버(127.0.0.1:47821)의 /api/state 를 ~0.45초마다 폴링해
     조과 메모장 · 실시간 리포트 · 차트를 즉시 갱신합니다.
   · 리포트 PNG / 스냅 시트 PNG 는 브라우저 canvas 로 만들어 내려받습니다.
   · 외부 라이브러리 · CDN 없음.
   ========================================================================== */
'use strict';

/* --------------------------------------------------------------------------
   1) 상수 · 작은 유틸
   -------------------------------------------------------------------------- */
const POLL_MS = 450;
/* v1.0.0 🪟 .exe 자동 종료 — 탭이 열려 있는 동안 2초마다 ui-ping, 닫히면 pagehide 에서 ui-bye */
const UI_PING_MS = 2000;

function uiPing() {
  try {
    fetch('/api/ui-ping', { method: 'POST', cache: 'no-store', keepalive: true }).catch(() => {});
  } catch (e) { /* 서버가 먼저 꺼졌을 때는 조용히 넘어감 */ }
}
function uiBye() {
  try {
    if (navigator.sendBeacon) {
      navigator.sendBeacon('/api/ui-bye', '');
    } else {
      fetch('/api/ui-bye', { method: 'POST', cache: 'no-store', keepalive: true }).catch(() => {});
    }
  } catch (e) { /* 종료 직전 오류는 무시 */ }
}

/* v1.3.1 🐾 순대 스티커 4종 — 헤더 배지 + 리포트·시트 스탬프(트로피 순대) 이미지 미리 불러오기 */
const SUNDAE_BADGE_URL = 'assets/sundae-badge.png';
const SUNDAE_TROPHY_URL = 'assets/sundae-trophy.png';
const sundaeBadgeImg = new Image();
sundaeBadgeImg.decoding = 'async';
sundaeBadgeImg.src = SUNDAE_BADGE_URL;
const sundaeTrophyImg = new Image();
sundaeTrophyImg.decoding = 'async';
sundaeTrophyImg.src = SUNDAE_TROPHY_URL;
function sundaeBadgeReady() { return !!(sundaeBadgeImg.complete && sundaeBadgeImg.naturalWidth); }
function sundaeTrophyReady() { return !!(sundaeTrophyImg.complete && sundaeTrophyImg.naturalWidth); }
function loadSundaeImage(img, ready) {
  if (ready()) return Promise.resolve(img);
  return new Promise((res) => {
    const done = () => res(img);
    if (img.complete) return done();
    img.addEventListener('load', done, { once: true });
    img.addEventListener('error', done, { once: true });
    setTimeout(done, 1500);
  });
}
function loadSundaeBadge() { return loadSundaeImage(sundaeBadgeImg, sundaeBadgeReady); }
function loadSundaeTrophy() { return loadSundaeImage(sundaeTrophyImg, sundaeTrophyReady); }
/* 웹폰트(Jua·Gowun Dodum)가 준비되면 캔버스 글꼴도 바로 반영 */
function waitCuteFonts() {
  try {
    if (document.fonts && document.fonts.load) {
      return Promise.all([document.fonts.load('400 16px Jua'), document.fonts.load('400 13px "Gowun Dodum"')])
        .then(() => (document.fonts.ready || Promise.resolve()))
        .catch(() => {});
    }
  } catch (e) { /* 구형 브라우저는 그대로 진행 */ }
  return Promise.resolve();
}

const $id = (id) => document.getElementById(id);
const els = {};
[
  'brandVer', 'modeAuto', 'modeF12', 'btnStart', 'captureDot', 'pillState', 'pillSpeed', 'pillCount',
  'pillOcr', 'pillNickWarn', 'btnSound', 'rngSoundVol', 'soundVolVal', 'soundVolWrap', 'selPreset', 'presetWrap', 'selWaterbody',
  'soundDlg', 'soundClose', 'soundCancel', 'soundSave', 'dlgSoundOn', 'dlgSoundType', 'btnSoundPreview', 'soundPreviewHint',
  'selMonitor', 'monSelWrap', 'setMonitor', 'setPreset', 'inpPlayerName', 'btnRoom',
  'btnSnap', 'hotkeyLabel', 'btnSettings', 'btnHelp', 'tableCount', 'btnClearAll', 'ocrGuide',
  'todayTrophyShelf',
  'clipList', 'recordsEmpty', 'storageInfo', 'lastLogLine', 'btnReportPng', 'btnSheetPng',
  'reportPaper', 'clipDlg', 'clipDlgTitle', 'clipDlgSub', 'clipDlgClose', 'clipDlgImg', 'clipDlgMeta',
  'settingsDlg', 'settingsClose', 'settingsTitle', 'setHotkey', 'setHotkeyHint', 'setF12Folder',
  'setPlayerName',
  'btnPickShots', 'shotFileInput', 'uploadStatus', 'setOcrInfo', 'setDataDir', 'settingsSave',
  'settingsCancel', 'helpDlg', 'helpClose', 'helpOk', 'confirmDlg', 'confirmTitle', 'confirmMsg',
  'confirmOk', 'confirmCancel', 'toasts',
  'mapCard', 'recordsCard', 'mapTitle', 'mapKingBadge', 'mapBadge', 'mapBounds', 'mapZoomIn', 'mapZoomOut',
  'mapFit', 'mapToggle', 'mapWrap', 'mapCanvas', 'mapTip', 'mapEmpty',
  'mapLayerBar', 'chkPeerSpots', 'chkActiveSpots', 'mapSpotsUpdated', 'mapLegend',
  'lgMine', 'lgPeer', 'lgSpot', 'lgMineCount', 'lgPeerCount', 'lgSpotCount',
  'roomDlg', 'roomClose', 'roomCancel', 'roomSave', 'setSyncUrl', 'setRoomCode', 'roomStatus',
  'roomSyncNow', 'roomClear', 'roomList', 'roomCount', 'roomOnlineList', 'roomOnlineCount',
  'btnMonitorPicker', 'monitorDlg', 'monitorDlgClose', 'monitorDlgOk', 'monitorRefresh',
  'monitorGrid', 'monitorDlgStatus',
  // v1.3.9 ✏️ 조과 직접 수정 · 오인식 자동 학습
  'editCatchDlg', 'editCatchTitle', 'editCatchSub', 'editCatchClose', 'editSnapWrap', 'editSnapImg',
  'editFish', 'speciesList', 'editFishHint', 'editWeight', 'editLength', 'editWaterbody',
  'editAliasNote', 'editCatchSave', 'editCatchCancel',
  // v1.4.6 💰 오늘 은화 배지 · 📅 일·주·월 기록
  'mapSilverBadge', 'btnPeriodStats', 'periodDlg', 'periodClose', 'periodOk', 'periodTabDay', 'periodTabWeek',
  'periodTabMonth', 'periodPrev', 'periodNext', 'periodLabel', 'periodContent',
].forEach((id) => { els[id] = $id(id); });

/* RF4 수역(맵) 18곳 — 원본 앱(app.js v2.0.4)의 좌표 범위(bounds)와 지도 이미지 */
const RF4_MAPS = [
  { id: 'level_001_lake',            ko: '모기 호수',            en: 'Mosquito Lake',          level: 1,  bounds: [30, 34, 112, 115],      img: 'maps/map_level_001_lake.webp',          aliases: ['Mosquito Lake', '모스키토 호수'] },
  { id: 'level_002_kirzah_river',    ko: '굽이치는 개울',        en: 'Winding Rivulet',        level: 1,  bounds: [45, 54, 142, 151],      img: 'maps/map_level_002_kirzah.webp',        aliases: ['굽이치는 시내', 'Winding Rivulet', 'Kirzah River'] },
  { id: 'level_004_torfyanoe_ozero', ko: '올드 버그 호수',       en: 'Old Burg Lake',          level: 12, bounds: [-2, -2, 83, 83],        img: 'maps/map_level_004_torfyanoe.webp',     aliases: ['Old Burg Lake', 'Old Burg'] },
  { id: 'level_010_belaya',          ko: '벨라야 강',            en: 'Belaya River',           level: 12, bounds: [0, -6, 114, 107],      img: 'maps/map_level_010_belaya.webp',        aliases: ['Belaya River', 'Belaya'] },
  { id: 'level_003_viiveri_lake',    ko: '쿠오리 호수',          en: 'Kuori Lake',             level: 16, bounds: [53, 53, 149, 149],      img: 'maps/map_level_003_viiveri_lake.webp',  aliases: ['Kuori Lake'] },
  { id: 'level_007_grass_lake',      ko: '곰 호수',              en: 'Bear Lake',              level: 18, bounds: [4, 3, 95, 93],         img: 'maps/map_level_007_grass_lake.webp',    aliases: ['Bear Lake'] },
  { id: 'level_005_volhov',          ko: '볼호프 강',            en: 'Volkhov River',          level: 20, bounds: [-9, -8, 210, 208],     img: 'maps/map_level_005_volhov.webp',        aliases: ['Volkhov River', 'Volkhov'] },
  { id: 'level_013_sev_don',         ko: '세베르스키 도네츠 강', en: 'Seversky Donets River',  level: 22, bounds: [5, 4, 196, 195],       img: 'maps/map_level_013_sev_don.webp',       aliases: ['Seversky Donets River', 'Seversky Donets'] },
  { id: 'level_008_sura_river',      ko: '수라 강',              en: 'Sura River',             level: 24, bounds: [-5, -4, 162, 165],     img: 'maps/map_level_008_sura_river.webp',    aliases: ['Sura River', 'Sura'] },
  { id: 'level_006_ladoga',          ko: '라도가 호수',          en: 'Ladoga Lake',            level: 26, bounds: [5, 0, 102, 97],        img: 'maps/map_level_006_ladoga.webp',        aliases: ['Ladoga Lake'] },
  { id: 'level_014_carp_lake',       ko: '엠버 호수',            en: 'The Amber Lake',         level: 26, bounds: [0, 18, 194, 213],      img: 'maps/map_level_014_carp_lake.webp',     aliases: ['Amber Lake', 'The Amber Lake'] },
  { id: 'level_011_ladoga_02',       ko: '라도가 군도',          en: 'Ladoga Archipelago',     level: 27, bounds: [-25, -25, 625, 625],   img: 'maps/map_level_011_ladoga_02.webp',     aliases: ['Ladoga archipelago', 'Ladoga Archipelago'] },
  { id: 'level_009_ahtuba',          ko: '악투바 강',            en: 'Akhtuba River',          level: 28, bounds: [-8, -7, 208, 207],     img: 'maps/map_level_009_ahtuba.webp',        aliases: ['아흐투바 강', 'Akhtuba River', 'Akhtuba'] },
  { id: 'level_018_moskitnoe',       ko: '카퍼 호수',            en: 'Copper Lake',            level: 29, bounds: [23, 23, 78, 78],       img: 'maps/map_level_018_moskitnoe.webp',     aliases: ['코퍼 호수', 'Copper Lake', 'Copper lake'] },
  { id: 'level_015_tunguska',        ko: '니즈냐야 퉁구스카 강', en: 'Lower Tunguska River',   level: 30, bounds: [-10, -10, 251, 251],   img: 'maps/map_level_015_tunguska.webp',      aliases: ['로어 퉁구스카 강', 'Nizhnyaya Tunguska', 'Lower Tunguska River'] },
  { id: 'level_016_yama',            ko: '야마 강',              en: 'Yama River',             level: 32, bounds: [-12, -12, 310, 311],   img: 'maps/map_level_016_yama.webp',          aliases: ['Yama River', 'Yama'] },
  { id: 'level_012_north_sea',       ko: '노르웨이 해',          en: 'Norwegian Sea',          level: 34, bounds: [-40, -40, 1036, 1036], img: 'maps/map_level_012_north_sea.webp',     aliases: ['Norwegian Sea'] },
  { id: 'level_019_american_pond',   ko: '엘크 호수',            en: 'Elk Lake',               level: 1,  bounds: [38, 38, 162, 162],      img: 'maps/map_level_019_american_pond.webp', aliases: ['Elk Lake'] },
];
const RF4_MAP_BY_ID = new Map(RF4_MAPS.map((m) => [m.id, m]));

const APP = {
  state: null,
  mode: 'auto',
  lastRecordsJson: '',
  lastSettingsKey: '',
  lastEventsSeq: 0,
  lastMapId: '',
  firstPoll: true,
  connected: true,
  selectedClipId: null,
  reportModel: null,
  lastSheetInfo: null,
  lastReportInfo: null,
  monitorPreviews: null,
  suppressMonitorEvent: false,
  // v1.4.0 🗺️ 사용자가 🗺 수역 셀렉트로 직접 바꿀 때는 ‘자동 전환’ 토스트를 띄우지 않는다
  suppressMapToast: false,
  timeChartLayout: null,
  // v1.3.4 🔥 지도 레이어 — 기본값은 둘 다 켜짐(저장된 선택이 있으면 그걸 따름), localStorage 에 기억
  showPeers: true,
  showActiveSpots: true,
  activeSpots: { updatedAt: null, spots: {}, offline: false, error: '', loading: false, fetchedAt: 0, regions: 0 },
  spotsTimer: null,
  spotsLoading: false,
  spotsRetry: 0,
  lastPeerSig: '',
  // v1.3.9 ✏️ 조과 직접 수정 모달 · 252종 어종 자동완성 목록
  editCatchId: null,
  species: null,
  // v1.4.6 💰 오늘 은화 배지 · 📅 일·주·월 기록
  allRecords: null,          // /api/records?all=1 — 전체 수역 조과 (개인 일간·주간·월간 기록 합산용)
  silverEntries: [],         // /api/silver — 은화 기록 (판매 은화 · 어시장 자동 인식 예정)
  silverToday: 0,
  periodTab: 'day',          // 'day' | 'week' | 'month'
  periodDayAnchor: null,     // 선택한 날의 로컬 0시 Date
  periodWeekAnchor: null,    // 선택한 주의 월요일 Date
  periodMonth: null,         // { y, m(0-based) }
  periodSummary: null,
  // v1.4.7 💰 어시장 자동 인식 → /api/state.silverRev 가 바뀌면 은화 기록을 즉시 다시 받아 온다
  lastSilverRev: null,
  // v1.5.1 🔊 알림음 트리거 — 스냅 저장 수(saves)가 아니라 서버가 실제로 알림음을 울린 횟수(stats.chimes)를 따라간다
  lastChimes: null,
  // v1.5.1 📐 조과 메모장 높이 = 수역 지도 카드 높이 (ResizeObserver)
  mapRO: null,
  // v1.5.5 📅 날짜 구분선이 가리키는 ‘오늘’ 날짜 키 — 자정이 지나 바뀌면 (오늘)/(어제) 표시를 다시 그린다
  notepadDaySig: null,
};

function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
function pad2(n) { return String(n).padStart(2, '0'); }
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function clockSecOf(ms) {
  const d = new Date(ms);
  if (isNaN(d)) return '—';
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}
function dateOf(ms) {
  const d = new Date(ms);
  if (isNaN(d)) return '';
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}
function dateKoOf(ms) {
  const d = new Date(ms);
  if (isNaN(d)) return '';
  return `${d.getFullYear()}년 ${d.getMonth() + 1}월 ${d.getDate()}일`;
}
function stamp() {
  const d = new Date();
  return `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}-${pad2(d.getHours())}${pad2(d.getMinutes())}`;
}
function fmtPlayTime(sec) {
  if (sec == null || !Number.isFinite(+sec)) return '—';
  sec = Math.max(0, Math.round(+sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return `${pad2(h)}:${pad2(m)}:${pad2(s)}`;
}
function fmtInt(n) {
  if (n == null || !Number.isFinite(+n)) return '—';
  return Math.round(+n).toLocaleString('en-US');
}
function fmtWeightShort(g) {
  if (g == null || !Number.isFinite(+g)) return null;
  return `${fmtInt(g)} g`;
}
function fmtWeightLong(g) {
  if (g == null || !Number.isFinite(+g) || +g <= 0) return '—';
  const v = +g;
  if (v >= 1000) return `${fmtInt(v)} g (${(v / 1000).toFixed(v >= 10000 ? 1 : 2)} kg)`;
  return `${fmtInt(v)} g`;
}
function fmtLengthShort(cm) {
  if (cm == null || !Number.isFinite(+cm)) return null;
  const v = +cm;
  return `${Number.isInteger(v) ? v : (+v.toFixed(1))} cm`;
}
function fmtGramCell(g) {
  if (g == null || !Number.isFinite(+g)) return '—';
  return `${Math.round(+g).toLocaleString('en-US')} g`;
}
function fmtPct(p) {
  if (p == null || !Number.isFinite(+p)) return '—';
  return `${(+p).toFixed(1)}%`;
}
function fmtCoordNum(n) {
  if (n == null || !Number.isFinite(+n)) return '';
  const v = +n;
  if (Number.isInteger(v)) return String(v);
  return String(Math.round(v * 100) / 100);
}
function coordText(x, y) { return (x != null && y != null) ? `${fmtCoordNum(x)}:${fmtCoordNum(y)}` : ''; }
function activeWaterbody() {
  const s = APP.state && APP.state.settings;
  return RF4_MAP_BY_ID.get(s && s.mapId) || RF4_MAPS[0];
}
function roundRect(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

/* --------------------------------------------------------------------------
   2) 토스트 · API
   -------------------------------------------------------------------------- */
function toast(msg, kind, ms) {
  if (!els.toasts) return;
  const div = document.createElement('div');
  div.className = 'toast' + (kind ? ' ' + kind : '');
  div.textContent = msg;
  els.toasts.appendChild(div);
  while (els.toasts.children.length > 4) els.toasts.removeChild(els.toasts.firstChild);
  setTimeout(() => { div.classList.add('out'); setTimeout(() => { try { div.remove(); } catch (e) {} }, 280); }, ms || 3200);
}

async function api(path, body) {
  try {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
      cache: 'no-store',
    });
    let obj = null;
    try { obj = await res.json(); } catch (e) { obj = null; }
    if (!obj) return { ok: false, error: `서버 응답 오류 (${res.status})` };
    if (!res.ok && obj.ok === undefined) obj.ok = false;
    return obj;
  } catch (e) {
    return { ok: false, error: '로컬 서버에 연결할 수 없습니다: ' + ((e && e.message) || e) };
  }
}

/* --------------------------------------------------------------------------
   3) 🔊 알림음 (v1.4.2) — 🐶 순대 멍! 기본 · 10가지 소리
   미리 불러 둔 Web Audio 버퍼(mp3 8종) / 합성음(띠링 · 레트로 코인)으로 즉시(0ms) 재생
   -------------------------------------------------------------------------- */
const SOUND_TYPES = [
  { id: 'woof',               emoji: '🐶', full: '🐶 순대 멍! (기본)' },
  { id: 'puppy',              emoji: '🐾', full: '🐾 아기 강아지 멍!' },
  { id: 'squeak',             emoji: '🧸', full: '🧸 삑삑이 인형' },
  { id: 'voice-yeongcha',     emoji: '🗣️', full: '🗣️ "죠아쒀! 영차!"' },
  { id: 'voice-joasseo',      emoji: '🗣️', full: '🗣️ "조아쒀!!"' },
  { id: 'voice-fish-on',      emoji: '🗣️', full: '🗣️ "어복! 잡았다!"' },
  { id: 'voice-nice-catch',   emoji: '🗣️', full: '🗣️ "나이스~ 기록 완료!"' },
  { id: 'voice-big-one',      emoji: '🗣️', full: '🗣️ "오, 한 마리 왔네요!"' },
  { id: 'ding',               emoji: '🔔', full: '🔔 띠링' },
  { id: 'coin',               emoji: '🎮', full: '🎮 레트로 코인' },
];
const SOUND_ASSETS = {
  'woof': 'assets/short-woof.mp3',
  'puppy': 'assets/real-puppy-woof.mp3',
  'squeak': 'assets/plush-squeak.mp3',
  'voice-yeongcha': 'assets/voice-yeongcha.mp3',
  'voice-joasseo': 'assets/voice-joasseo.mp3',
  'voice-fish-on': 'assets/voice-fish-on.mp3',
  'voice-nice-catch': 'assets/voice-nice-catch.mp3',
  'voice-big-one': 'assets/voice-big-one.mp3',
};
function normalizeSoundType(v) {
  const s = String(v || '').trim().toLowerCase();
  if (s === 'chime' || s === 'bell') return 'ding';
  return SOUND_TYPES.some((t) => t.id === s) ? s : 'woof';
}
function soundTypeMeta(id) {
  const k = normalizeSoundType(id);
  return SOUND_TYPES.find((t) => t.id === k) || SOUND_TYPES[0];
}
const SOUND = {
  ctx: null, master: null, buffers: {}, raw: {}, loading: {}, log: [], previewAt: 0, keepAlive: null, preloadStarted: false,
  ensureCtx() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!this.ctx) {
        this.ctx = new AC();
        this.master = this.ctx.createGain();
        this.master.gain.value = 1;
        this.master.connect(this.ctx.destination);
        Object.keys(this.raw || {}).forEach((id) => this._decode(id));
      }
      if (this.ctx.state === 'suspended') this.ctx.resume().catch(() => {});
      return this.ctx;
    } catch (e) { return null; }
  },
  /* 무음 1-샘플 루프 — 탭이 게임 뒤로 밀려도 AudioContext 가 잠들지 않게 (0ms 재생 유지) */
  startKeepAlive() {
    try {
      const ctx = this.ensureCtx();
      if (!ctx || this.keepAlive) return;
      const buf = ctx.createBuffer(1, 1, ctx.sampleRate || 44100);
      const src = ctx.createBufferSource();
      src.buffer = buf; src.loop = true;
      const gain = ctx.createGain(); gain.gain.value = 0;
      src.connect(gain); gain.connect(ctx.destination); src.start(0);
      this.keepAlive = { src, gain };
    } catch (e) { this.keepAlive = null; }
  },
  stopKeepAlive() {
    const ka = this.keepAlive; this.keepAlive = null;
    if (!ka) return;
    try { ka.src.stop(); } catch (e) {}
    try { ka.src.disconnect(); } catch (e) {}
    try { ka.gain.disconnect(); } catch (e) {}
  },
  _decode(id) {
    const ab = this.raw && this.raw[id];
    const ctx = this.ctx;
    if (!ab || !ctx) return null;
    if (this.buffers[id]) return Promise.resolve(this.buffers[id]);
    this._dec = this._dec || {};
    if (this._dec[id]) return this._dec[id];
    this._dec[id] = new Promise((res, rej) => ctx.decodeAudioData(ab.slice(0), res, rej))
      .then((buf) => { this.buffers[id] = buf; return buf; })
      .catch(() => null);
    return this._dec[id];
  },
  preload() {
    if (this.preloadStarted) return; this.preloadStarted = true;
    Object.keys(SOUND_ASSETS).forEach((id) => {
      this.loading[id] = fetch(SOUND_ASSETS[id], { cache: 'force-cache' })
        .then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); })
        .then((ab) => { this.raw[id] = ab; return this._decode(id); })
        .catch(() => null);
    });
  },
  ready() { return Object.keys(SOUND_ASSETS).every((id) => !!this.buffers[id]); },
  _note(type, volume, how) {
    const entry = { type, volume, how, at: Date.now() };
    this.log.push(entry);
    if (this.log.length > 30) this.log.shift();
    return entry;
  },
  gainFor(volume) { return Math.max(0, Math.min(1.5, (+volume || 0) / 100)); },
  play(id, volume, force) {
    const type = normalizeSoundType(id);
    const vol = Math.max(0, Math.min(100, Math.round(Number(volume) || 0)));
    if (!force && vol <= 0) return null;
    const ctx = this.ensureCtx();
    if (SOUND_ASSETS[type]) {
      if (ctx && this.buffers[type]) {
        try {
          const src = ctx.createBufferSource();
          const gain = ctx.createGain();
          src.buffer = this.buffers[type];
          gain.gain.value = this.gainFor(vol);
          src.connect(gain); gain.connect(this.master || ctx.destination);
          src.start(0);
          return this._note(type, vol, 'webaudio');
        } catch (e) {}
      }
      // 버퍼가 아직 없거나 디코드 실패 → 미리 불러 둔 <audio> 폴백
      try {
        const a = new Audio(SOUND_ASSETS[type]);
        a.preload = 'auto';
        a.volume = Math.max(0, Math.min(1, vol / 100));
        const pr = a.play();
        if (pr && pr.catch) pr.catch(() => {});
        return this._note(type, vol, 'audio');
      } catch (e) { return null; }
    }
    if (type === 'ding') { this._playDing(ctx, vol); return this._note(type, vol, 'webaudio'); }
    if (type === 'coin') { this._playCoin(ctx, vol); return this._note(type, vol, 'webaudio'); }
    return null;
  },
  /* 🔔 띠링 — C6 → E6 두 음 (웹앱 playCatchChime 과 같은 모양) */
  _playDing(ctx, vol) {
    if (!ctx) return;
    try {
      const g0 = this.gainFor(vol) * 1.15;
      const t0 = ctx.currentTime;
      const notes = [
        { freq: 1046.5, at: 0,    dur: 0.16, v: 0.50 },
        { freq: 1318.5, at: 0.11, dur: 0.28, v: 0.52 },
      ];
      const out = ctx.createGain(); out.gain.value = g0; out.connect(ctx.destination);
      for (const n of notes) {
        const osc = ctx.createOscillator(), tri = ctx.createOscillator(), osc2 = ctx.createOscillator();
        const gain = ctx.createGain(), gTri = ctx.createGain(), g2 = ctx.createGain();
        osc.type = 'sine'; osc.frequency.value = n.freq;
        tri.type = 'triangle'; tri.frequency.value = n.freq; gTri.gain.value = 0.22;
        osc2.type = 'sine'; osc2.frequency.value = n.freq * 2; g2.gain.value = 0.16;
        osc.connect(gain); tri.connect(gTri); gTri.connect(gain); osc2.connect(g2); g2.connect(gain);
        gain.connect(out);
        const g = gain.gain;
        g.setValueAtTime(0.0001, t0 + n.at);
        g.exponentialRampToValueAtTime(n.v, t0 + n.at + 0.004);
        g.exponentialRampToValueAtTime(0.0001, t0 + n.at + n.dur);
        osc.start(t0 + n.at); tri.start(t0 + n.at); osc2.start(t0 + n.at);
        osc.stop(t0 + n.at + n.dur + 0.03); tri.stop(t0 + n.at + n.dur + 0.03); osc2.stop(t0 + n.at + n.dur + 0.03);
      }
      setTimeout(() => { try { out.disconnect(); } catch (e) {} }, 900);
    } catch (e) {}
  },
  /* 🎮 레트로 코인 — 8-bit coin chime B5 → E6 (추가 파일 없음) */
  _playCoin(ctx, vol) {
    if (!ctx) return;
    try {
      const g0 = this.gainFor(vol) * 0.9;
      const t0 = ctx.currentTime;
      const notes = [
        { freq: 987.77, at: 0,      dur: 0.072, v: 0.42 }, // B5
        { freq: 1318.51, at: 0.072, dur: 0.26,  v: 0.48 }, // E6
      ];
      for (const n of notes) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'square'; osc.frequency.value = n.freq;
        osc.connect(gain); gain.connect(ctx.destination);
        const g = gain.gain;
        g.setValueAtTime(0.0001, t0 + n.at);
        g.exponentialRampToValueAtTime(n.v * g0, t0 + n.at + 0.003);
        g.setValueAtTime(n.v * g0, t0 + n.at + n.dur * 0.72);
        g.exponentialRampToValueAtTime(0.0001, t0 + n.at + n.dur);
        osc.start(t0 + n.at); osc.stop(t0 + n.at + n.dur + 0.02);
      }
    } catch (e) {}
  },
  preview(id, volume) {
    const now = performance.now();
    if (now - this.previewAt < 160) return null;
    this.previewAt = now;
    return this.play(id, volume, true);
  },
  previewNow(id, volume) {
    this.previewAt = performance.now();
    return this.play(id, volume, true);
  },
};

/* --------------------------------------------------------------------------
   3-b) 상태 폴링 & 화면 갱신
   -------------------------------------------------------------------------- */
async function pollState() {
  try {
    const res = await fetch('/api/state', { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    APP.state = await res.json();
    APP.connected = true;
    onState(APP.state);
  } catch (e) {
    if (APP.connected) {
      APP.connected = false;
      toast('로컬 서버와의 연결이 끊어졌습니다. 서버 창이 열려 있는지 확인하세요.', 'err', 5000);
    }
  }
}

function onState(s) {
  APP.mode = s.mode === 'f12' ? 'f12' : 'auto';
  /* --- 🔊 확인된 조과 알림음만 재생 (v1.5.1) ---
     예전에는 스냅이 저장될 때마다(saves) 바로 울려서, 장비창·통계창을 조과로 잘못 감지한 스냅
     (OCR 확인 뒤 조용히 지워지는 기록)에도 알림음이 났다. 이제는 서버가 OCR 로 실제 조과를
     확인했을 때만 늘리는 stats.chimes 만 따라간다 — 초기 로드(마지막 값 없음)에서는 울리지 않고,
     감시를 새로 시작해 chimes 가 줄어들면(초기화) 조용히 기준값만 맞춘다. */
  const chimesNow = (s.stats && s.stats.chimes) || 0;
  if (APP.lastChimes != null && chimesNow > APP.lastChimes) {
    const sst = s.settings || {};
    const sType = normalizeSoundType(sst.soundType);
    const sVol = Math.round(sst.volume != null ? sst.volume : 100);
    /* v1.5.3 🔊 브라우저가 최소화·백그라운드여도 즉시 들리도록 Windows(.exe)는 winsound 로 서버가 직접 재생한다.
       서버가 재생했으면(s.audio.serverPlayed) Web Audio 로 다시 울리지 않는다 — 이중 재생 방지. */
    const serverPlayed = !!(s.audio && s.audio.serverPlayed);
    if (!serverPlayed && sst.sound !== false && sVol > 0) SOUND.play(sType, sVol, true);
  }
  APP.lastChimes = chimesNow;
  /* --- 상단 바 --- */
  if (els.brandVer) els.brandVer.textContent = `v${s.version} · 정식판 · 초고속 윈도우 네이티브`;
  if (els.modeAuto) els.modeAuto.setAttribute('aria-selected', APP.mode === 'auto' ? 'true' : 'false');
  if (els.modeF12) els.modeF12.setAttribute('aria-selected', APP.mode === 'f12' ? 'true' : 'false');
  if (els.btnStart) {
    els.btnStart.textContent = s.running ? '■ 중지' : '▶ 감시 시작';
    els.btnStart.classList.toggle('running', !!s.running);
    els.btnStart.title = s.running ? '감시를 중지합니다.' : '감시를 시작합니다. 조과 창이 뜨는 순간 0ms 알림음과 함께 조과 스냅이 저장됩니다.';
  }
  if (els.captureDot) {
    els.captureDot.classList.toggle('live', !!s.running);
    els.captureDot.classList.toggle('ok', !s.running && !!(s.ocr && s.ocr.available));
    els.captureDot.title = s.running ? '감시 중' : '감시 꺼짐';
  }
  if (els.pillState) {
    els.pillState.textContent = s.running
      ? (APP.mode === 'auto' ? '감시 중 · 자동' : '감시 중 · F12 폴더')
      : '대기 중';
    els.pillState.className = 'pill' + (s.running ? ' live' : '');
  }
  if (els.pillSpeed) {
    const ms = s.stats && s.stats.lastDetectMs;
    if (s.running && ms != null) {
      els.pillSpeed.textContent = `⚡ 감지 ${ms < 10 ? ms.toFixed(1) : Math.round(ms)}ms`;
      els.pillSpeed.title = `마지막 조과 창 감지 ${ms}ms · 마지막 스냅 저장 ${s.stats.lastSnapMs != null ? s.stats.lastSnapMs + 'ms' : '—'} · 확인 ${s.stats.checks}회`;
    } else {
      els.pillSpeed.textContent = '⚡ 대기';
      els.pillSpeed.title = '감시를 시작하면 평상시 100ms · 랜딩 중(물고기 아이콘)엔 16ms 마다 조과 창 버튼 영역만 확인합니다';
    }
  }
  const n = s.records.length;
  if (els.pillCount) els.pillCount.textContent = `조과 ${n}건`;
  if (els.pillOcr) {
    const ocr = s.ocr || {};
    if (ocr.available) {
      els.pillOcr.textContent = `🔤 OCR ${ocr.lang || 'ko-KR'} 준비됨`;
      els.pillOcr.className = 'pill ok';
      els.pillOcr.title = 'Windows 내장 OCR (Windows.Media.Ocr)이 백그라운드에서 어종·무게·길이를 읽습니다.';
    } else {
      els.pillOcr.textContent = '🔤 OCR 미설치';
      els.pillOcr.className = 'pill warn';
      els.pillOcr.title = (ocr.reason || '') ;
    }
  }

  /* --- 🔊 알림음 설정 버튼 (v1.4.2: 누르면 #soundDlg — 켜기/끄기 · 음량 · 소리 바꾸기) --- */
  const st = s.settings || {};
  const on = st.sound !== false;
  const sType = normalizeSoundType(st.soundType);
  const sMeta = soundTypeMeta(sType);
  const vol = Math.round(st.volume != null ? st.volume : 100);
  if (els.btnSound) {
    els.btnSound.textContent = on ? `${sMeta.emoji} 알림음 설정 · ${vol}%` : '🔇 알림음 꺼짐';
    els.btnSound.classList.toggle('off', !on);
    els.btnSound.setAttribute('aria-pressed', on ? 'true' : 'false');
    els.btnSound.title = on
      ? `알림음 설정 — 지금 '${sMeta.full}' ${vol}% · 눌러서 켜기/끄기 · 음량 · 소리 바꾸기`
      : '알림음이 꺼져 있습니다 — 눌러서 알림음 설정 열기';
  }
  if (els.soundVolWrap) els.soundVolWrap.classList.toggle('off', !on);
  /* --- 설정 대화상자(닫혀 있을 때만) 값 동기화 --- */
  if (els.soundDlg && !els.soundDlg.open) syncSoundDialog(s);
  if (els.selPreset && document.activeElement !== els.selPreset && st.preset) {
    if (els.selPreset.value !== st.preset) els.selPreset.value = st.preset;
  }
  if (els.selWaterbody) {
    if (!els.selWaterbody.options.length && Array.isArray(s.waterbodies)) {
      els.selWaterbody.innerHTML = s.waterbodies.map((w) => `<option value="${esc(w.id)}">${esc(w.ko)}</option>`).join('');
    }
    if (document.activeElement !== els.selWaterbody && st.mapId && els.selWaterbody.value !== st.mapId) {
      els.selWaterbody.value = st.mapId;
    }
  }
  /* --- 👤 닉네임 입력 (상단 컴팩트 pill) --- */
  if (els.inpPlayerName) {
    const curName = st.playerName || '';
    if (document.activeElement !== els.inpPlayerName && els.inpPlayerName.value !== curName) els.inpPlayerName.value = curName;
    els.inpPlayerName.title = curName
      ? `내 닉네임: ${curName} — 바꾸고 Enter를 누르면 즉시 저장됩니다`
      : '조과 기록과 공유 방에 표시되는 내 닉네임을 입력하세요';
  }
  /* --- v1.5.3 ⚠️ 공유 방이 켜져 있는데 닉네임이 비어 있으면 상단 경고 배지 표시 --- */
  if (els.pillNickWarn) {
    const roomOn = !!(s.room && s.room.enabled);
    const noName = !String(st.playerName || '').trim();
    els.pillNickWarn.hidden = !(roomOn && noName);
  }
  /* --- 👥 현재 접속자 상태 버튼 (v1.3.7: 🌐 공유 방 → 👥 접속 N명 · 클릭하면 방 변경/끄기) --- */
  if (els.btnRoom) {
    const room = s.room || {};
    const enabled = !!room.enabled;
    const connected = !!(enabled && room.connected);
    const users = Array.isArray(room.onlineUsers) ? room.onlineUsers : [];
    const n = (room.onlineCount != null && isFinite(+room.onlineCount)) ? Math.max(0, +room.onlineCount) : users.length;
    const nicks = users.map((u) => String((u && (u.nick || u.nickname)) || '익명').trim() || '익명');
    els.btnRoom.classList.toggle('room-on', connected);
    els.btnRoom.classList.toggle('room-err', !!(enabled && room.lastError && !room.connected));
    if (!enabled) {
      els.btnRoom.textContent = '👥 공유 꺼짐';
      els.btnRoom.title = '공유 방 꺼짐 — 클릭해서 방을 켜거나 바꾸세요 (같은 방의 플레이어와 조과를 주고받습니다 · Cloudflare Worker 릴레이)';
    } else if (!connected) {
      els.btnRoom.textContent = '👥 오프라인';
      els.btnRoom.title = `공유 방 ‘${room.roomCode}’ 오프라인${room.lastError ? ' — ' + room.lastError : ' — 연결 중…'} · 클릭하면 방 변경/끄기`;
    } else {
      els.btnRoom.textContent = `👥 접속 ${n}명`;
      const who = nicks.length ? `: ${nicks.join(', ')}` : '';
      els.btnRoom.title = `현재 접속 중 (${n}명)${who} · 방 ${room.roomCode} · 클릭하면 방 변경/끄기`;
    }
  }
  /* --- 캡처 모니터 선택 (모니터가 2개 이상일 때 상단에 표시) --- */
  const mons = Array.isArray(s.monitors) ? s.monitors : [];
  const curMon = String(st.monitorIndex || 1);
  const monSig = mons.map((m) => `${m.index}:${m.label}`).join(',');
  if (els.selMonitor) {
    if (els.selMonitor.dataset.sig !== monSig) {
      els.selMonitor.dataset.sig = monSig;
      els.selMonitor.innerHTML = mons.map((m) => `<option value="${m.index}">${esc(m.label)}</option>`).join('');
    }
    if (document.activeElement !== els.selMonitor && els.selMonitor.value !== curMon) els.selMonitor.value = curMon;
  }
  if (els.monSelWrap) els.monSelWrap.hidden = mons.length <= 1;
  if (els.hotkeyLabel) els.hotkeyLabel.textContent = st.hotkey || 'F9';
  if (els.btnSnap) els.btnSnap.title = `지금 화면에서 바로 조과 스냅을 찍습니다 (전역 단축키 ${st.hotkey || 'F9'})`;

  /* --- OCR 미설치 안내 (1줄) --- */
  if (els.ocrGuide) {
    const ocr = s.ocr || {};
    if (!ocr.available) {
      els.ocrGuide.hidden = false;
      const reason = String(ocr.reason || '');
      // 기본 안내 문장과 겹치지 않는 추가 설명(예: Windows PC가 아님)만 덧붙인다
      const extra = reason && !/시간 및 언어/.test(reason) ? `<br><span class="muted">${esc(reason)}</span>` : '';
      els.ocrGuide.innerHTML = `<b>⚠ OCR 미설치</b> — 조과 스냅 이미지는 그대로 저장됩니다. 한국어 OCR을 쓰려면: ` +
        `Windows 설정 → 시간 및 언어 → 언어 및 지역 → <b>한국어</b> → 언어 옵션 → <b>OCR</b> 설치 후 앱을 다시 시작하세요.` + extra;
    } else {
      els.ocrGuide.hidden = true;
    }
  }

  /* --- 기록 목록 · 리포트 · 지도 --- */
  const recordsJson = JSON.stringify(s.records);
  const settingsKey = `${st.mapId}|${st.waterbody}|${st.preset}|${st.dataDir}`;
  const mapIdNow = String(st.mapId || '');
  const mapChanged = mapIdNow !== APP.lastMapId;
  const prevMapId = APP.lastMapId;
  /* --- v1.5.5 📅 자정이 지나 날짜가 바뀌면 날짜 구분선의 (오늘)/(어제) 표시를 다시 그린다 (스크롤 위치 유지) ---
     v1.5.6 🏆 오늘 트로피 전시도 같은 날짜 기준이라 함께 초기화한다 (메모장이 비어 구분선이 없어도 전시 띠는 다시 그린다) */
  const notepadDayNow = dateOf(Date.now());
  if (APP.notepadDaySig && notepadDayNow && APP.notepadDaySig !== notepadDayNow) {
    if (els.clipList && els.clipList.querySelectorAll('.clip-date-divider').length) {
      const notepadTop = els.clipList.scrollTop;
      renderNotepad();
      els.clipList.scrollTop = notepadTop;
    } else {
      renderTodayTrophyShelf();
      APP.notepadDaySig = notepadDayNow;
    }
  }
  if (recordsJson !== APP.lastRecordsJson || settingsKey !== APP.lastSettingsKey) {
    const recordsChanged = recordsJson !== APP.lastRecordsJson;
    APP.lastRecordsJson = recordsJson;
    APP.lastSettingsKey = settingsKey;
    if (recordsChanged) {
      const prevRecs = APP._lastRecords || [];
      const sameIds = prevRecs.length === s.records.length && prevRecs.every((r, i) => r.id === s.records[i].id);
      APP._lastRecords = s.records;
      // v1.5.5 📅 날짜 구분선이 끼어 있어도 ‘행(.clip-row) 수’로 같은 목록인지 확인한다
      if (sameIds && els.clipList && els.clipList.querySelectorAll('.clip-row').length === s.records.length) updateClipRowInPlace();
      else renderNotepad();
      // v1.4.6 📅 주간·월간 기록은 전체 수역 합산 — 조과가 바뀌면 전체 기록도 다시 받아 온다
      fetchAllRecords();
    }
    // 리포트는 다시 그리되 스크롤 위치는 유지
    const sc = document.querySelector('.report-scroll');
    const scTop = sc ? sc.scrollTop : 0;
    renderReport();
    if (sc) sc.scrollTop = scTop;
    if (mapChanged) {
      APP.lastMapId = mapIdNow;
      onMapWaterbodyChanged();
      // v1.4.0 🗺️ 백엔드가 로딩 화면을 읽어 수역을 바꾸면 짧은 토스트로 알려 준다
      // (처음 불러올 때와 사용자가 🗺 수역 셀렉트로 직접 바꿀 때는 띄우지 않는다)
      if (prevMapId && !APP.suppressMapToast) {
        const wbKo = st.waterbody || ((RF4_MAP_BY_ID.get(mapIdNow) || {}).ko) || mapIdNow;
        toast(`🗺️ 수역 자동 전환: ${wbKo}`, 'ok', 3500);
      }
    } else {
      drawMap();
    }
    APP.suppressMapToast = false;
  }
  if (mapChanged && APP.lastMapId !== mapIdNow) APP.lastMapId = mapIdNow;
  updateCounts();
  syncMapLayerUI();
  updateMapKingBadge(); // v1.3.8 👑 수역 총 무게 1등 왕관 배지 (내 조과 + 공유 방 조과 · 최근 72시간)
  updateMapSilverBadge(); // v1.4.6 💰 오늘 은화 배지 (오늘 기록된 은화 · 없으면 오늘 조과 예상 은화)
  /* --- v1.4.7 💰 어시장 판매 자동 인식으로 은화 기록이 추가되면 배지 · 리포트 · 기간 창을 즉시 갱신 --- */
  const silverRevNow = s.silverRev != null ? String(s.silverRev) : '';
  if (APP.lastSilverRev == null) {
    APP.lastSilverRev = silverRevNow;
  } else if (silverRevNow && silverRevNow !== APP.lastSilverRev) {
    APP.lastSilverRev = silverRevNow;
    fetchSilver();
  }
  // 공유 방 원격 조과가 바뀌면 '다른 사람 조과' 레이어를 다시 그린다
  const peerSig = APP.showPeers ? ((s.room && s.room.remote) || []).map((r) => `${r.id}:${r.x}:${r.y}:${r.waterbody || ''}`).join('|') : '';
  if (peerSig !== APP.lastPeerSig) { APP.lastPeerSig = peerSig; if (APP.showPeers) drawMap(); }

  /* --- 이벤트 → 토스트 / 마지막 로그 --- */
  const events = Array.isArray(s.events) ? s.events : [];
  if (APP.firstPoll) {
    APP.lastEventsSeq = events.reduce((m, e) => Math.max(m, e.seq || 0), 0);
    APP.firstPoll = false;
  } else {
    for (const ev of events) {
      if ((ev.seq || 0) > APP.lastEventsSeq) {
        APP.lastEventsSeq = ev.seq;
        // 🖼 모니터 미리보기 고르기에서 이미 토스트를 띄웠으면 같은 이벤트 토스트는 건너뛴다
        if (APP.suppressMonitorEvent && /^🖥 캡처 모니터를/.test(ev.msg || '')) continue;
        // v1.4.0 🗺️ 로딩 화면 수역 자동 전환은 mapId 변경 토스트(🗺️ 수역 자동 전환: …)로 대신 보여 준다
        if (/^🗺️ 로딩 화면 감지/.test(ev.msg || '')) continue;
        if (ev.kind === 'ok' || ev.kind === 'err' || ev.kind === 'warn') toast(ev.msg, ev.kind, ev.kind === 'err' ? 5000 : 3000);
      }
    }
  }
  const logs = Array.isArray(s.logs) ? s.logs : [];
  if (logs.length && els.lastLogLine) {
    const last = logs[logs.length - 1];
    els.lastLogLine.textContent = last.msg;
    els.lastLogLine.title = last.msg;
  }

  /* --- 설정 대화상자(닫혀 있을 때만 갱신) --- */
  if (els.settingsDlg && !els.settingsDlg.open) syncSettingsDialog(s);
  /* --- 🌐 공유 방 상태·입력 --- */
  renderRoomInfo(s.room || {});
  if (els.roomDlg && !els.roomDlg.open) syncRoomInputs(s);
}

function updateCounts() {
  const s = APP.state; if (!s) return;
  const recs = s.records || [];
  const done = recs.filter((r) => r.ocrStatus === 'done').length;
  if (els.tableCount) els.tableCount.textContent = recs.length ? `총 ${recs.length}건 · OCR 완료 ${done}건` : '';
  if (els.storageInfo) {
    const dir = (s.settings && s.settings.dataDir) || '';
    const shortDir = dir.replace(/\\/g, '/').split('/').slice(-2).join('/');
    els.storageInfo.textContent = recs.length
      ? `스냅 ${recs.length}건 · 데이터 폴더: ${shortDir || 'data'}`
      : `데이터 폴더: ${shortDir || 'data'}`;
    els.storageInfo.title = dir;
  }
  if (els.btnClearAll) els.btnClearAll.disabled = recs.length === 0;
  if (els.btnReportPng) els.btnReportPng.disabled = recs.length === 0;
  if (els.btnSheetPng) els.btnSheetPng.disabled = recs.length === 0;
  if (els.recordsEmpty) els.recordsEmpty.hidden = recs.length > 0;
  if (els.clipList) els.clipList.hidden = recs.length === 0;
}

/* --------------------------------------------------------------------------
   4) 조과 메모장 (콤팩트 행)
   -------------------------------------------------------------------------- */
function srcLabel(r) {
  if (r.source === 'auto') return '📺 자동';
  if (r.source === 'f12') return '📸 F12';
  if (r.source === 'file') return '🖼 파일';
  return '⌨ 직접';
}

function measureCell(label, valueTxt) {
  if (valueTxt == null) return `<span class="m"><i>${label}</i><b>—</b></span>`;
  return `<span class="m"><i>${label}</i><b>${esc(valueTxt)}</b></span>`;
}

/* ---------- v1.2.0: 등급 배지 · 예상 은화 ---------- */
/* v1.5.7 🃏 rare 에는 보라 ‘희귀 어종’ 배지와 파란 ‘레어 트로피’ 배지가 모두 매핑된다 (💎 희귀) */
const GRADE_ORDER = ['valuable', 'trophy', 'super_trophy', 'rare'];
const GRADE_META = {
  valuable: { cls: 'g-valuable', txt: '✓ 가치있음', title: '가치 있음 등급 배지' },
  trophy: { cls: 'g-trophy', txt: '🏆 트로피', title: '트로피 등급 배지' },
  super_trophy: { cls: 'g-super', txt: '👑 슈퍼트로피', title: '슈퍼 트로피 등급 배지' },
  rare: { cls: 'g-rare', txt: '💎 희귀', title: '희귀 어종 · 레어 트로피 등급 배지' },
};
function gradeTokens(grade) {
  const raw = Array.isArray(grade) ? grade : String(grade == null ? '' : grade).split(/[,\s|/]+/);
  const toks = raw.map((t) => String(t).trim().toLowerCase().replace('-', '_')).filter(Boolean);
  return GRADE_ORDER.filter((g) => toks.includes(g));
}
function gradePillsHtml(r) {
  return gradeTokens(r && r.grade).map((t) => {
    const m = GRADE_META[t];
    return `<span class="grade-pill ${m.cls}" title="${esc(m.title)}">${esc(m.txt)}</span>`;
  }).join('');
}
function fmtSilver(n) {
  if (n == null || n === '' || !Number.isFinite(+n)) return null;
  const v = +n;
  if (v >= 100) return Math.round(v).toLocaleString('en-US');
  if (v >= 10) return String(Math.round(v));
  return String(Math.round(v * 10) / 10);
}
function silverHtml(r) {
  const s = fmtSilver(r && r.silverEst);
  if (s == null) return '';
  // 🥈 은화는 금색 동전(🪙)이 아니라 메탈릭 실버 코인 + 쿨 슬레이트 실버 글씨로 표시한다
  return `<span class="clip-silver" title="RF4 공개 시세 기준 근사치 — 실제 판매 가격·수역별 시세와 다를 수 있습니다"><i class="silver-coin" aria-hidden="true"></i>~${esc(s)} 은화</span>`;
}
function clipRowHtml(r, num) {
  const timeTxt = clockSecOf(r.capturedAt);
  const playTxt = r.playTimeSec != null ? fmtPlayTime(r.playTimeSec) : '—';
  const st = r.ocrStatus;
  let fishHtml;
  let measureHtml;
  if (st === 'pending') {
    fishHtml = `<span class="clip-fish unrec">인식 중…</span>`;
    measureHtml = `<span class="clip-measure"><span class="warn">🔤 백그라운드 OCR 진행 중</span></span>`;
  } else if (st === 'unavailable') {
    fishHtml = `<span class="clip-fish unrec">OCR 미설치</span>`;
    measureHtml = `<span class="clip-measure">${measureCell('무게', null)}${measureCell('길이', null)}</span>`;
  } else if (st === 'failed') {
    fishHtml = `<span class="clip-fish unrec">인식 실패</span>`;
    measureHtml = `<span class="clip-measure">${measureCell('무게', null)}${measureCell('길이', null)}</span>`;
  } else {
    const f = r.fish || '';
    fishHtml = f
      ? `<span class="clip-fish${r.fishSnapped ? ' snapped' : ''}" title="${esc(r.fishSnapped ? `OCR 원문: ${r.fishRaw || ''}` : f)}">${esc(f)}</span>`
      : `<span class="clip-fish unrec" title="${esc(r.ocrText || '')}">어종 미인식</span>`;
    measureHtml = `<span class="clip-measure">${measureCell('무게', fmtWeightShort(r.weightG))}${measureCell('길이', fmtLengthShort(r.lengthCm))}</span>`;
  }
  const tip = `#${num} · ${dateOf(r.capturedAt)} ${timeTxt}${r.fileName ? ' · ' + r.fileName : ''} · ${srcLabel(r)}`;
  const player = String(r.playerName || '').trim();
  const coordTxt = coordText(r.x, r.y);
  const playerHtml = `<span class="clip-player" title="플레이어 닉네임">👤 ${esc(player || '—')}</span>`;
  const coordHtml = `<span class="clip-coord${coordTxt ? '' : ' none'}" title="RF4 HUD 좌표 (X:Y)${coordTxt ? ' — 지도에 핀으로 표시됩니다' : ''}">📍 ${esc(coordTxt || '—')}</span>`;
  const gradeHtml = gradePillsHtml(r);
  const silverSpan = silverHtml(r);
  // v1.3.9 ✏️ 직접 수정한 조과 표시 — manualEdited
  const editedHtml = r.manualEdited ? `<span class="clip-edited" title="직접 수정한 조과 (manualEdited)">✏️ 수정</span>` : '';
  // 메모장 행은 글자만 깔끔하게: #번호 · 잡은 시간 · 플레이 시간 · 👤 닉네임 · 어종 · 무게 · 길이 · 등급 · 🥈 예상 은화 · 📍 좌표 + 📷 · ✕
  // (스냅 이미지는 디스크에 그대로 저장되고, 📷 버튼이나 행을 누르면 크게 볼 수 있다)
  return `<article class="clip-row" data-id="${esc(r.id)}" title="${esc(tip)}" tabindex="0">
    <span class="clip-num">#${num}</span>
    <div class="clip-times">
      <span class="clip-time"><b>잡은</b><span class="mono">${esc(timeTxt)}</span></span>
      <span class="clip-play"><b>플레이</b><span class="mono">${esc(playTxt)}</span></span>
    </div>
    <div class="clip-info">
      <div class="clip-line1">${fishHtml}${measureHtml}${gradeHtml}${silverSpan}${editedHtml}</div>
      <div class="clip-line2">${playerHtml}${coordHtml}</div>
    </div>
    <button type="button" class="icon-btn clip-edit" data-act="edit" title="어종·무게·길이·수역 직접 수정" aria-label="조과 #${num} 직접 수정">✏️</button>
    <button type="button" class="icon-btn clip-open" data-act="view" title="스냅 이미지 보기" aria-label="조과 스냅 #${num} 크게 보기">📷</button>
    <button type="button" class="icon-btn danger clip-del" data-act="del" title="이 스냅 삭제" aria-label="스냅 #${num} 삭제">✕</button>
  </article>`;
}

/* ---------- v1.5.5 📅 날짜 구분선 · 하루마다 #1 로 초기화 ---------- */
const NOTEPAD_UNKNOWN_DATE = '날짜 미상';

function notepadDateKeyOf(r) {
  const ms = r && r.capturedAt;
  if (ms == null || ms === '') return NOTEPAD_UNKNOWN_DATE;
  return dateOf(ms) || NOTEPAD_UNKNOWN_DATE;
}

/* 오늘 · 어제면 ‘(오늘)’ · ‘(어제)’ 를 붙이기 위한 이름 */
function notepadDateRelOf(dateKey) {
  if (!dateKey || dateKey === NOTEPAD_UNKNOWN_DATE) return '';
  const now = new Date();
  if (dateKey === dateOf(now.getTime())) return '오늘';
  const yest = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  if (dateKey === dateOf(yest.getTime())) return '어제';
  return '';
}

function notepadTsOf(r) {
  const ms = r && r.capturedAt;
  if (ms == null || ms === '') return NaN;
  const v = Number(ms);
  if (Number.isFinite(v)) return v;
  const t = Date.parse(String(ms));
  return Number.isFinite(t) ? t : NaN;
}

/* 최신순(recs[0] = 가장 최신) 기록을 날짜별로 묶는다.
   날짜 묶음은 최신 날짜가 먼저 오고, 날짜가 없거나 잘못된 기록은 ‘날짜 미상’ 한 묶음으로 맨 아래에 모인다.
   하루 안에서도 잡은 시각 기준 최신순으로 놓고, 그날 가장 오래된 조과가 #1 · 가장 최신 조과가 #count 가 된다. */
function groupRecordsByDate(recs) {
  const byKey = new Map();
  (Array.isArray(recs) ? recs : []).forEach((r) => {
    const key = notepadDateKeyOf(r);
    let g = byKey.get(key);
    if (!g) { g = { key, recs: [] }; byKey.set(key, g); }
    g.recs.push(r);
  });
  const groups = Array.from(byKey.values()).sort((a, b) => {
    if (a.key === NOTEPAD_UNKNOWN_DATE) return 1;
    if (b.key === NOTEPAD_UNKNOWN_DATE) return -1;
    return a.key < b.key ? 1 : a.key > b.key ? -1 : 0;
  });
  return groups.map((g) => {
    const items = g.recs.slice();
    if (g.key !== NOTEPAD_UNKNOWN_DATE) {
      items.sort((a, b) => {
        const ta = notepadTsOf(a), tb = notepadTsOf(b);
        if (!Number.isFinite(ta) || !Number.isFinite(tb)) return 0;
        return tb - ta;
      });
    }
    const count = items.length;
    return { key: g.key, count, items: items.map((r, i) => ({ r, num: count - i })) };
  });
}

/* 하루 안에서의 #번호 — 메모장 행 · 크게 보기 · 직접 수정 창이 같은 번호를 쓴다 */
function dailyNumOfRecord(recs, idx) {
  const list = Array.isArray(recs) ? recs : [];
  const r = list[idx];
  if (!r) return 0;
  const key = notepadDateKeyOf(r);
  const g = groupRecordsByDate(list).find((x) => x.key === key);
  if (!g) return 0;
  const pos = g.items.findIndex((it) => it.r === r || (it.r && r.id != null && it.r.id === r.id));
  return pos < 0 ? 0 : g.items[pos].num;
}

function notepadDateDividerHtml(key, count) {
  const unknown = !key || key === NOTEPAD_UNKNOWN_DATE;
  const rel = notepadDateRelOf(key);
  const cls = 'clip-date-divider' + (unknown ? ' unknown' : '') + (rel === '오늘' ? ' today' : '');
  const label = unknown
    ? '📅 날짜 미상'
    : `📅 ${esc(key)}` + (rel ? ` <em class="clip-date-rel">(${esc(rel)})</em>` : '');
  return `<div class="${cls}" data-date="${esc(key || NOTEPAD_UNKNOWN_DATE)}" role="separator">` +
    `<span class="clip-date-label">${label}</span>` +
    `<span class="clip-date-count"> · ${count}마리</span></div>`;
}

/* ---------- v1.5.6 🏆 오늘 트로피 전시 ----------
   조과 메모장 헤더의 🧹 이 수역 비우기 오른쪽에 오늘(로컬 날짜) 잡은 트로피 등급만 최신순으로 전시한다.
   - 🏆 트로피(trophy) · 👑 슈퍼트로피(super_trophy) · 💎 희귀(rare) 만 포함, 평범한 ✓ 가치있음(valuable)은 제외
   - 자정이 지나 날짜가 바뀌면 자동으로 비워진다 (onState 의 날짜 변경 감지 + dateOf(capturedAt) === 오늘)
   - 배지를 누르면 openClip(id) 로 그 스냅을 바로 크게 본다 (툴팁에 하루 안 번호·어종·무게·길이·시각·좌표) */
const TROPHY_SHELF_GRADES = ['trophy', 'super_trophy', 'rare'];
const TROPHY_SHELF_META = {
  trophy: { icon: '🏆', cls: 'ts-trophy', label: '트로피' },
  super_trophy: { icon: '👑', cls: 'ts-super', label: '슈퍼트로피' },
  rare: { icon: '💎', cls: 'ts-rare', label: '희귀' },   // v1.5.7: ‘레어 트로피’ 파란 배지도 rare 로 전시된다
};

function trophyShelfGradesOf(r) {
  return gradeTokens(r && r.grade).filter((t) => TROPHY_SHELF_GRADES.includes(t));
}

/* 한 줄 전시용 짧은 무게 — 1kg 미만은 g, 그 이상은 1~2자리 kg (예: 134g · 1.8kg · 18.5kg) */
function trophyShelfWeightShort(g) {
  if (g == null || !Number.isFinite(+g) || +g <= 0) return '';
  const v = +g;
  if (v >= 1000) {
    const dec = v >= 10000 ? 1 : 2;
    return `${Number((v / 1000).toFixed(dec))}kg`;
  }
  return `${Math.round(v)}g`;
}

function trophyShelfFishLabel(r) {
  const f = String((r && r.fish) || '').trim();
  if (f) return f;
  const st = r && r.ocrStatus;
  if (st === 'pending') return '인식 중…';
  if (st === 'unavailable') return 'OCR 미설치';
  if (st === 'failed') return '인식 실패';
  return '어종 미인식';
}

/* 오늘(로컬) 잡은 트로피 기록만 — 최신순(recs 순서와 무관하게 잡은 시각 내림차순) */
function todayTrophyRecords(recs) {
  const todayKey = dateOf(Date.now());
  const out = [];
  (Array.isArray(recs) ? recs : []).forEach((r, idx) => {
    if (!r || dateOf(r.capturedAt) !== todayKey) return;
    const grades = trophyShelfGradesOf(r);
    if (!grades.length) return;
    // GRADE_ORDER(trophy < super_trophy < rare) 중 가장 높은 배지를 대표 아이콘으로 쓴다
    out.push({ r, idx, grade: grades[grades.length - 1] });
  });
  out.sort((a, b) => {
    const ta = notepadTsOf(a.r), tb = notepadTsOf(b.r);
    const fa = Number.isFinite(ta) ? ta : -Infinity;
    const fb = Number.isFinite(tb) ? tb : -Infinity;
    if (fa !== fb) return fb - fa;
    return a.idx - b.idx;
  });
  return out;
}

function trophyShelfTooltipOf(r, num) {
  const weight = fmtWeightLong(r && r.weightG);
  const length = (r && r.lengthCm != null && Number.isFinite(+r.lengthCm)) ? fmtLengthShort(r.lengthCm) : '—';
  const coord = coordText(r && r.x, r && r.y) || '—';
  return `#${num} · ${trophyShelfFishLabel(r)} · 무게 ${weight} · 길이 ${length} · 잡은 시각 ${clockSecOf(r && r.capturedAt)} · 좌표 ${coord}`;
}

function renderTodayTrophyShelf() {
  if (!els.todayTrophyShelf) return;
  const s = APP.state;
  const recs = (s && s.records) || [];
  APP.notepadDaySig = dateOf(Date.now());
  const items = todayTrophyRecords(recs);
  if (!items.length) {
    els.todayTrophyShelf.innerHTML = `<span class="today-trophy-empty" title="오늘 잡은 트로피가 아직 없어요 — 🏆 트로피 · 👑 슈퍼트로피 · 💎 희귀 어종을 잡으면 여기에 전시됩니다 (자정에 초기화)">🏆 오늘 트로피 아직 없음</span>`;
    return;
  }
  const chips = items.map(({ r, idx, grade }) => {
    const meta = TROPHY_SHELF_META[grade];
    const num = dailyNumOfRecord(recs, idx);
    const fish = trophyShelfFishLabel(r);
    const wShort = trophyShelfWeightShort(r.weightG);
    const tip = trophyShelfTooltipOf(r, num);
    const aria = `${meta.label} ${fish}${wShort ? ' ' + wShort : ''} — 스냅 크게 보기`;
    return `<button type="button" class="today-trophy-chip ${meta.cls}" data-id="${esc(r.id)}" data-grade="${esc(grade)}" title="${esc(tip)}" aria-label="${esc(aria)}">` +
      `<span class="tt-ico" aria-hidden="true">${meta.icon}</span> <span class="tt-fish">${esc(fish)}</span>` +
      (wShort ? ` <span class="tt-weight">${esc(wShort)}</span>` : '') + `</button>`;
  }).join('');
  els.todayTrophyShelf.innerHTML = `<span class="today-trophy-count" title="오늘 잡은 트로피 ${items.length}마리 — 자정이 지나면 자동으로 초기화됩니다">` +
    `<span class="tt-ico" aria-hidden="true">🏆</span> 오늘 트로피 <b>${items.length}</b></span>` + chips;
}

function renderNotepad() {
  const s = APP.state; if (!s || !els.clipList) return;
  const recs = s.records || [];
  // v1.5.5 📅 날짜 구분선을 넣고 하루마다 #1부터 다시 센다 (recs[0] 이 가장 최신)
  const groups = groupRecordsByDate(recs);
  APP.notepadDaySig = dateOf(Date.now());
  els.clipList.innerHTML = groups.map((g) =>
    notepadDateDividerHtml(g.key, g.count) + g.items.map((it) => clipRowHtml(it.r, it.num)).join('')
  ).join('');
  // v1.5.6 🏆 오늘 트로피 전시도 메모장과 같은 날짜 기준으로 함께 갱신
  renderTodayTrophyShelf();
}

function updateClipRowInPlace() {
  // OCR이 끝난 행만 조용히 다시 그려 스크롤 위치를 유지한다
  const s = APP.state; if (!s || !els.clipList) return;
  const recs = s.records || [];
  const groups = groupRecordsByDate(recs);
  const prev = els.clipList.querySelectorAll('.clip-row');
  const divs = els.clipList.querySelectorAll('.clip-date-divider');
  // v1.5.5 📅 행 수 · 날짜 묶음(구분선 날짜와 순서 · 그날 행 순서)이 바뀌었으면 전체를 다시 그린다
  const domOrder = [];
  Array.from(els.clipList.children).forEach((el) => {
    if (el.classList.contains('clip-date-divider')) domOrder.push('D:' + (el.dataset.date || ''));
    else if (el.classList.contains('clip-row')) domOrder.push('R:' + (el.dataset.id || ''));
  });
  const freshOrder = [];
  groups.forEach((g) => {
    freshOrder.push('D:' + g.key);
    g.items.forEach((it) => freshOrder.push('R:' + (it.r && it.r.id != null ? it.r.id : '')));
  });
  if (prev.length !== recs.length || divs.length !== groups.length || domOrder.length !== freshOrder.length ||
      domOrder.some((k, i) => k !== freshOrder[i])) { renderNotepad(); return; }
  let i = -1;
  groups.forEach((g, gi) => {
    const d = divs[gi];
    if (d) {
      const tmpD = document.createElement('div');
      tmpD.innerHTML = notepadDateDividerHtml(g.key, g.count);
      const freshD = tmpD.firstElementChild;
      if (freshD && d.outerHTML !== freshD.outerHTML) d.replaceWith(freshD);
    }
    g.items.forEach((it) => {
      i++;
      const r = it.r;
      const el = prev[i];
      if (!el || el.dataset.id !== r.id) return;
      const tmp = document.createElement('div');
      tmp.innerHTML = clipRowHtml(r, it.num);
      const fresh = tmp.firstElementChild;
      const oldNum = el.querySelector('.clip-num');
      const freshNum = fresh.querySelector('.clip-num');
      if (oldNum && freshNum && oldNum.outerHTML !== freshNum.outerHTML) oldNum.replaceWith(freshNum);
      const oldLine1 = el.querySelector('.clip-line1');
      const freshLine1 = fresh.querySelector('.clip-line1');
      if (oldLine1 && freshLine1 && oldLine1.outerHTML !== freshLine1.outerHTML) oldLine1.replaceWith(freshLine1);
      const oldLine2 = el.querySelector('.clip-line2');
      const freshLine2 = fresh.querySelector('.clip-line2');
      if (oldLine2 && freshLine2 && oldLine2.outerHTML !== freshLine2.outerHTML) oldLine2.replaceWith(freshLine2);
      if (el.title !== fresh.title) el.title = fresh.title;
    });
  });
  APP.notepadDaySig = dateOf(Date.now());
  // v1.5.6 🏆 OCR 완료·직접 수정으로 행 내용만 바뀌어도 오늘 트로피 전시를 함께 맞춘다
  renderTodayTrophyShelf();
}

/* --------------------------------------------------------------------------
   5) 스냅 크게 보기 · 삭제
   -------------------------------------------------------------------------- */
function findRecord(id) {
  const s = APP.state; if (!s) return null;
  return (s.records || []).find((r) => r.id === id) || null;
}

function openClip(id) {
  const s = APP.state; if (!s) return;
  const idx = (s.records || []).findIndex((r) => r.id === id);
  if (idx < 0) return;
  const r = s.records[idx];
  // v1.5.5 📅 메모장 행과 같은 하루 안 번호 (#1 은 그날 가장 오래된 조과)
  const num = dailyNumOfRecord(s.records, idx);
  APP.selectedClipId = id;
  els.clipDlgTitle.textContent = `#${num} · ${r.fish || (r.ocrStatus === 'pending' ? 'OCR 인식 중…' : '어종 미인식')}`;
  els.clipDlgSub.textContent = `${dateOf(r.capturedAt)} ${clockSecOf(r.capturedAt)} · 플레이 ${r.playTimeSec != null ? fmtPlayTime(r.playTimeSec) : '—'} · ${srcLabel(r)}`;
  els.clipDlgImg.src = r.clipUrl;
  els.clipDlgImg.alt = `조과 스냅 #${num}`;
  const ocrTxt = r.ocrStatus === 'done'
    ? `OCR ${r.ocrMs != null ? r.ocrMs + 'ms' : ''} · “${r.ocrText || ''}”`
    : (r.ocrStatus === 'unavailable' ? 'OCR 미설치 — 이미지만 저장됨' : r.ocrStatus === 'failed' ? 'OCR 인식 실패' : 'OCR 인식 중…');
  els.clipDlgMeta.innerHTML =
    `<span><b>어종</b>${esc(r.fish || '—')}${r.fishSnapped ? ` <small class="muted">(보정: “${esc(r.fishRaw)}”)</small>` : ''}</span>` +
    `<span><b>등급</b>${gradePillsHtml(r) || '—'}</span>` +
    `<span><b>예상 은화</b>${fmtSilver(r.silverEst) != null ? `<span class="clip-silver"><i class="silver-coin" aria-hidden="true"></i>~${esc(fmtSilver(r.silverEst))} 은화</span> <small class="muted">(근사치)</small>` : '—'}</span>` +
    `<span><b>무게</b>${esc(fmtWeightLong(r.weightG))}</span>` +
    `<span><b>길이</b>${r.lengthCm != null ? esc(fmtLengthShort(r.lengthCm)) : '—'}</span>` +
    `<span><b>닉네임</b>${esc(r.playerName || '—')}</span>` +
    `<span><b>좌표</b>${coordText(r.x, r.y) ? `📍 ${esc(coordText(r.x, r.y))}` : '—'}</span>` +
    `<span><b>수역</b>${esc(r.waterbodyName || r.waterbody || '—')}</span>` +
    (r.fileName ? `<span><b>파일</b>${esc(r.fileName)}</span>` : '') +
    `<span><b>스냅</b>${r.clipW || '—'}×${r.clipH || '—'}${r.clipTight ? ' (타이트 크롭)' : ''}</span>` +
    `<span class="ocr-raw">${esc(ocrTxt)}</span>`;
  if (els.clipDlg && !els.clipDlg.open) els.clipDlg.showModal();
}

async function deleteClip(id) {
  const res = await api('/api/record/delete', { id });
  if (!res.ok) toast('스냅을 삭제하지 못했습니다.', 'err');
  if (APP.selectedClipId === id && els.clipDlg.open) els.clipDlg.close();
  await pollState();
}

/* --------------------------------------------------------------------------
   5.5) v1.3.9 ✏️ 조과 직접 수정 · 오인식 자동 학습
   -------------------------------------------------------------------------- */
const EDIT_PLACEHOLDER_RE = /^(?:미상|어종\s*미인식|인식\s*실패|인식\s*중|unknown|none|-)?$/i;

function isPlaceholderFish(name) {
  const s = String(name == null ? '' : name).trim();
  return EDIT_PLACEHOLDER_RE.test(s);
}

async function loadSpeciesList(force) {
  if (APP.species && !force) return APP.species;
  try {
    const res = await fetch('/api/species', { cache: 'no-store' });
    const obj = await res.json();
    if (obj && obj.ok && Array.isArray(obj.species)) {
      APP.species = obj.species;
      if (els.speciesList) {
        els.speciesList.innerHTML = obj.species.map((n) => `<option value="${esc(n)}"></option>`).join('');
      }
    }
  } catch (e) { /* 자동완성 목록은 없어도 수정은 그대로 동작 */ }
  return APP.species;
}

function openEditCatch(id) {
  const s = APP.state; if (!s) return;
  const idx = (s.records || []).findIndex((r) => r.id === id);
  if (idx < 0) return;
  const r = s.records[idx];
  // v1.5.5 📅 메모장 행과 같은 하루 안 번호
  const num = dailyNumOfRecord(s.records, idx);
  APP.editCatchId = id;
  loadSpeciesList(false);
  if (els.editCatchTitle) els.editCatchTitle.textContent = `✏️ 조과 직접 수정 · #${num}`;
  if (els.editCatchSub) els.editCatchSub.textContent = `${dateOf(r.capturedAt)} ${clockSecOf(r.capturedAt)} · ${srcLabel(r)}${r.playerName ? ' · 👤 ' + r.playerName : ''}`;
  if (els.editSnapWrap && els.editSnapImg) {
    if (r.clipUrl) {
      els.editSnapWrap.hidden = false;
      els.editSnapImg.src = r.clipUrl;
      els.editSnapImg.alt = `조과 스냅 #${num} 미리보기`;
    } else {
      els.editSnapWrap.hidden = true;
      els.editSnapImg.removeAttribute('src');
    }
  }
  if (els.editFish) els.editFish.value = r.fish || '';
  if (els.editWeight) els.editWeight.value = r.weightG != null ? String(r.weightG) : '';
  if (els.editLength) els.editLength.value = r.lengthCm != null ? String(r.lengthCm) : '';
  if (els.editWaterbody) {
    const wbs = Array.isArray(s.waterbodies) ? s.waterbodies : [];
    const sig = wbs.map((w) => `${w.id}:${w.ko}`).join(',');
    if (els.editWaterbody.dataset.sig !== sig) {
      els.editWaterbody.dataset.sig = sig;
      els.editWaterbody.innerHTML = wbs.map((w) => `<option value="${esc(w.id)}">${esc(w.ko)}</option>`).join('');
    }
    els.editWaterbody.value = r.waterbody || (s.settings && s.settings.mapId) || '';
  }
  const raw = String(r.ocrRawFish || r.fishRaw || '').trim();
  if (els.editFishHint) {
    els.editFishHint.textContent = raw && !isPlaceholderFish(raw)
      ? `OCR 원문: “${raw}”`
      : 'OCR 원문이 없거나 ‘미상’이라 자동 학습은 하지 않습니다.';
  }
  if (els.editAliasNote) {
    if (raw && !isPlaceholderFish(raw)) {
      els.editAliasNote.hidden = false;
      els.editAliasNote.textContent = `💡 저장하면 ‘${raw}’ 오인식도 자동 학습되어 다음부턴 자동으로 고쳐집니다.`;
    } else {
      els.editAliasNote.hidden = true;
      els.editAliasNote.textContent = '';
    }
  }
  if (els.editCatchDlg && !els.editCatchDlg.open) els.editCatchDlg.showModal();
  if (els.editFish) { try { els.editFish.focus(); } catch (e) {} }
}

async function saveEditCatch() {
  const id = APP.editCatchId;
  if (!id) return;
  const patch = {};
  if (els.editFish) patch.fish = els.editFish.value.trim();
  if (els.editWeight) {
    const v = els.editWeight.value.trim();
    patch.weightG = v === '' ? null : Number(v);
    if (patch.weightG !== null && !Number.isFinite(patch.weightG)) { toast('무게는 숫자(g)로 입력하세요.', 'warn'); return; }
  }
  if (els.editLength) {
    const v = els.editLength.value.trim();
    patch.lengthCm = v === '' ? null : Number(v);
    if (patch.lengthCm !== null && !Number.isFinite(patch.lengthCm)) { toast('길이는 숫자(cm)로 입력하세요.', 'warn'); return; }
  }
  if (els.editWaterbody && els.editWaterbody.value) patch.waterbody = els.editWaterbody.value;
  if (els.editCatchSave) els.editCatchSave.disabled = true;
  try {
    const res = await api(`/api/records/${encodeURIComponent(id)}/edit`, patch);
    if (!res.ok) { toast(res.error || '조과를 수정하지 못했습니다.', 'err', 5000); return; }
    if (els.editCatchDlg && els.editCatchDlg.open) els.editCatchDlg.close();
    APP.editCatchId = null;
    const learned = res.learnedAlias;
    toast(learned && learned.from && learned.to
      ? `✏️ 조과를 수정했습니다 · ‘${learned.from}’ 오인식도 자동 학습했습니다.`
      : '✏️ 조과를 수정했습니다.', 'ok', 4000);
    await pollState();
  } finally {
    if (els.editCatchSave) els.editCatchSave.disabled = false;
  }
}

function askConfirm(msg, onOk) {
  if (!els.confirmDlg) { if (window.confirm(msg)) onOk(); return; }
  els.confirmMsg.textContent = msg;
  const ok = () => { els.confirmOk.removeEventListener('click', ok); els.confirmCancel.removeEventListener('click', cancel); els.confirmDlg.close(); onOk(); };
  const cancel = () => { els.confirmOk.removeEventListener('click', ok); els.confirmCancel.removeEventListener('click', cancel); els.confirmDlg.close(); };
  els.confirmOk.addEventListener('click', ok);
  els.confirmCancel.addEventListener('click', cancel);
  if (!els.confirmDlg.open) els.confirmDlg.showModal();
}

/* --------------------------------------------------------------------------
   6) 실시간 조과 요약 리포트 (모델 · HTML · 차트)
   -------------------------------------------------------------------------- */
/* v1.3.3 ⏰ 4시간 단위 6개 시간대 버킷 — 잡은 시간(rec.capturedAt)의 시(hour) 기준
   00~04시 · 04~08시 · 08~12시 · 12~16시 · 16~20시 · 20~24시 */
const REPORT_BUCKETS = Array.from({ length: 6 }, (_, i) => ({
  key: `q${i}`, idx: i, start: i * 4, end: i * 4 + 4,
  label: `${pad2(i * 4)}~${pad2(i * 4 + 4)}시`, short: `${pad2(i * 4)}~${pad2(i * 4 + 4)}`,
}));
const REPORT_FONT = '"Gowun Dodum","Jua","Malgun Gothic","Apple SD Gothic Neo","Segoe UI",system-ui,sans-serif';
const REPORT_FONT_CUTE = '"Jua","Gowun Dodum","Malgun Gothic","Apple SD Gothic Neo","Segoe UI",system-ui,sans-serif';
/* v1.3.1 🐾 다꾸 리포트 팔레트 — 캐러멜/복숭아/버터/핑크/민트 파스텔 */
const REPORT_COLOR = {
  banner: '#b45309', bannerTo: '#e08a2e', infoBg: '#fbf1e2', infoLine: '#ecdcc6', infoInk: '#6b5a4a',
  kpiBg: '#f8f0e3', kpiLine: '#eadac4', kpiLabel: '#8a7663', kpiValue: '#3a2a1d',
  secTitle: '#a9490a', secRule: '#e2c8a4', chartTitle: '#6b4a2f', chartBox: '#ecd3b0',
  headBg: '#d97706', headInk: '#fffaf2', rowEven: '#fffdf8', rowOdd: '#fdf5e8', rowLine: '#e9d6ba',
  totalBg: '#fdeccf', totalLine: '#e2c296', ink: '#2b211a', inkMute: '#8a7663',
  bar: '#f59e0b', bar2: '#fb923c', pink: '#f472b6', mint: '#34d399', sky: '#60a5fa', lav: '#a78bfa',
  line: '#14b8a6', grid: '#f0dfc6', axis: '#d9bd97',
  paper: '#fffdf8', stampRing: '#fff3df', stampLabelBg: '#fffaf2', stampLabelLine: '#f0cf9f', stampLabel: '#a9490a',
  silverText: '#475569', silverTextMute: '#64748b', silverCoinHi: '#f8fafc', silverCoinMid: '#cbd5e1', silverCoinLo: '#94a3b8', silverCoinBorder: '#64748b',
};
/* KPI 스티커 카드 6종 파스텔 그라데이션 (위→아래) */
const KPI_PASTEL = [
  ['#fff8e0', '#ffe9b0'], ['#fff2e6', '#ffdcc2'], ['#ffeef4', '#ffd6e4'],
  ['#e9f9ef', '#cdf0dd'], ['#f1ecfc', '#ded4fa'], ['#f4f7fb', '#d9e2ee'],
];
const RP_LAYOUT = {
  W: 1000, M: 16, BANNER_H: 88, INFO_H: 30, KPI_GAP: 14, KPI_H: 64, KPI_GAP_X: 6,
  SEC_GAP: 20, SEC_TITLE_H: 38, HEAD_ROW_H: 26, ROW_H: 23, TOTAL_ROW_H: 27,
  CHART_GAP: 14, BOTTOM: 20,
};

function reportBucketHour(rec) {
  if (!rec) return null;
  const v = rec.capturedAt;
  if (v == null || v === '') return null;   // new Date(null) 이 1970년으로 읽히지 않게 먼저 차단
  const d = new Date(v);
  if (isNaN(d) || d.getTime() <= 0) return null;
  const h = d.getHours();
  return (h >= 0 && h <= 23) ? h : null;
}
function reportBucketIndex(rec) {
  const h = reportBucketHour(rec);
  return h == null ? null : Math.floor(h / 4);
}
function reportBucketKey(rec) {
  const i = reportBucketIndex(rec);
  return i == null ? null : `q${i}`;
}

function reportMeta() {
  const s = APP.state || {};
  const st = s.settings || {};
  const now = Date.now();
  return {
    date: dateOf(now),
    water: st.waterbody || '수역 미지정',
    dateKo: dateKoOf(now),
  };
}

function reportTitleText(meta) {
  meta = meta || {};
  const d = reportDateKoFrom(meta.date);
  return [d, meta.water, '조과 요약'].filter((s) => s && String(s).trim()).join(' ');
}
function reportDateKoFrom(dateStr) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dateStr || ''));
  if (!m) return dateKoOf(Date.now());
  return `${+m[1]}년 ${+m[2]}월 ${+m[3]}일`;
}
function reportInfoText(model) {
  const m = model.meta || {};
  const k = model.kpi || {};
  return `출조 정보: ${m.water || '수역 미지정'} | 총 ${fmtInt(k.total)}마리` +
    (k.totalW != null ? ` · 총 무게 ${fmtInt(k.totalW)} g` : '') +
    ` · OCR 자동 인식 (Windows 내장 OCR)`;
}

function buildReportModel(records, meta, todaySilver) {
  const list = (records || []).filter(Boolean);
  const total = list.length;
  let totalW = 0, withW = 0, maxW = null;
  const spMap = new Map();
  const timeMap = new Map();
  let totalSilver = 0, withSilver = 0;
  for (const b of REPORT_BUCKETS) timeMap.set(b.key, { label: b.label, short: b.short, idx: b.idx, start: b.start, end: b.end, count: 0, wSum: 0, wCount: 0, maxW: null });
  const unknown = { label: '미기록', short: null, idx: null, start: null, end: null, count: 0, wSum: 0, wCount: 0, maxW: null };
  for (const r of list) {
    const wv = r.weightG != null ? +r.weightG : NaN;
    const hasW = Number.isFinite(wv) && wv > 0;
    if (hasW) { totalW += wv; withW++; if (maxW == null || wv > maxW) maxW = wv; }
    const sv = r.silverEst != null ? +r.silverEst : NaN;
    if (Number.isFinite(sv) && sv > 0) { totalSilver += sv; withSilver++; }
    const fish = String(r.fish || '').trim() || '미인식';
    let sp = spMap.get(fish);
    if (!sp) { sp = { label: fish, count: 0, wSum: 0, wCount: 0, maxW: null }; spMap.set(fish, sp); }
    sp.count++;
    if (hasW) { sp.wSum += wv; sp.wCount++; if (sp.maxW == null || wv > sp.maxW) sp.maxW = wv; }
    const bk = reportBucketKey(r);
    const tb = bk ? timeMap.get(bk) : unknown;
    tb.count++;
    if (hasW) { tb.wSum += wv; tb.wCount++; if (tb.maxW == null || wv > tb.maxW) tb.maxW = wv; }
  }
  const finish = (o) => ({ ...o, pct: total ? (o.count / total * 100) : null, avgW: o.wCount ? (o.wSum / o.wCount) : null });
  const speciesRows = [...spMap.values()]
    .sort((a, b) => (b.count - a.count) || (b.wSum - a.wSum) || String(a.label).localeCompare(String(b.label), 'ko'))
    .map(finish);
  const timeRows = REPORT_BUCKETS.map((b) => timeMap.get(b.key)).map(finish);
  /* v1.3.3 ⏰ 시간을 읽을 수 없는 조과는 4시간 막대와 분리해 '미기록'으로 따로 집계 */
  const timeUnknown = unknown.count > 0 ? finish(unknown) : null;
  const totalRow = finish({ label: '합계 / 전체', count: total, wSum: totalW, wCount: withW, maxW });
  const speciesCount = new Set(list.map((r) => String(r.fish || '').trim() || '미인식')).size;
  return {
    meta: { ...(meta || {}) },
    total, withW, hasWeight: withW > 0,
    kpi: { total, totalW: withW ? totalW : null, avgW: withW ? totalW / withW : null, maxW, speciesCount,
           silverEst: withSilver ? totalSilver : null, withSilver,
           /* v1.4.9 🥈 오늘 은화 = 실제 판매 은화 합계(amount) · 오늘 조과 예상 은화(estimated) 를 항상 함께 보관 */
           todaySilver: {
             amount: Number((todaySilver || {}).amount) || 0,
             estimated: Number((todaySilver || {}).estimated) || 0,
             hasActual: !!(todaySilver || {}).hasActual,
           } },
    speciesRows, speciesTotal: totalRow,
    timeRows, timeUnknown, timeTotal: totalRow,
    maxSpeciesCount: speciesRows.reduce((m, r) => Math.max(m, r.count), 0),
    maxTimeCount: timeRows.reduce((m, r) => Math.max(m, r.count), 0),
    maxTimeW: timeRows.reduce((m, r) => Math.max(m, r.wSum), 0),
  };
}

/* v1.4.9 🥈 실제 판매 은화와 예상 은화를 함께 보여 주는 카드 보조 문구 */
function silverAsideText(actual, estimated) {
  const a = Number.isFinite(+actual) ? +actual : 0;
  const e = Number.isFinite(+estimated) ? +estimated : 0;
  if (a > 0 && e > 0) return `판매 기록 · 예상 ~${fmtSilverNum(e)}`;
  if (a > 0) return '판매 기록';
  if (e > 0) return `예상 ~${fmtSilverNum(e)}`;
  return '판매 없음';
}

function reportTodaySilverTitle(model) {
  const t = (model && model.kpi && model.kpi.todaySilver) || { amount: 0, estimated: 0 };
  const a = +t.amount || 0, e = +t.estimated || 0;
  const parts = [];
  if (a > 0) parts.push(`오늘 실제 판매 은화 합계 ${fmtSilverNum(a)} 은화`);
  if (e > 0) parts.push(`오늘 조과 예상 은화 ~${fmtSilverNum(e)} 은화 (근사치)`);
  return parts.length ? parts.join(' · ') : '오늘 기록된 실제 판매 은화와 예상 은화가 없습니다';
}

function reportKpiItems(model) {
  const k = model.kpi;
  const t = k.todaySilver || { amount: 0, estimated: 0 };
  return [
    { label: '오늘 은화', num: fmtSilverNum(t.amount), unit: '은화', today: true,
      sub: silverAsideText(t.amount, t.estimated) },
    { label: '총 마릿수', num: fmtInt(k.total), unit: '마리' },
    { label: '총 무게', num: k.totalW != null ? fmtInt(k.totalW) : null, unit: 'g' },
    { label: '평균 무게', num: k.avgW != null ? fmtInt(k.avgW) : null, unit: 'g' },
    { label: '최대어 무게', num: k.maxW != null ? fmtInt(k.maxW) : null, unit: 'g' },
    { label: '어종 수', num: fmtInt(k.speciesCount), unit: '종' },
    { label: '총 예상 은화', num: k.silverEst != null ? '~' + fmtInt(k.silverEst) : null, unit: '은화', silver: true },
  ];
}

function reportChartBoxHeight(model) {
  const rows = Math.max(1, model && model.speciesRows ? model.speciesRows.length : 0);
  return Math.max(300, Math.min(600, rows * 22 + 80));
}

function renderReport() {
  const s = APP.state; if (!s || !els.reportPaper) return;
  const meta = reportMeta();
  const model = buildReportModel(s.records || [], meta, todaySilverInfo());
  APP.reportModel = model;
  const kpiHtml = reportKpiItems(model).map((it) =>
    `<div class="rp-kpi${it.today ? ' rp-kpi-today' : ''}${it.silver ? ' rp-kpi-silver' : ''}"${it.today ? ` title="${esc(reportTodaySilverTitle(model))}"` : ''}><div class="rp-kpi-k">${(it.silver || it.today) ? '<i class="silver-coin" aria-hidden="true"></i>' : ''}${esc(it.label)}</div><div class="rp-kpi-v">${it.num == null ? '—' : `${esc(it.num)} <small>${esc(it.unit)}</small>`}</div>${it.today ? `<div class="rp-kpi-sub">${esc(it.sub || '')}</div>` : ''}</div>`
  ).join('');
  const spBody = model.speciesRows.length
    ? model.speciesRows.map((r) => `<tr><td class="l" title="${esc(r.label)}">${esc(r.label)}</td><td class="r">${esc(fmtInt(r.count))}</td><td class="r">${esc(fmtPct(r.pct))}</td><td class="r">${esc(fmtGramCell(r.wCount ? r.wSum : null))}</td><td class="r">${esc(fmtGramCell(r.avgW))}</td><td class="r">${esc(fmtGramCell(r.maxW))}</td></tr>`).join('')
    : '<tr><td class="l rp-empty" colspan="6">아직 기록이 없습니다. 감시를 시작하고 낚시하면 여기에 조과가 쌓입니다.</td></tr>';
  const st = model.speciesTotal;
  const spFoot = `<tr><td class="l">합계 / 전체</td><td class="r">${esc(fmtInt(st.count))}</td><td class="r">${esc(fmtPct(st.pct))}</td><td class="r">${esc(fmtGramCell(st.wCount ? st.wSum : null))}</td><td class="r">${esc(fmtGramCell(st.avgW))}</td><td class="r">${esc(fmtGramCell(st.maxW))}</td></tr>`;
  const timeRowHtml = (r) => `<tr><td class="l">${esc(r.label)}</td><td class="r">${esc(fmtInt(r.count))}</td><td class="r">${esc(fmtPct(r.pct))}</td><td class="r">${esc(fmtGramCell(r.wCount ? r.wSum : null))}</td><td class="r">${esc(fmtGramCell(r.avgW))}</td></tr>`;
  const tBody = model.timeRows.map(timeRowHtml).join('') + (model.timeUnknown ? timeRowHtml(model.timeUnknown) : '');
  const tt = model.timeTotal;
  const tFoot = `<tr><td class="l">합계 / 전체</td><td class="r">${esc(fmtInt(tt.count))}</td><td class="r">${esc(fmtPct(tt.pct))}</td><td class="r">${esc(fmtGramCell(tt.wCount ? tt.wSum : null))}</td><td class="r">${esc(fmtGramCell(tt.avgW))}</td></tr>`;
  const speciesChartH = clamp(model.speciesRows.length * 24 + 58, 190, 420);
  els.reportPaper.innerHTML = `
    <header class="rp-head">
      <div class="rp-banner">
        <h1 id="rpTitle">${esc(reportTitleText(meta))}</h1>
        <div class="rp-stamp" aria-label="순대 에디션 스탬프"><img src="assets/sundae-trophy.png" alt="트로피를 안은 순대"><span>SUNDAE EDITION</span></div>
      </div>
      <p class="rp-info" id="rpInfo">${esc(reportInfoText(model))}</p>
    </header>
    <div class="rp-body">
      <div class="rp-kpis">${kpiHtml}</div>
      <section class="rp-sec">
        <h2 class="rp-sec-title">1. 어종별 조과 요약</h2>
        <div class="rp-table-wrap">
          <table class="rp-table rp-table-species">
            <colgroup><col style="width:36%"><col style="width:10%"><col style="width:9%"><col style="width:15%"><col style="width:15%"><col style="width:15%"></colgroup>
            <thead><tr><th class="l">어종</th><th class="r">마릿수</th><th class="r">비율</th><th class="r">총 무게 (g)</th><th class="r">평균 무게 (g)</th><th class="r">최대 무게 (g)</th></tr></thead>
            <tbody>${spBody}</tbody>
            <tfoot>${spFoot}</tfoot>
          </table>
        </div>
      </section>
      <section class="rp-sec">
        <h2 class="rp-sec-title">2. 시간대별(4시간 단위) 조과 현황</h2>
        <div class="rp-table-wrap">
          <table class="rp-table rp-table-time">
            <colgroup><col style="width:38%"><col style="width:12%"><col style="width:10%"><col style="width:20%"><col style="width:20%"></colgroup>
            <thead><tr><th class="l">시간대 (4시간 단위)</th><th class="r">마릿수</th><th class="r">비율</th><th class="r">총 무게 (g)</th><th class="r">평균 무게 (g)</th></tr></thead>
            <tbody>${tBody}</tbody>
            <tfoot>${tFoot}</tfoot>
          </table>
        </div>
      </section>
      <section class="rp-sec rp-sec-charts">
        <h2 class="rp-sec-title">3. 조과 분포 시각화</h2>
        <div class="rp-charts">
          <div class="rp-chart-box">
            <h3>어종별 조과 마릿수</h3>
            <div class="rp-canvas-wrap" style="height:${speciesChartH}px"><canvas id="repChartSpecies" role="img" aria-label="어종별 조과 마릿수 가로 막대 차트"></canvas></div>
          </div>
          <div class="rp-chart-box">
            <h3>시간대별(4시간 단위) 마릿수 및 총 무게</h3>
            <div class="rp-canvas-wrap" style="height:240px"><canvas id="repChartTime" role="img" aria-label="시간대별 00~04시~20~24시 마릿수 막대와 총 무게 선 차트"></canvas></div>
          </div>
        </div>
      </section>
    </div>`;
  updateCounts();
  drawReportCharts();
}

/* ---------- 차트 (고해상도 canvas · 외부 라이브러리 없음) ---------- */
function rpFont(weight, size) { return `${weight} ${size}px ${REPORT_FONT}`; }
function rpCuteFont(size) { return `400 ${size}px ${REPORT_FONT_CUTE}`; }
/* 파스텔 막대 색 순환 (캐러멜→복숭아→핑크→민트→하늘→라벤더) */
const RP_BAR_PALETTE = ['#f59e0b', '#fb923c', '#f472b6', '#34d399', '#60a5fa', '#a78bfa'];
function rpLighten(hex, t) {
  const h = String(hex).replace('#', '');
  const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
  const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
  const mix = (c) => Math.round(c + (255 - c) * t);
  return `rgb(${mix(r)},${mix(g)},${mix(b)})`;
}
function rpNiceNum(rough) {
  if (!(rough > 0) || !Number.isFinite(rough)) return 1;
  const pow = Math.pow(10, Math.floor(Math.log10(rough)));
  const frac = rough / pow;
  const f = frac <= 1 ? 1 : frac <= 2 ? 2 : frac <= 2.5 ? 2.5 : frac <= 5 ? 5 : 10;
  return f * pow;
}
function rpAxisTicks(maxVal, targetTicks, integer) {
  const m = (Number.isFinite(maxVal) && maxVal > 0) ? maxVal : 0;
  let step = rpNiceNum((m > 0 ? m : 1) / Math.max(1, targetTicks));
  if (integer) step = Math.max(1, Math.ceil(step));
  const max = step * Math.max(1, Math.ceil(m / step));
  const ticks = [];
  for (let i = 0; i * step <= max + step * 1e-6; i++) ticks.push(i * step);
  if (ticks.length < 2) ticks.push(max || step);
  return { ticks, max, step };
}
function rpTruncate(ctx, text, maxW) {
  const s = String(text == null ? '' : text);
  if (maxW <= 0) return '';
  if (ctx.measureText(s).width <= maxW) return s;
  let lo = 0, hi = s.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(s.slice(0, mid) + '…').width <= maxW) lo = mid; else hi = mid - 1;
  }
  return lo > 0 ? s.slice(0, lo) + '…' : '…';
}
function drawSpeciesChart(ctx, x, y, w, h, model) {
  ctx.save();
  ctx.textBaseline = 'middle';
  const rows = model.speciesRows || [];
  if (!model.total || !rows.length) {
    ctx.fillStyle = REPORT_COLOR.inkMute; ctx.font = rpFont(500, 12); ctx.textAlign = 'center';
    ctx.fillText('기록이 없습니다', x + w / 2, y + h / 2);
    ctx.restore(); return;
  }
  const n = rows.length;
  ctx.font = rpCuteFont(11);
  let maxLabel = 0;
  for (const r of rows) maxLabel = Math.max(maxLabel, ctx.measureText(String(r.label)).width);
  const labelW = Math.min(Math.max(46, maxLabel), Math.max(60, w * 0.36));
  const plotL = x + 6 + labelW + 8;
  const plotR = x + w - 26;
  const plotT = y + 6;
  const plotB = y + h - 32;
  const plotW = Math.max(24, plotR - plotL);
  const plotH = Math.max(24, plotB - plotT);
  const rowH = plotH / n;
  const maxCount = rows.reduce((m, r) => Math.max(m, r.count), 0);
  const ticksN = Math.max(2, Math.min(6, Math.floor(plotW / 44)));
  const ax = rpAxisTicks(maxCount, ticksN, true);
  // v1.3.1 🐾 파스텔 점선 그리드
  ctx.setLineDash([3, 4]); ctx.lineWidth = 1;
  ctx.font = rpFont(400, 10); ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillStyle = REPORT_COLOR.inkMute;
  for (const t of ax.ticks) {
    const tx = plotL + (t / ax.max) * plotW;
    ctx.strokeStyle = t === 0 ? REPORT_COLOR.axis : REPORT_COLOR.grid;
    ctx.beginPath(); ctx.moveTo(Math.round(tx) + 0.5, plotT); ctx.lineTo(Math.round(tx) + 0.5, plotB); ctx.stroke();
    if (t !== 0) ctx.fillText(String(Math.round(t)), tx, plotB + 5);
  }
  ctx.setLineDash([]);
  const barH = Math.max(8, Math.min(15, rowH * 0.62));
  ctx.textBaseline = 'middle';
  rows.forEach((r, i) => {
    const cy = plotT + (i + 0.5) * rowH;
    ctx.font = rpCuteFont(11.5); ctx.textAlign = 'right'; ctx.fillStyle = REPORT_COLOR.ink;
    ctx.fillText(rpTruncate(ctx, r.label, labelW), plotL - 7, cy + 0.5);
    const bw = Math.max(barH, (r.count / ax.max) * plotW);
    const col = RP_BAR_PALETTE[i % RP_BAR_PALETTE.length];
    const bg = ctx.createLinearGradient(plotL, 0, plotL + bw, 0);
    bg.addColorStop(0, col); bg.addColorStop(1, rpLighten(col, 0.35));
    ctx.save();
    ctx.shadowColor = 'rgba(120, 72, 20, .16)'; ctx.shadowBlur = 4; ctx.shadowOffsetY = 1.5;
    roundRect(ctx, plotL, cy - barH / 2, bw, barH, barH / 2);
    ctx.fillStyle = bg; ctx.fill();
    ctx.restore();
    // 반짝 하이라이트
    roundRect(ctx, plotL + 3, cy - barH / 2 + 2, Math.max(2, bw - 6), Math.max(1.5, barH * 0.26), barH * 0.13);
    ctx.fillStyle = 'rgba(255,255,255,.40)'; ctx.fill();
    ctx.font = rpFont(700, 10); ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillStyle = REPORT_COLOR.inkMute;
    ctx.fillText(String(r.count), plotL + bw + 5, cy + 0.5);
  });
  ctx.strokeStyle = REPORT_COLOR.axis; ctx.lineWidth = 1.5; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(plotL, plotB + 0.5); ctx.lineTo(plotR + 12, plotB + 0.5); ctx.stroke();
  ctx.font = rpCuteFont(11); ctx.fillStyle = REPORT_COLOR.chartTitle;
  ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  ctx.fillText('마릿수', plotL + plotW / 2, plotB + 18);
  ctx.restore();
}
function drawTimeChart(ctx, x, y, w, h, model) {
  ctx.save();
  const rows = model.timeRows || [];
  if (!model.total || !rows.length) {
    ctx.fillStyle = REPORT_COLOR.inkMute; ctx.font = rpFont(500, 12); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('기록이 없습니다', x + w / 2, y + h / 2);
    ctx.restore(); return;
  }
  const hasW = model.hasWeight && model.maxTimeW > 0;
  const unknown = (model.timeUnknown && model.timeUnknown.count > 0) ? model.timeUnknown : null;
  const compact = w < 360;
  const padL = compact ? 28 : 38, padR = hasW ? (compact ? 44 : 54) : 10;
  const padT = unknown ? 26 : 14, padB = 56;
  const plotL = x + padL, plotR = x + w - padR, plotT = y + padT, plotB = y + h - padB;
  const plotW = Math.max(30, plotR - plotL), plotH = Math.max(30, plotB - plotT);
  const maxC = rows.reduce((m, r) => Math.max(m, r.count), 0);
  const left = rpAxisTicks(maxC, 4, true);
  const right = hasW ? rpAxisTicks(model.maxTimeW, 4, false) : null;
  ctx.font = rpFont(400, compact ? 9 : 10); ctx.lineWidth = 1;
  // v1.3.1 🐾 파스텔 점선 그리드
  ctx.setLineDash([3, 4]);
  for (const t of left.ticks) {
    const gy = plotB - (t / left.max) * plotH;
    ctx.strokeStyle = t === 0 ? REPORT_COLOR.axis : REPORT_COLOR.grid;
    ctx.beginPath(); ctx.moveTo(plotL, Math.round(gy) + 0.5); ctx.lineTo(plotR, Math.round(gy) + 0.5); ctx.stroke();
    ctx.fillStyle = REPORT_COLOR.inkMute; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    ctx.fillText(String(Math.round(t)), plotL - 5, gy);
  }
  ctx.setLineDash([]);
  ctx.textAlign = 'left';
  if (right && right.max > 0) {
    for (const t of right.ticks) {
      if (t > right.max + 1e-6) continue;
      const gy = plotB - (t / right.max) * plotH;
      ctx.fillStyle = REPORT_COLOR.inkMute;
      ctx.fillText(fmtInt(t) + ' g', plotR + 5, gy);
    }
  } else {
    ctx.fillStyle = REPORT_COLOR.inkMute;
    ctx.fillText('0 g', plotR + 5, plotB);
  }
  // v1.3.3 ⏰ 4시간 단위 6개 시간대 — 넉넉한 간격의 파스텔 캡슐 막대
  const slot = plotW / rows.length;
  const barW = Math.max(12, Math.min(44, slot * 0.5));
  const barR = Math.min(barW / 2, 18);
  const cxOf = (i) => plotL + (i + 0.5) * slot;
  // 총 무게 민트 선/영역은 기록이 있는 시간대만 이어 그려 6개 막대 사이로 깔끔하게
  const activeW = (right && right.max > 0)
    ? rows.map((r, i) => ({ r, i })).filter(({ r }) => r.wCount > 0 && r.wSum > 0)
    : [];
  const ptY = (r) => Math.max(plotT - 2, Math.min(plotB, plotB - (r.wSum / right.max) * plotH));
  // 민트빛 영역 채우기 — 막대·트랙 뒤에 먼저 그려 막대 색이 탁해지지 않게
  if (activeW.length > 1) {
    ctx.save();
    ctx.beginPath();
    activeW.forEach(({ r, i }, k) => {
      const cx = cxOf(i), py = ptY(r);
      if (k === 0) ctx.moveTo(cx, py); else ctx.lineTo(cx, py);
    });
    ctx.lineTo(cxOf(activeW[activeW.length - 1].i), plotB);
    ctx.lineTo(cxOf(activeW[0].i), plotB);
    ctx.closePath();
    ctx.fillStyle = 'rgba(52, 211, 153, .16)'; ctx.fill();
    ctx.restore();
  }
  // v1.3.3 ⏰ 6개 시간 칸마다 연한 파스텔 캡슐 받침(빈 트랙)
  rows.forEach((r, i) => {
    roundRect(ctx, cxOf(i) - barW / 2, plotT, barW, plotH, barR);
    ctx.fillStyle = '#fbf1e1'; ctx.fill();
    ctx.strokeStyle = '#f3e0c6'; ctx.lineWidth = 1; ctx.stroke();
  });
  // v1.3.1 🐾 캡슐(알약) 모양 파스텔 막대 (v1.3.3: 6개 4시간 세로 캡슐)
  const barGrad = ctx.createLinearGradient(0, plotT, 0, plotB);
  barGrad.addColorStop(0, '#fb923c'); barGrad.addColorStop(1, '#fde68a');
  const barCountLabels = [];
  rows.forEach((r, i) => {
    if (!r.count) return;
    const cx = cxOf(i);
    const bh = Math.max(8, Math.min(plotH, (r.count / left.max) * plotH));
    ctx.save();
    ctx.shadowColor = 'rgba(120, 72, 20, .16)'; ctx.shadowBlur = 5; ctx.shadowOffsetY = 1.5;
    roundRect(ctx, cx - barW / 2, plotB - bh, barW, bh, barR);
    ctx.fillStyle = barGrad; ctx.fill();
    ctx.restore();
    const hiPad = Math.max(2.5, barW * 0.18);
    roundRect(ctx, cx - barW / 2 + hiPad, plotB - bh + 4, Math.max(2, barW - hiPad * 2), Math.max(2, Math.min(8, bh * 0.2)), 3.5);
    ctx.fillStyle = 'rgba(255,255,255,.45)'; ctx.fill();
    barCountLabels.push({ x: cx, y: Math.max(plotT - 3, plotB - bh - 5), top: (plotB - bh - 5) < plotT + 1, text: String(r.count) });
  });
  if (activeW.length) {
    if (activeW.length > 1) {
      ctx.strokeStyle = REPORT_COLOR.line; ctx.lineWidth = 2.4; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
      ctx.beginPath();
      activeW.forEach(({ r, i }, k) => {
        const cx = cxOf(i), py = ptY(r);
        if (k === 0) ctx.moveTo(cx, py); else ctx.lineTo(cx, py);
      });
      ctx.stroke();
    }
    activeW.forEach(({ r, i }) => {
      const cx = cxOf(i);
      ctx.beginPath(); ctx.arc(cx, ptY(r), 3.4, 0, Math.PI * 2);
      ctx.fillStyle = '#fffdf8'; ctx.fill();
      ctx.strokeStyle = REPORT_COLOR.line; ctx.lineWidth = 2; ctx.stroke();
    });
  }
  // 막대 숫자는 민트 라인 위에 마지막으로 그려 라인·마커에 가려지지 않게 (밖 라벨은 밝은 테두리로 또렷하게)
  if (barCountLabels.length) {
    ctx.font = rpCuteFont(compact ? 11 : 11.5);
    ctx.textAlign = 'center';
    for (const it of barCountLabels) {
      if (it.top) { ctx.fillStyle = '#fffdf8'; ctx.textBaseline = 'top'; ctx.fillText(it.text, it.x, plotT + 5); }
      else {
        ctx.textBaseline = 'bottom';
        ctx.lineJoin = 'round'; ctx.lineWidth = 3.2; ctx.strokeStyle = 'rgba(255,253,248,.92)';
        ctx.strokeText(it.text, it.x, it.y);
        ctx.fillStyle = '#9a5a1f'; ctx.fillText(it.text, it.x, it.y);
      }
    }
  }
  // v1.3.3 ⏰ x축 00~04시~20~24시 라벨 — 6개라 기본 모두 표시, 좁으면 글자를 줄이고 마지막엔 '00~04' 형식
  const fullTexts = rows.map((r) => r.label);
  const shortTexts = rows.map((r) => r.short || r.label);
  const pickFont = (texts, sizes) => {
    let best = { fs: sizes[sizes.length - 1], maxW: Infinity };
    for (const fs of sizes) {
      ctx.font = rpCuteFont(fs);
      const mw = texts.reduce((m, s) => Math.max(m, ctx.measureText(s).width), 0);
      if (mw < best.maxW) best = { fs, maxW: mw };
      if (mw <= slot - 6) return { fs, maxW: mw, fits: true };
    }
    return { ...best, fits: false };
  };
  const sizes = compact ? [11.5, 11, 10.5, 10, 9.5, 9, 8.5] : [12.5, 12, 11.5, 11, 10.5, 10, 9.5, 9, 8.5];
  let labelMode = 'full';
  let fit = pickFont(fullTexts, sizes);
  let labelTexts = fullTexts;
  if (!fit.fits) { labelMode = 'short'; fit = pickFont(shortTexts, sizes); labelTexts = shortTexts; }
  const labelFont = fit.fs;
  ctx.font = rpCuteFont(labelFont); ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillStyle = REPORT_COLOR.ink;
  const shownBuckets = [];
  rows.forEach((r, i) => {
    ctx.fillText(labelTexts[i], cxOf(i), plotB + 7);
    shownBuckets.push(i);
  });
  ctx.font = rpCuteFont(compact ? 10.5 : 11); ctx.fillStyle = REPORT_COLOR.chartTitle;
  ctx.fillText('시간대 (4시간 단위)', plotL + plotW / 2, plotB + 23);
  ctx.save();
  ctx.translate(x + 8, plotT + plotH / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.font = rpCuteFont(11); ctx.fillStyle = REPORT_COLOR.chartTitle;
  ctx.fillText('마릿수', 0, 0);
  ctx.restore();
  // v1.3.3 🕐 미기록 조과가 있으면 4시간 막대와 따로 작은 알약 배지로 표시
  if (unknown) {
    const txt = `미기록 ${fmtInt(unknown.count)}마리`;
    ctx.font = rpCuteFont(9.5);
    const tw = ctx.measureText(txt).width + 14, bh = 15;
    const bx = plotR - tw, by = y + 3;
    roundRect(ctx, bx, by, tw, bh, bh / 2);
    ctx.fillStyle = '#fff1dc'; ctx.fill(); ctx.strokeStyle = '#f0cf9f'; ctx.lineWidth = 1; ctx.stroke();
    ctx.fillStyle = REPORT_COLOR.secTitle; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(txt, bx + tw / 2, by + bh / 2 + 0.5);
  }
  ctx.font = rpCuteFont(compact ? 9.5 : 10.5);
  const l1 = '마릿수', l2 = '총 무게 (g)';
  const w1 = ctx.measureText(l1).width, w2 = ctx.measureText(l2).width;
  const itemGap = compact ? 10 : 16, sw = 12, lw = 18, gap = 5;
  const totalW = sw + gap + w1 + itemGap + lw + gap + w2;
  let lx = plotL + Math.max(0, (plotW - totalW) / 2);
  const ly = y + h - 9;
  ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  roundRect(ctx, lx, ly - sw / 2, sw, sw, sw / 2);
  const lg = ctx.createLinearGradient(0, ly - sw / 2, 0, ly + sw / 2);
  lg.addColorStop(0, '#fb923c'); lg.addColorStop(1, '#fde68a');
  ctx.fillStyle = lg; ctx.fill();
  lx += sw + gap; ctx.fillStyle = REPORT_COLOR.ink; ctx.fillText(l1, lx, ly + 0.5);
  lx += w1 + itemGap;
  ctx.strokeStyle = REPORT_COLOR.line; ctx.lineWidth = 2.4;
  ctx.beginPath(); ctx.moveTo(lx, ly); ctx.lineTo(lx + lw, ly); ctx.stroke();
  ctx.beginPath(); ctx.arc(lx + lw / 2, ly, 3, 0, Math.PI * 2);
  ctx.fillStyle = '#fffdf8'; ctx.fill(); ctx.strokeStyle = REPORT_COLOR.line; ctx.lineWidth = 2; ctx.stroke();
  lx += lw + gap; ctx.fillStyle = REPORT_COLOR.ink; ctx.fillText(l2, lx, ly + 0.5);
  APP.timeChartLayout = {
    slot: Math.round(slot * 10) / 10, barW: Math.round(barW * 10) / 10,
    labelFont, labelMode, labelStep: 1, labelsDrawn: shownBuckets.length, totalLabels: rows.length,
    shownBuckets, bucketLabels: rows.map((r) => r.label), labelTexts: labelTexts.slice(),
    unknownCount: unknown ? unknown.count : 0, compact,
    plotL: Math.round(plotL), plotR: Math.round(plotR), plotW: Math.round(plotW), plotH: Math.round(plotH),
    canvasW: w, canvasH: h,
  };
  ctx.restore();
}
function drawReportCharts() {
  const model = APP.reportModel;
  if (!model || !els.reportPaper) return;
  const dpr = Math.max(2, Math.min(3, window.devicePixelRatio || 1));
  const targets = [['repChartSpecies', drawSpeciesChart], ['repChartTime', drawTimeChart]];
  for (const [id, fn] of targets) {
    const cv = els.reportPaper.querySelector('#' + id);
    if (!cv) continue;
    const wrap = cv.parentElement;
    const cw = Math.floor(wrap.clientWidth || 0), ch = Math.floor(wrap.clientHeight || 0);
    if (cw < 20 || ch < 20) continue;
    cv.width = Math.round(cw * dpr);
    cv.height = Math.round(ch * dpr);
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);
    ctx.fillStyle = REPORT_COLOR.paper;
    ctx.fillRect(0, 0, cw, ch);
    try { fn(ctx, 0, 0, cw, ch, model); } catch (e) { /* 차트 하나가 실패해도 페이지는 그대로 */ }
  }
}

/* ---------- 리포트 PNG 내보내기 (전체 문서를 오프스크린 캔버스에 그림) ---------- */
function reportCanvasHeight(model) {
  const L = RP_LAYOUT;
  const rows1 = Math.max(1, model.speciesRows.length);
  const rows2 = Math.max(1, model.timeRows.length) + (model.timeUnknown ? 1 : 0);
  return Math.round(
    L.BANNER_H + L.INFO_H + L.KPI_GAP + L.KPI_H + 18
    + L.SEC_TITLE_H + L.HEAD_ROW_H + rows1 * L.ROW_H + L.TOTAL_ROW_H + L.SEC_GAP
    + L.SEC_TITLE_H + L.HEAD_ROW_H + rows2 * L.ROW_H + L.TOTAL_ROW_H + L.SEC_GAP
    + L.SEC_TITLE_H + reportChartBoxHeight(model) + L.BOTTOM
  );
}
function reportSpeciesCols(W) {
  const cw = W - RP_LAYOUT.M * 2;
  const w = [90, 84, 130, 132, 132];
  return [
    { label: '어종', align: 'l', w: cw - w.reduce((a, b) => a + b, 0) },
    { label: '마릿수', align: 'r', w: w[0] },
    { label: '비율', align: 'r', w: w[1] },
    { label: '총 무게 (g)', align: 'r', w: w[2] },
    { label: '평균 무게 (g)', align: 'r', w: w[3] },
    { label: '최대 무게 (g)', align: 'r', w: w[4] },
  ];
}
function reportTimeCols(W) {
  const cw = W - RP_LAYOUT.M * 2;
  const w = [110, 100, 160, 166];
  return [
    { label: '시간대 (4시간 단위)', align: 'l', w: cw - w.reduce((a, b) => a + b, 0) },
    { label: '마릿수', align: 'r', w: w[0] },
    { label: '비율', align: 'r', w: w[1] },
    { label: '총 무게 (g)', align: 'r', w: w[2] },
    { label: '평균 무게 (g)', align: 'r', w: w[3] },
  ];
}
function drawRpSectionTitle(ctx, y, text) {
  const L = RP_LAYOUT;
  ctx.save();
  // v1.3.1 🐾 파스텔 점선 구분선 + 귀여운 제목 알약 스티커
  ctx.setLineDash([4, 4]); ctx.strokeStyle = REPORT_COLOR.secRule; ctx.lineWidth = 1.25;
  ctx.beginPath(); ctx.moveTo(L.M, y + 3.5); ctx.lineTo(L.W - L.M, y + 3.5); ctx.stroke();
  ctx.setLineDash([]);
  ctx.font = rpCuteFont(16.5);
  const label = '✦ ' + text;
  const tw = Math.min(L.W - L.M * 2 - 8, ctx.measureText(label).width);
  const pillH = 25, pillY = y + 9;
  roundRect(ctx, L.M, pillY, tw + 26, pillH, pillH / 2);
  ctx.fillStyle = '#fff1dc'; ctx.fill();
  ctx.strokeStyle = '#f0cf9f'; ctx.lineWidth = 1.1; ctx.stroke();
  ctx.fillStyle = REPORT_COLOR.secTitle; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText(rpTruncate(ctx, label, tw), L.M + 13, pillY + pillH / 2 + 1);
  ctx.restore();
  return y + L.SEC_TITLE_H;
}
function drawRpTable(ctx, x, y, w, cols, rows, totalRow) {
  const L = RP_LAYOUT;
  const totalH = L.HEAD_ROW_H + rows.length * L.ROW_H + (totalRow ? L.TOTAL_ROW_H : 0);
  ctx.save();
  // v1.3.1 🐾 다꾸 공책 표 — 둥근 모서리 + 캐러멜 헤더 + 점선 줄
  roundRect(ctx, x, y, w, totalH, 14);
  ctx.save(); ctx.clip();
  const hg = ctx.createLinearGradient(0, y, 0, y + L.HEAD_ROW_H);
  hg.addColorStop(0, '#f09a3a'); hg.addColorStop(1, '#e07a12');
  ctx.fillStyle = hg; ctx.fillRect(x, y, w, L.HEAD_ROW_H);
  ctx.fillStyle = REPORT_COLOR.headInk; ctx.font = rpCuteFont(12.5); ctx.textBaseline = 'middle';
  let cx = x;
  for (const c of cols) {
    if (c.align === 'r') { ctx.textAlign = 'center'; ctx.fillText(rpTruncate(ctx, c.label, c.w - 6), cx + c.w / 2, y + L.HEAD_ROW_H / 2 + 0.5); }
    else { ctx.textAlign = 'left'; ctx.fillText(rpTruncate(ctx, c.label, c.w - 22), cx + 12, y + L.HEAD_ROW_H / 2 + 0.5); }
    cx += c.w;
  }
  let ry = y + L.HEAD_ROW_H;
  rows.forEach((cells, ri) => {
    ctx.fillStyle = ri % 2 === 0 ? REPORT_COLOR.rowEven : REPORT_COLOR.rowOdd;
    ctx.fillRect(x, ry, w, L.ROW_H);
    ctx.strokeStyle = REPORT_COLOR.rowLine; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(x + 6, Math.round(ry + L.ROW_H) - 0.5); ctx.lineTo(x + w - 6, Math.round(ry + L.ROW_H) - 0.5); ctx.stroke();
    ctx.setLineDash([]);
    cx = x;
    cells.forEach((cell, ci) => {
      const c = cols[ci], s = String(cell == null ? '' : cell);
      ctx.font = ci === 0 ? rpCuteFont(12.5) : rpFont(500, 11.5);
      ctx.fillStyle = REPORT_COLOR.ink;
      if (c.align === 'r') { ctx.textAlign = 'right'; ctx.fillText(s, cx + c.w - 9, ry + L.ROW_H / 2 + 0.5); }
      else { ctx.textAlign = 'left'; ctx.fillText(rpTruncate(ctx, s, c.w - 22), cx + 12, ry + L.ROW_H / 2 + 0.5); }
      cx += c.w;
    });
    ry += L.ROW_H;
  });
  if (totalRow) {
    ctx.fillStyle = REPORT_COLOR.totalBg; ctx.fillRect(x, ry, w, L.TOTAL_ROW_H);
    ctx.strokeStyle = REPORT_COLOR.totalLine; ctx.lineWidth = 1; ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(x + 6, Math.round(ry) + 0.5); ctx.lineTo(x + w - 6, Math.round(ry) + 0.5); ctx.stroke();
    ctx.setLineDash([]);
    cx = x;
    totalRow.forEach((cell, ci) => {
      const c = cols[ci], s = String(cell == null ? '' : cell);
      ctx.font = ci === 0 ? rpCuteFont(12.5) : rpFont(700, 11.5);
      ctx.fillStyle = REPORT_COLOR.ink;
      if (c.align === 'r') { ctx.textAlign = 'right'; ctx.fillText(s, cx + c.w - 9, ry + L.TOTAL_ROW_H / 2 + 0.5); }
      else { ctx.textAlign = 'left'; ctx.fillText(rpTruncate(ctx, s, c.w - 22), cx + 12, ry + L.TOTAL_ROW_H / 2 + 0.5); }
      cx += c.w;
    });
    ry += L.TOTAL_ROW_H;
  }
  ctx.restore();
  roundRect(ctx, x + 0.5, y + 0.5, w - 1, totalH - 1, 14);
  ctx.setLineDash([5, 3]); ctx.strokeStyle = '#eacda6'; ctx.lineWidth = 1.25; ctx.stroke(); ctx.setLineDash([]);
  ctx.restore();
  return ry;
}
function drawRpChartBox(ctx, bx, by, bw, bh, innerH, title, drawInner) {
  ctx.save();
  // v1.3.1 🐾 둥근 파스텔 스티커 차트 박스 + 제목 알약
  const g = ctx.createLinearGradient(0, by, 0, by + bh);
  g.addColorStop(0, '#fffdf7'); g.addColorStop(1, '#fff7ec');
  roundRect(ctx, bx, by, bw, bh, 16);
  ctx.fillStyle = g; ctx.fill();
  ctx.setLineDash([6, 4]); ctx.strokeStyle = REPORT_COLOR.chartBox; ctx.lineWidth = 1.25; ctx.stroke(); ctx.setLineDash([]);
  ctx.font = rpCuteFont(13.5);
  const tw = Math.min(bw - 34, ctx.measureText('✦ ' + title).width) + 24;
  roundRect(ctx, bx + 10, by + 9, tw, 24, 12);
  ctx.fillStyle = '#fff1d9'; ctx.fill();
  ctx.strokeStyle = '#f0d3a8'; ctx.lineWidth = 1; ctx.stroke();
  ctx.fillStyle = REPORT_COLOR.chartTitle; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText('✦ ' + rpTruncate(ctx, title, tw - 26), bx + 21, by + 21.5);
  ctx.restore();
  ctx.save();
  drawInner(ctx, bx + 12, by + 40, bw - 24, innerH);
  ctx.restore();
}
function buildReportCanvas(model, scale) {
  scale = scale || 2;
  const L = RP_LAYOUT, W = L.W, H = reportCanvasHeight(model);
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(W * scale);
  canvas.height = Math.round(H * scale);
  const ctx = canvas.getContext('2d');
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.fillStyle = REPORT_COLOR.paper; ctx.fillRect(0, 0, W, H);
  const m = model.meta;
  const bannerGrad = ctx.createLinearGradient(0, 0, W, 0);
  bannerGrad.addColorStop(0, REPORT_COLOR.banner); bannerGrad.addColorStop(1, REPORT_COLOR.bannerTo);
  ctx.fillStyle = bannerGrad; ctx.fillRect(0, 0, W, L.BANNER_H);
  ctx.fillStyle = '#ffe2a8'; ctx.font = rpCuteFont(18); ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText('✦', L.M + 4, L.BANNER_H / 2 + 1);
  ctx.fillStyle = '#fffaf2'; ctx.font = rpCuteFont(23); ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText(reportTitleText(m), L.M + 24, L.BANNER_H / 2 + 1, W - (L.M + 24) - 132);
  drawSundaeStamp(ctx, W, L.BANNER_H);
  const iy = L.BANNER_H;
  ctx.fillStyle = REPORT_COLOR.infoBg; ctx.fillRect(0, iy, W, L.INFO_H);
  ctx.strokeStyle = REPORT_COLOR.infoLine; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(0, iy + L.INFO_H - 0.5); ctx.lineTo(W, iy + L.INFO_H - 0.5); ctx.stroke();
  ctx.fillStyle = REPORT_COLOR.infoInk; ctx.font = rpFont(500, 11.5);
  ctx.fillText(reportInfoText(model), L.M + 4, iy + L.INFO_H / 2 + 0.5, W - (L.M + 4) * 2);
  let y = iy + L.INFO_H + L.KPI_GAP;
  const kx = L.M, kw = W - L.M * 2, kh = L.KPI_H, kgx = L.KPI_GAP_X;
  // v1.4.6 🐾 KPI 7종 — 파스텔 스티커 카드 (첫 장은 강조된 '오늘 은화') + 점선 테두리 + 은은한 그림자
  const kpiItems = reportKpiItems(model);
  const cardW = (kw - kgx * (kpiItems.length - 1)) / kpiItems.length;
  let pastelIdx = 0;
  kpiItems.forEach((it, i) => {
    const px = kx + i * (cardW + kgx);
    const isToday = !!it.today;
    const pale = isToday ? ['#fff3c9', '#ffd75e'] : KPI_PASTEL[pastelIdx++ % KPI_PASTEL.length];
    const isSilver = !!it.silver || isToday;
    const kg = ctx.createLinearGradient(0, y, 0, y + kh);
    kg.addColorStop(0, pale[0]); kg.addColorStop(1, pale[1]);
    ctx.save();
    ctx.shadowColor = 'rgba(120, 72, 20, .13)'; ctx.shadowBlur = 6; ctx.shadowOffsetY = 2;
    roundRect(ctx, px, y, cardW, kh, 14); ctx.fillStyle = kg; ctx.fill();
    ctx.restore();
    roundRect(ctx, px + 0.5, y + 0.5, cardW - 1, kh - 1, 14);
    ctx.setLineDash(isToday ? [] : [5, 3]); ctx.strokeStyle = isToday ? '#e0a21a' : isSilver ? '#b9c6d8' : '#eed6b4'; ctx.lineWidth = isToday ? 1.5 : 1.15; ctx.stroke(); ctx.setLineDash([]);
    const cx = px + cardW / 2;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    if (isSilver) {
      // 🥈 오늘 은화 · 총 예상 은화 — 라벨 옆 메탈릭 실버 코인 + 쿨 슬레이트(오늘 은화는 골드 잉크) 글씨
      ctx.font = rpCuteFont(isToday ? 11.5 : 12);
      ctx.fillStyle = isToday ? '#7a4a05' : REPORT_COLOR.silverTextMute;
      const lw = ctx.measureText(it.label).width, cd = isToday ? 10 : 11, cg = isToday ? 3 : 4, total = cd + cg + lw;
      const lx0 = cx - total / 2;
      drawSilverCoin(ctx, lx0 + cd / 2, y + (isToday ? 17 : 19), cd);
      ctx.textAlign = 'left';
      ctx.fillText(it.label, lx0 + cd + cg, y + (isToday ? 17.5 : 19.5));
      ctx.textAlign = 'center';
      ctx.fillStyle = isToday ? '#7a3f05' : REPORT_COLOR.silverText;
    } else {
      ctx.font = rpCuteFont(12); ctx.fillStyle = REPORT_COLOR.kpiLabel;
      ctx.fillText(it.label, cx, y + 19.5);
      ctx.fillStyle = REPORT_COLOR.kpiValue;
    }
    const valY = isToday ? y + 39 : y + 44;
    const valSize = isToday ? 17 : 19;
    if (it.num == null) {
      ctx.font = rpFont(800, valSize); ctx.fillText('—', cx, valY);
    } else {
      ctx.font = rpFont(800, valSize);
      const nw = ctx.measureText(it.num).width;
      ctx.font = rpFont(700, isToday ? 11 : 12);
      const uw = it.unit ? ctx.measureText(' ' + it.unit).width : 0;
      const sx = cx - (nw + uw) / 2;
      ctx.textAlign = 'left';
      ctx.font = rpFont(800, valSize); ctx.fillText(it.num, sx, valY);
      if (it.unit) { ctx.font = rpFont(700, isToday ? 11 : 12); ctx.fillStyle = isToday ? '#9a5b06' : isSilver ? REPORT_COLOR.silverTextMute : REPORT_COLOR.kpiValue; ctx.fillText(' ' + it.unit, sx + nw, valY + 1); }
      ctx.textAlign = 'center';
    }
    if (isToday && it.sub) {
      /* v1.4.9 — '판매 기록 · 예상 ~N' 이 카드 밖으로 넘치지 않게 폭에 맞춰 글씨를 줄이고 maxWidth 로 자른다 */
      const maxSubW = cardW - 8;
      let subSize = 9.5;
      ctx.font = rpFont(700, subSize); ctx.fillStyle = '#9a5b06'; ctx.textAlign = 'center';
      const sw = ctx.measureText(it.sub).width;
      if (sw > maxSubW) {
        subSize = Math.max(7, subSize * maxSubW / sw);
        ctx.font = rpFont(700, subSize);
      }
      ctx.fillText(it.sub, cx, y + 55, maxSubW);
    }
  });
  y += kh + 18;
  y = drawRpSectionTitle(ctx, y, '1. 어종별 조과 요약');
  const spCells = model.speciesRows.length
    ? model.speciesRows.map((r) => [r.label, fmtInt(r.count), fmtPct(r.pct), fmtGramCell(r.wCount ? r.wSum : null), fmtGramCell(r.avgW), fmtGramCell(r.maxW)])
    : [['기록이 없습니다.', '', '', '', '', '']];
  const st = model.speciesTotal;
  y = drawRpTable(ctx, L.M, y, W - L.M * 2, reportSpeciesCols(W), spCells,
    ['합계 / 전체', fmtInt(st.count), fmtPct(st.pct), fmtGramCell(st.wCount ? st.wSum : null), fmtGramCell(st.avgW), fmtGramCell(st.maxW)]);
  y += L.SEC_GAP;
  y = drawRpSectionTitle(ctx, y, '2. 시간대별(4시간 단위) 조과 현황');
  const tCells = model.timeRows.map((r) => [r.label, fmtInt(r.count), fmtPct(r.pct), fmtGramCell(r.wCount ? r.wSum : null), fmtGramCell(r.avgW)]);
  if (model.timeUnknown) {
    const u = model.timeUnknown;
    tCells.push([u.label, fmtInt(u.count), fmtPct(u.pct), fmtGramCell(u.wCount ? u.wSum : null), fmtGramCell(u.avgW)]);
  }
  const tt = model.timeTotal;
  y = drawRpTable(ctx, L.M, y, W - L.M * 2, reportTimeCols(W), tCells,
    ['합계 / 전체', fmtInt(tt.count), fmtPct(tt.pct), fmtGramCell(tt.wCount ? tt.wSum : null), fmtGramCell(tt.avgW)]);
  y += L.SEC_GAP;
  y = drawRpSectionTitle(ctx, y, '3. 조과 분포 시각화');
  const boxH = reportChartBoxHeight(model), innerH = Math.max(160, boxH - 50);
  const boxW = (W - L.M * 2 - L.CHART_GAP) / 2;
  drawRpChartBox(ctx, L.M, y, boxW, boxH, innerH, '어종별 조과 마릿수', (c, ix, iy2, iw, ih) => drawSpeciesChart(c, ix, iy2, iw, ih, model));
  drawRpChartBox(ctx, L.M + boxW + L.CHART_GAP, y, boxW, boxH, innerH, '시간대별(4시간 단위) 마릿수 및 총 무게', (c, ix, iy2, iw, ih) => drawTimeChart(c, ix, iy2, iw, ih, model));
  return canvas;
}

/* v1.3.1 🐾 리포트 배너 오른쪽의 76px 트로피 순대 스티커 스탬프 ('SUNDAE EDITION') — 내보내는 PNG 에도 그대로 찍힙니다 */
/* 🥈 메탈릭 실버 코인 아이콘 (리포트 캔버스용) */
function drawSilverCoin(ctx, cx, cy, d) {
  const r = d / 2;
  const g = ctx.createRadialGradient(cx - r * 0.35, cy - r * 0.35, r * 0.1, cx, cy, r);
  g.addColorStop(0, '#ffffff'); g.addColorStop(0.35, REPORT_COLOR.silverCoinHi);
  g.addColorStop(0.65, REPORT_COLOR.silverCoinMid); g.addColorStop(1, REPORT_COLOR.silverCoinLo);
  ctx.save();
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fillStyle = g; ctx.fill();
  ctx.lineWidth = Math.max(0.8, d * 0.09); ctx.strokeStyle = REPORT_COLOR.silverCoinBorder; ctx.stroke();
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.58, 0, Math.PI * 2);
  ctx.lineWidth = Math.max(0.6, d * 0.06); ctx.strokeStyle = 'rgba(100,116,139,.55)'; ctx.stroke();
  ctx.restore();
}

function drawSundaeStamp(ctx, W, H) {
  /* v1.3.1 🐾 리포트 배너 오른쪽의 76px 트로피 순대 스티커 스탬프 ('SUNDAE EDITION') — 내보내는 PNG 에도 그대로 찍힙니다 */
  const D = 76, labelH = 15;
  const cx = W - RP_LAYOUT.M - 10 - D / 2;
  const cy = Math.max(4 + D / 2, (H - labelH + 4) / 2);
  ctx.save();
  // 크림 원판 + 카라멜 링
  const dg = ctx.createRadialGradient(cx - D * 0.16, cy - D * 0.22, 2, cx, cy, D / 2 + 2.5);
  dg.addColorStop(0, '#fffdf6'); dg.addColorStop(0.62, '#fff1d6'); dg.addColorStop(1, '#f8dcae');
  ctx.beginPath(); ctx.arc(cx, cy, D / 2 + 2.5, 0, Math.PI * 2); ctx.fillStyle = dg; ctx.fill();
  ctx.strokeStyle = REPORT_COLOR.stampRing; ctx.lineWidth = 2.5;
  ctx.beginPath(); ctx.arc(cx, cy, D / 2 + 1.5, 0, Math.PI * 2); ctx.stroke();
  if (sundaeTrophyReady()) {
    const sd = D + 12;
    ctx.save();
    ctx.shadowColor = 'rgba(80, 40, 5, .28)'; ctx.shadowBlur = 4; ctx.shadowOffsetY = 2;
    ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(sundaeTrophyImg, cx - sd / 2, cy - sd / 2 - 1, sd, sd);
    ctx.restore();
  } else {
    ctx.fillStyle = '#b45309'; ctx.font = rpCuteFont(20); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('순대', cx, cy);
  }
  const text = 'SUNDAE EDITION';
  ctx.font = rpCuteFont(9);
  const tw = ctx.measureText(text).width;
  const pw = Math.min(D + 24, tw + 16), ph = labelH;
  const py = Math.min(H - ph / 2 - 2, cy + D / 2 + 2);
  ctx.fillStyle = REPORT_COLOR.stampLabelBg; ctx.strokeStyle = REPORT_COLOR.stampLabelLine; ctx.lineWidth = 1;
  roundRect(ctx, cx - pw / 2, py - ph / 2, pw, ph, ph / 2); ctx.fill(); ctx.stroke();
  ctx.fillStyle = REPORT_COLOR.stampLabel; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(text, cx, py + 0.5);
  ctx.restore();
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename; a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { try { a.remove(); URL.revokeObjectURL(url); } catch (e) {} }, 1200);
}

async function exportReportPng() {
  const model = APP.reportModel;
  if (!model) return;
  if (!model.total) { toast('저장할 조과 기록이 없습니다.', 'warn'); return; }
  try {
    await Promise.all([loadSundaeTrophy(), waitCuteFonts()]);
    const canvas = buildReportCanvas(model, 2);
    const blob = await new Promise((res) => canvas.toBlob(res, 'image/png'));
    if (!blob) throw new Error('PNG 이미지를 만들지 못했습니다.');
    const m = model.meta || {};
    const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(m.date || ''));
    const n = new Date();
    const dd = d ? { y: d[1], m: d[2], d: d[3] } : { y: n.getFullYear(), m: pad2(n.getMonth() + 1), d: pad2(n.getDate()) };
    const water = String(m.water || '조과').replace(/[\\/:*?"<>|]/g, '').replace(/\s+/g, '_').slice(0, 30) || '조과';
    const fn = `RF4_조과요약_${dd.y}${dd.m}${dd.d}_${water}.png`;
    downloadBlob(blob, fn);
    APP.lastReportInfo = { width: canvas.width, height: canvas.height, count: model.total, filename: fn };
    window.__lastReport = APP.lastReportInfo;
    toast('리포트 이미지(PNG)를 저장했습니다.', 'ok');
  } catch (e) {
    toast('리포트 이미지를 만들지 못했습니다: ' + ((e && e.message) || e), 'err', 4500);
  }
}

/* --------------------------------------------------------------------------
   7) 스냅 시트 PNG (모든 스냅을 한 장으로 — 카톡 공유용)
   -------------------------------------------------------------------------- */
const SHEET = { W: 760, M: 18, GAP: 8, SCALE: 2, PAD: 10, NUMW: 40, IMGW: 292, IMGH: 96 };
const SHEET_FONT = REPORT_FONT;
const SHEET_MONO = 'ui-monospace,"Cascadia Mono","Consolas","SFMono-Regular",Menlo,monospace';

function loadImageSrc(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = async () => {
      try { if (img.decode) await img.decode().catch(() => {}); } catch (e) {}
      resolve(img);
    };
    img.onerror = () => reject(new Error('이미지를 불러오지 못했습니다: ' + src));
    img.src = src;
  });
}

async function buildSheetCanvas() {
  const s = APP.state;
  const list = (s.records || []).slice().reverse(); // 오래된 것부터 #1, #2, …
  if (!list.length) return null;
  const imgs = await Promise.all(list.map((r) => loadImageSrc(r.clipUrl).catch(() => null)));
  const S = SHEET.SCALE, W = SHEET.W * S, M = SHEET.M * S, innerW = W - M * 2, gap = SHEET.GAP * S;
  const cardPad = SHEET.PAD * S, numW = SHEET.NUMW * S, imgMaxW = SHEET.IMGW * S, imgMaxH = SHEET.IMGH * S;
  const colGap = 10 * S, headH = 86 * S, footH = 30 * S;
  const items = list.map((r, i) => {
    const im = imgs[i];
    const natW = im ? (im.naturalWidth || im.width) : (r.clipW || 420);
    const natH = im ? (im.naturalHeight || im.height) : (r.clipH || 120);
    const sc = Math.min(1, imgMaxW / natW, imgMaxH / natH);
    const dw = Math.max(1, Math.round(natW * sc)), dh = Math.max(1, Math.round(natH * sc));
    const cardH = cardPad * 2 + Math.max(dh, 50 * S);
    return { r, im, num: i + 1, dw, dh, cardH };
  });
  const slotW = Math.min(imgMaxW, Math.max(...items.map((it) => it.dw)));
  let totalH = M + headH;
  for (const it of items) totalH += it.cardH + gap;
  totalH += footH + M - gap;
  const cv = document.createElement('canvas');
  cv.width = W; cv.height = Math.max(160 * S, Math.round(totalH));
  const g = cv.getContext('2d');
  const bgGrad = g.createLinearGradient(0, 0, 0, cv.height);
  bgGrad.addColorStop(0, '#fff9ef'); bgGrad.addColorStop(1, '#f6efe4');
  g.fillStyle = bgGrad; g.fillRect(0, 0, cv.width, cv.height);
  const meta = reportMeta();
  g.textAlign = 'left'; g.textBaseline = 'alphabetic';
  g.fillStyle = '#b45309';
  g.font = `800 ${Math.round(21 * S)}px ${SHEET_FONT}`;
  g.fillText('🎣 RF4 조과 스냅', M, M + 28 * S);
  g.fillStyle = '#5b4636';
  g.font = `600 ${Math.round(11.5 * S)}px ${SHEET_FONT}`;
  g.fillText(`${meta.dateKo} · ${meta.water} · 총 ${list.length}마리`, M, M + 49 * S);
  g.fillStyle = '#8a7663';
  g.font = `500 ${Math.round(9.5 * S)}px ${SHEET_FONT}`;
  g.fillText('조과 창이 뜨는 순간 잘라낸 스냅 · Windows 내장 OCR로 읽은 어종·무게·길이', M, M + 67 * S);
  // v1.3.1 🐾 스냅 시트 머리말 오른쪽 위 — 트로피 순대 스티커 (크림 원판)
  const sd = 54 * S, sdx = W - M - sd, sdy = M - 3 * S, sdc = sdx + sd / 2, sdyc = sdy + sd / 2;
  g.save();
  g.beginPath(); g.arc(sdc, sdyc, sd / 2 + 2 * S, 0, Math.PI * 2); g.fillStyle = '#fff3df'; g.fill();
  g.beginPath(); g.arc(sdc, sdyc, sd / 2, 0, Math.PI * 2); g.clip();
  if (sundaeTrophyReady()) {
    g.fillStyle = '#fff6e6'; g.fillRect(sdx, sdy, sd, sd);
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
    g.drawImage(sundaeTrophyImg, sdx - 2 * S, sdy - 2 * S, sd + 4 * S, sd + 4 * S);
  } else { g.fillStyle = '#e08a2e'; g.fillRect(sdx, sdy, sd, sd); }
  g.restore();
  g.strokeStyle = '#e2b56f'; g.lineWidth = Math.max(1, S);
  g.beginPath(); g.arc(sdc, sdyc, sd / 2 + S, 0, Math.PI * 2); g.stroke();

  const drawPair = (label, value, x, cy) => {
    g.textAlign = 'left'; g.textBaseline = 'middle';
    g.font = `700 ${Math.round(10.5 * S)}px ${SHEET_FONT}`;
    g.fillStyle = '#8a7663';
    g.fillText(label, x, cy);
    const lw = g.measureText(label).width;
    g.font = `600 ${Math.round(13 * S)}px ${SHEET_MONO}`;
    g.fillStyle = '#2b211a';
    g.fillText(value, x + lw + 6 * S, cy);
    return x + lw + 6 * S + g.measureText(value).width;
  };

  let y = M + headH;
  for (const it of items) {
    const r = it.r;
    g.fillStyle = '#fffdf8';
    roundRect(g, M, y, innerW, it.cardH, 12 * S); g.fill();
    g.strokeStyle = '#e5d6c3'; g.lineWidth = Math.max(1, S * 0.8);
    roundRect(g, M, y, innerW, it.cardH, 12 * S); g.stroke();
    // 번호
    g.textAlign = 'left'; g.textBaseline = 'middle';
    g.fillStyle = '#b45309';
    g.font = `800 ${Math.round(16 * S)}px ${SHEET_MONO}`;
    g.fillText(`#${it.num}`, M + cardPad, y + it.cardH / 2);
    // 스냅 이미지
    const ix = M + cardPad + numW + colGap;
    const iy = y + Math.round((it.cardH - it.dh) / 2);
    if (it.im) {
      g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
      g.drawImage(it.im, ix, iy, it.dw, it.dh);
      g.strokeStyle = 'rgba(120,72,20,.18)'; g.lineWidth = Math.max(1, S * 0.5);
      g.strokeRect(ix + 0.5, iy + 0.5, it.dw - 1, it.dh - 1);
    } else {
      g.fillStyle = '#f4ead9'; g.fillRect(ix, iy, it.dw, it.dh);
      g.fillStyle = '#8a7663'; g.textAlign = 'center';
      g.font = `600 ${Math.round(11 * S)}px ${SHEET_FONT}`;
      g.fillText('스냅 이미지를 불러오지 못했습니다', ix + it.dw / 2, iy + it.dh / 2);
    }
    // 메타: 어종·무게·길이 / 잡은 시간·플레이 시간·출처
    const mx = ix + slotW + colGap;
    const lineH = Math.round(20 * S);
    const cy1 = y + Math.round(it.cardH / 2 - lineH * 0.55);
    const cy2 = y + Math.round(it.cardH / 2 + lineH * 0.55);
    const fishTxt = r.fish || (r.ocrStatus === 'pending' ? 'OCR 인식 중…' : '어종 미인식');
    g.textAlign = 'left'; g.textBaseline = 'middle';
    g.fillStyle = r.fish ? '#2b211a' : '#8a7663';
    g.font = `800 ${Math.round(14 * S)}px ${SHEET_FONT}`;
    g.fillText(fishTxt, mx, cy1);
    const fw = g.measureText(fishTxt).width;
    const measureTxt = [fmtWeightShort(r.weightG), fmtLengthShort(r.lengthCm)].filter(Boolean).join(' · ');
    if (measureTxt) {
      g.fillStyle = '#b45309';
      g.font = `700 ${Math.round(12 * S)}px ${SHEET_MONO}`;
      g.fillText(measureTxt, mx + fw + 9 * S, cy1 + 1 * S);
    }
    const endX = drawPair('잡은', clockSecOf(r.capturedAt), mx, cy2);
    g.textAlign = 'left'; g.textBaseline = 'middle';
    g.font = `600 ${Math.round(10.5 * S)}px ${SHEET_FONT}`;
    g.fillStyle = '#8a7663';
    g.fillText(`· 플레이 ${r.playTimeSec != null ? fmtPlayTime(r.playTimeSec) : '—'} · ${srcLabel(r)}`, endX + 10 * S, cy2);
    y += it.cardH + gap;
  }
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillStyle = '#8a7663';
  g.font = `500 ${Math.round(9.5 * S)}px ${SHEET_FONT}`;
  g.fillText('RF4 조과 기록기 PC판 · 60ms 화면 감지 · Windows 내장 OCR · 모든 스냅은 이 PC에만 저장', W / 2, y + footH / 2);
  return cv;
}

async function exportSheetPng() {
  const recs = (APP.state && APP.state.records) || [];
  if (!recs.length) { toast('저장할 조과 스냅이 없습니다.', 'warn'); return; }
  if (els.btnSheetPng) els.btnSheetPng.disabled = true;
  try {
    await Promise.all([loadSundaeTrophy(), loadSundaeBadge(), waitCuteFonts()]);
    const cv = await buildSheetCanvas();
    if (!cv) return;
    const blob = await new Promise((res) => cv.toBlob(res, 'image/png'));
    if (!blob) throw new Error('PNG 이미지를 만들지 못했습니다.');
    const d = new Date();
    const fn = `RF4_조과스냅_${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}_${pad2(d.getHours())}${pad2(d.getMinutes())}.png`;
    downloadBlob(blob, fn);
    APP.lastSheetInfo = { width: cv.width, height: cv.height, count: recs.length, filename: fn };
    window.__lastSheet = APP.lastSheetInfo;
    toast(`전체 조과 스냅 ${recs.length}건을 PNG 이미지로 저장했습니다.`, 'ok', 3500);
  } catch (err) {
    toast('스냅 시트 PNG 저장 실패: ' + ((err && err.message) || err), 'err', 4500);
  } finally {
    if (els.btnSheetPng) els.btnSheetPng.disabled = recs.length === 0;
  }
}

/* --------------------------------------------------------------------------
   8) 상단 바 · 설정 대화상자 이벤트
   -------------------------------------------------------------------------- */
async function toggleStart() {
  const s = APP.state; if (!s) return;
  // 사용자 클릭 시점에 Web Audio 를 깨워 둔다 (게임 화면 뒤에서도 0ms 알림음)
  SOUND.ensureCtx();
  SOUND.startKeepAlive();
  if (s.running) {
    await api('/api/stop', {});
  } else {
    const res = await api('/api/start', { mode: APP.mode });
    if (!res.ok) {
      toast(res.error || '감시를 시작하지 못했습니다.', 'err', 6000);
      if (APP.mode === 'f12') openSettings();
    }
  }
  await pollState();
}

async function setMode(mode) {
  const s = APP.state; if (!s) return;
  if (APP.mode === mode && (s.running || (s.settings && s.settings.mode === mode))) {
    // 이미 그 모드 — 새로 시작만
  }
  const res = await api('/api/settings', { mode });
  if (!res.ok) toast(res.error || '모드를 바꾸지 못했습니다.', 'err', 6000);
  await pollState();
}

async function toggleSound() {
  openSound();
}

/* ---------- 🔊 알림음 설정 대화상자 (v1.4.2) ---------- */
function dialogSoundType() {
  return normalizeSoundType(els.dlgSoundType ? els.dlgSoundType.value : 'woof');
}
function syncSoundDialog(s) {
  if (!els.soundDlg) return;
  const st = (s && s.settings) || {};
  const on = st.sound !== false;
  const vol = Math.round(st.volume != null ? st.volume : 100);
  if (els.dlgSoundOn) els.dlgSoundOn.checked = on;
  if (els.rngSoundVol) els.rngSoundVol.value = String(vol);
  if (els.soundVolVal) els.soundVolVal.textContent = `${vol}%`;
  if (els.soundVolWrap) els.soundVolWrap.classList.toggle('off', !on);
  if (els.dlgSoundType) els.dlgSoundType.value = normalizeSoundType(st.soundType);
}
function openSound() {
  if (!APP.state) return;
  SOUND.ensureCtx();
  SOUND.startKeepAlive();
  syncSoundDialog(APP.state);
  if (els.soundDlg && !els.soundDlg.open) els.soundDlg.showModal();
}
function onDlgVolumeInput() {
  const v = clamp(Math.round(+(els.rngSoundVol.value || 0)), 0, 100);
  if (els.soundVolVal) els.soundVolVal.textContent = `${v}%`;
}
function onDlgVolumeChange() {
  const v = clamp(Math.round(+(els.rngSoundVol.value || 0)), 0, 100);
  if (els.soundVolVal) els.soundVolVal.textContent = `${v}%`;
  SOUND.preview(dialogSoundType(), v);
}
function onDlgSoundTypeChange() {
  const v = clamp(Math.round(+(els.rngSoundVol.value || 0)), 0, 100);
  SOUND.preview(dialogSoundType(), v);
}
function onSoundPreviewClick() {
  const v = clamp(Math.round(+(els.rngSoundVol.value || 0)), 0, 100);
  if (v <= 0) { toast('음량이 0% 입니다 — 슬라이더를 올려 보세요.', 'warn'); return; }
  SOUND.previewNow(dialogSoundType(), v);
}
async function saveSoundDialog() {
  const on = !!(els.dlgSoundOn && els.dlgSoundOn.checked);
  const v = clamp(Math.round(+(els.rngSoundVol.value || 0)), 0, 100);
  const type = dialogSoundType();
  const res = await api('/api/settings', { sound: on, volume: v, soundType: type });
  if (!res.ok) { toast(res.error || '알림음 설정을 저장하지 못했습니다.', 'err', 5000); return; }
  if (els.soundDlg) els.soundDlg.close();
  toast(on ? `알림음 설정을 저장했습니다 — ${soundTypeMeta(type).full} · ${v}%` : '알림음을 껐습니다.', 'ok');
  await pollState();
}

async function onPresetChange() {
  const key = els.selPreset.value;
  const res = await api('/api/settings', { preset: key });
  if (!res.ok) toast(res.error || '해상도 프리셋을 바꾸지 못했습니다.', 'err');
  await pollState();
}

async function onWaterbodyChange() {
  // v1.4.0: 사용자가 직접 고른 수역 변경은 ‘자동 전환’ 토스트를 띄우지 않는다
  APP.suppressMapToast = true;
  try {
    const res = await api('/api/settings', { mapId: els.selWaterbody.value });
    if (!res.ok) toast(res.error || '수역을 바꾸지 못했습니다.', 'err');
    await pollState();
  } finally {
    APP.suppressMapToast = false;
  }
}

async function onMonitorChange(val) {
  const idx = parseInt(val, 10);
  if (!Number.isFinite(idx) || idx < 1) return;
  const res = await api('/api/settings', { monitorIndex: idx });
  if (!res.ok) toast(res.error || '모니터를 바꾸지 못했습니다.', 'err');
  await pollState();
}

async function manualSnap() {
  if (els.btnSnap) els.btnSnap.disabled = true;
  try {
    const res = await api('/api/snap', {});
    if (!res.ok) toast(res.error || '스냅을 찍지 못했습니다.', 'err', 5000);
    await pollState();
  } finally {
    if (els.btnSnap) els.btnSnap.disabled = false;
  }
}

async function clearAll() {
  const s = APP.state; if (!s) return;
  const n = (s.records || []).length;
  if (!n) return;
  const wbName = (s.settings && s.settings.waterbody) || '현재 수역';
  askConfirm(`‘${wbName}’ 수역의 조과 스냅 ${n}건을 지웁니다. 다른 수역의 기록은 그대로 유지됩니다. 되돌릴 수 없습니다. 계속할까요?`, async () => {
    const res = await api('/api/records/clear', {});
    if (!res.ok) toast('메모장을 비우지 못했습니다.', 'err');
    await pollState();
  });
}

/* ---------- 설정 대화상자 ---------- */
function syncSettingsDialog(s) {
  if (!els.settingsDlg) return;
  const st = s.settings || {};
  if (els.setHotkey) {
    const opts = st.hotkeyOptions && st.hotkeyOptions.length ? st.hotkeyOptions : ['F9'];
    const cur = st.hotkey || 'F9';
    const wanted = opts.includes(cur) ? opts : [cur].concat(opts);
    const sig = wanted.join(',');
    if (els.setHotkey.dataset.sig !== sig) {
      els.setHotkey.dataset.sig = sig;
      els.setHotkey.innerHTML = wanted.map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join('');
    }
    if (document.activeElement !== els.setHotkey) els.setHotkey.value = cur;
    if (els.setHotkeyHint) {
      if (!st.hotkeySupported) els.setHotkeyHint.textContent = 'Windows PC에서만 전역 단축키를 등록할 수 있습니다 (지금은 대시보드의 ⌨ 직접 스냅 버튼을 쓰세요).';
      else if (st.hotkeyActive) els.setHotkeyHint.textContent = `지금 ${cur} 가 게임 화면 위에서도 동작합니다 (전역 단축키).`;
      else els.setHotkeyHint.textContent = st.hotkeyError || '단축키를 등록하지 못했습니다. 다른 키를 골라 보세요.';
    }
  }
  if (els.setMonitor) {
    const mons = Array.isArray(s.monitors) ? s.monitors : [];
    const curMon = String(st.monitorIndex || 1);
    const sig = mons.map((m) => `${m.index}:${m.label}`).join(',');
    if (els.setMonitor.dataset.sig !== sig) {
      els.setMonitor.dataset.sig = sig;
      els.setMonitor.innerHTML = mons.map((m) => `<option value="${m.index}">${esc(m.label)}</option>`).join('');
    }
    if (document.activeElement !== els.setMonitor && els.setMonitor.value !== curMon) els.setMonitor.value = curMon;
  }
  // v1.4.2 ✨ 해상도 — 기본 'auto'(모니터 맞춤), RF4 21종 해상도 전체 목록은 index.html 의 optgroup 그대로
  if (els.setPreset && document.activeElement !== els.setPreset) {
    const curPreset = st.preset || 'auto';
    if (els.setPreset.value !== curPreset) els.setPreset.value = curPreset;
  }
  if (els.setF12Folder && document.activeElement !== els.setF12Folder) {
    const cur = st.f12Folder || '';
    if (els.setF12Folder.value !== cur) els.setF12Folder.value = cur;
  }
  if (els.setPlayerName && document.activeElement !== els.setPlayerName) {
    const curName = st.playerName || '';
    if (els.setPlayerName.value !== curName) els.setPlayerName.value = curName;
  }
  if (els.setDataDir) els.setDataDir.textContent = st.dataDir || '';
  if (els.setOcrInfo) {
    const ocr = s.ocr || {};
    if (ocr.available) {
      els.setOcrInfo.innerHTML = `<span class="ok">✅ Windows 내장 OCR 사용 가능</span> · 언어 <b>${esc(ocr.lang || 'ko-KR')}</b>` +
        ` · 엔진 <code>Windows.Media.Ocr</code><br><span class="muted">조회된 인식 언어: ${esc((ocr.langs || []).join(', ') || ocr.lang || 'ko-KR')}</span>`;
    } else {
      const reason = String(ocr.reason || '');
      const hasGuide = /시간 및 언어/.test(reason);
      els.setOcrInfo.innerHTML = `<span class="bad">⚠ 한국어 OCR을 사용할 수 없습니다</span>` +
        (reason ? `<br>${esc(reason)}` : '') +
        (hasGuide ? '' : `<br><span class="muted">설치 경로: Windows 설정 → 시간 및 언어 → 언어 및 지역 → 한국어 → 언어 옵션 → OCR 설치 → 앱 다시 시작.</span>`) +
        `<br><span class="muted">지금도 조과 스냅 이미지는 정상 저장됩니다.</span>` +
        ((ocr.langs && ocr.langs.length) ? `<br><span class="muted">현재 인식 가능 언어: ${esc(ocr.langs.join(', '))}</span>` : '');
    }
  }
}

function openSettings() {
  if (!APP.state) return;
  syncSettingsDialog(APP.state);
  if (els.uploadStatus) els.uploadStatus.textContent = '';
  if (els.settingsDlg && !els.settingsDlg.open) els.settingsDlg.showModal();
}

async function saveSettings() {
  const patch = {};
  if (els.setMonitor && els.setMonitor.value) {
    const mi = parseInt(els.setMonitor.value, 10);
    if (Number.isFinite(mi) && mi >= 1) patch.monitorIndex = mi;
  }
  if (els.setHotkey && els.setHotkey.value) patch.hotkey = els.setHotkey.value;
  if (els.setPreset && els.setPreset.value) {
    const curPreset = (APP.state && APP.state.settings && APP.state.settings.preset) || 'auto';
    if (els.setPreset.value !== curPreset) patch.preset = els.setPreset.value;
  }
  if (els.setF12Folder && els.setF12Folder.value.trim()) patch.f12Folder = els.setF12Folder.value.trim();
  if (els.setPlayerName) patch.playerName = els.setPlayerName.value.trim();
  const res = await api('/api/settings', patch);
  if (!res.ok) { toast(res.error || '설정을 저장하지 못했습니다.', 'err', 5000); return; }
  els.settingsDlg.close();
  toast('설정을 저장했습니다.', 'ok');
  await pollState();
}

async function uploadShotFiles(files) {
  const list = Array.from(files || []).filter((f) => /\.(png|jpe?g|webp)$/i.test(f.name) || /^image\//.test(f.type || ''));
  if (!list.length) { toast('스크린샷 이미지 파일(PNG · JPG · WEBP)을 골라 주세요.', 'warn'); return; }
  let ok = 0, fail = 0;
  for (let i = 0; i < list.length; i++) {
    const f = list[i];
    if (els.uploadStatus) els.uploadStatus.textContent = `처리 중… ${i + 1}/${list.length} (${f.name})`;
    try {
      const res = await fetch(`/api/shot?name=${encodeURIComponent(f.name)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: f, cache: 'no-store',
      });
      const obj = await res.json().catch(() => null);
      if (res.ok && obj && obj.ok) ok++; else fail++;
    } catch (e) { fail++; }
  }
  if (els.uploadStatus) els.uploadStatus.textContent = `${ok}장 기록 완료${fail ? ` · ${fail}장 실패` : ''}`;
  if (ok) toast(`스샷 ${ok}장을 조과 스냅으로 기록했습니다.`, 'ok');
  if (fail) toast(`스샷 ${fail}장을 처리하지 못했습니다.`, 'err');
  await pollState();
}

/* --------------------------------------------------------------------------
   8.5) 👤 닉네임 · 🌐 공유 방 · 🗺 수역 지도
   -------------------------------------------------------------------------- */
async function commitPlayerName() {
  if (!els.inpPlayerName || !APP.state) return;
  const val = (els.inpPlayerName.value || '').trim();
  const cur = (APP.state.settings && APP.state.settings.playerName) || '';
  if (val === cur) return;
  const res = await api('/api/settings', { playerName: val });
  if (!res.ok) toast(res.error || '닉네임을 저장하지 못했습니다.', 'err');
  else toast(val ? `닉네임을 ‘${val}’(으)로 저장했습니다.` : '닉네임을 비웠습니다.', 'ok');
  await pollState();
}

/* ---------- 🌐 공유 방 ---------- */
function syncRoomInputs(s) {
  const st = (s && s.settings) || {};
  if (els.setSyncUrl && els.setSyncUrl.value !== (st.syncUrl || '')) els.setSyncUrl.value = st.syncUrl || '';
  if (els.setRoomCode && els.setRoomCode.value !== (st.roomCode || '')) els.setRoomCode.value = st.roomCode || '';
}

function renderRoomInfo(room) {
  room = room || {};
  const onlineUsers = Array.isArray(room.onlineUsers) ? room.onlineUsers : [];
  const onlineCount = (room.onlineCount != null && isFinite(+room.onlineCount)) ? Math.max(0, +room.onlineCount) : onlineUsers.length;
  if (els.roomStatus) {
    if (!room.enabled) {
      els.roomStatus.innerHTML = `⚪ <b>꺼짐</b> — 릴레이 주소와 방 코드를 둘 다 넣고 저장하면 켜집니다. 꺼져 있으면 아무 것도 전송·수신하지 않습니다.`;
    } else {
      const when = room.lastSyncAt ? clockSecOf(room.lastSyncAt) : '—';
      const dot = room.connected ? '🟢 연결됨' : (room.lastError ? '🟠 연결 오류' : '🟡 연결 중…');
      els.roomStatus.innerHTML = `${dot} · 방 <b>${esc(room.roomCode)}</b>${room.customized ? '' : ' <span class="room-def-tag">기본 방</span>'} · 👥 접속 ${onlineCount}명 · 보냄 ${fmtInt(room.sent || 0)} · 받음 ${fmtInt(room.received || 0)} · 대기 ${fmtInt(room.pending || 0)} · 마지막 동기화 ${esc(when)}` +
        (room.lastError ? `<br><span class="bad">${esc(room.lastError)}</span> <span class="small-note">(오프라인이어도 조용히 다시 시도합니다)</span>` : '') +
        `<br><span class="mono small-note">${esc(room.syncUrl || '')}</span>`;
    }
  }
  if (els.roomOnlineCount) els.roomOnlineCount.textContent = room.enabled ? `${onlineCount}명` : '';
  if (els.roomOnlineList) {
    if (!room.enabled) {
      els.roomOnlineList.innerHTML = '<span class="muted small-note">공유 방이 꺼져 있어 접속자를 세지 않습니다.</span>';
    } else if (!room.connected) {
      els.roomOnlineList.innerHTML = '<span class="muted small-note">오프라인 — 연결되면 접속자가 표시됩니다.</span>';
    } else if (!onlineUsers.length) {
      els.roomOnlineList.innerHTML = '<span class="muted small-note">아직 표시할 접속자가 없습니다.</span>';
    } else {
      els.roomOnlineList.innerHTML = onlineUsers.map((u) => {
        const nick = String((u && (u.nick || u.nickname)) || '익명').trim() || '익명';
        return `<span class="online-chip">👤 ${esc(nick)}</span>`;
      }).join(' ');
    }
  }
  const remote = Array.isArray(room.remote) ? room.remote : [];
  if (els.roomCount) els.roomCount.textContent = remote.length ? `${remote.length}건` : '';
  if (els.roomList) {
    if (!remote.length) {
      els.roomList.innerHTML = '<div class="muted small-note">아직 받은 조과가 없습니다. 같은 방의 다른 플레이어가 조과를 보내면 여기에 표시됩니다.</div>';
    } else {
      els.roomList.innerHTML = remote.map((r) => {
        const fish = r.fish || '어종 미인식';
        const wt = r.weightG != null ? fmtWeightShort(r.weightG) : null;
        const ln = r.lengthCm != null ? fmtLengthShort(r.lengthCm) : null;
        const c = coordText(r.x, r.y);
        const wb = r.waterbodyName || r.waterbody || '';
        const tm = r.capturedAt ? clockSecOf(r.capturedAt) : '—';
        const gHtml = gradePillsHtml(r);
        const sTxt = fmtSilver(r.silverEst);
        return `<div class="room-item"><span class="ri-who">👤 ${esc(r.playerName || '플레이어')}</span><span class="ri-fish">${esc(fish)}</span>` +
          gHtml + (wt ? `<span class="ri-m">${esc(wt)}</span>` : '') + (ln ? `<span class="ri-m">${esc(ln)}</span>` : '') +
          (sTxt != null ? `<span class="ri-m ri-silver"><i class="silver-coin" aria-hidden="true"></i>~${esc(sTxt)} 은화</span>` : '') +
          (c ? `<span class="ri-coord">📍 ${esc(c)}</span>` : '') + (wb ? `<span class="ri-wb">${esc(wb)}</span>` : '') +
          `<span class="ri-time mono">${esc(tm)}</span></div>`;
      }).join('');
    }
  }
}

function openRoom() {
  if (!APP.state) return;
  syncRoomInputs(APP.state);
  renderRoomInfo(APP.state.room || {});
  if (els.roomDlg && !els.roomDlg.open) els.roomDlg.showModal();
}

async function saveRoom() {
  const patch = {
    syncUrl: ((els.setSyncUrl && els.setSyncUrl.value) || '').trim(),
    roomCode: ((els.setRoomCode && els.setRoomCode.value) || '').trim(),
  };
  const res = await api('/api/settings', patch);
  if (!res.ok) { toast(res.error || '공유 방 설정을 저장하지 못했습니다.', 'err', 5000); return; }
  if (els.roomDlg) els.roomDlg.close();
  toast((patch.syncUrl && patch.roomCode) ? `공유 방 ‘${patch.roomCode}’ 설정을 저장했습니다 — 백그라운드로 조과를 주고받습니다.` : '공유 방을 껐습니다 — 다시 켤 때까지 아무 것도 전송·수신하지 않습니다.', 'ok', 4000);
  await pollState();
}

async function roomSyncNow() {
  const res = await api('/api/room/sync', {});
  if (!res.ok) toast(res.error || '공유 방 동기화를 실행하지 못했습니다.', 'err');
  else if (res.room && res.room.error) toast('공유 방: ' + res.room.error, 'warn', 4000);
  else toast('공유 방 동기화를 실행했습니다.', 'ok');
  await pollState();
}

async function roomClearRemote() {
  const res = await api('/api/room/clear', {});
  if (!res.ok) toast('받은 조과 목록을 비우지 못했습니다.', 'err');
  await pollState();
}

/* ---------- 🗺 수역 지도 ---------- */
const speciesColorCache = new Map();
function speciesColor(name) {
  const key = String(name || '');
  if (speciesColorCache.has(key)) return speciesColorCache.get(key);
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) % 360;
  const hue = (h * 47 + 24) % 360;
  const c = `hsl(${hue} 68% 48%)`;
  speciesColorCache.set(key, c);
  return c;
}
function weightRadius(g) {
  const w = Math.max(1, +g || 0);
  return clamp(3.2 + (Math.log10(w) - 1) * 2.1, 3.2, 12);
}

const map = {
  wrap: null, canvas: null, ctx: null, CSSW: 0, CSSH: 0, dpr: 1, ro: null,
  view: { scale: 5, ox: 0, oy: 0 }, fitScale: 5, fitted: false,
  drag: null, hover: null, pin: null, images: new Map(),
};

/* v1.3.4 🗺 지도 핀 3종 색 — ● 민트(내 조과) · ● 하늘(다른 사람) · ◆ 호박색(활성 포인트) */
const MAP_COLORS = {
  mine: { fill0: '#6ee7b7', fill1: '#10b981', stroke: '#065f46' },
  peer: { fill0: '#7dd3fc', fill1: '#0ea5e9', stroke: '#4338ca' },
  spot: { fill0: '#fef3c7', fill1: '#fbbf24', fill2: '#d97706', ink: '#4a1f04' },
};
const LAYER_PREF = { peers: 'rf4pc.showPeers', spots: 'rf4pc.showActiveSpots' };

function mapPoints() {
  const s = APP.state; if (!s) return [];
  return (s.records || []).filter((r) => r.x != null && r.y != null && Number.isFinite(+r.x) && Number.isFinite(+r.y));
}

/* 👥 다른 사람 조과 — 공유 방 remote 중 현재 수역 · 내 닉네임 제외 */
function peerPoints() {
  const s = APP.state; if (!s) return [];
  const room = s.room || {};
  const remote = Array.isArray(room.remote) ? room.remote : [];
  const wb = activeWaterbody();
  const wbId = wb ? wb.id : '';
  const myNick = String((s.settings && s.settings.playerName) || '').trim().toLowerCase();
  const out = [];
  for (const r of remote) {
    if (!r || r.x == null || r.y == null) continue;
    if (!Number.isFinite(+r.x) || !Number.isFinite(+r.y)) continue;
    const rw = String(r.waterbody || '').trim();
    if (rw) {
      if (rw !== wbId) continue;
    } else {
      const rwn = String(r.waterbodyName || '').trim();
      if (!rwn || !wb || (rwn !== wb.ko && rwn !== wb.en)) continue;
    }
    const nick = String(r.playerName || r.player || '').trim().toLowerCase();
    if (myNick && nick && nick === myNick) continue;
    out.push(r);
  }
  return out;
}

/* 🔥 오늘의 활성 포인트 (rf4db · 현재 수역) */
function activeSpotsForCurrent() {
  const wb = activeWaterbody(); if (!wb) return [];
  const store = APP.activeSpots && APP.activeSpots.spots;
  const arr = store && Array.isArray(store[wb.id]) ? store[wb.id] : [];
  return arr.map((spot, i) => Object.assign({}, spot, { rank: i + 1 }))
    .filter((spot) => Number.isFinite(+spot.x) && Number.isFinite(+spot.y));
}
function spotMarkerRadius(spot) {
  const rank = spot && spot.rank ? spot.rank : 99;
  const base = rank <= 3 ? 13 : rank <= 10 ? 11 : 9.5;
  const heat = Math.log10(Math.max(1, +spot.catches || 0) + 1);
  return clamp(base + Math.min(2.5, (heat - 1) * 0.8), 9, 15.5);
}

function loadWaterbodyImage(wb) {
  if (!wb) return null;
  let entry = map.images.get(wb.id);
  if (entry) return entry;
  const img = new Image();
  entry = { img, loaded: false, failed: false };
  map.images.set(wb.id, entry);
  img.decoding = 'async';
  img.onload = () => { entry.loaded = true; if (activeWaterbody().id === wb.id) drawMap(); };
  img.onerror = () => { entry.failed = true; if (activeWaterbody().id === wb.id) drawMap(); };
  img.src = wb.img;
  return entry;
}
function currentWaterbodyImage(wb) {
  if (!wb) return null;
  const entry = loadWaterbodyImage(wb);
  if (entry && entry.loaded && entry.img.naturalWidth) return entry.img;
  return null;
}
function worldToScreen(x, y) {
  const v = map.view;
  return { x: v.ox + x * v.scale, y: v.oy - y * v.scale };
}
function resizeMapCanvas() {
  if (!map.wrap || !map.canvas) return;
  const rect = map.wrap.getBoundingClientRect();
  const w = Math.max(120, Math.round(rect.width));
  const h = Math.max(120, Math.round(rect.height));
  const dpr = window.devicePixelRatio || 1;
  map.CSSW = w; map.CSSH = h; map.dpr = dpr;
  map.canvas.width = Math.round(w * dpr); map.canvas.height = Math.round(h * dpr);
  map.ctx = map.canvas.getContext('2d');
  map.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
function fitMap() {
  if (!map.CSSW) return;
  const W = map.CSSW, H = map.CSSH;
  const wb = activeWaterbody();
  let minX = wb.bounds[0], minY = wb.bounds[1], maxX = wb.bounds[2], maxY = wb.bounds[3];
  if (!(maxX > minX) || !(maxY > minY)) { minX = 0; maxX = 100; minY = 0; maxY = 100; }
  const sx = Math.max(1, maxX - minX), sy = Math.max(1, maxY - minY);
  const pad = 1.04;
  const scale = Math.max(0.001, Math.min(W / (sx * pad), H / (sy * pad)));
  map.view.scale = scale; map.fitScale = scale;
  map.view.ox = W / 2 - (minX + maxX) / 2 * scale;
  map.view.oy = H / 2 + (minY + maxY) / 2 * scale;
  map.fitted = true;
  drawMap();
}
function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const n = raw / p;
  let m = 1; if (n > 5) m = 10; else if (n > 2) m = 5; else if (n > 1) m = 2;
  return m * p;
}
function fmtAxis(v, step) {
  if (Math.abs(v) < 1e-9) return '0';
  const dec = step < 1 ? Math.min(3, Math.max(0, Math.ceil(-Math.log10(step) - 1e-9))) : 0;
  return v.toFixed(dec).replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1');
}
function drawMapGrid(ctx, W, H, v, onImage) {
  const step = niceStep(76 / v.scale);
  ctx.save();
  ctx.lineWidth = 1;
  ctx.strokeStyle = onImage ? 'rgba(90,60,25,.22)' : 'rgba(120,90,55,.20)';
  ctx.fillStyle = onImage ? 'rgba(60,40,20,.90)' : 'rgba(120,90,60,.85)';
  ctx.font = '10.5px ui-monospace, Consolas, monospace';
  const xMin = (0 - v.ox) / v.scale, xMax = (W - v.ox) / v.scale;
  const yMax = (v.oy - 0) / v.scale, yMin = (v.oy - H) / v.scale;
  const startX = Math.ceil(xMin / step) * step, startY = Math.ceil(yMin / step) * step;
  ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
  let guard = 0;
  for (let x = startX; x <= xMax + 1e-9 && guard++ < 200; x += step) {
    const sx = Math.round(v.ox + x * v.scale) + 0.5;
    ctx.beginPath(); ctx.moveTo(sx, 0); ctx.lineTo(sx, H - 16); ctx.stroke();
    ctx.fillText(fmtAxis(x, step), sx, H - 3);
  }
  ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  guard = 0;
  for (let y = startY; y <= yMax + 1e-9 && guard++ < 200; y += step) {
    const sy = Math.round(v.oy - y * v.scale) + 0.5;
    ctx.beginPath(); ctx.moveTo(0, sy); ctx.lineTo(W, sy); ctx.stroke();
    if (Math.abs(sy - H / 2) > 10) ctx.fillText(fmtAxis(y, step), 6, sy - 8);
  }
  ctx.restore();
}
function drawNorthMark(ctx) {
  ctx.save();
  ctx.fillStyle = 'rgba(255,250,242,.92)'; roundRect(ctx, 8, 8, 36, 34, 8); ctx.fill();
  ctx.strokeStyle = 'rgba(180,120,60,.30)'; ctx.lineWidth = 1; roundRect(ctx, 8.5, 8.5, 35, 33, 8); ctx.stroke();
  ctx.fillStyle = '#8a5a30'; ctx.font = '700 11px ui-monospace, Consolas, monospace'; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  ctx.fillText('N', 26, 11);
  ctx.strokeStyle = '#b45309'; ctx.fillStyle = '#b45309'; ctx.lineWidth = 2; ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(26, 36); ctx.lineTo(26, 25); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(26, 22); ctx.lineTo(22, 28); ctx.lineTo(30, 28); ctx.closePath(); ctx.fill();
  ctx.restore();
}
function drawWaterbodyImage(ctx, wb, img, v) {
  const b = wb.bounds;
  const x = v.ox + b[0] * v.scale, y = v.oy - b[3] * v.scale;
  const w = (b[2] - b[0]) * v.scale, h = (b[3] - b[1]) * v.scale;
  ctx.save();
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(img, x, y, w, h);
  ctx.fillStyle = 'rgba(120,80,25,.07)';
  ctx.fillRect(x, y, w, h);
  ctx.restore();
}
function drawWaterbodyStatus(ctx, W, H, wb) {
  const entry = map.images.get(wb.id);
  ctx.save();
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.font = '600 13px "Noto Sans KR","Malgun Gothic",sans-serif';
  const failed = !!(entry && entry.failed);
  const msg = failed ? `지도 이미지를 불러오지 못했습니다 (${wb.img}) — web/maps 폴더를 확인해 주세요` : `${wb.ko} 지도 불러오는 중…`;
  const tw = Math.min(W - 24, ctx.measureText(msg).width + 24);
  ctx.fillStyle = 'rgba(255,250,242,.94)'; roundRect(ctx, (W - tw) / 2, H / 2 - 17, tw, 34, 9); ctx.fill();
  ctx.fillStyle = failed ? '#b91c1c' : '#4a3a2f';
  ctx.fillText(msg, W / 2, H / 2);
  ctx.restore();
}
function updateMapHeader() {
  const wb = activeWaterbody();
  if (!wb) return;
  const b = wb.bounds;
  if (els.mapBadge) els.mapBadge.innerHTML = `<b>${esc(wb.ko)}</b><span>Lv.${esc(wb.level)} · ${esc(wb.en)}</span>`;
  if (els.mapBounds) els.mapBounds.textContent = `좌표 X ${b[0]}~${b[2]} · Y ${b[1]}~${b[3]}`;
}
function updateMapEmpty() {
  if (!els.mapEmpty) return;
  const mine = mapPoints().length;
  const peers = APP.showPeers ? peerPoints().length : 0;
  const spots = APP.showActiveSpots ? activeSpotsForCurrent().length : 0;
  if (mine || peers || spots) { els.mapEmpty.hidden = true; return; }
  els.mapEmpty.hidden = false;
  els.mapEmpty.innerHTML = `<img class="map-empty-mascot" src="assets/sundae-waiting.png" alt="낚시하는 순대"><b>아직 좌표가 기록된 조과가 없습니다</b><span>게임 화면 오른쪽 아래 HUD 의 <code>X:Y</code> 좌표가 자동 감지 중에 읽히면, 이 수역의 조과가 여기 지도에 핀으로 표시됩니다.</span>`;
}
/* ● 원형 핀 — 내 조과(민트) · 다른 사람(하늘+남색 테두리) */
function drawCatchPin(ctx, p, r, kind, selected, hovered) {
  const col = kind === 'peer' ? MAP_COLORS.peer : MAP_COLORS.mine;
  const rad = weightRadius(r.weightG);
  ctx.save();
  ctx.shadowColor = kind === 'peer' ? 'rgba(67,56,202,.38)' : 'rgba(6,95,70,.34)';
  ctx.shadowBlur = 4;
  const grad = ctx.createRadialGradient(p.x - rad * 0.35, p.y - rad * 0.4, rad * 0.12, p.x, p.y, rad);
  grad.addColorStop(0, col.fill0);
  grad.addColorStop(1, col.fill1);
  ctx.beginPath(); ctx.arc(p.x, p.y, rad, 0, Math.PI * 2);
  ctx.fillStyle = grad; ctx.globalAlpha = selected ? 1 : 0.96; ctx.fill(); ctx.globalAlpha = 1;
  ctx.shadowColor = 'transparent'; ctx.shadowBlur = 0;
  if (kind === 'peer') {
    ctx.lineWidth = selected || hovered ? 2.4 : 2;
    ctx.strokeStyle = selected ? '#fffaf2' : col.stroke; ctx.stroke();
    ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(1.5, rad * 0.26), 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(255,250,242,.95)'; ctx.fill();
  } else if (selected || hovered) {
    ctx.lineWidth = 2.2; ctx.strokeStyle = selected ? '#fffaf2' : 'rgba(255,250,242,.88)'; ctx.stroke();
  } else {
    ctx.lineWidth = 1.4; ctx.strokeStyle = col.stroke; ctx.stroke();
  }
  ctx.restore();
}
/* ◆ 호박색 다이아몬드 핀 — 오늘의 활성 포인트 (은은한 발광 + 순위 숫자) */
function drawSpotMarker(ctx, p, spot, hovered) {
  const R = spotMarkerRadius(spot);
  const top3 = spot.rank <= 3;
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(p.x, p.y - R); ctx.lineTo(p.x + R, p.y); ctx.lineTo(p.x, p.y + R); ctx.lineTo(p.x - R, p.y); ctx.closePath();
  ctx.shadowColor = top3 ? 'rgba(245,158,11,1)' : 'rgba(245,158,11,.85)';
  ctx.shadowBlur = hovered ? 20 : (top3 ? 15 : 9);
  const g = ctx.createLinearGradient(p.x - R, p.y - R, p.x + R, p.y + R);
  g.addColorStop(0, MAP_COLORS.spot.fill0);
  g.addColorStop(0.4, MAP_COLORS.spot.fill1);
  g.addColorStop(1, MAP_COLORS.spot.fill2);
  ctx.fillStyle = g; ctx.fill();
  ctx.shadowColor = 'transparent'; ctx.shadowBlur = 0;
  ctx.lineWidth = 2.2; ctx.strokeStyle = '#fffaf2'; ctx.stroke();
  ctx.lineWidth = hovered ? 2.4 : 1.1; ctx.strokeStyle = hovered ? '#7c2d12' : 'rgba(120,53,15,.72)'; ctx.stroke();
  ctx.fillStyle = MAP_COLORS.spot.ink;
  ctx.font = `700 ${top3 ? 11.5 : 9.5}px "Jua", "Noto Sans KR", sans-serif`;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(String(spot.rank), p.x, p.y + 0.5);
  ctx.restore();
}
function drawMap() {
  const ctx = map.ctx;
  if (!ctx || !map.CSSW) return;
  const W = map.CSSW, H = map.CSSH, v = map.view;
  ctx.clearRect(0, 0, W, H);
  const bg = ctx.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, '#f8f0e2'); bg.addColorStop(1, '#efe2cd');
  ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
  const wb = activeWaterbody();
  const img = wb ? currentWaterbodyImage(wb) : null;
  if (img && wb) drawWaterbodyImage(ctx, wb, img, v);
  drawMapGrid(ctx, W, H, v, !!img);
  const hoverType = map.hover ? map.hover.type : null;
  const hoverCatchId = hoverType === 'catch' ? map.hover.id : null;
  const hoverPeerId = hoverType === 'peer' ? map.hover.id : null;
  const hoverSpotRank = hoverType === 'spot' ? map.hover.spot.rank : null;
  // 1) 🔥 활성 포인트 (호박색 다이아몬드) — 맨 아래 레이어
  if (APP.showActiveSpots) {
    const spots = activeSpotsForCurrent().slice().sort((a, b) => b.rank - a.rank);
    for (const spot of spots) {
      const p = worldToScreen(+spot.x, +spot.y);
      if (p.x < -24 || p.y < -24 || p.x > W + 24 || p.y > H + 24) continue;
      drawSpotMarker(ctx, p, spot, spot.rank === hoverSpotRank);
    }
  }
  // 2) 👥 다른 사람 조과 (하늘색 원)
  if (APP.showPeers) {
    const ppts = peerPoints().slice().sort((a, b) => (b.weightG || 0) - (a.weightG || 0));
    for (const r of ppts) {
      const p = worldToScreen(+r.x, +r.y);
      if (p.x < -20 || p.y < -20 || p.x > W + 20 || p.y > H + 20) continue;
      drawCatchPin(ctx, p, r, 'peer', false, r.id === hoverPeerId);
    }
  }
  // 3) ● 내 조과 (민트색 원) — 맨 위 레이어
  const pts = mapPoints().slice().sort((a, b) => (b.weightG || 0) - (a.weightG || 0));
  for (const r of pts) {
    const p = worldToScreen(+r.x, +r.y);
    if (p.x < -20 || p.y < -20 || p.x > W + 20 || p.y > H + 20) continue;
    drawCatchPin(ctx, p, r, 'mine', r.id === APP.selectedClipId, r.id === hoverCatchId);
  }
  if (wb && !img) drawWaterbodyStatus(ctx, W, H, wb);
  drawNorthMark(ctx);
  updateMapEmpty();
}
function zoomMapAt(factor, cx, cy) {
  const v = map.view;
  const minS = (map.fitScale || 1) * 0.25, maxS = (map.fitScale || 1) * 60;
  const ns = clamp(v.scale * factor, minS, maxS); const k = ns / v.scale;
  v.ox = cx - (cx - v.ox) * k; v.oy = cy - (cy - v.oy) * k; v.scale = ns;
  drawMap();
}
function hitTestMap(mx, my) {
  const pts = mapPoints();
  let best = null, bd = Infinity;
  for (const r of pts) {
    const p = worldToScreen(+r.x, +r.y);
    const d = Math.hypot(p.x - mx, p.y - my);
    const lim = Math.max(11, weightRadius(r.weightG) + 4);
    if (d <= lim && d < bd) { best = r; bd = d; }
  }
  return best;
}
/* 세 레이어 중 마우스에 가장 가까운 핀 찾기 (켜져 있는 레이어만) */
function hitTestAny(mx, my) {
  let best = null, bestScore = Infinity;
  const consider = (hit, dist, lim) => {
    if (dist <= lim) {
      const score = dist / lim;
      if (score < bestScore) { bestScore = score; best = hit; }
    }
  };
  for (const r of mapPoints()) {
    const p = worldToScreen(+r.x, +r.y);
    const lim = Math.max(11, weightRadius(r.weightG) + 4);
    consider({ type: 'catch', id: r.id, rec: r, hit: r }, Math.hypot(p.x - mx, p.y - my), lim);
  }
  if (APP.showPeers) {
    for (const r of peerPoints()) {
      const p = worldToScreen(+r.x, +r.y);
      const lim = Math.max(11, weightRadius(r.weightG) + 4);
      consider({ type: 'peer', id: r.id, rec: r, hit: r }, Math.hypot(p.x - mx, p.y - my), lim);
    }
  }
  if (APP.showActiveSpots) {
    for (const spot of activeSpotsForCurrent()) {
      const p = worldToScreen(+spot.x, +spot.y);
      const lim = Math.max(12, spotMarkerRadius(spot) + 2);
      consider({ type: 'spot', id: 'spot-' + spot.rank, spot: spot, hit: spot }, Math.hypot(p.x - mx, p.y - my), lim);
    }
  }
  return best;
}
function positionTip(tip, mx, my) {
  tip.hidden = false;
  const W = map.wrap.clientWidth, H = map.wrap.clientHeight;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  let x = mx + 14, y = my + 14;
  if (x + tw > W - 6) x = mx - tw - 12;
  if (y + th > H - 6) y = my - th - 12;
  x = clamp(x, 6, Math.max(6, W - tw - 6)); y = clamp(y, 6, Math.max(6, H - th - 6));
  tip.style.left = x + 'px'; tip.style.top = y + 'px';
}
function showMapTip(r, mx, my) {
  const tip = els.mapTip; if (!tip) return;
  const fish = r.fish || (r.ocrStatus === 'pending' ? 'OCR 인식 중…' : '어종 미인식');
  const wt = r.weightG != null ? fmtWeightShort(r.weightG) : null;
  const ln = r.lengthCm != null ? fmtLengthShort(r.lengthCm) : null;
  const c = coordText(r.x, r.y);
  tip.innerHTML = `<b><i class="sp-dot" style="background:${speciesColor(r.fish)}"></i>${esc(fish)}${wt ? ' · ' + esc(wt) : ''}</b>` +
    `<div>👤 ${esc(r.playerName || '—')}${ln ? ' · ' + esc(ln) : ''} · ${esc(clockSecOf(r.capturedAt))}</div>` +
    `<div class="tip-dim">📍 ${esc(c)}${r.waterbodyName ? ' · ' + esc(r.waterbodyName) : ''}</div>`;
  positionTip(tip, mx, my);
}
/* 👥 친구(공유 방) 조과 툴팁 — 닉네임 · 어종 · 무게 */
function showPeerTip(r, mx, my) {
  const tip = els.mapTip; if (!tip) return;
  const fish = r.fish || '어종 미인식';
  const wt = r.weightG != null ? fmtWeightShort(r.weightG) : null;
  const ln = r.lengthCm != null ? fmtLengthShort(r.lengthCm) : null;
  const c = coordText(r.x, r.y);
  tip.innerHTML = `<b><i class="peer-dot"></i>👤 ${esc(r.playerName || r.player || '플레이어')} · ${esc(fish)}${wt ? ' · ' + esc(wt) : ''}</b>` +
    `<div>🌐 친구 조과${ln ? ' · ' + esc(ln) : ''}${r.capturedAt ? ' · ' + esc(clockSecOf(r.capturedAt)) : ''}</div>` +
    `<div class="tip-dim">📍 ${esc(c)}${r.waterbodyName ? ' · ' + esc(r.waterbodyName) : ''}</div>`;
  positionTip(tip, mx, my);
}
/* 🔥 활성 포인트 툴팁 — 좌표 · 조과 수 · 어종 */
function showSpotTip(spot, mx, my) {
  const tip = els.mapTip; if (!tip) return;
  const fishes = Array.isArray(spot.fishes) ? spot.fishes : [];
  const fishTxt = fishes.slice(0, 5).map(esc).join(' · ') || '어종 정보 없음';
  const c = spot.coord || coordText(spot.x, spot.y);
  const upMs = APP.activeSpots && APP.activeSpots.updatedAt ? Date.parse(APP.activeSpots.updatedAt) : NaN;
  const upd = !isNaN(upMs) ? ` · 기준 ${esc(clockSecOf(upMs))}` : '';
  tip.innerHTML = `<b><i class="spot-diamond"></i>🔥 활성 포인트 #${esc(spot.rank)}</b>` +
    `<div class="tip-hot">📍 ${esc(c)} · 최근 조과 ${esc(fmtInt(spot.catches || 0))}건</div>` +
    `<div class="tip-fish">${fishTxt}</div>` +
    `<div class="tip-dim">rf4db 오늘의 핫스팟${upd}</div>`;
  positionTip(tip, mx, my);
}
function showHitTip(hit, mx, my) {
  if (!hit) return;
  if (hit.type === 'spot') return showSpotTip(hit.spot, mx, my);
  if (hit.type === 'peer') return showPeerTip(hit.rec, mx, my);
  return showMapTip(hit.rec, mx, my);
}
function setupMap() {
  map.wrap = els.mapWrap; map.canvas = els.mapCanvas;
  if (!map.wrap || !map.canvas) return;
  resizeMapCanvas();
  if (typeof ResizeObserver !== 'undefined') {
    map.ro = new ResizeObserver(() => {
      if (els.mapWrap && els.mapWrap.hidden) return;
      resizeMapCanvas();
      if (!map.fitted) fitMap(); else drawMap();
    });
    map.ro.observe(map.wrap);
  }
  const canvas = map.canvas;
  canvas.addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    map.pin = null;
    map.drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, ox: map.view.ox, oy: map.view.oy, moved: false };
    try { canvas.setPointerCapture(e.pointerId); } catch (err) {}
    canvas.classList.add('dragging');
    if (els.mapTip) els.mapTip.hidden = true;
  });
  canvas.addEventListener('pointermove', (e) => {
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    if (map.drag && map.drag.id === e.pointerId) {
      const dx = e.clientX - map.drag.sx, dy = e.clientY - map.drag.sy;
      if (Math.abs(dx) + Math.abs(dy) > 3) map.drag.moved = true;
      if (map.drag.moved) { map.view.ox = map.drag.ox + dx; map.view.oy = map.drag.oy + dy; drawMap(); }
      return;
    }
    const hit = hitTestAny(mx, my);
    if (hit) {
      map.pin = null;
      const key = hit.type + ':' + hit.id;
      const changed = !map.hover || (map.hover.type + ':' + map.hover.id) !== key;
      map.hover = hit;
      showHitTip(hit, mx, my);
      if (changed) drawMap();
    } else if (map.pin) {
      showHitTip(map.pin.hit, map.pin.mx, map.pin.my);
    } else if (map.hover) {
      map.hover = null;
      if (els.mapTip) els.mapTip.hidden = true;
      drawMap();
    }
  });
  const endDrag = (e) => {
    if (!map.drag || map.drag.id !== e.pointerId) return;
    const d = map.drag; map.drag = null; canvas.classList.remove('dragging');
    try { canvas.releasePointerCapture(e.pointerId); } catch (err) {}
    if (!d.moved) {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left, my = e.clientY - rect.top;
      const hit = hitTestAny(mx, my);
      if (hit) {
        if (hit.type === 'catch') {
          APP.selectedClipId = hit.id; openClip(hit.id); drawMap();
        } else {
          map.hover = hit; map.pin = { hit, mx, my }; showHitTip(hit, mx, my); drawMap();
        }
      } else {
        map.pin = null;
        if (map.hover) { map.hover = null; if (els.mapTip) els.mapTip.hidden = true; drawMap(); }
      }
    }
  };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', () => { if (map.drag) { map.drag = null; canvas.classList.remove('dragging'); } });
  canvas.addEventListener('pointerleave', () => {
    if (map.pin) return; // 클릭으로 고정한 툴팁은 그대로 둔다
    if (map.hover) { map.hover = null; if (els.mapTip) els.mapTip.hidden = true; drawMap(); }
  });
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    zoomMapAt(Math.exp(-e.deltaY * 0.0015), e.clientX - rect.left, e.clientY - rect.top);
  }, { passive: false });
  els.mapZoomIn && els.mapZoomIn.addEventListener('click', () => zoomMapAt(1.4, map.CSSW / 2, map.CSSH / 2));
  els.mapZoomOut && els.mapZoomOut.addEventListener('click', () => zoomMapAt(1 / 1.4, map.CSSW / 2, map.CSSH / 2));
  els.mapFit && els.mapFit.addEventListener('click', () => fitMap());
  els.mapToggle && els.mapToggle.addEventListener('click', () => {
    if (!els.mapWrap) return;
    const hide = !els.mapWrap.hidden;
    els.mapWrap.hidden = hide;
    els.mapToggle.textContent = hide ? '펼치기' : '접기';
    els.mapToggle.setAttribute('aria-expanded', hide ? 'false' : 'true');
    syncNotepadHeight();
    if (!hide) { resizeMapCanvas(); if (!map.fitted) fitMap(); else drawMap(); }
  });
  // v1.3.4 🔥 지도 레이어 체크박스 (기본값 둘 다 켜짐 — 저장된 선택이 없으면 두 레이어 모두 표시)
  els.chkPeerSpots && els.chkPeerSpots.addEventListener('change', () => {
    APP.showPeers = !!els.chkPeerSpots.checked;
    try { localStorage.setItem(LAYER_PREF.peers, APP.showPeers ? '1' : '0'); } catch (err) {}
    map.hover = null; map.pin = null; if (els.mapTip) els.mapTip.hidden = true;
    syncMapLayerUI(); drawMap();
  });
  els.chkActiveSpots && els.chkActiveSpots.addEventListener('change', () => {
    APP.showActiveSpots = !!els.chkActiveSpots.checked;
    try { localStorage.setItem(LAYER_PREF.spots, APP.showActiveSpots ? '1' : '0'); } catch (err) {}
    map.hover = null; map.pin = null; if (els.mapTip) els.mapTip.hidden = true;
    syncMapLayerUI(); drawMap();
    if (APP.showActiveSpots && !APP.activeSpots.fetchedAt) loadActiveSpots(false);
  });
}
function onMapWaterbodyChanged() {
  map.fitted = false;
  map.hover = null;
  map.pin = null;
  if (els.mapTip) els.mapTip.hidden = true;
  updateMapHeader();
  updateMapKingBadge();
  syncMapLayerUI();
  if (els.mapWrap && !els.mapWrap.hidden) { resizeMapCanvas(); fitMap(); }
  else drawMap();
}

/* ---------- 👑 v1.3.8 수역 총 무게 1등 왕관 배지 ----------
   현재 선택한 수역에서 최근 72시간(3일 — 공유 서버 보존 기간과 동일) 동안
   내 조과(records) + 공유 방 조과(room.remote)를 id 로 중복 제거해 합산하고,
   플레이어별 총 무게 → 마릿수 → 최대어 무게 순으로 순위를 낸다 (전부 프론트 계산). */
const KING_WINDOW_MS = 72 * 3600 * 1000;
const KING_TOP_N = 3;

function kingCatchWeightG(r) {
  if (!r) return 0;
  const raw = r.weightG != null ? r.weightG : r.weightGrams;
  const w = +raw;
  return Number.isFinite(w) && w > 0 ? w : 0;
}
function kingCatchInWaterbody(r, wb) {
  if (!r || !wb) return false;
  const wbId = String(r.waterbody || '').trim();
  if (wbId) return wbId === wb.id;
  const wbName = String(r.waterbodyName || '').trim();
  return !!wbName && (wbName === wb.ko || wbName === wb.en);
}
function buildMapKingRanking(nowMs) {
  const s = APP.state;
  if (!s) return [];
  const wb = activeWaterbody();
  if (!wb) return [];
  const now = (nowMs != null && Number.isFinite(+nowMs)) ? +nowMs : Date.now();
  const cutoff = now - KING_WINDOW_MS;
  const st = s.settings || {};
  const myName = String(st.playerName || '').trim();
  const records = Array.isArray(s.records) ? s.records : [];
  const remote = Array.isArray((s.room || {}).remote) ? s.room.remote : [];
  const seenIds = new Set();
  const groups = new Map();

  const add = (r, isOwn) => {
    if (!kingCatchInWaterbody(r, wb)) return;
    const w = kingCatchWeightG(r);
    if (!(w > 0)) return;
    const ts = +r.capturedAt;
    if (!Number.isFinite(ts) || ts < cutoff) return;
    const cid = String(r.id || '').trim();
    if (cid) {
      if (seenIds.has(cid)) return; // 내 조과가 공유 방으로 되돌아온 같은 id 는 두 번 세지 않는다
      seenIds.add(cid);
    }
    let nick;
    if (isOwn) nick = String(r.playerName || '').trim() || myName || '나';
    else nick = String(r.playerName || r.player || '').trim() || '익명';
    let g = groups.get(nick);
    if (!g) { g = { nick, totalG: 0, count: 0, maxG: 0 }; groups.set(nick, g); }
    g.totalG += w;
    g.count += 1;
    if (w > g.maxG) g.maxG = w;
  };
  for (const r of records) add(r, true);   // 내 조과 먼저 — 같은 id 의 원격 사본보다 우선
  for (const r of remote) add(r, false);

  return Array.from(groups.values()).sort((a, b) =>
    (b.totalG - a.totalG) ||
    (b.count - a.count) ||
    (b.maxG - a.maxG) ||
    a.nick.localeCompare(b.nick, 'ko')
  );
}
function fmtKingWeight(g) {
  const v = +g;
  if (!Number.isFinite(v) || v <= 0) return '0 g';
  if (v >= 1000) return `${(v / 1000).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} kg`;
  return `${fmtInt(v)} g`;
}
function updateMapKingBadge() {
  const el = els.mapKingBadge;
  if (!el) return;
  const wb = activeWaterbody();
  const wbName = wb ? wb.ko : '';
  const ranking = buildMapKingRanking();
  if (!ranking.length) {
    el.textContent = '👑 1등 · 아직 기록 없음';
    el.classList.add('empty');
    el.title = `${wbName} 최근 3일 총 무게 순위 — 아직 무게가 기록된 조과가 없습니다`;
    return;
  }
  const top = ranking[0];
  el.classList.remove('empty');
  el.textContent = `👑 1등 · ${top.nick} · ${fmtKingWeight(top.totalG)} (${top.count}마리)`;
  const lines = [`${wbName} 최근 3일 총 무게 순위`];
  ranking.slice(0, KING_TOP_N).forEach((g, i) => {
    lines.push(`${i + 1}위 ${g.nick} · ${fmtKingWeight(g.totalG)} (${g.count}마리)`);
  });
  el.title = lines.join('\n');
}

/* ---------- v1.3.4 🔥 지도 레이어(다른 사람 조과 · 활성 포인트) ---------- */
function loadMapLayerPrefs() {
  // v1.3.6: 저장된 값이 없으면 기본 켜짐 — 사용자가 끈 경우('0')에만 꺼짐
  try {
    APP.showPeers = localStorage.getItem(LAYER_PREF.peers) !== '0';
    APP.showActiveSpots = localStorage.getItem(LAYER_PREF.spots) !== '0';
  } catch (err) {
    APP.showPeers = true; APP.showActiveSpots = true;
  }
}
function syncMapLayerUI() {
  const peerBox = els.chkPeerSpots ? els.chkPeerSpots.closest('.layer-check') : null;
  const spotBox = els.chkActiveSpots ? els.chkActiveSpots.closest('.layer-check') : null;
  if (els.chkPeerSpots) els.chkPeerSpots.checked = !!APP.showPeers;
  if (els.chkActiveSpots) els.chkActiveSpots.checked = !!APP.showActiveSpots;
  if (peerBox) peerBox.classList.toggle('on', !!APP.showPeers);
  if (spotBox) spotBox.classList.toggle('on', !!APP.showActiveSpots);
  const mine = mapPoints().length;
  const peers = peerPoints().length;
  const spots = activeSpotsForCurrent().length;
  if (els.lgMineCount) els.lgMineCount.textContent = mine ? String(mine) : '';
  if (els.lgPeer) els.lgPeer.hidden = !APP.showPeers;
  if (els.lgPeerCount) els.lgPeerCount.textContent = peers ? String(peers) : '';
  if (els.lgSpot) els.lgSpot.hidden = !APP.showActiveSpots;
  if (els.lgSpotCount) els.lgSpotCount.textContent = spots ? String(spots) : '';
  if (els.mapSpotsUpdated) {
    const a = APP.activeSpots || {};
    if (!APP.showActiveSpots) els.mapSpotsUpdated.textContent = '';
    else if (a.offline && !a.regions) els.mapSpotsUpdated.textContent = '오프라인 — 활성 포인트를 나중에 다시 시도합니다';
    else {
      const ms = a.updatedAt ? Date.parse(a.updatedAt) : NaN;
      els.mapSpotsUpdated.textContent = !isNaN(ms)
        ? `활성 포인트 기준 ${clockSecOf(ms)}${a.offline ? ' · 오프라인 캐시' : ''}`
        : (a.loading ? '활성 포인트 불러오는 중…' : '');
    }
  }
}
async function loadActiveSpots(force) {
  if (APP.spotsLoading) return;
  APP.spotsLoading = true;
  try {
    const res = await fetch('/api/active-spots' + (force ? '?refresh=1' : ''), { cache: 'no-store' });
    const data = await res.json();
    if (data && data.ok) {
      const prevRetry = APP.spotsRetry || 0;
      APP.activeSpots = {
        updatedAt: data.updatedAt || null,
        spots: (data.spots && typeof data.spots === 'object' && !Array.isArray(data.spots)) ? data.spots : {},
        offline: !!data.offline, error: data.error || '', loading: !!data.loading,
        regions: data.regions || 0, fetchedAt: Date.now(),
      };
      if (data.loading && !APP.activeSpots.regions && prevRetry < 2) {
        APP.spotsRetry = prevRetry + 1;
        setTimeout(() => loadActiveSpots(false), 2200);
      } else { APP.spotsRetry = 0; }
    } else {
      APP.activeSpots = Object.assign({}, APP.activeSpots, { offline: true, error: (data && data.error) || '활성 포인트 응답 오류', loading: false, fetchedAt: Date.now() });
    }
  } catch (err) {
    APP.activeSpots = Object.assign({}, APP.activeSpots, { offline: true, error: String((err && err.message) || err), loading: false, fetchedAt: Date.now() });
  } finally {
    APP.spotsLoading = false;
    syncMapLayerUI();
    drawMap();
  }
}

/* --------------------------------------------------------------------------
   8.6) 🖼 모니터 화면 보고 고르기 (v1.3.2)
   -------------------------------------------------------------------------- */
function renderMonitorCards(previews, errMsg) {
  if (!els.monitorGrid) return;
  const s = APP.state || {};
  const st = s.settings || {};
  const curIdx = parseInt(st.monitorIndex || 1, 10) || 1;
  let list = (previews && Array.isArray(previews.monitors)) ? previews.monitors.slice() : [];
  if (!list.length && Array.isArray(s.monitors)) {
    list = s.monitors.map((m) => ({
      index: m.index, width: m.width, height: m.height, left: m.left, top: m.top,
      is_primary: m.index === 1, image: '',
    }));
  }
  if (!list.length) {
    els.monitorGrid.innerHTML = '<div class="monitor-loading">표시할 모니터가 없습니다 — Windows PC에서 다시 시도해 주세요.</div>';
    return;
  }
  list.sort((a, b) => (a.index || 0) - (b.index || 0));
  els.monitorGrid.innerHTML = list.map((m) => {
    const idx = parseInt(m.index, 10) || 1;
    const active = idx === curIdx;
    const w = parseInt(m.width, 10) || 0;
    const h = parseInt(m.height, 10) || 0;
    const ratio = (w > 0 && h > 0) ? `${w} / ${h}` : '16 / 9';
    const thumb = m.image
      ? `<img class="monitor-thumb" src="${esc(m.image)}" alt="${esc('모니터 ' + idx)} 미리보기" draggable="false">`
      : `<div class="monitor-thumb-empty">${esc(errMsg || '미리보기를 가져오지 못했습니다')}</div>`;
    const tag = m.is_primary
      ? '<span class="monitor-tag">주 모니터</span>'
      : '<span class="monitor-tag sub">보조 모니터</span>';
    return `<button type="button" class="monitor-card${active ? ' active' : ''}" data-monitor="${idx}" aria-pressed="${active ? 'true' : 'false'}" title="모니터 ${idx} — 누르면 이 모니터를 캡처 대상으로 선택합니다">
      <span class="monitor-thumb-wrap" style="aspect-ratio:${ratio}">${thumb}${active ? '<span class="monitor-active-tag">✓ 현재 선택됨</span>' : ''}</span>
      <span class="monitor-card-head"><span class="monitor-name">🖥 모니터 ${idx}</span><span class="monitor-tags">${tag}</span></span>
      <span class="monitor-meta"><span class="monitor-res">${w}×${h}</span><span class="monitor-pick-hint">${active ? '지금 캡처 중' : '눌러서 이 화면 고르기'}</span></span>
    </button>`;
  }).join('');
}

async function loadMonitorPreviews() {
  if (!els.monitorGrid) return;
  const btn = els.monitorRefresh;
  if (btn) btn.disabled = true;
  if (els.monitorDlgStatus) els.monitorDlgStatus.textContent = '📷 화면을 찍는 중…';
  if (!els.monitorGrid.querySelector('.monitor-card')) {
    els.monitorGrid.innerHTML = '<div class="monitor-loading">📷 모니터 화면을 찍고 있어요…</div>';
  }
  let data = null;
  try {
    const res = await fetch('/api/monitor-previews', { cache: 'no-store' });
    data = await res.json().catch(() => null);
  } catch (e) { data = null; }
  APP.monitorPreviews = (data && data.ok) ? data : null;
  const n = data && Array.isArray(data.monitors) ? data.monitors.length : 0;
  if (data && data.ok && n) {
    if (els.monitorDlgStatus) els.monitorDlgStatus.textContent = `✅ 모니터 ${n}개 미리보기 완료 · ${clockSecOf(Date.now())} 촬영`;
  } else {
    const err = (data && data.error) || '화면 미리보기를 가져오지 못했습니다.';
    if (els.monitorDlgStatus) els.monitorDlgStatus.textContent = `⚠ ${err}`;
  }
  renderMonitorCards(data, (data && data.error) || '미리보기 없음');
  if (btn) btn.disabled = false;
}

function openMonitorPicker() {
  if (!els.monitorDlg) return;
  if (!els.monitorDlg.open) els.monitorDlg.showModal();
  loadMonitorPreviews();
}

async function pickMonitor(idx) {
  idx = parseInt(idx, 10);
  if (!Number.isFinite(idx) || idx < 1) return;
  const res = await api('/api/settings', { monitor: idx });
  if (!res.ok) { toast(res.error || '모니터를 바꾸지 못했습니다.', 'err'); return; }
  if (APP.state && APP.state.settings) APP.state.settings.monitorIndex = idx;
  if (els.selMonitor && els.selMonitor.options.length) els.selMonitor.value = String(idx);
  if (els.setMonitor && els.setMonitor.options.length) els.setMonitor.value = String(idx);
  if (els.monitorDlg && els.monitorDlg.open) els.monitorDlg.close();
  toast(`🖥 모니터 ${idx} 를 캡처 대상으로 선택했습니다.`, 'ok');
  APP.suppressMonitorEvent = true;
  try { await pollState(); } finally { APP.suppressMonitorEvent = false; }
}

/* --------------------------------------------------------------------------
   8-b) v1.4.6 💰 오늘 은화 배지 · 📅 일·주·월 기록 (모든 수역 합산 · 로컬 시간대)
   -------------------------------------------------------------------------- */
const PERIOD_WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];
const PERIOD_TOP_N = 5;
const PERIOD_DAY_BUCKETS = ['00~04시', '04~08시', '08~12시', '12~16시', '16~20시', '20~24시'];

/* 주간은 월요일 00:00 ~ 다음 월요일 00:00 (일요일은 그 주의 마지막 날) */
function periodStartOfWeek(d) {
  const base = d instanceof Date ? d : new Date(d);
  const x = new Date(base.getFullYear(), base.getMonth(), base.getDate());
  const diff = (x.getDay() + 6) % 7; // 월=0 … 일=6
  x.setDate(x.getDate() - diff);
  return x;
}
function periodAddDays(d, n) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
}
function periodWeekLabel(start) {
  const end = periodAddDays(start, 6);
  const a = `${start.getFullYear()}.${pad2(start.getMonth() + 1)}.${pad2(start.getDate())}(${PERIOD_WEEKDAYS[start.getDay()]})`;
  const b = start.getFullYear() === end.getFullYear()
    ? `${pad2(end.getMonth() + 1)}.${pad2(end.getDate())}(${PERIOD_WEEKDAYS[end.getDay()]})`
    : `${end.getFullYear()}.${pad2(end.getMonth() + 1)}.${pad2(end.getDate())}(${PERIOD_WEEKDAYS[end.getDay()]})`;
  return `${a} ~ ${b}`;
}
function periodWeekRange(anchor) {
  const start = periodStartOfWeek(anchor || new Date());
  const end = periodAddDays(start, 7);
  return { start, end, startMs: start.getTime(), endMs: end.getTime(), label: periodWeekLabel(start) };
}
/* 일간은 그 날 로컬 00:00 ~ 다음 날 00:00 — 라벨 YYYY.MM.DD(요일) */
function periodDayRange(anchor) {
  const base = anchor instanceof Date ? anchor : (anchor != null ? new Date(anchor) : new Date());
  const start = new Date(base.getFullYear(), base.getMonth(), base.getDate());
  const end = new Date(base.getFullYear(), base.getMonth(), base.getDate() + 1);
  return {
    start, end, startMs: start.getTime(), endMs: end.getTime(),
    label: `${start.getFullYear()}.${pad2(start.getMonth() + 1)}.${pad2(start.getDate())}(${PERIOD_WEEKDAYS[start.getDay()]})`,
  };
}
function periodMonthRange(y, m) {
  const first = new Date(y, m, 1);
  const end = new Date(y, m + 1, 1);
  const lastDay = new Date(y, m + 1, 0).getDate();
  return {
    start: first, end, startMs: first.getTime(), endMs: end.getTime(),
    label: `${first.getFullYear()}년 ${first.getMonth() + 1}월`,
    year: first.getFullYear(), month: first.getMonth(), days: lastDay,
  };
}
function periodEntryMs(e) {
  const t = e && e.ts != null ? +e.ts : NaN;
  if (Number.isFinite(t) && t > 0) return t;
  const d = e && e.date ? new Date(String(e.date) + 'T00:00:00') : null;
  return d && !isNaN(d) ? d.getTime() : NaN;
}
function fmtPeriodWeight(g) {
  const v = +g;
  if (!Number.isFinite(v) || v <= 0) return { num: '0', unit: 'g', title: '0 g' };
  if (v >= 1000) return { num: (v / 1000).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 }), unit: 'kg', title: `${fmtInt(v)} g` };
  return { num: fmtInt(v), unit: 'g', title: `${fmtInt(v)} g` };
}
function fmtSilverNum(n) {
  const v = +n;
  if (!Number.isFinite(v) || v <= 0) return '0';
  if (Math.abs(v - Math.round(v)) < 0.05) return fmtInt(v);
  return (+v.toFixed(1)).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/* 한 기간(주간/월간)의 내 조과 요약 — records(전체 수역) + silverEntries 를 받아 계산한다 */
function buildPeriodSummary(records, silverEntries, startMs, endMs, opts) {
  opts = opts || {};
  const allRecs = Array.isArray(records) ? records : [];
  const allEnts = Array.isArray(silverEntries) ? silverEntries : [];
  const recs = allRecs.filter((r) => {
    const t = r && r.capturedAt != null ? +r.capturedAt : NaN;
    return Number.isFinite(t) && t >= startMs && t < endMs;
  });
  const ents = allEnts.filter((e) => {
    const t = periodEntryMs(e);
    return Number.isFinite(t) && t >= startMs && t < endMs;
  });
  const sumEnts = (list) => list.reduce((s, e) => s + (Number.isFinite(+e.amount) ? +e.amount : 0), 0);
  const sumEst = (list) => list.reduce((s, r) => s + (r && r.silverEst != null && Number.isFinite(+r.silverEst) ? +r.silverEst : 0), 0);
  /* v1.4.9 🥈 은화 합계 = 실제 판매 은화만 (판매 기록이 없으면 0 — 예상 은화로 대체하지 않음). 예상 은화는 estimated 로 따로 함께 보여 준다. */
  const actualSilver = sumEnts(ents);
  const estimatedSilver = sumEst(recs);
  const silver = actualSilver;

  let totalWeightG = 0;
  let weightCount = 0;
  const speciesMap = new Map();
  const wbMap = new Map();
  for (const r of recs) {
    const w = r.weightG != null && Number.isFinite(+r.weightG) && +r.weightG > 0 ? +r.weightG : 0;
    if (w > 0) { totalWeightG += w; weightCount += 1; }
    const name = String(r.fish || r.fishRaw || '').trim() || '미상';
    const sp = speciesMap.get(name) || { name, count: 0, weightG: 0 };
    sp.count += 1; sp.weightG += w;
    speciesMap.set(name, sp);
    const wbId = String(r.waterbody || '');
    const wbName = r.waterbodyName || ((RF4_MAP_BY_ID.get(wbId) || {}).ko) || wbId || '수역 미지정';
    const wbKey = wbId || wbName;
    const wb = wbMap.get(wbKey) || { id: wbId, name: wbName, count: 0, weightG: 0 };
    wb.count += 1; wb.weightG += w;
    wbMap.set(wbKey, wb);
  }
  const count = recs.length;
  const topSpecies = Array.from(speciesMap.values())
    .sort((a, b) => b.count - a.count || b.weightG - a.weightG || a.name.localeCompare(b.name, 'ko'))
    .slice(0, PERIOD_TOP_N)
    .map((s) => ({ name: s.name, count: s.count, weightG: s.weightG, pct: count ? (s.count * 100 / count) : 0 }));
  const waterbodyList = Array.from(wbMap.values())
    .sort((a, b) => b.count - a.count || b.weightG - a.weightG || a.name.localeCompare(b.name, 'ko'));
  const topWaterbody = waterbodyList[0] || null;

  /* 기간별 내역 — 일간: 4시간 단위 6구간(00~04시 … 20~24시) · 주간: 월~일 7일 · 월간: 1주차(1~7일) ~ 5주차(29~말일) */
  const nowMs = opts.nowMs != null ? opts.nowMs : Date.now();
  const todayStr = dateOf(nowMs);
  const breakdown = [];
  const bucketSilver = (aMs, bMs) => {
    const subRecs = recs.filter((r) => { const t = +r.capturedAt; return t >= aMs && t < bMs; });
    const subEnts = ents.filter((e) => { const t = periodEntryMs(e); return t >= aMs && t < bMs; });
    return { count: subRecs.length, silver: sumEnts(subEnts), est: sumEst(subRecs) };
  };
  if (opts.tab === 'day') {
    const sd = new Date(startMs);
    const y = sd.getFullYear(), m = sd.getMonth(), d = sd.getDate();
    for (let i = 0; i < 6; i += 1) {
      const a = new Date(y, m, d, i * 4, 0, 0, 0);
      const b = i === 5 ? new Date(y, m, d + 1, 0, 0, 0, 0) : new Date(y, m, d, (i + 1) * 4, 0, 0, 0);
      const aMs = a.getTime(), bMs = b.getTime();
      const bs = bucketSilver(aMs, bMs);
      breakdown.push({
        key: 'h' + i, label: PERIOD_DAY_BUCKETS[i], sub: '',
        startMs: aMs, endMs: bMs, count: bs.count, silver: bs.silver, est: bs.est, isToday: nowMs >= aMs && nowMs < bMs,
      });
    }
  } else if (opts.tab === 'month') {
    const sd = new Date(startMs);
    const y = sd.getFullYear(), m = sd.getMonth();
    const lastDay = new Date(y, m + 1, 0).getDate();
    let wk = 1;
    for (let d = 1; d <= lastDay; d += 7, wk += 1) {
      const a = new Date(y, m, d);
      const b = new Date(y, m, Math.min(d + 7, lastDay + 1));
      const d2 = new Date(y, m, Math.min(d + 6, lastDay));
      const aMs = a.getTime(), bMs = b.getTime();
      const bs = bucketSilver(aMs, bMs);
      breakdown.push({
        key: 'w' + wk, label: `${wk}주차`, sub: `${pad2(a.getMonth() + 1)}.${pad2(a.getDate())} ~ ${pad2(d2.getMonth() + 1)}.${pad2(d2.getDate())}`,
        startMs: aMs, endMs: bMs, count: bs.count, silver: bs.silver, est: bs.est, isToday: nowMs >= aMs && nowMs < bMs,
      });
    }
  } else {
    for (let i = 0; i < 7; i += 1) {
      const a = periodAddDays(new Date(startMs), i);
      const b = periodAddDays(a, 1);
      const aMs = a.getTime(), bMs = b.getTime();
      const bs = bucketSilver(aMs, bMs);
      breakdown.push({
        key: dateOf(aMs), label: `${pad2(a.getMonth() + 1)}.${pad2(a.getDate())}`, sub: PERIOD_WEEKDAYS[a.getDay()],
        startMs: aMs, endMs: bMs, count: bs.count, silver: bs.silver, est: bs.est, isToday: dateOf(aMs) === todayStr,
      });
    }
  }
  const maxBar = breakdown.reduce((mx, b) => Math.max(mx, b.count), 0);
  for (const b of breakdown) b.pct = maxBar ? (b.count * 100 / maxBar) : 0;

  return {
    startMs, endMs, count, totalWeightG, weightCount,
    silver, silverIsEstimate: false, hasSales: ents.length > 0,
    silverActual: actualSilver, silverEstimated: estimatedSilver,
    topSpecies, waterbodyList, topWaterbody, breakdown, records: recs, entries: ents,
  };
}

/* v1.4.9 🥈 오늘의 은화 — 실제 판매 은화 합계(/api/silver) 와 오늘 조과 예상 은화 합계를 항상 따로 계산한다.
   실제 판매 기록이 없어도 예상 은화로 대체하지 않고, amount = 실제 판매 은화(0) · estimated = 예상 은화 로 함께 내려 준다. */
function todaySilverInfo(nowMs) {
  const today = dateOf(nowMs != null ? nowMs : Date.now());
  const ents = (APP.silverEntries || []).filter((e) => (e.date || dateOf(e.ts)) === today);
  const recs = (APP.allRecords || []).filter((r) => r && r.capturedAt != null && dateOf(r.capturedAt) === today);
  const actual = ents.reduce((s, e) => s + (Number.isFinite(+e.amount) ? +e.amount : 0), 0);
  const estimated = recs.reduce((s, r) => s + (r.silverEst != null && Number.isFinite(+r.silverEst) ? +r.silverEst : 0), 0);
  return { amount: actual, actual: actual, estimated: estimated, hasActual: ents.length > 0, today };
}

function updateMapSilverBadge() {
  const el = els.mapSilverBadge;
  if (!el) return;
  const info = todaySilverInfo();
  const a = Math.round((info.amount || 0) * 10) / 10;
  const e = Math.round((info.estimated || 0) * 10) / 10;
  const estHtml = e > 0 ? ` <span class="map-silver-est">예상 ~${esc(fmtSilverNum(e))}</span>` : '';
  el.innerHTML = `<span class="map-silver-main">💰 오늘 ${esc(fmtSilverNum(a))} 은화</span>${estHtml}`;
  el.classList.toggle('zero', !(a > 0) && !(e > 0));
  const tips = [];
  if (a > 0) tips.push(`오늘 실제 판매 은화 ${fmtSilverNum(a)} 은화`);
  if (e > 0) tips.push(`오늘 조과 예상 은화 ~${fmtSilverNum(e)} 은화 (근사치)`);
  el.title = (tips.length ? tips.join(' · ') + ' — ' : '오늘 기록된 실제 판매 은화와 예상 은화가 없습니다 — ') + '눌러서 오늘 일간 기록 보기';
}

/* 리포트(하단) 다시 그리기 — 스크롤 위치 유지 (오늘 은화 카드 갱신용) */
function rerenderReportKeepingScroll() {
  if (!els.reportPaper) return;
  const sc = document.querySelector('.report-scroll');
  const scTop = sc ? sc.scrollTop : 0;
  renderReport();
  if (sc) sc.scrollTop = scTop;
}

function periodTabOf(v) {
  return v === 'week' ? 'week' : (v === 'month' ? 'month' : 'day');
}

function renderPeriod() {
  const tab = periodTabOf(APP.periodTab);
  if (els.periodTabDay) els.periodTabDay.setAttribute('aria-selected', tab === 'day' ? 'true' : 'false');
  if (els.periodTabWeek) els.periodTabWeek.setAttribute('aria-selected', tab === 'week' ? 'true' : 'false');
  if (els.periodTabMonth) els.periodTabMonth.setAttribute('aria-selected', tab === 'month' ? 'true' : 'false');
  if (!APP.periodDayAnchor) APP.periodDayAnchor = periodDayRange(new Date()).start;
  if (!APP.periodWeekAnchor) APP.periodWeekAnchor = periodStartOfWeek(new Date());
  if (!APP.periodMonth) { const n = new Date(); APP.periodMonth = { y: n.getFullYear(), m: n.getMonth() }; }
  const range = tab === 'day' ? periodDayRange(APP.periodDayAnchor)
    : tab === 'month' ? periodMonthRange(APP.periodMonth.y, APP.periodMonth.m)
      : periodWeekRange(APP.periodWeekAnchor);
  const navWord = tab === 'day' ? ['날', '일'] : (tab === 'month' ? ['달', '월'] : ['주', '주']);
  if (els.periodPrev) { els.periodPrev.textContent = `‹ 이전 ${navWord[0]}`; els.periodPrev.title = `이전 ${navWord[0]}`; }
  if (els.periodNext) { els.periodNext.textContent = `다음 ${navWord[0]} ›`; els.periodNext.title = `다음 ${navWord[0]}`; }
  if (els.periodLabel) els.periodLabel.textContent = range.label;
  const sum = buildPeriodSummary(APP.allRecords || [], APP.silverEntries || [], range.startMs, range.endMs, { tab });
  APP.periodSummary = sum;
  if (!els.periodContent) return;

  const w = fmtPeriodWeight(sum.totalWeightG);
  const topHtml = sum.topSpecies.length
    ? sum.topSpecies.map((sp, i) => (
      `<div class="period-top-row"><span class="pt-rank">${i + 1}</span>` +
      `<b class="pt-name" title="${esc(sp.name)}">${esc(sp.name)}</b>` +
      `<span class="pt-meta">${esc(fmtInt(sp.count))}마리 · ${esc(fmtWeightShort(sp.weightG) || '—')}</span>` +
      `<span class="pt-bar"><i style="width:${Math.max(0, Math.min(100, sp.pct)).toFixed(1)}%"></i></span>` +
      `<span class="pt-pct">${esc(fmtPct(sp.pct))}</span></div>`
    )).join('')
    : `<div class="period-empty">이 기간에는 아직 잡힌 물고기가 없어요 🐾</div>`;
  /* v1.4.9 🥈 내역 행 — 실제 판매 은화(0 이면 0) 를 먼저, 오늘 조과 예상 은화는 작은 회색 글씨로 함께 */
  const rowsHtml = sum.breakdown.map((b) => {
    const estHtml = b.est > 0 ? `<span class="pr-silver-est">예상 ~${esc(fmtSilverNum(b.est))}</span>` : '';
    return `<div class="period-row${b.isToday ? ' today' : ''}${b.count ? '' : ' zero'}">` +
      `<span class="pr-date">${esc(b.label)}</span><span class="pr-day">${esc(b.sub)}</span>` +
      `<span class="pr-count">${esc(fmtInt(b.count))}마리</span>` +
      `<span class="pr-silver${b.silver > 0 ? '' : ' pr-silver-none'}"><span class="pr-silver-main"><i class="silver-coin" aria-hidden="true"></i>${esc(fmtSilverNum(b.silver))}</span>${estHtml}</span>` +
      `<span class="pr-bar"><i style="width:${Math.max(0, Math.min(100, b.pct)).toFixed(1)}%"></i></span></div>`;
  }).join('');
  /* 일간 탭 — 그 날 은화 기록(/api/silver)이 있으면 시간·금액·메모를 작게 나열 */
  const dayEntriesHtml = (tab === 'day' && sum.entries.length)
    ? `<div class="period-sec"><h3 class="period-sec-title">은화 기록 (${sum.entries.length}건)</h3><div class="period-silver-list">` +
      sum.entries.slice().sort((a, b) => periodEntryMs(a) - periodEntryMs(b)).map((e) => {
        const t = periodEntryMs(e);
        const hhmm = Number.isFinite(t) ? `${pad2(new Date(t).getHours())}:${pad2(new Date(t).getMinutes())}` : (e.date || '');
        return `<div class="period-silver-row"><span class="ps-time">${esc(hhmm)}</span>` +
          `<span class="ps-amt"><i class="silver-coin" aria-hidden="true"></i>${esc(fmtSilverNum(e.amount))} 은화</span>` +
          `<span class="ps-note" title="${esc(e.note || '')}">${esc(e.note || (e.source === 'auto' ? '어시장 판매' : '직접 기록'))}</span></div>`;
      }).join('') + `</div></div>`
    : '';
  const breakdownTitle = tab === 'day' ? '시간대별 내역 (4시간 단위)' : '기간별 내역';
  const wbName = sum.topWaterbody ? sum.topWaterbody.name : '—';
  els.periodContent.innerHTML =
    `<div class="period-kpis">` +
      `<div class="period-kpi p1"><div class="period-kpi-k">총 조과</div><div class="period-kpi-v">${esc(fmtInt(sum.count))} <small>마리</small></div></div>` +
      `<div class="period-kpi p2"><div class="period-kpi-k">총 무게</div><div class="period-kpi-v" title="${esc(w.title)}">${esc(w.num)} <small>${esc(w.unit)}</small></div></div>` +
      `<div class="period-kpi p3"><div class="period-kpi-k"><i class="silver-coin" aria-hidden="true"></i>은화 합계</div><div class="period-kpi-v">${esc(fmtSilverNum(sum.silver))} <small>은화</small></div><div class="period-kpi-sub">${esc(silverAsideText(sum.silver, sum.silverEstimated))}</div></div>` +
      `<div class="period-kpi p4"><div class="period-kpi-k">주요 수역</div><div class="period-kpi-v period-kpi-wb" title="${esc(wbName)}">${esc(wbName)}</div><div class="period-kpi-sub">${sum.topWaterbody ? esc(fmtInt(sum.topWaterbody.count)) + '마리' : '기록 없음'}</div></div>` +
    `</div>` +
    `<div class="period-sec"><h3 class="period-sec-title">최다 어종 TOP 5</h3><div class="period-top">${topHtml}</div></div>` +
    `<div class="period-sec"><h3 class="period-sec-title">${breakdownTitle}</h3><div class="period-rows">${rowsHtml}</div></div>` +
    dayEntriesHtml;
}

async function fetchAllRecords() {
  try {
    const res = await fetch('/api/records?all=1', { cache: 'no-store' });
    if (!res.ok) return;
    const obj = await res.json();
    if (obj && obj.ok && Array.isArray(obj.records)) {
      APP.allRecords = obj.records;
      updateMapSilverBadge();
      if (els.periodDlg && els.periodDlg.open) renderPeriod();
      rerenderReportKeepingScroll(); // 리포트 '오늘 은화' — 오늘 조과 예상 은화도 함께 갱신
    }
  } catch (e) { /* 서버가 먼저 꺼졌을 때는 조용히 넘어감 */ }
}

async function fetchSilver() {
  try {
    const res = await fetch('/api/silver', { cache: 'no-store' });
    if (!res.ok) return;
    const obj = await res.json();
    if (obj && obj.ok) {
      APP.silverEntries = Array.isArray(obj.entries) ? obj.entries : [];
      APP.silverToday = Number(obj.todayTotal) || 0;
      updateMapSilverBadge();
      if (els.periodDlg && els.periodDlg.open) renderPeriod();
      rerenderReportKeepingScroll(); // 리포트 KPI '오늘 은화' 갱신
    }
  } catch (e) { /* 조용히 넘어감 */ }
}

function setPeriodTab(tab) {
  APP.periodTab = periodTabOf(tab);
  renderPeriod();
}

function periodNav(delta) {
  const tab = periodTabOf(APP.periodTab);
  const step = delta < 0 ? -1 : 1;
  if (tab === 'day') {
    const cur = APP.periodDayAnchor || periodDayRange(new Date()).start;
    APP.periodDayAnchor = periodAddDays(cur, step);
  } else if (tab === 'month') {
    const cur = APP.periodMonth || (() => { const n = new Date(); return { y: n.getFullYear(), m: n.getMonth() }; })();
    const d = new Date(cur.y, cur.m + step, 1);
    APP.periodMonth = { y: d.getFullYear(), m: d.getMonth() };
  } else {
    const cur = APP.periodWeekAnchor || periodStartOfWeek(new Date());
    APP.periodWeekAnchor = periodAddDays(cur, step * 7);
  }
  renderPeriod();
}

async function openPeriod(tab) {
  APP.periodTab = periodTabOf(tab == null ? APP.periodTab : tab);
  // 열 때는 항상 오늘 · 이번 주 · 이번 달부터 보여 준다
  const n = new Date();
  APP.periodDayAnchor = periodDayRange(n).start;
  APP.periodWeekAnchor = periodStartOfWeek(n);
  APP.periodMonth = { y: n.getFullYear(), m: n.getMonth() };
  renderPeriod();
  if (els.periodDlg && !els.periodDlg.open) els.periodDlg.showModal();
  await Promise.all([fetchAllRecords(), fetchSilver()]);
  renderPeriod();
}

/* --------------------------------------------------------------------------
   9) 이벤트 연결 · 초기화
   -------------------------------------------------------------------------- */
function bindEvents() {
  els.modeAuto && els.modeAuto.addEventListener('click', () => setMode('auto'));
  els.modeF12 && els.modeF12.addEventListener('click', () => setMode('f12'));
  els.btnStart && els.btnStart.addEventListener('click', toggleStart);
  els.btnSound && els.btnSound.addEventListener('click', openSound);
  els.soundClose && els.soundClose.addEventListener('click', () => els.soundDlg.close());
  els.soundCancel && els.soundCancel.addEventListener('click', () => els.soundDlg.close());
  els.soundSave && els.soundSave.addEventListener('click', saveSoundDialog);
  els.rngSoundVol && els.rngSoundVol.addEventListener('input', onDlgVolumeInput);
  els.rngSoundVol && els.rngSoundVol.addEventListener('change', onDlgVolumeChange);
  els.dlgSoundType && els.dlgSoundType.addEventListener('change', onDlgSoundTypeChange);
  els.btnSoundPreview && els.btnSoundPreview.addEventListener('click', onSoundPreviewClick);
  els.dlgSoundOn && els.dlgSoundOn.addEventListener('change', () => {
    if (els.soundVolWrap) els.soundVolWrap.classList.toggle('off', !els.dlgSoundOn.checked);
  });
  els.selPreset && els.selPreset.addEventListener('change', onPresetChange);
  els.selWaterbody && els.selWaterbody.addEventListener('change', onWaterbodyChange);
  els.selMonitor && els.selMonitor.addEventListener('change', () => onMonitorChange(els.selMonitor.value));
  els.setMonitor && els.setMonitor.addEventListener('change', () => onMonitorChange(els.setMonitor.value));
  els.btnMonitorPicker && els.btnMonitorPicker.addEventListener('click', openMonitorPicker);
  els.monitorDlgClose && els.monitorDlgClose.addEventListener('click', () => els.monitorDlg.close());
  els.monitorDlgOk && els.monitorDlgOk.addEventListener('click', () => els.monitorDlg.close());
  els.monitorRefresh && els.monitorRefresh.addEventListener('click', loadMonitorPreviews);
  els.monitorGrid && els.monitorGrid.addEventListener('click', (e) => {
    const card = e.target.closest('.monitor-card');
    if (!card) return;
    pickMonitor(card.dataset.monitor);
  });
  els.btnSnap && els.btnSnap.addEventListener('click', manualSnap);
  els.inpPlayerName && els.inpPlayerName.addEventListener('change', commitPlayerName);
  /* v1.5.3 ⚠️ 닉네임 경고 배지를 누르면 상단 닉네임 입력칸으로 바로 이동 */
  els.pillNickWarn && els.pillNickWarn.addEventListener('click', () => {
    if (!els.inpPlayerName) return;
    els.inpPlayerName.focus();
    if (els.inpPlayerName.select) els.inpPlayerName.select();
  });
  els.inpPlayerName && els.inpPlayerName.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); els.inpPlayerName.blur(); }
    else if (e.key === 'Escape') {
      if (APP.state && APP.state.settings) els.inpPlayerName.value = APP.state.settings.playerName || '';
      els.inpPlayerName.blur();
    }
  });
  els.btnRoom && els.btnRoom.addEventListener('click', openRoom);
  els.roomClose && els.roomClose.addEventListener('click', () => els.roomDlg.close());
  els.roomCancel && els.roomCancel.addEventListener('click', () => els.roomDlg.close());
  els.roomSave && els.roomSave.addEventListener('click', saveRoom);
  els.roomSyncNow && els.roomSyncNow.addEventListener('click', roomSyncNow);
  els.roomClear && els.roomClear.addEventListener('click', roomClearRemote);
  els.btnReportPng && els.btnReportPng.addEventListener('click', exportReportPng);
  els.btnSheetPng && els.btnSheetPng.addEventListener('click', exportSheetPng);
  els.btnClearAll && els.btnClearAll.addEventListener('click', clearAll);

  els.btnSettings && els.btnSettings.addEventListener('click', openSettings);
  els.settingsClose && els.settingsClose.addEventListener('click', () => els.settingsDlg.close());
  els.settingsCancel && els.settingsCancel.addEventListener('click', () => els.settingsDlg.close());
  els.settingsSave && els.settingsSave.addEventListener('click', saveSettings);
  els.btnPickShots && els.btnPickShots.addEventListener('click', () => els.shotFileInput && els.shotFileInput.click());
  els.shotFileInput && els.shotFileInput.addEventListener('change', async () => {
    const files = Array.from(els.shotFileInput.files || []);
    els.shotFileInput.value = '';
    await uploadShotFiles(files);
  });

  els.btnHelp && els.btnHelp.addEventListener('click', () => { if (els.helpDlg && !els.helpDlg.open) els.helpDlg.showModal(); });
  els.helpClose && els.helpClose.addEventListener('click', () => els.helpDlg.close());
  els.helpOk && els.helpOk.addEventListener('click', () => els.helpDlg.close());

  // v1.4.6 💰 오늘 은화 배지 · 📅 일·주·월 기록
  els.mapSilverBadge && els.mapSilverBadge.addEventListener('click', () => openPeriod('day'));
  els.btnPeriodStats && els.btnPeriodStats.addEventListener('click', () => openPeriod(APP.periodTab || 'day'));
  els.periodClose && els.periodClose.addEventListener('click', () => els.periodDlg.close());
  els.periodOk && els.periodOk.addEventListener('click', () => els.periodDlg.close());
  els.periodTabDay && els.periodTabDay.addEventListener('click', () => setPeriodTab('day'));
  els.periodTabWeek && els.periodTabWeek.addEventListener('click', () => setPeriodTab('week'));
  els.periodTabMonth && els.periodTabMonth.addEventListener('click', () => setPeriodTab('month'));
  els.periodPrev && els.periodPrev.addEventListener('click', () => periodNav(-1));
  els.periodNext && els.periodNext.addEventListener('click', () => periodNav(1));

  els.clipDlgClose && els.clipDlgClose.addEventListener('click', () => els.clipDlg.close());
  els.clipDlg && els.clipDlg.addEventListener('click', (e) => { if (e.target === els.clipDlg) els.clipDlg.close(); });

  // v1.3.9 ✏️ 조과 직접 수정 대화상자
  els.editCatchClose && els.editCatchClose.addEventListener('click', () => els.editCatchDlg.close());
  els.editCatchCancel && els.editCatchCancel.addEventListener('click', () => els.editCatchDlg.close());
  els.editCatchSave && els.editCatchSave.addEventListener('click', saveEditCatch);
  els.editCatchDlg && els.editCatchDlg.addEventListener('click', (e) => { if (e.target === els.editCatchDlg) els.editCatchDlg.close(); });
  els.editCatchDlg && els.editCatchDlg.addEventListener('close', () => { APP.editCatchId = null; });
  els.editFish && els.editFish.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); saveEditCatch(); } });

  // 메모장 행 클릭: 스냅 보기 / ✏️ 직접 수정 / 삭제
  els.clipList && els.clipList.addEventListener('click', (e) => {
    const row = e.target.closest('.clip-row'); if (!row) return;
    const id = row.dataset.id;
    const act = e.target.closest('[data-act]');
    if (act && act.dataset.act === 'del') { e.stopPropagation(); deleteClip(id); return; }
    if (act && act.dataset.act === 'edit') { e.stopPropagation(); openEditCatch(id); return; }
    openClip(id);
  });
  els.clipList && els.clipList.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const row = e.target.closest('.clip-row'); if (!row) return;
    if (e.target.closest('[data-act]')) return;
    e.preventDefault(); openClip(row.dataset.id);
  });
  // v1.5.6 🏆 오늘 트로피 전시 배지를 누르면 그 스냅을 바로 크게 연다
  els.todayTrophyShelf && els.todayTrophyShelf.addEventListener('click', (e) => {
    const chip = e.target.closest('.today-trophy-chip');
    if (!chip || !chip.dataset.id) return;
    openClip(chip.dataset.id);
  });

  window.addEventListener('resize', () => {
    clearTimeout(APP._rsz);
    APP._rsz = setTimeout(() => {
      drawReportCharts();
      if (els.mapWrap && !els.mapWrap.hidden) { resizeMapCanvas(); if (!map.fitted) fitMap(); else drawMap(); }
    }, 150);
  });

  // 전역 단축키(F9)가 등록되지 않은 환경(Windows가 아닌 PC 등)에서만 브라우저 키로 직접 스냅
  window.addEventListener('keydown', (e) => {
    if (e.key !== 'F9' || e.repeat || e.ctrlKey || e.altKey || e.metaKey) return;
    if (APP.state && APP.state.settings && APP.state.settings.hotkeyActive) return; // Windows 전역 단축키와 중복 방지
    const inDialog = document.querySelector('dialog[open]');
    if (!inDialog) { e.preventDefault(); manualSnap(); }
  });
  // 🔊 알림음 — 대시보드 AudioContext 를 사용자 동작 시점에 깨워 두고, mp3 3종을 미리 불러 디코드한다
  SOUND.preload();
  const unlockSound = () => { SOUND.ensureCtx(); };
  ['pointerdown', 'keydown', 'touchstart'].forEach((ev) => window.addEventListener(ev, unlockSound, { passive: true }));
  // 대화상자 바깥 클릭으로 닫기
  [els.settingsDlg, els.helpDlg, els.soundDlg, els.confirmDlg, els.roomDlg, els.monitorDlg, els.editCatchDlg, els.periodDlg].forEach((dlg) => {
    if (!dlg) return;
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
  });
}

/* v1.5.1 📐 조과 메모장 높이를 수역 지도 카드 높이에 맞춘다.
   기록이 50~200건 넘게 쌓여도 메모장(#clipList)만 그 높이 안에서 스크롤되고, 지도 카드가
   늘어나 아래쪽에 텅 빈 공간이 생기지 않는다. 지도 접기(mapWrap hidden)일 때는 마지막 높이를
   그대로 두고, 지도를 다시 펼치거나 창 크기가 바뀌면 ResizeObserver 가 즉시 다시 맞춘다. */
function syncNotepadHeight() {
  try {
    if (!els.mapCard) return;
    if (els.mapWrap && els.mapWrap.hidden) return;
    const h = Math.round(els.mapCard.getBoundingClientRect().height);
    if (h > 0) document.documentElement.style.setProperty('--map-card-h', h + 'px');
  } catch (e) {}
}

function init() {
  bindEvents();
  loadMapLayerPrefs();
  setupMap();
  syncMapLayerUI();
  syncNotepadHeight();
  if (window.ResizeObserver && els.mapCard) {
    try {
      APP.mapRO = new ResizeObserver(() => syncNotepadHeight());
      APP.mapRO.observe(els.mapCard);
    } catch (e) { APP.mapRO = null; }
  }
  loadActiveSpots(false);
  setInterval(() => loadActiveSpots(false), 5 * 60 * 1000);
  loadSpeciesList(false); // v1.3.9 ✏️ 조과 직접 수정 — 252종 어종 자동완성 미리 받아 둔다
  // v1.4.6 💰 오늘 은화 배지 · 📅 주간·월간 기록 — 전체 수역 조과와 은화 기록을 받아 둔다
  fetchAllRecords();
  fetchSilver();
  setInterval(fetchSilver, 15000);
  pollState();
  setInterval(pollState, POLL_MS);
  // v1.0.0 🪟 .exe 자동 종료 — 탭이 열려 있는 동안 ui-ping, 탭을 닫으면 ui-bye (F5 새로고침은 다시 ping 해 살아남는다)
  uiPing();
  setInterval(uiPing, UI_PING_MS);
  window.addEventListener('pagehide', uiBye);
  // v1.3.1 🐾 Jua·Gowun Dodum 웹폰트가 도착하면 캔버스(차트·지도)도 한 번 다시 그려 준다
  waitCuteFonts().then(() => { try { drawReportCharts(); drawMap(); } catch (e) {} });
  // 테스트·디버그용 핸들 (외부에서 상태/내보내기 함수를 확인할 수 있게)
  window.__rf4 = {
    APP, pollState, exportReportPng, exportSheetPng, buildReportCanvas, buildSheetCanvas,
    SOUND, SOUND_TYPES, normalizeSoundType, soundTypeMeta, openSound, saveSoundDialog, syncSoundDialog,
    buildReportModel, renderReport, openClip, toggleStart, setMode, manualSnap,
    openEditCatch, saveEditCatch, loadSpeciesList, isPlaceholderFish,
    RF4_MAPS, map, mapPoints, peerPoints, activeSpotsForCurrent, fitMap, drawMap, hitTestMap, hitTestAny,
    buildMapKingRanking, updateMapKingBadge, fmtKingWeight, kingCatchWeightG, KING_WINDOW_MS,
    showMapTip, showPeerTip, showSpotTip, showHitTip, syncMapLayerUI, loadActiveSpots, loadMapLayerPrefs, spotMarkerRadius,
    commitPlayerName, openRoom, saveRoom, renderRoomInfo,
    openMonitorPicker, loadMonitorPreviews, renderMonitorCards, pickMonitor,
    gradeTokens, gradePillsHtml, fmtSilver, silverHtml, reportKpiItems, clipRowHtml,
    // v1.5.5 📅 날짜 구분선 · 하루마다 #1 초기화
    groupRecordsByDate, dailyNumOfRecord, notepadDateDividerHtml, renderNotepad, updateClipRowInPlace,
    NOTEPAD_UNKNOWN_DATE, notepadDateRelOf, notepadDateKeyOf,
    // v1.5.6 🏆 오늘 트로피 전시
    renderTodayTrophyShelf, todayTrophyRecords, trophyShelfGradesOf, trophyShelfWeightShort, trophyShelfFishLabel,
    trophyShelfTooltipOf, TROPHY_SHELF_GRADES, TROPHY_SHELF_META,
    REPORT_BUCKETS, reportBucketHour, reportBucketIndex, reportBucketKey, RP_LAYOUT, reportCanvasHeight, drawTimeChart,
    uiPing, uiBye,
    // v1.4.6 💰 오늘 은화 배지 · 📅 일·주·월 기록
    openPeriod, renderPeriod, setPeriodTab, periodNav, fetchAllRecords, fetchSilver,
    updateMapSilverBadge, todaySilverInfo, buildPeriodSummary, periodStartOfWeek, periodWeekRange,
    periodDayRange, periodMonthRange, periodWeekLabel, fmtPeriodWeight, fmtSilverNum,
    PERIOD_WEEKDAYS, PERIOD_DAY_BUCKETS, PERIOD_TOP_N, reportTodaySilverTitle,
    onState, syncNotepadHeight,
  };
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();
