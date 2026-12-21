/* ==========================================================================
   谱梦师 MuseSmith — 编曲台（arrange）
   window.MuseArrange.mount(container, { projectId, instruments, onBack, onToast, onProjectUpdated })
     -> { destroy(), refresh() }

   独立组件：自渲染头部 / 传输条 / 多轨时间线 / 乐谱与写谱区 / 校验提示。
   数据：GET  /api/projects/<id>/studio
         POST /api/projects/<id>/studio/notes  { track_id, notes }
   依赖：window.MuseNotation.mount（缺失时降级提示，不崩）。
   无外链、无构建、无第三方依赖；样式全部在 .arr-* 作用域内（见 arrange.css）。
   ========================================================================== */
(function () {
  'use strict';

  if (typeof window === 'undefined') return;

  var VERSION = '1.2.0';
  var LOAD_TIMEOUT = 90000;      // 首次为旧作品补渲染分轨可能较慢
  var SAVE_TIMEOUT = 120000;     // 合同 §7.7：保存超时 120s
  var ROW_H = 70;                // 与 CSS --arr-row-h 保持一致（音符纵向映射用）
  var NOTE_H = 9;
  var STORAGE_PREFIX = 'musesmith.arrange.mix.';

  var ROLE_LABEL = { lead: '主旋律', harmony: '伴奏', bass: '低音', rhythm: '节奏' };
  var SECTION_SHORT = { intro: '前奏', A: 'A', A2: 'A′', B: 'B', A3: 'A″', outro: '尾奏' };
  var SECTION_FULL = { intro: '前奏', A: 'A 段', A2: 'A′ 段', B: 'B 段', A3: 'A″ 段', outro: '尾奏' };
  var ISSUE_LABEL = {
    out_of_scale: '调外音',
    out_of_range: '超出音域',
    strong_beat_non_chord: '强拍非和弦音',
    monophonic_overlap: '同轨音符重叠',
    bar_overrun: '越界音符',
    no_sections: '曲式数据'
  };
  var HARMONY_PALETTE = ['#3f6b54', '#7e957f', '#5f7b83', '#8a5a44', '#c99a45', '#6d7d58'];
  var ROLE_SWATCH = { lead: '#bd5b35', harmony: '#3f6b54', bass: '#a3762f', rhythm: '#4a4f45' };

  var ICON_PLAY = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M8 4.6v14.8a.7.7 0 0 0 1.07.6l11.3-7.4a.7.7 0 0 0 0-1.2L9.07 4A.7.7 0 0 0 8 4.6Z" fill="currentColor"/></svg>';
  var ICON_PAUSE = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><rect x="6.2" y="4.6" width="4.1" height="14.8" rx="1.2" fill="currentColor"/><rect x="13.7" y="4.6" width="4.1" height="14.8" rx="1.2" fill="currentColor"/></svg>';
  var ICON_RESTART = '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4.6 12a7.4 7.4 0 1 0 2.5-5.6"/><path d="M4.1 4.4v4.1h4.1"/></svg>';
  var ICON_BACK = '<svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M11.6 4.2 5.8 10l5.8 5.8"/><path d="M6.2 10h8.4"/></svg>';
  var ICON_RETRY = '<svg viewBox="0 0 20 20" width="14" height="14" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M16.4 10a6.4 6.4 0 1 1-2-4.7"/><path d="M16.8 3.6v3.7h-3.7"/></svg>';

  /* ======================= 纯工具函数 ======================= */
  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }
  function clamp(n, lo, hi) { return Math.min(hi, Math.max(lo, n)); }
  function num(v, fallback) { var n = Number(v); return Number.isFinite(n) ? n : (fallback == null ? 0 : fallback); }
  function wait(ms) { return new Promise(function (resolve) { window.setTimeout(resolve, ms); }); }
  function round6(n) { return Math.round(Number(n) * 1e6) / 1e6; }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function fmtBeat(n) {
    var v = Number(n);
    if (!Number.isFinite(v)) return '?';
    return Math.abs(v - Math.round(v)) < 1e-6 ? String(Math.round(v)) : String(Math.round(v * 100) / 100);
  }
  function midiToName(m) {
    var names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    var n = Math.round(Number(m));
    if (!Number.isFinite(n)) return '';
    var pc = ((n % 12) + 12) % 12;
    return names[pc] + (Math.floor(n / 12) - 1);
  }
  function formatClock(seconds, tenths) {
    var s = Math.max(0, Number(seconds) || 0);
    if (tenths) {
      var totalTenths = Math.floor(s * 10 + 1e-6);
      var m = Math.floor(totalTenths / 600);
      var sec = Math.floor((totalTenths % 600) / 10);
      var tenth = totalTenths % 10;
      return m + ':' + pad2(sec) + '.' + tenth;
    }
    var total = Math.round(s + 1e-6);
    return Math.floor(total / 60) + ':' + pad2(total % 60);
  }
  function formatDurationCn(seconds) {
    var total = Math.max(0, Math.round(Number(seconds) || 0));
    if (total < 60) return total + ' 秒';
    return Math.floor(total / 60) + ' 分 ' + pad2(total % 60) + ' 秒';
  }
  function beatsPerBar(meter) {
    var m = String(meter || '').match(/^\s*(\d+)\s*\/\s*(\d+)\s*$/);
    if (!m) return 4;
    var n = parseInt(m[1], 10), d = parseInt(m[2], 10);
    if (!n || !d) return 4;
    return (n * 4) / d;
  }
  function cmpNotes(a, b) {
    return (a.start - b.start) || (a.pitch - b.pitch) || (a.dur - b.dur);
  }
  function roleLabel(track) {
    if (!track) return '';
    return ROLE_LABEL[track.role] || track.role || '声部';
  }
  function sectionShort(id) { return SECTION_SHORT[id] || id || ''; }
  function sectionFull(id) { return SECTION_FULL[id] || SECTION_SHORT[id] || id || ''; }
  function safeText(v) { return v == null ? '' : String(v); }

  /* ======================= 模块入口 ======================= */
  function mount(container, rawOptions) {
    if (!container || container.nodeType !== 1) {
      throw new Error('MuseArrange.mount：需要传入一个有效的容器元素。');
    }
    var opts = rawOptions || {};
    var projectId = opts.projectId != null ? String(opts.projectId) : '';

    // 同一容器重复 mount 时先清理旧实例，避免叠加播放
    try {
      if (container.__museArrange && typeof container.__museArrange.destroy === 'function') {
        container.__museArrange.destroy();
      }
    } catch (err) { /* ignore */ }

    var destroyed = false;
    var root = document.createElement('div');
    root.className = 'arr-root';
    root.setAttribute('data-arr-root', '');
    root.setAttribute('data-audio-mode', 'loading');
    root.setAttribute('data-dirty', 'false');
    root.setAttribute('data-saving', 'false');
    root.setAttribute('data-playing', 'false');
    root.setAttribute('data-selected-track', '');
    container.innerHTML = '';
    container.appendChild(root);

    /* ---------- 状态 ---------- */
    var state = {
      data: null,                 // { project, stems, master_url, zip_url, files, validation }
      instruments: normalizeInstrumentInput(opts.instruments),
      instrumentsPromise: null,
      instrumentsReady: false,
      mix: {},                    // trackId -> { muted, solo, volume }
      selectedTrackId: null,
      draft: null,                // { trackId, notes }  当前轨未保存草稿
      dirty: false,
      saving: false,
      editorError: '',
      saveAbort: null,
      saveToken: 0,
      notation: null,
      el: {},
      timeline: { metrics: null },
      liveSection: null,
      lastClock: null,
      lastDuration: null,
      lastAria: null,
      lastIcon: null,
      lastModeForControls: null,
      loading: true,
      loadError: '',
      loadAbort: null,
      loadToken: 0,
      ro: null,
      measureRaf: 0,
      laneRaf: 0,
      raf: 0,
      dragging: false,
      scrub: null,
      audio: {
        mode: 'loading',        // loading | webaudio | fallback | unavailable
        stage: 'fetching',      // fetching | buffers | decoding | ready | fallback | unavailable
        gen: 0,
        controllers: [],
        raw: null,              // Map(trackId -> ArrayBuffer)
        buffers: null,          // Map(trackId -> AudioBuffer)
        decoded: false,
        ctx: null,
        stemList: null,
        prefetchPromise: null,
        decodePromise: null,
        progress: { done: 0, total: 0 },
        fallbackAudio: null,
        reason: '',
        masterError: false
      },
      play: {
        playing: false,
        starting: false,
        position: 0,
        duration: 0,
        token: 0,
        nodes: [],
        offset: 0,
        startCtx: 0,
        started: 0,
        ended: 0
      }
    };

    /* ---------- 小工具：读取工程数据 ---------- */
    function project() { return state.data && state.data.project ? state.data.project : null; }
    function projectTracks() {
      var p = project();
      return p && Array.isArray(p.tracks) ? p.tracks : [];
    }
    function projectForm() {
      var p = project();
      return p && Array.isArray(p.form) ? p.form : [];
    }
    function findTrack(id) {
      var list = projectTracks();
      for (var i = 0; i < list.length; i++) if (String(list[i].id) === String(id)) return list[i];
      return null;
    }
    function currentTrack() {
      return state.selectedTrackId ? findTrack(state.selectedTrackId) : null;
    }
    function projectBpm() {
      var p = project();
      var b = p ? num(p.bpm) : 0;
      return b > 0 ? b : 100;
    }
    function projectTotalBeats() {
      var p = project();
      if (!p) return 0;
      var t = num(p.total_beats);
      if (t > 0) return t;
      return projectForm().reduce(function (sum, sec) { return sum + num(sec.duration_beats); }, 0);
    }
    function timelineDuration() {
      return projectTotalBeats() * 60 / projectBpm();
    }
    function laneMinPx() {
      return Math.max(320, Math.round(timelineDuration() * 9));
    }
    function sectionForBeat(beat) {
      var form = projectForm();
      for (var i = 0; i < form.length; i++) {
        var s = form[i];
        var st = num(s.start_beat), du = num(s.duration_beats);
        if (beat >= st - 1e-9 && beat < st + du - 1e-9) return safeText(s.id);
      }
      return '';
    }

    /* ---------- 乐器 / 音色 ---------- */
    function normalizeInstrumentInput(input) {
      var map = new Map();
      function put(id, item) {
        if (!id) return;
        var key = String(id);
        var prev = map.get(key);
        if (!prev) { map.set(key, item); return; }
        // 合并：已有字段优先，缺失字段用新数据补齐（range 等）
        map.set(key, Object.assign({}, item, prev));
      }
      if (!input) return map;
      if (input instanceof Map) {
        input.forEach(function (val, key) {
          if (val && typeof val === 'object') put(val.id || key, Object.assign({}, val, { id: String(val.id || key) }));
        });
      } else if (Array.isArray(input)) {
        input.forEach(function (val, idx) {
          if (val && typeof val === 'object') put(val.id || String(idx), Object.assign({}, val, { id: String(val.id || idx) }));
        });
      } else if (typeof input === 'object') {
        Object.keys(input).forEach(function (key) {
          var val = input[key];
          if (val && typeof val === 'object') put(val.id || key, Object.assign({}, val, { id: String(val.id || key) }));
        });
      }
      return map;
    }
    function ensureInstruments() {
      if (state.instrumentsPromise) return state.instrumentsPromise;
      state.instrumentsPromise = (async function () {
        try {
          var ctrl = new AbortController();
          var timer = window.setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, 8000);
          var res = await fetch('/api/bootstrap', { headers: { Accept: 'application/json' }, signal: ctrl.signal, cache: 'no-store' });
          window.clearTimeout(timer);
          if (!res.ok) return;
          var data = await res.json();
          var incoming = data && data.instruments;
          if (!incoming) return;
          var list = Array.isArray(incoming) ? incoming : Object.keys(incoming).map(function (k) { return incoming[k]; });
          list.forEach(function (item) {
            if (!item || typeof item !== 'object' || !item.id) return;
            var key = String(item.id);
            var prev = state.instruments.get(key);
            if (!prev) {
              state.instruments.set(key, Object.assign({}, item, { id: key }));
            } else if (!Array.isArray(prev.range) && Array.isArray(item.range)) {
              state.instruments.set(key, Object.assign({}, item, prev, { range: item.range.slice(0, 2) }));
            }
          });
        } catch (err) { /* 乐器元数据只是锦上添花：失败不影响编曲台 */ }
        finally { state.instrumentsReady = true; }
      })();
      return state.instrumentsPromise;
    }
    function resolveInstrument(track) {
      var p = project();
      var projInst = null;
      var list = p && Array.isArray(p.instruments) ? p.instruments : [];
      for (var i = 0; i < list.length; i++) if (list[i] && String(list[i].id) === String(track.instrument_id)) { projInst = list[i]; break; }
      var meta = state.instruments.get(String(track.instrument_id)) || {};
      var merged = Object.assign({}, projInst || {}, meta);
      merged.id = track.instrument_id || meta.id || (projInst && projInst.id) || '';
      merged.name = (projInst && projInst.name) || meta.name || track.instrument || merged.id || '乐器';
      if (Array.isArray(meta.range)) merged.range = meta.range.slice(0, 2).map(Number);
      else if (Array.isArray(projInst && projInst.range)) merged.range = projInst.range.slice(0, 2).map(Number);
      else merged.range = null;
      merged.roles = meta.roles || (projInst && projInst.roles) || (track.role ? [track.role] : []);
      merged.role = track.role || merged.role || (merged.roles && merged.roles[0]) || '';
      merged.icon = (projInst && projInst.icon) || meta.icon || '';
      return merged;
    }
    function trackIcon(track) {
      var inst = resolveInstrument(track);
      if (inst && inst.icon) return inst.icon;
      if (track.kind === 'percussion') return '🥁';
      if (track.role === 'lead') return '♪';
      if (track.role === 'bass') return '♩';
      return '♫';
    }
    function trackInstrumentName(track) {
      if (!track) return '';
      var inst = resolveInstrument(track);
      return safeText(inst.name || track.instrument || track.instrument_id || '乐器');
    }
    function trackColor(track, index) {
      if (!track) return '#4b5247';
      if (track.kind === 'percussion') return '#4a4f45';
      if (track.role === 'lead') return '#bd5b35';
      if (track.role === 'bass') return '#a3762f';
      if (track.role === 'harmony') {
        var hi = 0;
        var list = projectTracks();
        for (var i = 0; i < list.length; i++) {
          if (String(list[i].id) === String(track.id)) break;
          if (list[i].role === 'harmony' && list[i].kind !== 'percussion') hi++;
        }
        return HARMONY_PALETTE[hi % HARMONY_PALETTE.length];
      }
      return HARMONY_PALETTE[(index || 0) % HARMONY_PALETTE.length];
    }

    /* ---------- 音符处理 ---------- */
    function normalizeNotes(list) {
      var out = [];
      var src = Array.isArray(list) ? list : [];
      for (var i = 0; i < src.length; i++) {
        var raw = src[i];
        if (!raw || typeof raw !== 'object') continue;
        var start = Number(raw.start), dur = Number(raw.dur), pitch = Number(raw.pitch);
        if (!Number.isFinite(start) || !Number.isFinite(dur) || !Number.isFinite(pitch)) continue;
        if (!(dur > 0) || start < 0) continue;
        var p = Math.round(pitch);
        var sec = sectionForBeat(start);
        out.push({
          start: start,
          dur: dur,
          pitch: p,
          name: raw.name ? String(raw.name) : midiToName(p),
          vel: Number.isFinite(Number(raw.vel)) ? clamp(Math.round(Number(raw.vel)), 1, 127) : 90,
          section: sec || (raw.section ? String(raw.section) : '')
        });
      }
      out.sort(cmpNotes);
      return out;
    }
    function savedNotesOf(track) {
      return normalizeNotes(track && track.notes);
    }
    function draftNotesFor(track) {
      if (state.draft && state.draft.trackId === String(track.id)) return state.draft.notes;
      return track.notes || [];
    }
    function notesEqual(a, b) {
      if (a.length !== b.length) return false;
      for (var i = 0; i < a.length; i++) {
        var x = a[i], y = b[i];
        if (Math.abs(x.start - y.start) > 1e-6) return false;
        if (Math.abs(x.dur - y.dur) > 1e-6) return false;
        if (x.pitch !== y.pitch) return false;
        if (Math.abs(x.vel - y.vel) > 0.001) return false;
      }
      return true;
    }
    function serializeNotes(notes) {
      return normalizeNotes(notes).map(function (n) {
        return { start: round6(n.start), dur: round6(n.dur), pitch: Math.round(n.pitch), vel: n.vel };
      });
    }

    /* ---------- 混音状态 ---------- */
    function ensureMix() {
      var next = {};
      var tracks = projectTracks();
      for (var i = 0; i < tracks.length; i++) {
        var id = String(tracks[i].id);
        next[id] = state.mix[id] || { muted: false, solo: false, volume: 1 };
      }
      state.mix = next;
    }
    function mixOf(id) {
      var key = String(id);
      if (!state.mix[key]) state.mix[key] = { muted: false, solo: false, volume: 1 };
      return state.mix[key];
    }
    function anySolo() {
      var tracks = projectTracks();
      for (var i = 0; i < tracks.length; i++) if (mixOf(tracks[i].id).solo) return true;
      return false;
    }
    function targetGain(id) {
      var m = mixOf(id);
      var audible = !m.muted && (!anySolo() || m.solo);
      return audible ? clamp(m.volume, 0, 1) : 0;
    }
    function audioControlsDisabled() {
      return state.audio.mode === 'fallback' || state.audio.mode === 'unavailable';
    }

    /* ---------- 提示 ---------- */
    function notify(msg, type) {
      if (!msg) return;
      var kind = type === 'error' || type === 'success' ? type : 'info';
      if (typeof opts.onToast === 'function') {
        try { opts.onToast(String(msg), kind); } catch (err) { /* ignore */ }
        return;
      }
      var host = state.el && state.el.toasts;
      if (!host) return;
      var el = document.createElement('div');
      el.className = 'arr-toast arr-toast-' + kind;
      el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
      el.textContent = String(msg);
      host.appendChild(el);
      window.setTimeout(function () {
        el.classList.add('is-out');
        window.setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 280);
      }, kind === 'error' ? 4600 : 3000);
    }

    /* ======================= 加载流程 ======================= */
    function normalizeValidation(v) {
      var issues = v && Array.isArray(v.issues) ? v.issues.filter(function (x) { return x && typeof x === 'object'; }) : [];
      var errors = issues.filter(function (x) { return x.severity === 'error'; }).length;
      var warnings = issues.length - errors;
      return {
        passed: v && typeof v.passed === 'boolean' ? v.passed : issues.length === 0,
        errors: v && Number.isFinite(Number(v.errors)) ? Number(v.errors) : errors,
        warnings: v && Number.isFinite(Number(v.warnings)) ? Number(v.warnings) : warnings,
        issues: issues
      };
    }
    function normalizePayload(data) {
      var d = data && typeof data === 'object' ? data : {};
      return {
        project: d.project && typeof d.project === 'object' ? d.project : null,
        stems: Array.isArray(d.stems) ? d.stems.filter(function (s) { return s && s.track_id && s.url; }) : [],
        master_url: d.master_url ? String(d.master_url) : '',
        zip_url: d.zip_url ? String(d.zip_url) : '',
        files: Array.isArray(d.files) ? d.files : [],
        validation: normalizeValidation(d.validation)
      };
    }
    function pickInitialTrackId(preferred) {
      var tracks = projectTracks();
      if (!tracks.length) return null;
      if (preferred) {
        for (var i = 0; i < tracks.length; i++) if (String(tracks[i].id) === String(preferred)) return String(tracks[i].id);
      }
      for (var j = 0; j < tracks.length; j++) if (tracks[j].role === 'lead' && tracks[j].kind !== 'percussion') return String(tracks[j].id);
      for (var k = 0; k < tracks.length; k++) if (tracks[k].kind !== 'percussion') return String(tracks[k].id);
      return String(tracks[0].id);
    }

    function renderLoading() {
      stopPlaybackForReload();
      root.setAttribute('data-audio-mode', 'loading');
      root.setAttribute('data-loading', 'true');
      root.innerHTML =
        '<div class="arr-inner">' +
          '<header class="arr-head arr-head-simple">' +
            '<div class="arr-head-bar">' +
              '<p class="arr-eyebrow"><span class="arr-eyebrow-line" aria-hidden="true"></span>编曲台 <i>/</i> ARRANGE</p>' +
              '<button type="button" class="arr-back" data-arr="back" title="返回制作台" aria-label="返回制作台">' + ICON_BACK + '<span>返回制作台</span></button>' +
            '</div>' +
            '<div class="arr-head-main"><div class="arr-head-copy"><h1 class="arr-title">正在调出编曲台…</h1><p class="arr-sub">把每条音轨、分轨试听和乐谱摊开，稍等一小会儿。</p></div></div>' +
          '</header>' +
          '<div class="arr-state arr-loading" role="status" aria-live="polite">' +
            '<div class="arr-state-loading-head"><span class="arr-spinner arr-spinner-lg" aria-hidden="true"></span><div><strong>正在准备多轨时间线与分轨音频</strong><span>第一次打开旧作品时，系统可能需要先补渲染分轨，通常几秒钟就好。</span></div></div>' +
            '<div class="arr-skeleton" aria-hidden="true"><span class="arr-skeleton-bar is-wide"></span><span class="arr-skeleton-band"></span><span class="arr-skeleton-row"></span><span class="arr-skeleton-row"></span><span class="arr-skeleton-row is-short"></span></div>' +
          '</div>' +
        '</div>';
      state.el = { root: root, back: null };
      bindBackButtons();
    }

    function renderError(message) {
      root.setAttribute('data-loading', 'false');
      root.setAttribute('data-load-error', 'true');
      root.innerHTML =
        '<div class="arr-inner">' +
          '<header class="arr-head arr-head-simple">' +
            '<div class="arr-head-bar">' +
              '<p class="arr-eyebrow"><span class="arr-eyebrow-line" aria-hidden="true"></span>编曲台 <i>/</i> ARRANGE</p>' +
              '<button type="button" class="arr-back" data-arr="back" title="返回制作台" aria-label="返回制作台">' + ICON_BACK + '<span>返回制作台</span></button>' +
            '</div>' +
            '<div class="arr-head-main"><div class="arr-head-copy"><h1 class="arr-title">编曲台没能打开</h1><p class="arr-sub">作品不会因此丢失；可以重试，或先回到制作台。</p></div></div>' +
          '</header>' +
          '<div class="arr-state arr-error-state" role="alert">' +
            '<span class="arr-state-mark" aria-hidden="true">!</span>' +
            '<h2 class="arr-state-title">没能载入编曲台</h2>' +
            '<p class="arr-state-msg">' + esc(message || '载入编曲台时出了点问题。') + '</p>' +
            '<div class="arr-state-actions">' +
              '<button type="button" class="arr-btn arr-btn-primary" data-arr="retry">' + ICON_RETRY + '<span>再试一次</span></button>' +
              '<button type="button" class="arr-btn arr-btn-ghost" data-arr="back">返回制作台</button>' +
            '</div>' +
            '<p class="arr-state-hint">如果一直失败，请确认本机后端已启动，或稍后从作品集重新打开这份作品。</p>' +
          '</div>' +
        '</div>';
      state.el = { root: root, back: null };
      bindBackButtons();
      var retry = root.querySelector('[data-arr="retry"]');
      if (retry) retry.addEventListener('click', function () {
        if (destroyed) return;
        loadStudio();
      });
    }
    function bindBackButtons() {
      var backs = root.querySelectorAll('[data-arr="back"]');
      for (var i = 0; i < backs.length; i++) backs[i].addEventListener('click', handleBack);
    }

    function stopPlaybackForReload() {
      var a = state.audio;
      a.gen = (a.gen || 0) + 1;
      abortAudioControllers();
      state.play.token = (state.play.token || 0) + 1;
      stopSources();
      stopRaf();
      state.play.playing = false;
      state.play.starting = false;
      state.play.position = 0;
      state.play.ended = 0;
      state.play.started = 0;
      state.play.nodes = [];
      a.prefetchPromise = null;
      a.decodePromise = null;
      a.raw = null;
      a.buffers = null;
      a.decoded = false;
      state.scrub = null;
      state.dragging = false;
      detachFallbackAudio();
      if (state.el && state.el.fallback) { state.el.fallback.hidden = true; state.el.fallback.innerHTML = ''; }
      state.liveSection = null;
    }
    function abortAudioControllers() {
      var a = state.audio;
      var list = a.controllers || [];
      a.controllers = [];
      for (var i = 0; i < list.length; i++) { try { list[i].abort(); } catch (e) { /* ignore */ } }
    }

    async function loadStudio() {
      if (destroyed) return false;
      if (!projectId) { renderError('缺少作品编号，无法打开编曲台。'); return false; }
      var token = ++state.loadToken;
      if (state.loadAbort) { try { state.loadAbort.abort(); } catch (e) {} state.loadAbort = null; }
      state.loading = true;
      state.loadError = '';
      renderLoading();
      var ctrl = new AbortController();
      state.loadAbort = ctrl;
      var timedOut = false;
      var timer = window.setTimeout(function () { timedOut = true; try { ctrl.abort(); } catch (e) {} }, LOAD_TIMEOUT);
      try {
        // 乐器元数据（bootstrap）与 studio 并行；若已由调用方传入则无需等待
        if (!state.instrumentsReady && state.instrumentsPromise) {
          try { await Promise.race([state.instrumentsPromise, wait(6000)]); } catch (e) { /* ignore */ }
        }
        if (destroyed || token !== state.loadToken) return false;
        var res = await fetch('/api/projects/' + encodeURIComponent(projectId) + '/studio', {
          headers: { Accept: 'application/json' },
          signal: ctrl.signal,
          cache: 'no-store'
        });
        var text = '';
        try { text = await res.text(); } catch (e) { text = ''; }
        var data = null;
        if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
        if (destroyed || token !== state.loadToken) return false;
        if (!res.ok) {
          var m = data && typeof data === 'object' ? safeText(data.error || data.message) : '';
          var msg;
          if (res.status === 404) msg = m || '没有找到这份作品，它可能已被删除。';
          else if (m) msg = '加载编曲台失败：' + m;
          else msg = '加载编曲台失败（HTTP ' + res.status + '），请稍后重试。';
          throw new Error(msg);
        }
        if (!data || typeof data !== 'object' || !data.project || typeof data.project !== 'object') {
          throw new Error('服务返回的数据不完整，暂时打不开编曲台。请确认后端版本与页面匹配。');
        }
        state.instrumentsReady = true;
        state.loading = false;
        installPayload(data);
        return true;
      } catch (err) {
        if (destroyed || token !== state.loadToken) return false;
        state.loading = false;
        var message;
        if (err && err.name === 'AbortError') {
          message = timedOut ? '加载超时了：分轨准备或服务响应超过了 90 秒，请稍后重试。' : '加载被取消了，请重试。';
        } else if (err && err.message && !/Failed to fetch|NetworkError|Load failed/i.test(err.message)) {
          message = err.message;
        } else {
          message = '连不上本机服务，请确认「谱梦师」后端已经启动，然后再试。';
        }
        state.loadError = message;
        renderError(message);
        return false;
      } finally {
        window.clearTimeout(timer);
        if (state.loadAbort === ctrl) state.loadAbort = null;
      }
    }

    function installPayload(data) {
      stopPlaybackForReload();
      state.data = normalizePayload(data);
      state.draft = null;
      state.dirty = false;
      state.editorError = '';
      state.saveAbort = null;
      ensureMix();
      var preferred = state.selectedTrackId;
      var tracks = projectTracks();
      if (!tracks.length) state.selectedTrackId = null;
      else state.selectedTrackId = pickInitialTrackId(preferred);
      renderAll();
      startAudioLoad();
    }

    /* ======================= 主界面渲染 ======================= */
    function metaChipsHtml() {
      var p = project();
      if (!p) return '';
      var chips = [];
      function chip(label, value) {
        if (value == null || value === '') return;
        chips.push('<span class="arr-chip"><span class="arr-chip-k">' + esc(label) + '</span><span class="arr-chip-v">' + esc(value) + '</span></span>');
      }
      var styleName = p.style && p.style.name ? p.style.name : (p.style && p.style.id ? p.style.id : '');
      chip('曲风', styleName);
      chip('调性', p.key_display || p.key || '');
      if (num(p.bpm) > 0) chip('速度', num(p.bpm) + ' BPM');
      chip('拍号', p.meter || '');
      var seconds = num(p.duration_seconds) || timelineDuration();
      chip('时长', '约 ' + formatDurationCn(seconds));
      var revCount = p.revision && Number.isFinite(Number(p.revision.count)) ? Number(p.revision.count) : 0;
      chip('修订', revCount > 0 ? '已修订 ' + revCount + ' 次' : '未修订');
      if (p.emotion_arc && p.emotion_arc.name) chip('情绪走向', p.emotion_arc.name);
      return chips.join('');
    }

    function shellHtml() {
      var p = project();
      var title = p && p.title ? String(p.title) : '未命名作品';
      var subParts = [];
      if (p && p.mood) subParts.push('情绪 · ' + p.mood);
      if (p && p.style && p.style.tagline) subParts.push(p.style.tagline);
      var sub = subParts.join(' · ');
      return '' +
        '<div class="arr-inner">' +
          '<header class="arr-head">' +
            '<div class="arr-head-bar">' +
              '<p class="arr-eyebrow"><span class="arr-eyebrow-line" aria-hidden="true"></span>编曲台 <i>/</i> ARRANGE</p>' +
              '<button type="button" class="arr-back" data-arr="back" title="返回制作台" aria-label="返回制作台">' + ICON_BACK + '<span>返回制作台</span></button>' +
            '</div>' +
            '<div class="arr-head-main">' +
              '<div class="arr-head-copy">' +
                '<h1 class="arr-title" data-arr="title">' + esc(title) + '</h1>' +
                (sub ? '<p class="arr-sub">' + esc(sub) + '</p>' : '') +
              '</div>' +
              '<div class="arr-meta" data-arr="meta" aria-label="作品信息">' + metaChipsHtml() + '</div>' +
            '</div>' +
          '</header>' +

          '<section class="arr-transport" aria-label="播放与分轨混音">' +
            '<div class="arr-transport-main">' +
              '<button type="button" class="arr-playbtn" data-arr="play" aria-label="播放" title="播放 / 暂停">' + ICON_PLAY + '</button>' +
              '<button type="button" class="arr-iconbtn" data-arr="restart" aria-label="从头重播" title="从头重播">' + ICON_RESTART + '</button>' +
              '<div class="arr-clock" aria-live="off"><span class="arr-clock-cur" data-arr="time">0:00.0</span><span class="arr-clock-sep">/</span><span class="arr-clock-dur" data-arr="duration">0:00</span></div>' +
              '<div class="arr-progress" data-arr="progress" role="slider" tabindex="0" aria-label="播放进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-valuetext="0:00">' +
                '<div class="arr-progress-track"><div class="arr-progress-fill"></div><div class="arr-progress-knob"></div></div>' +
              '</div>' +
              '<div class="arr-status" data-arr="audio-status" role="status" aria-live="polite"><span class="arr-status-dot" aria-hidden="true"></span><span class="arr-status-text">正在准备分轨…</span></div>' +
            '</div>' +
            '<div class="arr-fallback" data-arr="fallback" hidden></div>' +
          '</section>' +

          '<section class="arr-card arr-tl-card" aria-label="多轨时间线">' +
            '<div class="arr-card-head">' +
              '<div class="arr-card-titles">' +
                '<p class="arr-kicker">多轨时间线 <i>/</i> TIMELINE</p>' +
                '<h2 class="arr-card-title">每条轨，都在同一张谱上</h2>' +
              '</div>' +
              '<p class="arr-card-note">点击轨道或音符选中并写谱；点击小节尺定位播放头；鼓轨只读。</p>' +
            '</div>' +
            '<div class="arr-timeline" data-arr="timeline" role="group" aria-label="多轨时间线，可横向滚动">' +
              '<div class="arr-tl-grid" data-arr-grid></div>' +
            '</div>' +
            '<div class="arr-tl-foot">' +
              '<p class="arr-legend" aria-label="轨道角色图例">' + legendHtml() + '</p>' +
              '<p class="arr-tl-tip"><b>M</b> 静音 · <b>S</b> 独奏（有独奏时只响独奏轨）· 拖动音量即时生效</p>' +
            '</div>' +
          '</section>' +

          '<section class="arr-card arr-editor-card" id="arr-editor-card" aria-label="乐谱与写谱">' +
            '<div class="arr-editor-head">' +
              '<div class="arr-card-titles">' +
                '<p class="arr-kicker">乐谱与写谱 <i>/</i> SCORE</p>' +
                '<h2 class="arr-card-title">乐谱与写谱</h2>' +
                '<p class="arr-editor-now">正在编辑：<strong data-arr="editor-track">—</strong><span class="arr-dot-sep" aria-hidden="true">·</span><span data-arr="editor-inst"></span><span class="arr-dirty" data-arr="dirty" hidden>未保存</span></p>' +
              '</div>' +
              '<div class="arr-editor-actions">' +
                '<button type="button" class="arr-btn arr-btn-ghost" data-arr="reset" title="放弃当前轨的修改" disabled>放弃修改</button>' +
                '<button type="button" class="arr-btn arr-btn-primary" data-arr="save" title="保存乐谱并重新合成" disabled>保存并重新合成</button>' +
              '</div>' +
            '</div>' +
            '<p class="arr-editor-hint" data-arr="editor-hint"></p>' +
            '<div class="arr-error" data-arr="editor-error" role="alert" hidden></div>' +
            '<div class="arr-validation" data-arr="validation" role="status" aria-live="polite"></div>' +
            '<div class="arr-editor" data-arr="editor"></div>' +
          '</section>' +

          '<footer class="arr-foot"><p>编曲台里的修改只作用于当前选中的那条轨；保存后系统会自动重新合成试听、分轨、MIDI、简谱与制作包。鼓轨（打击乐）只读。</p></footer>' +
        '</div>' +
        '<div class="arr-toasts" data-arr="toasts" aria-live="polite"></div>';
    }

    function legendHtml() {
      var seen = {};
      var out = [];
      var tracks = projectTracks();
      for (var i = 0; i < tracks.length; i++) {
        var role = tracks[i].role || '';
        if (!role || seen[role]) continue;
        seen[role] = true;
        out.push('<span class="arr-legend-item"><i class="arr-legend-dot" style="background:' + (ROLE_SWATCH[role] || '#7e957f') + '"></i>' + esc(ROLE_LABEL[role] || role) + '</span>');
      }
      return out.join('');
    }

    function cacheEls() {
      var q = function (sel) { return root.querySelector(sel); };
      state.el = {
        root: root,
        inner: q('.arr-inner'),
        back: q('[data-arr="back"]'),
        title: q('[data-arr="title"]'),
        transport: q('.arr-transport'),
        play: q('[data-arr="play"]'),
        restart: q('[data-arr="restart"]'),
        time: q('[data-arr="time"]'),
        duration: q('[data-arr="duration"]'),
        progress: q('[data-arr="progress"]'),
        audioStatus: q('[data-arr="audio-status"]'),
        audioStatusText: q('.arr-status-text'),
        fallback: q('[data-arr="fallback"]'),
        timeline: q('[data-arr="timeline"]'),
        grid: q('[data-arr-grid]'),
        editorCard: q('#arr-editor-card'),
        editorTrack: q('[data-arr="editor-track"]'),
        editorInst: q('[data-arr="editor-inst"]'),
        dirty: q('[data-arr="dirty"]'),
        editorHint: q('[data-arr="editor-hint"]'),
        editorError: q('[data-arr="editor-error"]'),
        validation: q('[data-arr="validation"]'),
        editor: q('[data-arr="editor"]'),
        saveBtn: q('[data-arr="save"]'),
        resetBtn: q('[data-arr="reset"]'),
        toasts: q('[data-arr="toasts"]'),
        playhead: null,
        sections: null
      };
    }

    function bindShell() {
      var el = state.el;
      if (el.back) el.back.addEventListener('click', handleBack);
      if (el.play) el.play.addEventListener('click', onPlayClick);
      if (el.restart) el.restart.addEventListener('click', onRestartClick);
      if (el.progress) {
        el.progress.addEventListener('pointerdown', onProgressPointerDown);
        el.progress.addEventListener('keydown', onProgressKeydown);
      }
      if (el.timeline) {
        el.timeline.addEventListener('click', onTimelineClick);
        el.timeline.addEventListener('input', onTimelineInput);
        el.timeline.addEventListener('change', onTimelineInput);
      }
      if (el.saveBtn) el.saveBtn.addEventListener('click', onSaveClick);
      if (el.resetBtn) el.resetBtn.addEventListener('click', onResetClick);
      if (typeof window.addEventListener === 'function') {
        // 窗口尺寸变化（ResizeObserver 之外的双保险，destroy 时移除）
        // 注：同一函数引用保存在 state 上
      }
    }

    function renderAll() {
      if (destroyed || !state.data || !state.data.project) return;
      stopRaf();
      state.scrub = null;
      state.dragging = false;
      state.lastClock = null;
      state.lastDuration = null;
      state.lastAria = null;
      state.lastIcon = null;
      state.lastModeForControls = null;
      state.liveSection = null;
      state.laneRaf = 0;
      state.timeline.metrics = null;
      root.setAttribute('data-loading', 'false');
      root.removeAttribute('data-load-error');
      root.innerHTML = shellHtml();
      cacheEls();
      bindShell();
      destroyNotation();
      renderTracks();
      measureTimeline();
      mountEditor();
      updateEditorChrome();
      renderValidation();
      updateTransportUI();
      updatePlayheadPosition(state.play.position || 0);
      updateClock(state.play.position || 0);
      observeResize();
    }

    /* ---------- 时间线 ---------- */
    function renderRuler(totalBeats) {
      var bpb = beatsPerBar(project().meter);
      var totalBars = Math.max(1, Math.round(totalBeats / bpb));
      var form = projectForm();
      var sections = '';
      if (form.length) {
        for (var i = 0; i < form.length; i++) {
          var s = form[i];
          var st = num(s.start_beat), du = num(s.duration_beats);
          if (!(du > 0)) continue;
          var left = clamp(st / totalBeats * 100, 0, 100);
          var width = clamp(du / totalBeats * 100, 0, 100 - left);
          if (width <= 0) continue;
          var sid = safeText(s.id);
          var label = sectionShort(sid);
          var full = sectionFull(sid);
          var bars = Number.isFinite(Number(s.bars)) ? Number(s.bars) : Math.round(du / bpb);
          sections += '<span class="arr-section arr-sec-' + ((i % 4) + 1) + '" data-section="' + esc(sid) + '" style="left:' + left.toFixed(4) + '%;width:' + width.toFixed(4) + '%" title="' + esc(full + ' · ' + bars + ' 小节 · ' + (s.description || '')) + '"><b>' + esc(label) + '</b>' + (width >= 8 ? '<em>' + bars + ' 小节</em>' : '') + '</span>';
        }
      } else {
        sections = '<span class="arr-section arr-sec-1" style="left:0%;width:100%"><b>全曲</b></span>';
      }
      var step = totalBars <= 28 ? 1 : (totalBars <= 56 ? 2 : 4);
      var barsHtml = '';
      for (var b = 0; b < totalBars; b++) {
        var bl = (b * bpb) / totalBeats * 100;
        var showNum = b % step === 0;
        barsHtml += '<span class="arr-bar' + (showNum ? ' has-num' : '') + '" style="left:' + bl.toFixed(4) + '%">' + (showNum ? '<i>' + (b + 1) + '</i>' : '') + '</span>';
      }
      return '<div class="arr-ruler-head" aria-hidden="true"><span>段落</span><span>小节</span></div>' +
        '<div class="arr-ruler" data-arr="ruler" role="group" aria-label="段落与小节刻度，点击可定位播放头">' +
          '<div class="arr-sections">' + sections + '</div>' +
          '<div class="arr-bars">' + barsHtml + '</div>' +
        '</div>';
    }

    function renderLaneNoteHtml(notes, track, totalBeats) {
      if (!Array.isArray(notes) || !notes.length) {
        return '<span class="arr-lane-empty">' + (track.kind === 'percussion' ? '这条鼓轨还没有音符' : '这条轨还没有音符 · 点击这里开始写谱') + '</span>';
      }
      var isPerc = track.kind === 'percussion';
      var pitches = [];
      for (var i = 0; i < notes.length; i++) {
        var pv = Number(notes[i] && notes[i].pitch);
        if (Number.isFinite(pv)) pitches.push(pv);
      }
      if (!pitches.length) pitches.push(60);
      var minP = Math.min.apply(null, pitches), maxP = Math.max.apply(null, pitches);
      var topMin = 9, topMax = ROW_H - 9 - NOTE_H;
      var out = '';
      for (var j = 0; j < notes.length; j++) {
        var n = notes[j];
        if (!n || typeof n !== 'object') continue;
        var start = Number(n.start), dur = Number(n.dur), pitch = Number(n.pitch);
        if (!Number.isFinite(start) || !Number.isFinite(dur) || !Number.isFinite(pitch) || !(dur > 0)) continue;
        var leftPct = clamp(start / totalBeats * 100, 0, 100);
        var widthPct = clamp(dur / totalBeats * 100, 0, 100 - leftPct);
        if (widthPct <= 0) widthPct = 0.05;
        var y = maxP === minP ? 0.5 : (maxP - pitch) / (maxP - minP);
        var top = topMin + y * (topMax - topMin);
        var nm = n.name || midiToName(pitch);
        var tip = nm + ' · ' + fmtBeat(start) + ' 拍起 · ' + fmtBeat(dur) + ' 拍长' + (n.vel ? ' · 力度 ' + n.vel : '');
        out += '<span class="arr-note' + (isPerc ? ' is-drum' : '') + '" style="left:' + leftPct.toFixed(4) + '%;width:' + widthPct.toFixed(4) + '%;top:' + top.toFixed(2) + 'px" data-note-start="' + start + '" data-note-dur="' + dur + '" data-note-pitch="' + pitch + '" title="' + esc(tip) + '"></span>';
      }
      return out;
    }

    function renderTracks() {
      if (!state.el.grid || !state.data) return;
      var totalBeats = projectTotalBeats();
      if (!(totalBeats > 0)) totalBeats = 1;
      var tracks = projectTracks();
      var html = '<div class="arr-ruler-row">' + renderRuler(totalBeats) + '</div>';
      var soloOn = anySolo();
      for (var i = 0; i < tracks.length; i++) {
        var t = tracks[i];
        var id = String(t.id);
        var selected = id === String(state.selectedTrackId);
        var isPerc = t.kind === 'percussion';
        var m = mixOf(id);
        var silent = m.muted || (soloOn && !m.solo);
        var color = trackColor(t, i);
        var notes = draftNotesFor(t);
        var role = roleLabel(t);
        var inst = trackInstrumentName(t);
        var icon = trackIcon(t);
        var disabledAttr = audioControlsDisabled() ? ' disabled' : '';
        var volPct = Math.round(clamp(m.volume, 0, 1) * 100);
        html += '<div class="arr-track' + (selected ? ' is-selected' : '') + (isPerc ? ' is-perc' : '') + (m.muted ? ' is-muted' : '') + (m.solo ? ' is-solo' : '') + (silent ? ' is-silent' : '') + (soloOn && !m.solo ? ' is-solo-silent' : '') + '" data-arr-track="' + esc(id) + '" data-selected="' + (selected ? 'true' : 'false') + '" data-audible="' + (silent ? 'false' : 'true') + '" data-gain="' + (silent ? 0 : clamp(m.volume, 0, 1)) + '" style="--track-color:' + color + '">' +
          '<div class="arr-track-head">' +
            '<button type="button" class="arr-track-pick" data-arr="track-pick" aria-pressed="' + (selected ? 'true' : 'false') + '" title="选中并编辑：' + esc(safeText(t.name)) + '">' +
              '<span class="arr-track-icon" aria-hidden="true">' + esc(icon) + '</span>' +
              '<span class="arr-track-name"><strong>' + esc(safeText(t.name || '未命名轨道')) + '</strong><em>' + esc(role + ' · ' + inst + (isPerc ? ' · 只读' : '')) + '</em></span>' +
            '</button>' +
            '<div class="arr-track-mix">' +
              '<button type="button" class="arr-mbtn" data-arr="mute" aria-pressed="' + (m.muted ? 'true' : 'false') + '" aria-label="静音：' + esc(safeText(t.name)) + '" title="静音（M）"' + disabledAttr + '>M</button>' +
              '<button type="button" class="arr-mbtn arr-sbtn" data-arr="solo" aria-pressed="' + (m.solo ? 'true' : 'false') + '" aria-label="独奏：' + esc(safeText(t.name)) + '" title="独奏（S）"' + disabledAttr + '>S</button>' +
              '<label class="arr-vol" title="音量：' + esc(safeText(t.name)) + '">' +
                '<span class="arr-sr-only">音量：' + esc(safeText(t.name)) + '</span>' +
                '<input type="range" min="0" max="100" step="1" value="' + volPct + '" data-arr="vol" aria-label="音量：' + esc(safeText(t.name)) + '"' + disabledAttr + '>' +
                '<span class="arr-vol-val" data-arr="vol-val">' + volPct + '%</span>' +
              '</label>' +
            '</div>' +
          '</div>' +
          '<div class="arr-lane" data-lane-track="' + esc(id) + '" data-arr-lane="' + esc(id) + '" style="--arr-bars:' + Math.max(1, Math.round(totalBeats / beatsPerBar(project().meter))) + '">' + renderLaneNoteHtml(notes, t, totalBeats) + '</div>' +
        '</div>';
      }
      html += '<div class="arr-playhead" data-arr="playhead" aria-hidden="true" style="left:0;opacity:0"><span class="arr-playhead-cap"></span></div>';
      state.el.grid.innerHTML = html;
      state.el.playhead = state.el.grid.querySelector('.arr-playhead');
      state.el.sections = state.el.grid.querySelectorAll('.arr-section');
      state.liveSection = null;
      state.timeline.metrics = null;
      root.setAttribute('data-selected-track', state.selectedTrackId || '');
      root.setAttribute('data-solo-active', soloOn ? 'true' : 'false');
    }

    function refreshLane(trackId) {
      if (!state.el.grid) return;
      var track = findTrack(trackId);
      if (!track) return;
      var lane = null;
      var lanes = state.el.grid.querySelectorAll('.arr-lane');
      for (var i = 0; i < lanes.length; i++) if (lanes[i].getAttribute('data-lane-track') === String(trackId)) { lane = lanes[i]; break; }
      if (!lane) return;
      var totalBeats = projectTotalBeats();
      if (!(totalBeats > 0)) totalBeats = 1;
      lane.innerHTML = renderLaneNoteHtml(draftNotesFor(track), track, totalBeats);
    }
    function scheduleLaneRefresh(trackId) {
      if (state.laneRaf) return;
      state.laneRaf = window.requestAnimationFrame(function () {
        state.laneRaf = 0;
        if (destroyed) return;
        refreshLane(trackId);
      });
    }

    function measureTimeline() {
      if (destroyed || !state.el.grid || !state.el.timeline) return;
      var grid = state.el.grid;
      var scroller = state.el.timeline;
      var headEl = grid.querySelector('.arr-track-head') || grid.querySelector('.arr-ruler-head');
      var headW = headEl ? Math.round(headEl.getBoundingClientRect().width) : 232;
      var avail = scroller.clientWidth || 0;
      var laneW = Math.max(laneMinPx(), Math.floor(avail - headW));
      grid.style.setProperty('--arr-lane-w', laneW + 'px');
      var lane = grid.querySelector('.arr-lane');
      if (lane) {
        state.timeline.metrics = { left: lane.offsetLeft, width: lane.clientWidth || laneW };
      } else {
        state.timeline.metrics = { left: headW, width: laneW };
      }
      updatePlayheadPosition(state.play.position || 0);
    }

    function observeResize() {
      if (state.ro) { try { state.ro.disconnect(); } catch (e) {} state.ro = null; }
      if (typeof window.ResizeObserver === 'function' && state.el.timeline) {
        try {
          state.ro = new window.ResizeObserver(function () { scheduleMeasure(); });
          state.ro.observe(state.el.timeline);
        } catch (err) { state.ro = null; }
      }
    }
    function scheduleMeasure() {
      if (state.measureRaf || destroyed) return;
      state.measureRaf = window.requestAnimationFrame(function () {
        state.measureRaf = 0;
        if (!destroyed) measureTimeline();
      });
    }
    function onWindowResize() { scheduleMeasure(); }

    /* ---------- 校验提示 ---------- */
    function issueHtml(issue) {
      var sev = issue.severity === 'error' ? 'error' : 'warning';
      var label = ISSUE_LABEL[issue.code] || (sev === 'error' ? '校验错误' : '校验提示');
      var track = null;
      var tid = issue.track || issue.track_id;
      if (tid) track = findTrack(tid);
      var meta = [];
      if (track && track.name) meta.push('轨：' + track.name);
      if (issue.section) meta.push('段落：' + sectionFull(issue.section));
      var msg = safeText(issue.message || issue.msg || '').trim();
      if (!msg) msg = label;
      return '<li class="arr-val-item is-' + sev + '" data-code="' + esc(safeText(issue.code)) + '">' +
        '<span class="arr-val-tag">' + esc(label) + '</span>' +
        '<span class="arr-val-msg">' + esc(msg) + '</span>' +
        (meta.length ? '<span class="arr-val-meta">' + esc(meta.join(' · ')) + '</span>' : '') +
        (issue.code ? '<span class="arr-val-code">' + esc(safeText(issue.code)) + '</span>' : '') +
      '</li>';
    }
    function renderValidation() {
      var box = state.el && state.el.validation;
      if (!box) return;
      var v = (state.data && state.data.validation) || { passed: true, errors: 0, warnings: 0, issues: [] };
      var issues = v.issues || [];
      if (!issues.length) {
        if (v.passed === false) {
          box.innerHTML = '<div class="arr-val arr-val-error" role="status"><div class="arr-val-head"><span class="arr-val-icon" aria-hidden="true">!</span><div><strong>校验未通过</strong><span>服务端没有返回具体问题；可以继续修改，或回到制作台让 AI 检查。</span></div></div></div>';
        } else {
          box.innerHTML = '<div class="arr-val arr-val-ok" role="status"><div class="arr-val-head"><span class="arr-val-icon" aria-hidden="true">✓</span><div><strong>乐谱校验通过</strong><span>没有发现调外音、越界或同轨重叠等问题；保存后会照常重新合成。</span></div></div></div>';
        }
        return;
      }
      var errCount = 0;
      for (var i = 0; i < issues.length; i++) if (issues[i].severity === 'error') errCount++;
      var warnCount = issues.length - errCount;
      var title = '发现 ' + issues.length + ' 条校验提示' + (errCount ? '（含 ' + errCount + ' 条错误）' : '');
      var sub = errCount
        ? '建议先处理带“校验错误”的条目；手写音符不会被自动改动。'
        : '手写音符不会自动修：可继续手动修改，或回到制作台让 AI 修正。';
      var list = '';
      var shown = issues.slice(0, 8);
      for (var j = 0; j < shown.length; j++) list += issueHtml(shown[j]);
      var more = issues.length > 8 ? '<p class="arr-val-more">还有 ' + (issues.length - 8) + ' 条未列出；保存后可在制作台重新校验。</p>' : '';
      box.innerHTML = '<div class="arr-val ' + (errCount ? 'arr-val-error' : 'arr-val-warn') + '" role="status" data-warnings="' + warnCount + '" data-errors="' + errCount + '">' +
        '<div class="arr-val-head"><span class="arr-val-icon" aria-hidden="true">!</span><div><strong>' + esc(title) + '</strong><span>' + esc(sub) + '</span></div></div>' +
        '<ul class="arr-val-list">' + list + '</ul>' + more +
      '</div>';
    }

    /* ---------- 编辑器外框 ---------- */
    function updateEditorChrome() {
      var el = state.el;
      if (!el || !el.root || !el.editorHint) return;
      var track = currentTrack();
      var busy = !!state.saving;
      var dirty = !!state.dirty;
      var perc = !!(track && track.kind === 'percussion');
      var trackName = track ? safeText(track.name || '未命名轨道') : '未选择轨道';
      if (el.editorTrack) el.editorTrack.textContent = trackName;
      if (el.editorInst) {
        el.editorInst.textContent = track ? (roleLabel(track) + ' · ' + trackInstrumentName(track) + (perc ? ' · 只读鼓谱' : '')) : '请先在时间线里选择一条轨道';
      }
      if (el.dirty) el.dirty.hidden = !dirty;
      var hint;
      if (!track) hint = '请先在时间线里选择一条轨道，再查看或手写乐谱。';
      else if (perc) hint = '鼓轨只读：鼓谱用节奏网格显示每个鼓件的落点，暂不支持手写；切到旋律、和声或低音轨即可继续写谱。';
      else if (!window.MuseNotation || typeof window.MuseNotation.mount !== 'function') hint = '乐谱模块还没有加载，暂时无法显示乐谱；时间线、分轨试听与保存仍可使用。';
      else hint = '写谱小贴士：点击谱面空白处添加音符，选中后按 Delete 删除；「五线谱 / 六线谱 / 钢琴卷帘」都能写，简谱与鼓谱只读。修改会即时显示在时间线上并标记「未保存」，改完点「保存并重新合成」。';
      if (el.editorHint.textContent !== hint) el.editorHint.textContent = hint;
      renderEditorError();
      var saveBtn = el.saveBtn;
      if (saveBtn) {
        saveBtn.disabled = !(track && !perc && dirty && !busy);
        saveBtn.classList.toggle('is-busy', busy);
        saveBtn.setAttribute('aria-busy', busy ? 'true' : 'false');
        var label = busy ? '正在重新合成…' : '保存并重新合成';
        if (saveBtn.getAttribute('data-label') !== label) {
          saveBtn.setAttribute('data-label', label);
          saveBtn.innerHTML = busy ? '<span class="arr-spinner" aria-hidden="true"></span><span>' + esc(label) + '</span>' : esc(label);
        }
        saveBtn.title = busy ? '正在保存并重新合成，请稍候…'
          : perc ? '鼓轨暂不支持手写编辑，请切换其它轨'
          : !dirty ? '先修改乐谱再保存'
          : '保存当前轨乐谱，并重新合成试听、分轨、MIDI、简谱与制作包';
      }
      var resetBtn = el.resetBtn;
      if (resetBtn) {
        resetBtn.disabled = busy || !dirty;
        resetBtn.title = busy ? '正在保存并重新合成，请稍候…' : !dirty ? '当前没有未保存的修改' : '放弃当前轨的修改，恢复为上次保存的乐谱';
      }
      el.root.setAttribute('data-dirty', dirty ? 'true' : 'false');
      el.root.setAttribute('data-saving', busy ? 'true' : 'false');
      el.root.setAttribute('data-selected-track', state.selectedTrackId || '');
    }
    function renderEditorError() {
      var box = state.el && state.el.editorError;
      if (!box) return;
      var msg = state.editorError || '';
      box.hidden = !msg;
      if (msg) box.innerHTML = '<span class="arr-error-icon" aria-hidden="true">!</span><span>' + esc(msg) + '</span>';
      else box.innerHTML = '';
    }

    /* ---------- 编辑器挂载 ---------- */
    function destroyNotation() {
      var ctrl = state.notation;
      state.notation = null;
      if (ctrl && typeof ctrl.destroy === 'function') { try { ctrl.destroy(); } catch (err) { /* ignore */ } }
    }
    function mountEditor() {
      var el = state.el;
      if (!el || !el.editor) return;
      destroyNotation();
      el.editor.classList.remove('is-missing');
      var track = currentTrack();
      if (!track) {
        el.editor.innerHTML = '<div class="arr-editor-empty">这份作品没有可编辑的音轨。</div>';
        return;
      }
      var savedNotes = savedNotesOf(track);
      var inst = resolveInstrument(track);
      var p = project();
      if (!window.MuseNotation || typeof window.MuseNotation.mount !== 'function') {
        el.editor.classList.add('is-missing');
        el.editor.innerHTML = '<div class="arr-editor-missing" role="alert"><strong>乐谱模块还没有加载</strong><p>页面缺少 /static/notation.js，暂时画不出乐谱。时间线、分轨试听、静音 / 独奏 / 音量与保存仍然可用；刷新页面后再试。</p></div>';
        return;
      }
      var trackCopy = Object.assign({}, track, { notes: savedNotes.map(function (n) { return Object.assign({}, n); }) });
      var projectCopy = Object.assign({}, p, {
        tracks: (Array.isArray(p.tracks) ? p.tracks : []).map(function (t) {
          if (String(t.id) !== String(track.id)) return t;
          return Object.assign({}, t, { notes: savedNotes.map(function (n) { return Object.assign({}, n); }) });
        })
      });
      var mountedId = String(track.id);
      try {
        state.notation = window.MuseNotation.mount(el.editor, {
          project: projectCopy,
          track: trackCopy,
          instrument: inst,
          editable: track.kind !== 'percussion',
          onChange: function (notes) { handleNotesChange(notes, mountedId); },
          onError: function (msg) { if (msg && !destroyed) notify(String(msg), 'error'); }
        }) || null;
      } catch (err) {
        state.notation = null;
        el.editor.innerHTML = '<div class="arr-editor-missing" role="alert"><strong>乐谱编辑器初始化失败</strong><p>' + esc('' + ((err && err.message) || '未知错误')) + '</p><p>时间线、分轨试听与保存仍可使用；可以切换轨道或刷新页面再试。</p></div>';
        notify('乐谱编辑器初始化失败：' + ((err && err.message) || '未知错误'), 'error');
      }
    }

    /* ---------- 编辑草稿 ---------- */
    function handleNotesChange(notes, trackId) {
      if (destroyed || !state.data) return;
      if (String(trackId) !== String(state.selectedTrackId)) return;
      var track = findTrack(trackId);
      if (!track || track.kind === 'percussion') return;
      var clean = normalizeNotes(notes);
      state.draft = { trackId: String(trackId), notes: clean };
      state.dirty = !notesEqual(clean, savedNotesOf(track));
      if (state.editorError) { state.editorError = ''; renderEditorError(); }
      scheduleLaneRefresh(trackId);
      updateEditorChrome();
    }

    function selectTrack(id, options) {
      if (destroyed || !state.data) return false;
      var opt = options || {};
      var track = findTrack(id);
      if (!track) return false;
      var same = String(id) === String(state.selectedTrackId);
      if (same) {
        if (opt.scroll) scrollEditorIntoView();
        return true;
      }
      if (state.saving) {
        notify('正在保存并重新合成，请稍候再切换轨道。', 'info');
        return false;
      }
      if (state.dirty) {
        var ok = false;
        try { ok = window.confirm('当前轨有未保存的修改，切换将丢弃，继续吗？'); } catch (err) { ok = false; }
        if (!ok) return false;
      }
      state.draft = null;
      state.dirty = false;
      state.editorError = '';
      state.selectedTrackId = String(id);
      destroyNotation();
      renderTracks();
      measureTimeline();
      mountEditor();
      updateEditorChrome();
      updateMixClasses();
      if (opt.scroll) scrollEditorIntoView();
      return true;
    }
    function scrollEditorIntoView() {
      var card = state.el && state.el.editorCard;
      if (!card || typeof card.scrollIntoView !== 'function') return;
      try { card.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
      catch (err) { try { card.scrollIntoView(); } catch (e) { /* ignore */ } }
    }

    /* ======================= 时间线交互 ======================= */
    function findRow(id) {
      if (!state.el.grid) return null;
      var rows = state.el.grid.querySelectorAll('.arr-track');
      for (var i = 0; i < rows.length; i++) if (rows[i].getAttribute('data-arr-track') === String(id)) return rows[i];
      return null;
    }
    function onTimelineClick(e) {
      if (destroyed || !state.data) return;
      var target = e.target;
      if (!target || !target.closest) return;
      // 1) 混音按钮
      var muteBtn = target.closest('[data-arr="mute"]');
      if (muteBtn && state.el.timeline.contains(muteBtn)) {
        var mrow = muteBtn.closest('[data-arr-track]');
        if (mrow) toggleMute(mrow.getAttribute('data-arr-track'));
        return;
      }
      var soloBtn = target.closest('[data-arr="solo"]');
      if (soloBtn && state.el.timeline.contains(soloBtn)) {
        var srow = soloBtn.closest('[data-arr-track]');
        if (srow) toggleSolo(srow.getAttribute('data-arr-track'));
        return;
      }
      if (target.closest('.arr-track-mix')) return;
      // 2) 轨道头：选中 + 滚到编辑器
      var pick = target.closest('[data-arr="track-pick"]');
      var head = target.closest('.arr-track-head');
      if (pick || head) {
        var hrow = target.closest('[data-arr-track]');
        if (hrow) selectTrack(hrow.getAttribute('data-arr-track'), { scroll: true });
        return;
      }
      // 3) 小节尺 / 轨道空白：选中 + 定位
      var row = target.closest('[data-arr-track]');
      var lane = target.closest('.arr-lane');
      var ruler = target.closest('.arr-ruler');
      var contentEl = lane || ruler;
      if (contentEl) {
        var rect = contentEl.getBoundingClientRect();
        var frac = rect.width > 0 ? clamp((e.clientX - rect.left) / rect.width, 0, 1) : 0;
        var seconds = frac * timelineDuration();
        if (row) {
          var ok = selectTrack(row.getAttribute('data-arr-track'), {});
          if (!ok) return;
        }
        seekTo(seconds);
        return;
      }
      if (row) selectTrack(row.getAttribute('data-arr-track'), {});
    }
    function onTimelineInput(e) {
      if (destroyed || !state.data) return;
      var target = e.target;
      if (!target || !target.matches || !target.matches('input[data-arr="vol"]')) return;
      var row = target.closest('[data-arr-track]');
      if (!row) return;
      var id = row.getAttribute('data-arr-track');
      var val = clamp(Math.round(num(target.value, 100)), 0, 100);
      var m = mixOf(id);
      if (m.volume === val / 100) return;
      m.volume = val / 100;
      var vv = row.querySelector('[data-arr="vol-val"]');
      if (vv) vv.textContent = val + '%';
      applyGains();
      updateMixClasses();
    }
    function toggleMute(id) {
      if (audioControlsDisabled()) { notify('当前是整曲试听模式，静音 / 独奏暂不可用；可以点「重试加载分轨」。', 'info'); return; }
      var m = mixOf(id);
      m.muted = !m.muted;
      applyGains();
      updateMixClasses();
    }
    function toggleSolo(id) {
      if (audioControlsDisabled()) { notify('当前是整曲试听模式，静音 / 独奏暂不可用；可以点「重试加载分轨」。', 'info'); return; }
      var m = mixOf(id);
      m.solo = !m.solo;
      applyGains();
      updateMixClasses();
    }
    function updateMixClasses() {
      var soloOn = anySolo();
      var rows = state.el.grid ? state.el.grid.querySelectorAll('.arr-track') : [];
      for (var i = 0; i < rows.length; i++) {
        var row = rows[i];
        var id = row.getAttribute('data-arr-track');
        var m = mixOf(id);
        var audible = !m.muted && (!soloOn || m.solo);
        row.classList.toggle('is-muted', !!m.muted);
        row.classList.toggle('is-solo', !!m.solo);
        row.classList.toggle('is-silent', !audible);
        row.classList.toggle('is-solo-silent', soloOn && !m.solo);
        row.setAttribute('data-audible', audible ? 'true' : 'false');
        row.setAttribute('data-gain', String(Math.round((audible ? clamp(m.volume, 0, 1) : 0) * 1000) / 1000));
        var mb = row.querySelector('[data-arr="mute"]');
        if (mb) mb.setAttribute('aria-pressed', m.muted ? 'true' : 'false');
        var sb = row.querySelector('[data-arr="solo"]');
        if (sb) sb.setAttribute('aria-pressed', m.solo ? 'true' : 'false');
        var vol = row.querySelector('[data-arr="vol"]');
        if (vol && document.activeElement !== vol) vol.value = String(Math.round(clamp(m.volume, 0, 1) * 100));
        var vv = row.querySelector('[data-arr="vol-val"]');
        if (vv) vv.textContent = Math.round(clamp(m.volume, 0, 1) * 100) + '%';
      }
      if (root) root.setAttribute('data-solo-active', soloOn ? 'true' : 'false');
    }
    function applyGains() {
      var a = state.audio;
      var nodes = state.play.nodes || [];
      if (!a.ctx || !nodes.length) return;
      var now = a.ctx.currentTime;
      for (var i = 0; i < nodes.length; i++) {
        var g = targetGain(nodes[i].trackId);
        try { nodes[i].gain.gain.setTargetAtTime(g, now, 0.018); }
        catch (err) { try { nodes[i].gain.gain.value = g; } catch (e) { /* ignore */ } }
      }
    }
    function refreshMixControls() {
      if (!state.el.grid) return;
      var disabled = audioControlsDisabled();
      var controls = state.el.grid.querySelectorAll('[data-arr="mute"], [data-arr="solo"], [data-arr="vol"]');
      for (var i = 0; i < controls.length; i++) controls[i].disabled = disabled;
    }

    /* ======================= 音频：加载 / 解码 / 播放 ======================= */
    function stemsDurationMax() {
      var max = 0;
      var stems = state.data && Array.isArray(state.data.stems) ? state.data.stems : [];
      for (var i = 0; i < stems.length; i++) {
        var d = num(stems[i] && stems[i].duration_seconds);
        if (d > max) max = d;
      }
      var p = project();
      if (p && num(p.duration_seconds) > max) max = num(p.duration_seconds);
      return max;
    }
    function refreshDuration(extra) {
      var d = timelineDuration();
      var p = project();
      if (p && num(p.duration_seconds) > d) d = num(p.duration_seconds);
      if (extra && extra > d) d = extra;
      state.play.duration = Math.max(0.1, d);
      return state.play.duration;
    }
    function audioStageForUi() {
      return state.audio.stage || (state.audio.mode === 'loading' ? 'fetching' : state.audio.mode);
    }
    function detachFallbackAudio() {
      var a = state.audio;
      var audio = a.fallbackAudio;
      a.fallbackAudio = null;
      a.masterError = false;
      if (!audio) return;
      // 先摘掉监听，避免 pause 等事件在离开/重载时回调到新状态
      try { audio.removeEventListener('loadedmetadata', onFallbackMeta); } catch (e) { /* ignore */ }
      try { audio.removeEventListener('durationchange', onFallbackMeta); } catch (e) { /* ignore */ }
      try { audio.removeEventListener('play', onFallbackPlay); } catch (e) { /* ignore */ }
      try { audio.removeEventListener('pause', onFallbackPause); } catch (e) { /* ignore */ }
      try { audio.removeEventListener('ended', onFallbackEnded); } catch (e) { /* ignore */ }
      try { audio.removeEventListener('error', onFallbackError); } catch (e) { /* ignore */ }
      try { audio.pause(); } catch (e) { /* ignore */ }
      try { audio.removeAttribute('src'); audio.load(); } catch (e) { /* ignore */ }
      if (audio.parentNode) audio.parentNode.removeChild(audio);
    }
    function hideFallback() {
      var fb = state.el && state.el.fallback;
      if (!fb) return;
      fb.hidden = true;
      fb.innerHTML = '';
    }
    function showFallback(reason) {
      var fb = state.el && state.el.fallback;
      if (!fb) return;
      var a = state.audio;
      var hasAudio = !!a.fallbackAudio;
      fb.hidden = false;
      fb.innerHTML = '<div class="arr-fallback-note" role="status">' +
          '<span class="arr-fallback-mark" aria-hidden="true">!</span>' +
          '<div class="arr-fallback-copy"><strong>' + esc(reason || '分轨试听暂不可用，已切换为整曲试听。') + '</strong>' +
          '<span>' + (hasAudio
            ? '当前用整曲试听代替：静音 / 独奏 / 音量分轨控制暂不可用，你仍可以编辑乐谱、保存并重新合成。'
            : '分轨与整曲音频都还没准备好：你仍可以查看乐谱、编辑并保存，保存后会重新尝试合成音频。') + '</span></div>' +
          '<button type="button" class="arr-btn arr-btn-outline arr-btn-sm" data-arr="audio-retry">' + ICON_RETRY + '<span>重试加载分轨</span></button>' +
        '</div>' +
        '<div class="arr-fallback-audio" data-arr="fallback-audio-wrap"></div>';
      var wrap = fb.querySelector('.arr-fallback-audio');
      if (wrap && a.fallbackAudio) wrap.appendChild(a.fallbackAudio);
      var retry = fb.querySelector('[data-arr="audio-retry"]');
      if (retry) retry.addEventListener('click', retryAudioLoad);
    }
    function retryAudioLoad() {
      if (destroyed) return;
      if (state.audio.mode === 'loading') return;
      notify('正在重试加载分轨…', 'info');
      startAudioLoad();
    }

    function onFallbackPlay() { if (destroyed) return; state.play.playing = true; updateTransportUI(); startFallbackRaf(); }
    function onFallbackPause() {
      if (destroyed) return;
      state.play.playing = false;
      stopRaf();
      var audio = state.audio.fallbackAudio;
      var t = audio && !audio.ended ? (Number(audio.currentTime) || 0) : 0;
      state.play.position = clamp(t, 0, state.play.duration || t);
      updatePlayheadPosition(state.play.position);
      updateClock(state.play.position);
      updateTransportUI();
    }
    function onFallbackEnded() {
      if (destroyed) return;
      state.play.playing = false;
      stopRaf();
      var audio = state.audio.fallbackAudio;
      if (audio) { try { audio.currentTime = 0; } catch (e) { /* ignore */ } }
      state.play.position = 0;
      updatePlayheadPosition(0);
      updateClock(0);
      updateTransportUI();
    }
    function onFallbackMeta() {
      if (destroyed) return;
      var audio = state.audio.fallbackAudio;
      if (!audio) return;
      var d = Number(audio.duration);
      if (Number.isFinite(d) && d > 0) {
        refreshDuration(d);
        if (state.play.position > state.play.duration) state.play.position = state.play.duration;
        updateTransportUI();
        updatePlayheadPosition(state.play.position);
        updateClock(state.play.position);
      }
    }
    function onFallbackError() {
      if (destroyed) return;
      var a = state.audio;
      if (a.masterError) return;
      a.masterError = true;
      var fb = state.el && state.el.fallback;
      if (fb) {
        var strong = fb.querySelector('.arr-fallback-copy strong');
        if (strong) strong.textContent = '整曲试听加载失败';
      }
      updateTransportUI();
      notify('整曲试听加载失败，可以点击「重试加载分轨」。', 'error');
    }
    function createFallbackAudio(masterUrl) {
      var audio = document.createElement('audio');
      audio.className = 'arr-fallback-audio';
      audio.setAttribute('data-arr', 'fallback-audio');
      audio.controls = true;
      audio.preload = 'auto';
      audio.src = masterUrl;
      audio.setAttribute('aria-label', '整曲试听（分轨暂不可用）');
      audio.addEventListener('loadedmetadata', onFallbackMeta);
      audio.addEventListener('durationchange', onFallbackMeta);
      audio.addEventListener('play', onFallbackPlay);
      audio.addEventListener('pause', onFallbackPause);
      audio.addEventListener('ended', onFallbackEnded);
      audio.addEventListener('error', onFallbackError);
      return audio;
    }

    function startAudioLoad() {
      if (destroyed || !state.data) return null;
      var a = state.audio;
      a.gen = (a.gen || 0) + 1;
      var gen = a.gen;
      abortAudioControllers();
      state.play.token = (state.play.token || 0) + 1;
      stopSources();
      stopRaf();
      state.play.playing = false;
      state.play.starting = false;
      state.play.position = 0;
      state.play.ended = 0;
      state.play.started = 0;
      state.play.nodes = [];
      state.scrub = null;
      state.dragging = false;
      detachFallbackAudio();
      hideFallback();
      a.raw = null;
      a.buffers = null;
      a.decoded = false;
      a.prefetchPromise = null;
      a.decodePromise = null;
      a.reason = '';
      a.mode = 'loading';
      a.stage = 'fetching';
      a.progress = { done: 0, total: 0 };
      refreshDuration(stemsDurationMax());
      state.liveSection = null;
      updateTransportUI();
      updatePlayheadPosition(0);
      updateClock(0);

      var tracks = projectTracks();
      var stems = Array.isArray(state.data.stems) ? state.data.stems : [];
      var map = {};
      for (var i = 0; i < stems.length; i++) if (stems[i] && stems[i].track_id && stems[i].url) map[String(stems[i].track_id)] = stems[i];
      var missing = 0;
      for (var t = 0; t < tracks.length; t++) if (!map[String(tracks[t].id)]) missing++;
      var masterUrl = state.data.master_url || '';
      if (!tracks.length || missing > 0) {
        var reason = !tracks.length ? '这份作品没有可试听的音轨。'
          : masterUrl ? '部分分轨还没准备好，已切换为整曲试听。'
          : '分轨音频暂不可用，且没有整曲试听。';
        if (masterUrl) enterFallback(reason, { toast: false });
        else enterUnavailable(reason, { toast: false });
        return null;
      }
      a.stemList = tracks.map(function (tr) { return { trackId: String(tr.id), url: map[String(tr.id)].url }; });
      a.progress = { done: 0, total: a.stemList.length };
      updateTransportUI();
      var ctrl = new AbortController();
      a.controllers = [ctrl];
      a.prefetchPromise = (async function () {
        try {
          var entries = await Promise.all(a.stemList.map(async function (stem) {
            var res;
            try {
              res = await fetch(stem.url, { signal: ctrl.signal, cache: 'no-store', headers: { Accept: 'audio/wav,audio/*;q=0.9,*/*;q=0.5' } });
            } catch (err) {
              if (err && err.name === 'AbortError') throw err;
              throw new Error('分轨加载失败');
            }
            if (!res.ok) throw new Error('分轨加载失败（HTTP ' + res.status + '）');
            var ab = await res.arrayBuffer();
            if (!ab || ab.byteLength < 44) throw new Error('分轨文件为空');
            a.progress.done = Math.min(a.progress.total, a.progress.done + 1);
            if (!destroyed && gen === a.gen && state.el && state.el.audioStatusText) updateTransportUI();
            return [stem.trackId, ab];
          }));
          if (destroyed || gen !== a.gen) return;
          a.raw = new Map(entries);
          a.mode = 'webaudio';
          a.stage = 'buffers';
          updateTransportUI();
          updatePlayheadPosition(state.play.position || 0);
        } catch (err) {
          if (destroyed || gen !== a.gen) return;
          if (err && err.name === 'AbortError') return;
          var msg = '分轨音频加载失败，已切换为整曲试听。';
          if (err && /HTTP/.test(err.message || '')) msg = '分轨音频加载失败（' + err.message.replace('分轨加载失败', '').trim() + '），已切换为整曲试听。';
          if (state.data && state.data.master_url) enterFallback(msg, { toast: true });
          else enterUnavailable(msg, { toast: true });
        }
      })();
      return a.prefetchPromise;
    }

    function enterFallback(reason, options) {
      if (destroyed) return;
      var a = state.audio;
      var opt = options || {};
      a.gen = (a.gen || 0) + 1;
      abortAudioControllers();
      state.play.token = (state.play.token || 0) + 1;
      stopSources();
      stopRaf();
      state.play.playing = false;
      state.play.starting = false;
      state.play.position = 0;
      state.play.ended = 0;
      state.play.started = 0;
      state.play.nodes = [];
      state.scrub = null;
      state.dragging = false;
      a.buffers = null;
      a.raw = null;
      a.decoded = false;
      a.decodePromise = null;
      a.prefetchPromise = null;
      a.reason = reason || '分轨试听暂不可用，已切换为整曲试听。';
      a.mode = 'fallback';
      a.stage = 'fallback';
      detachFallbackAudio();
      refreshDuration(stemsDurationMax());
      var masterUrl = state.data && state.data.master_url;
      if (masterUrl) {
        a.fallbackAudio = createFallbackAudio(masterUrl);
      } else {
        a.mode = 'unavailable';
        a.stage = 'unavailable';
        a.reason = reason || '音频暂不可用。';
      }
      state.liveSection = null;
      showFallback(a.reason);
      updateTransportUI();
      refreshMixControls();
      updatePlayheadPosition(0);
      updateClock(0);
      if (opt.toast) notify(a.reason, 'error');
    }
    function enterUnavailable(reason, options) {
      if (destroyed) return;
      var a = state.audio;
      var opt = options || {};
      a.gen = (a.gen || 0) + 1;
      abortAudioControllers();
      state.play.token = (state.play.token || 0) + 1;
      stopSources();
      stopRaf();
      state.play.playing = false;
      state.play.starting = false;
      state.play.position = 0;
      state.play.ended = 0;
      state.play.started = 0;
      state.play.nodes = [];
      a.buffers = null;
      a.raw = null;
      a.decoded = false;
      a.decodePromise = null;
      a.prefetchPromise = null;
      a.mode = 'unavailable';
      a.stage = 'unavailable';
      a.reason = reason || '音频暂不可用。';
      detachFallbackAudio();
      refreshDuration(stemsDurationMax());
      state.liveSection = null;
      showFallback(a.reason);
      updateTransportUI();
      refreshMixControls();
      updatePlayheadPosition(0);
      updateClock(0);
      if (opt.toast) notify(a.reason, 'error');
    }

    async function ensureDecoded() {
      var a = state.audio;
      if (destroyed) return false;
      if (a.mode === 'fallback' || a.mode === 'unavailable') return false;
      if (a.buffers) return true;
      if (a.decodePromise) return a.decodePromise;
      if (!a.raw) {
        if (a.prefetchPromise) { try { await a.prefetchPromise; } catch (err) { /* 失败会在下面按 mode 处理 */ } }
        if (destroyed) return false;
        if (a.mode === 'fallback' || a.mode === 'unavailable') return false;
        if (!a.raw) {
          // 极端情况：prefetch 刚结束但状态未落定，稍等一拍
          await wait(30);
          if (destroyed) return false;
          if (!a.raw) return false;
        }
      }
      a.decodePromise = (async function () {
        try {
          var Ctx = window.AudioContext || window.webkitAudioContext;
          if (!Ctx) throw new Error('no-webaudio');
          if (!a.ctx || a.ctx.state === 'closed') a.ctx = new Ctx();
          var ctx = a.ctx;
          try { if (ctx.state === 'suspended') await ctx.resume(); } catch (e) { /* resume 失败交给播放时再判断 */ }
          a.stage = 'decoding';
          updateTransportUI();
          var raw = a.raw;
          var decoded = new Map();
          var entries = Array.from(raw.entries());
          await Promise.all(entries.map(async function (pair) {
            try {
              var buf = await ctx.decodeAudioData(pair[1]);
              decoded.set(pair[0], buf);
            } catch (err) {
              throw new Error('decode:' + pair[0]);
            }
          }));
          if (destroyed) return false;
          a.raw = null;
          a.buffers = decoded;
          a.decoded = true;
          a.mode = 'webaudio';
          a.stage = 'ready';
          var maxDur = 0;
          decoded.forEach(function (buf) { if (buf && Number.isFinite(buf.duration) && buf.duration > maxDur) maxDur = buf.duration; });
          refreshDuration(maxDur);
          updateTransportUI();
          updatePlayheadPosition(state.play.position || 0);
          return true;
        } catch (err) {
          if (destroyed) return false;
          if (state.data && state.data.master_url) enterFallback('分轨音频解码失败，已切换为整曲试听。', { toast: true });
          else enterUnavailable('分轨音频解码失败，且没有整曲试听。', { toast: true });
          return false;
        } finally {
          a.decodePromise = null;
        }
      })();
      return a.decodePromise;
    }

    function stopSources() {
      var nodes = state.play.nodes || [];
      state.play.nodes = [];
      for (var i = 0; i < nodes.length; i++) {
        var n = nodes[i];
        try { n.source.onended = null; } catch (e) { /* ignore */ }
        try { n.source.stop(); } catch (e) { /* ignore */ }
        try { n.source.disconnect(); } catch (e) { /* ignore */ }
        try { n.gain.disconnect(); } catch (e) { /* ignore */ }
      }
    }
    function stopRaf() {
      if (state.raf) { try { window.cancelAnimationFrame(state.raf); } catch (e) { /* ignore */ } state.raf = 0; }
    }
    function currentPosition() {
      var a = state.audio;
      var dur = state.play.duration || 0;
      if (a.mode === 'fallback' && a.fallbackAudio) return clamp(Number(a.fallbackAudio.currentTime) || 0, 0, dur || Number(a.fallbackAudio.currentTime) || 0);
      if (state.play.playing && a.ctx) {
        var elapsed = Math.max(0, a.ctx.currentTime - state.play.startCtx);
        return clamp(state.play.offset + elapsed, 0, dur || state.play.offset + elapsed);
      }
      return clamp(state.play.position || 0, 0, dur || 0);
    }
    function tick() {
      state.raf = 0;
      if (destroyed || !state.play.playing || state.audio.mode !== 'webaudio') return;
      var pos = currentPosition();
      state.play.position = pos;
      if (pos >= (state.play.duration || 0) - 0.02) { finishPlayback(); return; }
      updatePlayheadPosition(pos);
      updateClock(pos);
      state.raf = window.requestAnimationFrame(tick);
    }
    function startFallbackRaf() {
      if (state.raf) return;
      var loop = function () {
        state.raf = 0;
        if (destroyed || state.audio.mode !== 'fallback' || !state.audio.fallbackAudio) return;
        var audio = state.audio.fallbackAudio;
        if (audio.paused || audio.ended) return;
        var t = Number(audio.currentTime) || 0;
        state.play.position = t;
        updatePlayheadPosition(t);
        updateClock(t);
        state.raf = window.requestAnimationFrame(loop);
      };
      state.raf = window.requestAnimationFrame(loop);
    }
    function startPlayback(offset) {
      if (destroyed || state.audio.mode !== 'webaudio' || !state.audio.buffers || !state.audio.ctx) return false;
      var ctx = state.audio.ctx;
      var a = state.audio;
      stopSources();
      stopRaf();
      state.play.token = (state.play.token || 0) + 1;
      var token = state.play.token;
      var dur = state.play.duration || timelineDuration() || 1;
      var off = clamp(Number(offset) || 0, 0, dur);
      if (off >= dur - 0.05) off = 0;
      var when = ctx.currentTime + 0.05;
      var nodes = [];
      var tracks = projectTracks();
      for (var i = 0; i < tracks.length; i++) {
        var tid = String(tracks[i].id);
        var buf = a.buffers.get(tid);
        if (!buf || !(buf.duration > 0)) continue;
        if (off >= buf.duration - 0.005) continue;
        var src, gain;
        try {
          src = ctx.createBufferSource();
          src.buffer = buf;
          gain = ctx.createGain();
          gain.gain.value = targetGain(tid);
          src.connect(gain);
          gain.connect(ctx.destination);
        } catch (err) { continue; }
        src.onended = (function (boundToken) {
          return function () {
            if (destroyed || state.play.token !== boundToken) return;
            state.play.ended = (state.play.ended || 0) + 1;
            if (state.play.ended >= state.play.started) finishPlayback();
          };
        })(token);
        try { src.start(when, off); } catch (err) {
          try { src.disconnect(); } catch (e) { /* ignore */ }
          try { gain.disconnect(); } catch (e) { /* ignore */ }
          continue;
        }
        nodes.push({ trackId: tid, source: src, gain: gain });
      }
      state.play.nodes = nodes;
      state.play.ended = 0;
      state.play.started = nodes.length;
      state.play.offset = off;
      state.play.startCtx = when;
      if (!nodes.length) {
        state.play.playing = false;
        state.play.position = 0;
        updatePlayheadPosition(0);
        updateClock(0);
        updateTransportUI();
        return false;
      }
      state.play.playing = true;
      state.play.position = off;
      try { ctx.resume(); } catch (e) { /* ignore */ }
      updateTransportUI();
      updatePlayheadPosition(off);
      updateClock(off);
      state.raf = window.requestAnimationFrame(tick);
      return true;
    }
    function finishPlayback() {
      var a = state.audio;
      if (a.mode === 'fallback' && a.fallbackAudio) {
        try { a.fallbackAudio.pause(); } catch (e) { /* ignore */ }
        try { a.fallbackAudio.currentTime = 0; } catch (e) { /* ignore */ }
      } else {
        state.play.token = (state.play.token || 0) + 1;
        stopSources();
      }
      stopRaf();
      state.play.playing = false;
      state.play.position = 0;
      updatePlayheadPosition(0);
      updateClock(0);
      updateTransportUI();
    }
    function pausePlayback() {
      var a = state.audio;
      if (a.mode === 'fallback') {
        if (a.fallbackAudio) { try { a.fallbackAudio.pause(); } catch (e) { /* ignore */ } }
        return;
      }
      if (!state.play.playing) return;
      var pos = currentPosition();
      state.play.token = (state.play.token || 0) + 1;
      stopSources();
      stopRaf();
      state.play.playing = false;
      state.play.position = clamp(pos, 0, state.play.duration || pos);
      updatePlayheadPosition(state.play.position);
      updateClock(state.play.position);
      updateTransportUI();
    }
    function seekTo(seconds) {
      if (destroyed || !state.data) return;
      var dur = Math.max(0.001, state.play.duration || 1);
      var t = clamp(Number(seconds) || 0, 0, dur);
      var a = state.audio;
      if (a.mode === 'fallback' && a.fallbackAudio) {
        var audioDur = Number(a.fallbackAudio.duration);
        var target = Number.isFinite(audioDur) && audioDur > 0 ? Math.min(t, audioDur) : t;
        try { a.fallbackAudio.currentTime = target; } catch (e) { /* ignore */ }
        state.play.position = t;
        updatePlayheadPosition(t);
        updateClock(t);
        return;
      }
      if (state.play.playing) {
        if (t >= dur - 0.02) { finishPlayback(); return; }
        state.play.token = (state.play.token || 0) + 1;
        stopSources();
        stopRaf();
        state.play.playing = false;
        state.play.position = t;
        startPlayback(t);
      } else {
        state.play.position = t;
        updatePlayheadPosition(t);
        updateClock(t);
        updateTransportUI();
      }
    }
    function toggleFallbackPlay() {
      var a = state.audio;
      if (a.mode === 'unavailable') { notify(a.reason || '音频暂不可用，可以点击「重试加载分轨」。', 'error'); return; }
      var audio = a.fallbackAudio;
      if (!audio) { notify('整曲试听暂不可用，可以点击「重试加载分轨」。', 'error'); return; }
      if (audio.error) { notify('整曲试听加载失败，请点击「重试加载分轨」。', 'error'); return; }
      if (audio.paused) {
        try {
          var p = audio.play();
          if (p && typeof p.catch === 'function') p.catch(function () {
            if (!destroyed) { notify('整曲试听播放失败，请再点一次播放。', 'error'); updateTransportUI(); }
          });
        } catch (err) { notify('整曲试听播放失败，请再点一次播放。', 'error'); }
      } else {
        try { audio.pause(); } catch (e) { /* ignore */ }
      }
    }
    // 在用户手势内创建/恢复 AudioContext：兼容对自动播放更严格的浏览器（Safari 等）
    function primeAudioContext() {
      var a = state.audio;
      if (a.mode === 'fallback' || a.mode === 'unavailable') return null;
      try {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return null;
        if (!a.ctx || a.ctx.state === 'closed') a.ctx = new Ctx();
        if (a.ctx.state === 'suspended') {
          var p = a.ctx.resume();
          if (p && typeof p.catch === 'function') p.catch(function () { /* ignore */ });
        }
        return a.ctx;
      } catch (err) { return null; }
    }
    async function onPlayClick() {
      if (destroyed) return;
      var a = state.audio;
      if (a.mode === 'fallback' || a.mode === 'unavailable') { toggleFallbackPlay(); return; }
      if (state.play.playing) { pausePlayback(); return; }
      if (state.play.starting) return;
      primeAudioContext();
      state.play.starting = true;
      updateTransportUI();
      try {
        var ok = await ensureDecoded();
        if (destroyed || !ok) return;
        if (state.audio.mode !== 'webaudio' || !state.audio.buffers) return;
        var pos = state.play.position || 0;
        if (pos >= (state.play.duration || 0) - 0.08) pos = 0;
        startPlayback(pos);
      } catch (err) {
        if (!destroyed) {
          if (state.data && state.data.master_url) enterFallback('分轨播放准备失败，已切换为整曲试听。', { toast: true });
          else enterUnavailable('分轨播放准备失败。', { toast: true });
        }
      } finally {
        state.play.starting = false;
        if (!destroyed) updateTransportUI();
      }
    }
    async function onRestartClick() {
      if (destroyed) return;
      var a = state.audio;
      if (a.mode === 'fallback' || a.mode === 'unavailable') {
        if (a.mode === 'unavailable' || !a.fallbackAudio) { notify('音频暂不可用，可以点击「重试加载分轨」。', 'error'); return; }
        try { a.fallbackAudio.currentTime = 0; } catch (e) { /* ignore */ }
        state.play.position = 0;
        updatePlayheadPosition(0);
        updateClock(0);
        if (a.fallbackAudio.paused) toggleFallbackPlay();
        return;
      }
      if (state.play.starting) return;
      primeAudioContext();
      state.play.starting = true;
      updateTransportUI();
      try {
        var ok = await ensureDecoded();
        if (destroyed || !ok) return;
        if (state.audio.mode !== 'webaudio' || !state.audio.buffers) return;
        state.play.token = (state.play.token || 0) + 1;
        stopSources();
        stopRaf();
        state.play.playing = false;
        state.play.position = 0;
        startPlayback(0);
      } catch (err) {
        if (!destroyed) {
          if (state.data && state.data.master_url) enterFallback('分轨播放准备失败，已切换为整曲试听。', { toast: true });
          else enterUnavailable('分轨播放准备失败。', { toast: true });
        }
      } finally {
        state.play.starting = false;
        if (!destroyed) updateTransportUI();
      }
    }

    /* ---------- 进度条 ---------- */
    function progressFractionForClientX(clientX) {
      var bar = state.el.progress;
      if (!bar) return 0;
      var rect = bar.getBoundingClientRect();
      if (!(rect.width > 0)) return 0;
      return clamp((clientX - rect.left) / rect.width, 0, 1);
    }
    function beginScrub(seconds) {
      if (state.scrub) return;
      var wasPlaying = !!state.play.playing;
      state.scrub = { wasPlaying: wasPlaying };
      if (wasPlaying) {
        if (state.audio.mode === 'fallback' && state.audio.fallbackAudio) {
          try { state.audio.fallbackAudio.pause(); } catch (e) { /* ignore */ }
        } else {
          state.play.token = (state.play.token || 0) + 1;
          stopSources();
          stopRaf();
          state.play.playing = false;
        }
      }
      scrubTo(seconds);
    }
    function scrubTo(seconds) {
      var dur = Math.max(0.001, state.play.duration || 1);
      var t = clamp(Number(seconds) || 0, 0, dur);
      state.play.position = t;
      if (state.audio.mode === 'fallback' && state.audio.fallbackAudio) {
        var audioDur = Number(state.audio.fallbackAudio.duration);
        try { state.audio.fallbackAudio.currentTime = Number.isFinite(audioDur) && audioDur > 0 ? Math.min(t, audioDur) : t; } catch (e) { /* ignore */ }
      }
      updatePlayheadPosition(t);
      updateClock(t);
    }
    function endScrub() {
      var s = state.scrub;
      if (!s) return;
      state.scrub = null;
      if (s.wasPlaying) {
        if (state.audio.mode === 'fallback' && state.audio.fallbackAudio) {
          try {
            var p = state.audio.fallbackAudio.play();
            if (p && typeof p.catch === 'function') p.catch(function () { /* ignore */ });
          } catch (e) { /* ignore */ }
        } else if (state.audio.mode === 'webaudio' && state.audio.buffers) {
          if (state.play.position >= (state.play.duration || 0) - 0.03) state.play.position = 0;
          startPlayback(state.play.position);
        }
      }
      updateTransportUI();
    }
    function onProgressPointerDown(e) {
      if (!state.el.progress) return;
      if (e.pointerType === 'mouse' && typeof e.button === 'number' && e.button !== 0) return;
      var bar = state.el.progress;
      e.preventDefault();
      try { bar.focus({ preventScroll: true }); } catch (err) { /* ignore */ }
      try { bar.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      state.dragging = true;
      beginScrub(progressFractionForClientX(e.clientX) * (state.play.duration || 0));
      var onMove = function (ev) {
        if (!state.dragging) return;
        scrubTo(progressFractionForClientX(ev.clientX) * (state.play.duration || 0));
      };
      var onUp = function (ev) {
        if (!state.dragging) return;
        state.dragging = false;
        bar.removeEventListener('pointermove', onMove);
        bar.removeEventListener('pointerup', onUp);
        bar.removeEventListener('pointercancel', onUp);
        try { bar.releasePointerCapture(ev.pointerId); } catch (err) { /* ignore */ }
        endScrub();
      };
      bar.addEventListener('pointermove', onMove);
      bar.addEventListener('pointerup', onUp);
      bar.addEventListener('pointercancel', onUp);
    }
    function onProgressKeydown(e) {
      var key = e.key;
      var delta = 0, jumpTo = null;
      if (key === 'ArrowRight' || key === 'ArrowUp') delta = 2;
      else if (key === 'ArrowLeft' || key === 'ArrowDown') delta = -2;
      else if (key === 'PageUp') delta = 10;
      else if (key === 'PageDown') delta = -10;
      else if (key === 'Home') jumpTo = 0;
      else if (key === 'End') jumpTo = state.play.duration || 0;
      else return;
      e.preventDefault();
      var base = state.play.playing ? currentPosition() : (state.play.position || 0);
      seekTo(jumpTo != null ? jumpTo : base + delta);
    }

    /* ======================= 传输条 / 播放头 UI ======================= */
    function updateTransportUI() {
      var el = state.el;
      if (destroyed || !el || !el.play || !el.root) return;
      var a = state.audio;
      var mode = a.mode;
      var stage = audioStageForUi();
      el.root.setAttribute('data-audio-mode', mode);
      el.root.setAttribute('data-audio-stage', stage);
      el.root.setAttribute('data-playing', state.play.playing ? 'true' : 'false');
      el.root.setAttribute('data-dirty', state.dirty ? 'true' : 'false');
      el.root.setAttribute('data-saving', state.saving ? 'true' : 'false');
      el.root.setAttribute('data-loading', 'false');
      // 播放按钮
      var playBtn = el.play;
      var playing = !!state.play.playing;
      var starting = !!state.play.starting;
      var unavailable = mode === 'unavailable';
      var icon = playing ? 'pause' : 'play';
      if (state.lastIcon !== icon) {
        state.lastIcon = icon;
        playBtn.innerHTML = playing ? ICON_PAUSE : ICON_PLAY;
      }
      playBtn.classList.toggle('is-playing', playing);
      playBtn.classList.toggle('is-busy', starting || a.stage === 'decoding');
      playBtn.disabled = unavailable;
      playBtn.setAttribute('aria-label', playing ? '暂停' : '播放');
      playBtn.setAttribute('title', playing ? '暂停（保留播放位置）' : (mode === 'fallback' ? '播放整曲试听' : '播放分轨同步试听'));
      playBtn.setAttribute('data-state', playing ? 'playing' : (starting ? 'loading' : 'paused'));
      playBtn.setAttribute('aria-pressed', playing ? 'true' : 'false');
      if (el.restart) {
        el.restart.disabled = unavailable;
        el.restart.setAttribute('title', unavailable ? '音频暂不可用' : '从头重播');
      }
      // 时间
      var durText = formatClock(state.play.duration || 0, false);
      if (state.lastDuration !== durText) {
        state.lastDuration = durText;
        if (el.duration) el.duration.textContent = durText;
      }
      // 状态文字
      var statusText = '';
      if (mode === 'loading') {
        var pr = a.progress || { done: 0, total: 0 };
        statusText = pr.total > 0 ? '正在加载分轨 ' + pr.done + '/' + pr.total + '…' : '正在加载分轨…';
      } else if (mode === 'webaudio') {
        if (a.stage === 'decoding' || a.stage === 'ready' && !a.decoded) statusText = '正在解码分轨…';
        else if (a.buffers) statusText = '分轨同步试听 · ' + projectTracks().length + ' 轨';
        else statusText = '分轨已就绪 · 点击播放';
      } else if (mode === 'fallback') statusText = '整曲试听（分轨暂不可用）';
      else if (mode === 'unavailable') statusText = '音频暂不可用';
      if (el.audioStatusText && el.audioStatusText.textContent !== statusText) el.audioStatusText.textContent = statusText;
      var statusBox = el.audioStatus;
      if (statusBox) {
        var st = mode === 'fallback' || mode === 'unavailable' ? 'is-warn' : (mode === 'webaudio' && (a.stage === 'ready' || a.stage === 'buffers') ? 'is-ready' : 'is-busy');
        if (statusBox.getAttribute('data-state') !== st) statusBox.setAttribute('data-state', st);
      }
      if (state.lastModeForControls !== mode) {
        state.lastModeForControls = mode;
        refreshMixControls();
      }
      // 整曲 fallback 时，播放按钮状态要跟 audio 元素同步
      if (mode === 'fallback' && a.fallbackAudio) {
        var ap = !a.fallbackAudio.paused;
        if (ap !== playing) {
          state.play.playing = ap;
          el.root.setAttribute('data-playing', ap ? 'true' : 'false');
        }
      }
    }
    function updateLiveSection(beat) {
      var sections = state.el && state.el.sections;
      if (!sections || !sections.length) return;
      var live = '';
      var form = projectForm();
      for (var i = 0; i < form.length; i++) {
        var st = num(form[i].start_beat), du = num(form[i].duration_beats);
        if (beat >= st - 1e-6 && beat < st + du - 1e-6) { live = safeText(form[i].id); break; }
      }
      if (state.liveSection === live) return;
      state.liveSection = live;
      for (var j = 0; j < sections.length; j++) sections[j].classList.toggle('is-live', sections[j].getAttribute('data-section') === live);
    }
    function updatePlayheadPosition(seconds) {
      if (destroyed || !state.el || !state.el.root) return;
      var dur = Math.max(0.001, state.play.duration || 1);
      var totalBeats = projectTotalBeats();
      var t = clamp(Number(seconds) || 0, 0, dur);
      var frac = clamp(t / dur, 0, 1) * 100;
      var progress = state.el.progress;
      if (progress) {
        progress.style.setProperty('--arr-p', frac.toFixed(3) + '%');
        var ariaNow = Math.round(frac);
        if (state.lastAria !== ariaNow) {
          state.lastAria = ariaNow;
          progress.setAttribute('aria-valuenow', String(ariaNow));
          progress.setAttribute('aria-valuetext', formatClock(t, true) + ' / ' + formatClock(dur, false));
        }
      }
      var m = state.timeline && state.timeline.metrics;
      var ph = state.el.playhead;
      if (ph && m && totalBeats > 0) {
        var beat = t * projectBpm() / 60;
        var pf = clamp(beat / totalBeats, 0, 1);
        ph.style.left = (m.left + m.width * pf).toFixed(1) + 'px';
        ph.style.opacity = '1';
        updateLiveSection(beat);
      }
    }
    function updateClock(seconds) {
      var cur = formatClock(seconds || 0, true);
      if (state.lastClock === cur) return;
      state.lastClock = cur;
      if (state.el && state.el.time) state.el.time.textContent = cur;
    }

    /* ======================= 保存 / 放弃 ======================= */
    function onSaveClick() {
      if (destroyed) return;
      saveNotes();
    }
    function onResetClick() {
      if (destroyed) return;
      resetDraft();
    }
    function setEditorError(msg) {
      state.editorError = msg || '';
      renderEditorError();
      updateEditorChrome();
    }
    async function saveNotes() {
      if (destroyed || state.saving || !state.data) return;
      var track = currentTrack();
      if (!track) return;
      if (track.kind === 'percussion') { notify('鼓轨暂不支持手写编辑。', 'info'); return; }
      if (!state.draft || state.draft.trackId !== String(track.id) || !state.dirty) return;
      var notes = serializeNotes(state.draft.notes);
      var trackId = String(track.id);
      var saveToken = ++state.saveToken;
      var savedOk = false;
      state.saving = true;
      state.editorError = '';
      updateEditorChrome();
      // 保存/重新合成期间锁住写谱，避免“保存中又在谱面改动”被服务端结果覆盖
      try { if (state.notation && typeof state.notation.setEditable === 'function') state.notation.setEditable(false); } catch (err) { /* ignore */ }
      var ctrl = new AbortController();
      state.saveAbort = ctrl;
      var timedOut = false;
      var timer = window.setTimeout(function () { timedOut = true; try { ctrl.abort(); } catch (e) { /* ignore */ } }, SAVE_TIMEOUT);
      try {
        var res = await fetch('/api/projects/' + encodeURIComponent(projectId) + '/studio/notes', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify({ track_id: trackId, notes: notes }),
          signal: ctrl.signal,
          cache: 'no-store'
        });
        var text = '';
        try { text = await res.text(); } catch (e) { text = ''; }
        var data = null;
        if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
        if (destroyed || saveToken !== state.saveToken) return;
        if (!res.ok) {
          var m = data && typeof data === 'object' ? safeText(data.error || data.message) : '';
          if (!m) m = '保存失败（HTTP ' + res.status + '）。';
          throw new Error(m);
        }
        if (!data || typeof data !== 'object' || !data.project || typeof data.project !== 'object') {
          throw new Error('服务返回的数据不完整，保存结果无法确认。请刷新后查看。');
        }
        // 保存成功：用返回的 project/stems/validation 刷新全部
        installPayload(data);
        savedOk = true;
        notify('已保存并重新合成。', 'success');
        if (typeof opts.onProjectUpdated === 'function') {
          try { opts.onProjectUpdated(project()); } catch (err) { /* ignore */ }
        }
      } catch (err) {
        if (destroyed || saveToken !== state.saveToken) return;
        var msg;
        if (err && err.name === 'AbortError') {
          msg = timedOut
            ? '保存超时了：重新合成超过 120 秒仍未完成。音频可能仍在后台生成，请稍后刷新查看或重试。'
            : '保存被取消了。';
        } else if (err && err.message && !/Failed to fetch|NetworkError|Load failed/i.test(err.message)) {
          msg = err.message;
        } else {
          msg = '连不上本机服务，保存没有成功。请确认后端已启动后重试。';
        }
        state.editorError = '保存失败：' + msg;
        renderEditorError();
        notify('保存失败：' + msg, 'error');
      } finally {
        window.clearTimeout(timer);
        if (state.saveAbort === ctrl) state.saveAbort = null;
        if (saveToken === state.saveToken) {
          state.saving = false;
          if (!destroyed) {
            if (!savedOk) {
              // 保存失败/超时：恢复写谱能力，保留草稿与错误提示
              var cur = currentTrack();
              if (cur && cur.kind !== 'percussion' && state.notation && typeof state.notation.setEditable === 'function') {
                try { state.notation.setEditable(true); } catch (err) { /* ignore */ }
              }
            }
            updateEditorChrome();
          }
        }
      }
    }

    function resetDraft() {
      if (destroyed || state.saving || !state.data) return;
      if (!state.dirty) return;
      var track = currentTrack();
      if (!track) return;
      state.draft = null;
      state.dirty = false;
      state.editorError = '';
      renderEditorError();
      refreshLane(track.id);
      var saved = savedNotesOf(track);
      if (state.notation && typeof state.notation.setNotes === 'function') {
        try { state.notation.setNotes(saved.map(function (n) { return Object.assign({}, n); })); }
        catch (err) { mountEditor(); }
      } else {
        mountEditor();
      }
      updateEditorChrome();
      notify('已放弃当前轨的修改，恢复为上次保存的乐谱。', 'info');
    }

    function handleBack() {
      if (destroyed) return;
      if (typeof opts.onBack === 'function') {
        try { opts.onBack(); } catch (err) { notify('返回制作台时遇到问题，请通过页面顶部导航返回。', 'error'); }
      } else {
        notify('请通过页面顶部导航返回制作台。', 'info');
      }
    }

    /* ======================= 生命周期 ======================= */
    function teardownAudio() {
      var a = state.audio;
      a.gen = (a.gen || 0) + 1;
      abortAudioControllers();
      state.play.token = (state.play.token || 0) + 1;
      stopSources();
      stopRaf();
      state.play.playing = false;
      state.play.starting = false;
      state.play.position = 0;
      detachFallbackAudio();
      a.buffers = null;
      a.raw = null;
      a.prefetchPromise = null;
      a.decodePromise = null;
      if (a.ctx) {
        var ctx = a.ctx;
        a.ctx = null;
        try {
          var p = ctx.close();
          if (p && typeof p.catch === 'function') p.catch(function () { /* ignore */ });
        } catch (err) { /* ignore */ }
      }
    }

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      try { state.loadToken += 1; if (state.loadAbort) state.loadAbort.abort(); } catch (err) { /* ignore */ }
      try { state.saveToken += 1; if (state.saveAbort) state.saveAbort.abort(); } catch (err) { /* ignore */ }
      if (state.laneRaf) { try { window.cancelAnimationFrame(state.laneRaf); } catch (e) { /* ignore */ } state.laneRaf = 0; }
      if (state.measureRaf) { try { window.cancelAnimationFrame(state.measureRaf); } catch (e) { /* ignore */ } state.measureRaf = 0; }
      teardownAudio();
      destroyNotation();
      if (state.ro) { try { state.ro.disconnect(); } catch (e) { /* ignore */ } state.ro = null; }
      try { window.removeEventListener('resize', onWindowResize); } catch (e) { /* ignore */ }
      state.el = {};
      state.data = null;
      state.draft = null;
      state.dirty = false;
      if (root && root.parentNode) root.parentNode.removeChild(root);
      if (container && container.__museArrange === controller) {
        try { delete container.__museArrange; } catch (e) { container.__museArrange = null; }
      }
    }

    async function refresh() {
      if (destroyed) return false;
      if (state.saving) { notify('正在保存并重新合成，请稍候再刷新。', 'info'); return false; }
      if (state.dirty) {
        var ok = false;
        try { ok = window.confirm('当前轨有未保存的修改，刷新将丢弃，继续吗？'); } catch (err) { ok = false; }
        if (!ok) return false;
        state.draft = null;
        state.dirty = false;
      }
      return loadStudio();
    }

    var controller = { destroy: destroy, refresh: refresh };
    container.__museArrange = controller;

    /* ---------- 启动 ---------- */
    if (!projectId) {
      renderError('缺少作品编号，无法打开编曲台。请回到制作台或作品集重新打开这份作品。');
      return controller;
    }
    // 乐器元数据：调用方未提供（或为空 / 缺 range）时从 /api/bootstrap 兜底
    var hasRangeInfo = false;
    state.instruments.forEach(function (item) { if (item && Array.isArray(item.range)) hasRangeInfo = true; });
    if (state.instruments.size === 0 || !hasRangeInfo) {
      state.instrumentsReady = false;
      ensureInstruments();
    } else {
      state.instrumentsReady = true;
    }
    window.addEventListener('resize', onWindowResize);
    loadStudio();

    return controller;
  }

  window.MuseArrange = {
    version: VERSION,
    mount: mount
  };
})();
