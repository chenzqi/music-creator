'use strict';

/* ==========================================================================
   谱梦师 MuseSmith — 前端应用（原生 ES6+，无构建、无外部依赖）
   接口契约见 docs/CONTRACT.md §6.2 / §6.6；页面结构见 web/index.html。
   ========================================================================== */
(() => {
  /* ======================= 常量 ======================= */
  const LLM_KEY = 'musesmith.llm.v1';
  const POLL_MS = 250;
  const RUN_TIMEOUT_MS = 240000;
  const ASK_TIMEOUT_MS = 120000;
  const POLL_TIMEOUT_MS = 15000;
  const POLL_MAX_FAILS = 5;
  const VIEWS = ['studio', 'styles', 'learn', 'works', 'arrange'];
  const VIEW_TITLES = {
    studio: '制作台',
    styles: '风格图鉴',
    learn: '音乐小课堂',
    works: '作品集',
    arrange: '编曲台',
  };
  const ROLE_LABELS = { lead: '主奏', harmony: '和声', bass: '低音', rhythm: '节奏' };
  const ROLE_ORDER = ['lead', 'harmony', 'bass', 'rhythm'];
  const TOOL_LABELS = {
    compose_song: '作曲引擎',
    validate_song: '质量校验',
    revise_song: '修改工坊',
    render_preview: '音频渲染',
    make_title_cover: '封面与标题',
    export_package: '打包交付',
    get_style_card: '曲风知识卡',
    get_music_terms: '音乐词条',
  };
  const ACTION_LABELS = {
    fix_issues: '修复校验问题',
    set_bpm: '调整速度',
    set_energy: '调整段落能量',
    regenerate_section: '重生成段落',
    regenerate_all: '整首重生成',
    add_instrument: '加入乐器',
    remove_instrument: '移除乐器',
    replace_instrument: '替换乐器',
    replace_lead: '更换主奏',
    set_mood: '调整情绪',
    set_title: '修改标题',
    new_title: '换一个标题',
    set_complexity: '调整复杂度',
  };
  const DEFAULT_PALETTE = ['#1d3b2f', '#e8d8b0', '#c9823b', '#7fb3a3'];
  /* 四个代表性灵感：覆盖世界民族 / 国风与融合 / 纯音乐与氛围 / 电子；
     旧后端没有新子风格时用 fallbackId 回退到旧 8 风格，保证卡片始终可用。 */
  const INSPIRATIONS = [
    { styleId: 'celtic', fallbackId: 'celtic', title: '雨夜凯尔特', mood: '雨夜、温暖、怀旧、辽阔', duration: 60, complexity: 'standard' },
    { styleId: 'guofeng', fallbackId: 'fusion', title: '霓虹古风', mood: '古意、夜色、从容', duration: 60, complexity: 'standard' },
    { styleId: 'healing_piano', fallbackId: 'baroque', title: '雨天琴房', mood: '安静、治愈、夜晚', duration: 60, complexity: 'standard' },
    { styleId: 'lofi', fallbackId: 'pop', title: 'Lofi 夜行', mood: '慵懒、雨夜、松弛', duration: 60, complexity: 'standard' },
  ];
  const CATEGORY_META = {
    '流行': { en: 'POP', color: '#bd5b35', blurb: '唱进日常的旋律、故事与心情，最容易跟着哼出来的那一类。' },
    '电子': { en: 'ELECTRONIC', color: '#3f6b54', blurb: '合成器、采样与节拍搭出的夜晚与未来感。' },
    '国风与融合': { en: 'CHINESE & FUSION', color: '#c99a45', blurb: '笛、筝、二胡与现代编曲相遇，古意也可以很当代。' },
    '世界民族': { en: 'WORLD TRADITIONS', color: '#1c2b24', blurb: '从凯尔特海岸到尼罗河、从日本到中东，各地的声音与故事。' },
    '摇滚与独立': { en: 'ROCK & INDIE', color: '#a34826', blurb: '吉他、鼓与不服输的劲儿，适合把音量开大一点。' },
    '嘻哈/R&B': { en: 'HIP-HOP & R&B', color: '#7e957f', blurb: '松弛的律动、贴近呼吸的旋律，以及夜晚的霓虹。' },
    '纯音乐与氛围': { en: 'INSTRUMENTAL & AMBIENT', color: '#8a6a2a', blurb: '没有人声也不孤单：钢琴、弦乐与留白。' },
    '古典与戏剧': { en: 'CLASSICAL & DRAMA', color: '#5d3a3a', blurb: '管弦、合唱与舞台感，把一段故事讲得郑重其事。' },
  };
  const VERSION_NAMES = { full: '完整版', simple: '精简版', accompaniment: '纯伴奏', no_drums: '无鼓版', climax: '高潮切片' };
  const PRESETS = [
    { id: 'openai', name: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
    { id: 'deepseek', name: 'DeepSeek', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
    { id: 'qwen', name: '通义千问', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
    { id: 'zhipu', name: '智谱', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-flash' },
  ];
  const CUSTOM_PRESET = {
    id: 'custom',
    name: '自定义（OpenAI 兼容）',
    tip: '任意 OpenAI 兼容接口都可以：Azure AI Foundry、本地 Ollama / One API 网关、自建代理等。接口地址填到 /v1 这一层，模型名按服务商文档填写。',
  };
  const FILE_LABELS = {
    'preview.wav': '试听音频',
    'cover.png': '专辑封面',
    'cover_prompt.txt': '封面提示词',
    'score.md': '简谱与和弦',
    'guide.md': '制作指南',
    'titles.txt': '标题备选',
    'suno_prompt.txt': 'Suno 提示词',
    'README.md': '制作包说明',
    'project.json': '工程文件',
    'package.zip': '完整制作包',
  };
  const KEY_MODE_CN = {
    major: '大调',
    minor: '小调',
    dorian: '多利亚调式',
    phrygian: '弗里吉亚调式',
    lydian: '利底亚调式',
    mixolydian: '混合利底亚调式',
    aeolian: '自然小调',
    ionian: '大调',
    locrian: '洛克里亚调式',
    harmonic_minor: '和声小调',
    phrygian_dominant: '弗里吉亚属',
  };
  const MODE_SHORT = {
    major: '大调',
    minor: '小调',
    dorian: '多利亚调式',
    phrygian: '弗里吉亚调式',
    lydian: '利底亚调式',
    mixolydian: '混合利底亚调式',
    locrian: '洛克里亚调式',
    harmonic_minor: '和声小调',
    phrygian_dominant: '弗里吉亚属',
  };

  const ICON = {
    arrow: '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10h13M11 4.5 16.5 10 11 15.5"/></svg>',
    chevron: '<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>',
    check: '<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 8.5 3.2 3.2L13 4.6"/></svg>',
    checkThin: '<svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m3 8.5 3.2 3.2L13 4.6"/></svg>',
    x: '<svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><path d="m3.5 3.5 9 9M12.5 3.5l-9 9"/></svg>',
    play: '<svg class="icon-play" viewBox="0 0 20 20" width="17" height="17" fill="currentColor" aria-hidden="true"><path d="M7 4.4v11.2a.6.6 0 0 0 .92.5l8.6-5.6a.6.6 0 0 0 0-1L7.92 3.9A.6.6 0 0 0 7 4.4Z"/></svg>',
    pause: '<svg class="icon-pause" viewBox="0 0 20 20" width="17" height="17" fill="currentColor" aria-hidden="true"><rect x="5" y="4" width="3.4" height="12" rx="1"/><rect x="11.6" y="4" width="3.4" height="12" rx="1"/></svg>',
    download: '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 3v9.5M6 9l4 4 4-4M4 16.5h12"/></svg>',
    copy: '<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5V4a1.5 1.5 0 0 0-1.5-1.5H4A1.5 1.5 0 0 0 2.5 4v5A1.5 1.5 0 0 0 4 10.5h1.5"/></svg>',
    alert: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2.8 18 16.8H2L10 2.8Z"/><path d="M10 7.6v4.2M10 14.4v.2"/></svg>',
    info: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="10" r="7.4"/><path d="M10 9v4.4M10 6.3v.2"/></svg>',
    rev: '<svg viewBox="0 0 20 20" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h8.6a3.6 3.6 0 0 1 0 7.2H8.2M4 7l2.4-2.4M4 7l2.4 2.4"/></svg>',
    shield: '<svg viewBox="0 0 20 20" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2.4 16.4 4.8v4.8c0 3.8-2.6 6.4-6.4 8-3.8-1.6-6.4-4.2-6.4-8V4.8L10 2.4Z"/><path d="m7.2 9.9 2 2 3.6-3.9"/></svg>',
    warn: '<svg viewBox="0 0 20 20" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2.8 18 16.8H2L10 2.8Z"/><path d="M10 7.6v4.2M10 14.4v.2"/></svg>',
    sliders: '<svg viewBox="0 0 20 20" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M4 6h12M4 10h12M4 14h12"/><circle cx="7" cy="6" r="1.7" fill="currentColor" stroke="none"/><circle cx="13" cy="10" r="1.7" fill="currentColor" stroke="none"/><circle cx="9" cy="14" r="1.7" fill="currentColor" stroke="none"/></svg>',
    pen: '<svg viewBox="0 0 20 20" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m13.6 3.4 3 3L7 16l-4 1 1-4 9.6-9.6Z"/></svg>',
    spark: '<svg viewBox="0 0 20 20" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2.6c.6 3.4 1.6 4.6 5 5.4-3.4.8-4.4 2-5 5.4-.6-3.4-1.6-4.6-5-5.4 3.4-.8 4.4-2 5-5.4ZM15.6 13.2c.3 1.5.8 2 2.2 2.4-1.4.4-1.9.9-2.2 2.4-.3-1.5-.8-2-2.2-2.4 1.4-.4 1.9-.9 2.2-2.4Z"/></svg>',
    refresh: '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16.5 6.5V3.2M16.5 6.5h-3.3M3.5 13.5v3.3M3.5 13.5h3.3"/><path d="M4.6 7.2A6.6 6.6 0 0 1 16.4 6.6M15.4 12.8A6.6 6.6 0 0 1 3.6 13.4"/></svg>',
    headphones: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 12.5V10a6.5 6.5 0 0 1 13 0v2.5"/><rect x="2.4" y="11.4" width="3.8" height="6" rx="1.6"/><rect x="13.8" y="11.4" width="3.8" height="6" rx="1.6"/></svg>',
    plus: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M10 4v12M4 10h12"/></svg>',
    arrange: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M3 5h14M3 10h14M3 15h14"/><circle cx="7" cy="5" r="1.9" fill="currentColor" stroke="none"/><circle cx="13" cy="10" r="1.9" fill="currentColor" stroke="none"/><circle cx="9" cy="15" r="1.9" fill="currentColor" stroke="none"/></svg>',
    layers: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m10 2.8 7.4 3.7L10 10.2 2.6 6.5 10 2.8Z"/><path d="m3 10.2 7 3.5 7-3.5M3 13.9l7 3.5 7-3.5"/></svg>',
  };

  /* ======================= 应用状态 ======================= */
  const state = {
    boot: null,
    bootLoading: true,
    bootError: null,
    view: 'studio',
    category: null, // 当前曲风类别（v1.2 的 8 大类；旧后端为 null）
    styleId: null,
    instruments: [],
    mood: '',
    duration: 60,
    complexity: 'standard',
    // 进阶设定（auto/null = 跟随曲风，不随生成请求发送）
    mode: 'auto',
    key: 'auto',
    bpm: null,
    bpmLastManual: null,
    meter: 'auto',
    emotionArc: 'auto',
    current: null, // { project, files, zip_url, guide, score, media }
    timeline: [],
    pendingTools: {},
    run: null,
    followTimeline: true,
    tab: 'package',
    works: null,
    worksError: null,
    worksLoading: false,
    llm: null, // 本机浏览器保存的 { base_url, model, api_key }
    customPreset: false, // 设置弹窗里「自定义（OpenAI 兼容）」是否被用户选中
    serverConfig: { llm_configured: false, mode: 'local', base_url: null, model: null },
    pendingStyleFocus: null,
    audio: null,
    audioRetry: 0,
    lastFailed: null,
    copyStore: new Map(),
    copySeq: 0,
    versions: null, // 多版本缓存 { key, loaded, stale, versions, generatedAt, loading, mode, error, errorKind }
    arrangeCtrl: null,
    arrangeProjectId: null,
    arrangeDirty: false,
    arrangeRefreshing: null,
    initialized: false,
  };

  const els = {};
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* ======================= 基础工具 ======================= */
  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }
  const esc = escapeHtml;
  const pad2 = (n) => String(n).padStart(2, '0');

  function truncate(str, n) {
    const s = String(str == null ? '' : str);
    return s.length > n ? `${s.slice(0, Math.max(0, n - 1))}…` : s;
  }

  function formatTime(sec) {
    const total = Math.max(0, Math.floor(Number(sec) || 0));
    return `${Math.floor(total / 60)}:${pad2(total % 60)}`;
  }

  function formatDuration(sec) {
    const n = Number(sec);
    if (!Number.isFinite(n) || n <= 0) return '—';
    if (n >= 60) {
      const m = Math.floor(Math.round(n) / 60);
      const s = Math.round(n) % 60;
      return `${m} 分 ${pad2(s)} 秒`;
    }
    return `${Math.round(n)} 秒`;
  }

  function formatBytes(n) {
    const v = Number(n);
    if (!Number.isFinite(v) || v < 0) return '';
    if (v < 1024) return `${v} B`;
    if (v < 1024 * 1024) return `${(v / 1024).toFixed(v < 10240 ? 1 : 0)} KB`;
    return `${(v / 1024 / 1024).toFixed(1)} MB`;
  }

  function formatDateTime(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    const now = new Date();
    const sameYear = d.getFullYear() === now.getFullYear();
    return `${sameYear ? '' : `${d.getFullYear()}年`}${d.getMonth() + 1}月${d.getDate()}日 ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }

  function formatKey(key) {
    const raw = String(key || '').trim();
    if (!raw) return { main: '—', raw: '' };
    const m = raw.match(/^([A-Ga-g][#b♯♭]?)\s+([A-Za-z_]+)$/);
    if (m && KEY_MODE_CN[m[2].toLowerCase()]) {
      const note = m[1].charAt(0).toUpperCase() + m[1].slice(1);
      return { main: `${note} ${KEY_MODE_CN[m[2].toLowerCase()]}`, raw };
    }
    return { main: raw, raw: '' };
  }

  function catalogNo(id) {
    const clean = String(id || '').replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
    return clean.slice(-4).padStart(4, '0');
  }

  function prettyJson(value) {
    let text;
    if (typeof value === 'string') {
      text = value;
    } else {
      try {
        text = JSON.stringify(value, null, 2);
      } catch (err) {
        text = String(value);
      }
    }
    if (text == null) text = '';
    if (text.length > 5000) text = `${text.slice(0, 5000)}\n…（内容较长，已截断）`;
    return text;
  }

  function withQuery(url, params) {
    if (!url) return url;
    const q = Object.entries(params || {})
      .filter(([, v]) => v !== undefined && v !== null && v !== '')
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
      .join('&');
    if (!q) return url;
    return `${url}${url.includes('?') ? '&' : '?'}${q}`;
  }

  function localUrl(url) {
    if (typeof url !== 'string' || !url) return null;
    if (url.startsWith('/')) return url;
    try {
      const u = new URL(url, window.location.origin);
      if (u.origin === window.location.origin) return `${u.pathname}${u.search}${u.hash}`;
    } catch (err) { /* ignore */ }
    return null;
  }

  function prefersReducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function scrollBehavior() {
    return prefersReducedMotion() ? 'auto' : 'smooth';
  }

  async function copyText(text) {
    const value = String(text == null ? '' : text);
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(value);
        return true;
      }
    } catch (err) { /* fall through */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = value;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.left = '-1000px';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (err) {
      return false;
    }
  }

  /* ======================= 存储（仅本机浏览器） ======================= */
  function readStoredLlm() {
    try {
      const raw = window.localStorage.getItem(LLM_KEY);
      if (!raw) return null;
      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object') return null;
      const base = typeof obj.base_url === 'string' ? obj.base_url.trim() : '';
      const model = typeof obj.model === 'string' ? obj.model.trim() : '';
      const key = typeof obj.api_key === 'string' ? obj.api_key : '';
      if (!base && !model && !key) return null;
      return { base_url: base, model, api_key: key };
    } catch (err) {
      return null;
    }
  }

  function writeStoredLlm(cfg) {
    try {
      window.localStorage.setItem(LLM_KEY, JSON.stringify(cfg));
      return true;
    } catch (err) {
      return false;
    }
  }

  function clearStoredLlm() {
    try {
      window.localStorage.removeItem(LLM_KEY);
    } catch (err) { /* ignore */ }
  }

  function isLlmConfigUsable(cfg) {
    return !!(cfg && typeof cfg.base_url === 'string' && cfg.base_url.trim() && typeof cfg.model === 'string' && cfg.model.trim());
  }

  function getLlmForRequest() {
    const cfg = state.llm;
    if (!isLlmConfigUsable(cfg)) return null;
    return {
      base_url: String(cfg.base_url).trim(),
      api_key: typeof cfg.api_key === 'string' ? cfg.api_key : '',
      model: String(cfg.model).trim(),
    };
  }

  function llmModeActive() {
    return isLlmConfigUsable(state.llm) || !!state.serverConfig.llm_configured;
  }

  /* ======================= HTTP ======================= */
  class ApiError extends Error {
    constructor(message, status, data) {
      super(message);
      this.name = 'ApiError';
      this.status = status || 0;
      this.data = data || null;
    }
  }

  async function api(path, { method = 'GET', body = null, timeout = 20000 } = {}) {
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), timeout);
    try {
      const headers = { Accept: 'application/json' };
      if (body !== null && body !== undefined) headers['Content-Type'] = 'application/json';
      const res = await fetch(path, {
        method,
        headers,
        body: body !== null && body !== undefined ? JSON.stringify(body) : undefined,
        signal: ctrl.signal,
        cache: 'no-store',
      });
      let text = '';
      try { text = await res.text(); } catch (err) { /* ignore */ }
      let data = null;
      if (text) {
        try { data = JSON.parse(text); } catch (err) { data = null; }
      }
      if (!res.ok) {
        const msg = (data && (data.error || data.message)) || `请求失败（HTTP ${res.status}）`;
        throw new ApiError(String(msg), res.status, data);
      }
      if (data === null || typeof data !== 'object') {
        throw new ApiError('服务返回了无法识别的内容，请确认后端版本与本页面匹配。', res.status, null);
      }
      return data;
    } catch (err) {
      if (err instanceof ApiError) throw err;
      if (err && err.name === 'AbortError') {
        throw new ApiError('请求超时，请检查本机服务是否忙碌。', 0, null);
      }
      throw new ApiError('连不上本机服务。请确认「谱梦师」后端已经启动，然后再试。', 0, null);
    } finally {
      window.clearTimeout(timer);
    }
  }

  /* ======================= Markdown 渲染（安全、够用） ======================= */
  function inlineMd(text) {
    const codes = [];
    let s = escapeHtml(text);
    s = s.replace(/`([^`]+)`/g, (m, c) => {
      codes.push(c);
      return `\u0000C${codes.length - 1}\u0000`;
    });
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)/g, (m, alt) => `<span class="md-img-note">［图片${alt ? `：${alt}` : ''}］</span>`);
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)/g, (m, label, url) => {
      const clean = url.replace(/&amp;/g, '&');
      if (/^https?:\/\//i.test(clean)) {
        return `<a href="${escapeHtml(clean)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
      }
      return label;
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/__([^_]+)__/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    s = s.replace(/~~([^~]+)~~/g, '<del>$1</del>');
    s = s.replace(/\u0000C(\d+)\u0000/g, (m, i) => `<code>${codes[Number(i)]}</code>`);
    return s;
  }

  function splitTableRow(line) {
    let s = line.trim();
    if (s.startsWith('|')) s = s.slice(1);
    if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1);
    const cells = [];
    let cur = '';
    let inCode = false;
    for (let k = 0; k < s.length; k++) {
      const ch = s[k];
      if (ch === '\\' && s[k + 1] === '|') { cur += '|'; k++; continue; }
      if (ch === '`') { inCode = !inCode; cur += ch; continue; }
      if (ch === '|' && !inCode) { cells.push(cur.trim()); cur = ''; continue; }
      cur += ch;
    }
    cells.push(cur.trim());
    return cells;
  }

  function parseListItems(items, start, baseIndent) {
    const ordered = items[start].ordered;
    let html = `<${ordered ? 'ol' : 'ul'}>`;
    let i = start;
    while (i < items.length) {
      const it = items[i];
      if (it.indent < baseIndent) break;
      if (it.indent > baseIndent) {
        const [sub, ni] = parseListItems(items, i, it.indent);
        html += sub;
        i = ni;
        continue;
      }
      if (it.ordered !== ordered) break;
      let li = `<li>${inlineMd(it.text)}`;
      i++;
      if (i < items.length && items[i].indent > baseIndent) {
        const [sub, ni] = parseListItems(items, i, items[i].indent);
        li += sub;
        i = ni;
      }
      html += `${li}</li>`;
    }
    html += `</${ordered ? 'ol' : 'ul'}>`;
    return [html, i];
  }

  function renderMarkdown(md) {
    const src = String(md == null ? '' : md).replace(/\r\n?/g, '\n');
    if (!src.trim()) return '';
    const lines = src.split('\n');
    const listRe = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
    let html = '';
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (/^\s*$/.test(line)) { i++; continue; }
      const fence = line.match(/^\s*(```|~~~)\s*([\w-]*)\s*$/);
      if (fence) {
        const marker = fence[1];
        const closeRe = new RegExp(`^\\s*${marker === '```' ? '```' : '~~~'}\\s*$`);
        const code = [];
        i++;
        while (i < lines.length && !closeRe.test(lines[i])) { code.push(lines[i]); i++; }
        if (i < lines.length) i++;
        html += `<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`;
        continue;
      }
      const h = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/);
      if (h) {
        const lvl = Math.min(h[1].length, 4);
        html += `<h${lvl}>${inlineMd(h[2])}</h${lvl}>`;
        i++;
        continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { html += '<hr>'; i++; continue; }
      if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])) {
        const header = splitTableRow(line);
        const aligns = splitTableRow(lines[i + 1]).map((cell) => {
          if (!/^:?-+:?$/.test(cell)) return 'left';
          if (cell.startsWith(':') && cell.endsWith(':')) return 'center';
          if (cell.endsWith(':')) return 'right';
          return 'left';
        });
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim() !== '' && lines[i].includes('|')) {
          rows.push(splitTableRow(lines[i]));
          i++;
        }
        const alignAttr = (ci) => (aligns[ci] && aligns[ci] !== 'left' ? ` style="text-align:${aligns[ci]}"` : '');
        html += `<div class="md-table-wrap"><table><thead><tr>${header.map((cell, ci) => `<th${alignAttr(ci)}>${inlineMd(cell)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr>${header.map((cell, ci) => `<td${alignAttr(ci)}>${inlineMd(row[ci] || '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
        continue;
      }
      if (/^\s*>/.test(line)) {
        const inner = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) {
          inner.push(lines[i].replace(/^\s*>\s?/, ''));
          i++;
        }
        html += `<blockquote>${renderMarkdown(inner.join('\n'))}</blockquote>`;
        continue;
      }
      if (listRe.test(line)) {
        const items = [];
        let baseIndent = null;
        let baseOrdered = null;
        while (i < lines.length) {
          const l = lines[i];
          if (/^\s*$/.test(l)) {
            let j = i + 1;
            while (j < lines.length && /^\s*$/.test(lines[j])) j++;
            if (j < lines.length && listRe.test(lines[j])) { i = j; continue; }
            break;
          }
          const m = l.match(listRe);
          if (m) {
            const indent = m[1].replace(/\t/g, '  ').length;
            const ordered = /\d/.test(m[2]);
            if (baseIndent === null) { baseIndent = indent; baseOrdered = ordered; }
            if (items.length && indent <= baseIndent && ordered !== baseOrdered) break;
            items.push({ indent, ordered, text: m[3].trim() });
            i++;
          } else if (items.length && /^\s{2,}\S/.test(l) && !/^#{1,6}\s/.test(l.trim())) {
            items[items.length - 1].text += ` ${l.trim()}`;
            i++;
          } else {
            break;
          }
        }
        if (items.length) {
          const base = Math.min(...items.map((it) => it.indent));
          const [listHtml] = parseListItems(items, 0, base);
          html += listHtml;
          continue;
        }
      }
      const para = [];
      while (i < lines.length) {
        const l = lines[i];
        if (/^\s*$/.test(l) || /^#{1,6}\s+/.test(l) || /^\s*(```|~~~)/.test(l) || /^\s*>/.test(l) || listRe.test(l) || /^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) break;
        if (l.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])) break;
        para.push(l.trim());
        i++;
      }
      if (para.length) {
        html += `<p>${para.map(inlineMd).join('<br>')}</p>`;
      } else if (i < lines.length) {
        html += `<p>${inlineMd(lines[i].trim())}</p>`;
        i++;
      }
    }
    return html;
  }

  /* ======================= 曲风色板艺术（内联 SVG，无外部图片） ======================= */
  function paletteOf(style) {
    const p = style && Array.isArray(style.palette) ? style.palette.filter((c) => typeof c === 'string' && c) : [];
    return [0, 1, 2, 3].map((i) => p[i] || DEFAULT_PALETTE[i]);
  }

  function isLightColor(hex) {
    const m = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(hex || '').trim());
    if (!m) return false;
    let h = m[1];
    if (h.length === 3) h = h.split('').map((c) => c + c).join('');
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.62;
  }

  function styleArtWork(style, index = 0) {
    const p = paletteOf(style);
    const id = (style && style.id) || '';
    const known = ['celtic', 'medieval', 'baroque', 'egyptian', 'opera', 'rock', 'pop', 'fusion'];
    const theme = (style && (style.cover_theme || style.family)) || '';
    const key = known.includes(theme) ? theme : (known.includes(id) ? id : `v${index % 4}`);
    let art = '';
    if (key === 'celtic') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <circle cx="314" cy="62" r="38" fill="${p[2]}" opacity=".92"/>
        <circle cx="314" cy="62" r="50" fill="none" stroke="${p[1]}" stroke-opacity=".28" stroke-width="1.2"/>
        <g stroke="${p[1]}" stroke-opacity=".28" stroke-width="1.2" stroke-linecap="round">
          <path d="M38 12 26 72M66 6 56 60M94 16 86 64M130 4 122 56M166 12 160 58M198 6 193 48M236 10 231 52"/>
        </g>
        <path d="M0 142 Q 58 104 126 138 T 262 132 T 400 138 V220 H0Z" fill="${p[3]}" opacity=".52"/>
        <path d="M0 170 Q 82 136 168 164 T 400 158 V220 H0Z" fill="${p[1]}" opacity=".7"/>
        <path d="M0 196 Q 100 170 200 190 T 400 184 V220 H0Z" fill="${p[0]}"/>
      `;
    } else if (key === 'medieval') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <g fill="${p[1]}" opacity=".16"><circle cx="42" cy="30" r="2.4"/><circle cx="86" cy="58" r="1.8"/><circle cx="340" cy="34" r="2.2"/><circle cx="372" cy="74" r="1.6"/><circle cx="28" cy="86" r="1.6"/></g>
        <rect x="50" y="86" width="44" height="134" fill="${p[3]}" opacity=".5"/>
        <rect x="306" y="86" width="44" height="134" fill="${p[3]}" opacity=".5"/>
        <path d="M50 86 72 64 94 86Z" fill="${p[3]}" opacity=".7"/>
        <path d="M306 86 328 64 350 86Z" fill="${p[3]}" opacity=".7"/>
        <path d="M138 220 V108 Q138 54 200 54 Q262 54 262 108 V220 Z" fill="${p[1]}" opacity=".9"/>
        <path d="M157 220 V114 Q157 76 200 76 Q243 76 243 114 V220 Z" fill="${p[0]}"/>
        <circle cx="200" cy="112" r="27" fill="${p[2]}"/>
        <g stroke="${p[0]}" stroke-width="2.2" opacity=".6"><path d="M200 85V139M173 112H227M181 93l38 38M219 93l-38 38"/></g>
        <circle cx="200" cy="112" r="7" fill="${p[1]}"/>
        <rect x="157" y="196" width="86" height="24" fill="${p[1]}" opacity=".22"/>
      `;
    } else if (key === 'baroque') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <g stroke="${p[2]}" stroke-opacity=".32" stroke-width="2.2" stroke-linecap="round">
          <path d="M312 62 312 4M312 62 366 26M312 62 374 66M312 62 352 110M312 62 282 112M312 62 252 68M312 62 258 28M312 62 292 8"/>
        </g>
        <circle cx="312" cy="62" r="30" fill="${p[2]}"/>
        <circle cx="312" cy="62" r="43" fill="none" stroke="${p[1]}" stroke-opacity=".24"/>
        <path d="M0 220 V162 Q 44 118 88 148 Q 122 108 162 140 Q 200 104 238 140 Q 280 110 318 148 Q 358 124 400 164 V220 Z" fill="${p[3]}" opacity=".55"/>
        <path d="M0 220 V188 Q 52 152 104 176 Q 150 146 198 172 Q 244 148 294 176 Q 348 154 400 188 V220 Z" fill="${p[1]}" opacity=".62"/>
        <g fill="${p[2]}" opacity=".7"><circle cx="52" cy="46" r="3"/><circle cx="94" cy="30" r="2"/><circle cx="150" cy="52" r="2.4"/><circle cx="214" cy="26" r="2"/></g>
        <path d="M0 206 H400" stroke="${p[0]}" stroke-opacity=".5" stroke-width="2"/>
      `;
    } else if (key === 'egyptian') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <circle cx="300" cy="60" r="34" fill="${p[2]}"/>
        <circle cx="300" cy="60" r="47" fill="none" stroke="${p[2]}" stroke-opacity=".35" stroke-width="1.4"/>
        <g fill="${p[1]}" opacity=".4"><circle cx="42" cy="38" r="2"/><circle cx="84" cy="62" r="1.6"/><circle cx="130" cy="28" r="2.2"/><circle cx="204" cy="48" r="1.6"/><circle cx="364" cy="34" r="1.8"/></g>
        <path d="M44 202 154 86 264 202Z" fill="${p[1]}" opacity=".86"/>
        <path d="M154 86 264 202 H204Z" fill="${p[0]}" opacity=".22"/>
        <path d="M150 202 238 118 326 202Z" fill="${p[3]}" opacity=".58"/>
        <path d="M238 118 326 202 H278Z" fill="${p[0]}" opacity=".18"/>
        <path d="M258 202 330 148 398 202Z" fill="${p[1]}" opacity=".32"/>
        <rect x="0" y="200" width="400" height="20" fill="${p[0]}"/>
        <path d="M0 200 H400" stroke="${p[2]}" stroke-opacity=".55" stroke-width="1.4"/>
      `;
    } else if (key === 'opera') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <ellipse cx="200" cy="150" rx="92" ry="66" fill="${p[1]}" opacity=".13"/>
        <path d="M0 0 H148 C 88 62 60 132 92 220 H0 Z" fill="${p[2]}"/>
        <path d="M148 0 C 96 60 72 130 100 220" fill="none" stroke="${p[0]}" stroke-opacity=".28" stroke-width="2"/>
        <path d="M400 0 H252 C 312 62 340 132 308 220 H400 Z" fill="${p[2]}" opacity=".82"/>
        <path d="M252 0 C 304 60 328 130 300 220" fill="none" stroke="${p[0]}" stroke-opacity=".28" stroke-width="2"/>
        <path d="M0 0 H400 V22 Q 340 8 300 22 Q 250 6 200 22 Q 150 6 100 22 Q 60 8 0 22 Z" fill="${p[1]}" opacity=".28"/>
        <g fill="${p[1]}"><path d="m200 70 5.6 12 13 1.6-9.8 8.8 2.8 12.8L200 98l-11.6 7.2 2.8-12.8-9.8-8.8 13-1.6Z" opacity=".9"/></g>
        <g fill="${p[2]}" opacity=".8"><circle cx="52" cy="188" r="3"/><circle cx="70" cy="178" r="2"/><circle cx="334" cy="184" r="2.6"/><circle cx="352" cy="172" r="1.8"/></g>
        <rect x="0" y="206" width="400" height="14" fill="${p[0]}"/>
        <path d="M0 206 H400" stroke="${p[2]}" stroke-opacity=".6" stroke-width="1.4"/>
      `;
    } else if (key === 'rock') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <path d="M120 0 H196 L74 220 H0 Z" fill="${p[2]}" opacity=".28"/>
        <path d="M224 0 H268 L158 220 H116 Z" fill="${p[3]}" opacity=".24"/>
        <g fill="${p[1]}" opacity=".22">
          <circle cx="324" cy="42" r="3"/><circle cx="348" cy="42" r="3"/><circle cx="372" cy="42" r="3"/>
          <circle cx="336" cy="64" r="3"/><circle cx="360" cy="64" r="3"/><circle cx="384" cy="64" r="3"/>
          <circle cx="348" cy="86" r="3"/><circle cx="372" cy="86" r="3"/>
          <circle cx="336" cy="108" r="3"/><circle cx="360" cy="108" r="3"/>
        </g>
        <path d="M248 22 174 112 H222 L180 196 282 88 H232 L268 22 Z" fill="${p[2]}"/>
        <path d="M248 22 214 68 H246 L214 118 282 88 H232 L268 22 Z" fill="${p[1]}" opacity=".9"/>
        <path d="M0 214 H400" stroke="${p[1]}" stroke-opacity=".5" stroke-width="2"/>
        <g stroke="${p[1]}" stroke-opacity=".35" stroke-width="1.4" stroke-linecap="round"><path d="M24 168 64 152M20 188 76 164M30 140 58 130"/></g>
      `;
    } else if (key === 'pop') {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <circle cx="304" cy="84" r="58" fill="${p[2]}"/>
        <circle cx="112" cy="150" r="46" fill="${p[1]}" opacity=".82"/>
        <circle cx="338" cy="174" r="30" fill="${p[3]}" opacity=".85"/>
        <circle cx="204" cy="46" r="18" fill="${p[3]}" opacity=".6"/>
        <circle cx="264" cy="194" r="10" fill="${p[1]}" opacity=".7"/>
        <path d="M34 72 Q 66 44 98 70 T 162 64 T 226 68" fill="none" stroke="${p[1]}" stroke-width="4" stroke-linecap="round" opacity=".8"/>
        <g fill="${p[1]}"><path d="m176 110 3.2 7 7.6.8-5.6 5.2 1.6 7.4-6.8-4-6.8 4 1.6-7.4-5.6-5.2 7.6-.8Z" opacity=".9"/><path d="m44 36 2.4 5.2 5.6.6-4.2 3.8 1.2 5.6-5-3-5 3 1.2-5.6-4.2-3.8 5.6-.6Z" opacity=".7"/></g>
        <g fill="${p[2]}" opacity=".9"><circle cx="206" cy="166" r="4"/><circle cx="240" cy="128" r="3"/><circle cx="70" cy="66" r="2.6"/></g>
      `;
    } else {
      art = `
        <rect width="400" height="220" fill="${p[0]}"/>
        <g fill="none" stroke-linecap="round">
          <path d="M-20 150 C 70 58 160 196 248 110 S 372 70 430 128" stroke="${p[2]}" stroke-width="3" opacity=".8"/>
          <path d="M-20 172 C 80 84 170 208 258 130 S 376 96 430 152" stroke="${p[1]}" stroke-width="2" opacity=".55"/>
          <path d="M-20 192 C 90 112 180 220 270 152 S 380 122 430 176" stroke="${p[3]}" stroke-width="2" opacity=".7"/>
        </g>
        <circle cx="318" cy="60" r="26" fill="${p[1]}" opacity=".85"/>
        <circle cx="318" cy="60" r="38" fill="none" stroke="${p[1]}" stroke-opacity=".28"/>
        <g fill="${p[1]}" opacity=".75">
          <rect x="52" y="24" width="7" height="22" rx="2"/><rect x="66" y="14" width="7" height="38" rx="2"/><rect x="80" y="30" width="7" height="20" rx="2"/><rect x="94" y="20" width="7" height="30" rx="2"/><rect x="108" y="34" width="7" height="16" rx="2"/>
        </g>
        <g fill="${p[2]}"><circle cx="352" cy="176" r="5"/><circle cx="86" cy="196" r="4"/></g>
      `;
    }
    const label = escapeHtml((style && style.name_en) || (style && style.name) || '');
    return `<svg viewBox="0 0 400 220" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${label} 的色板插画" focusable="false">${art}</svg>`;
  }

  /* ======================= 装饰性 SVG ======================= */
  function idleSvg() {
    return `
      <svg viewBox="0 0 320 112" fill="none" aria-hidden="true" focusable="false">
        <g stroke="#1c2b24" stroke-opacity=".15" stroke-width="1">
          <path d="M14 34h292M14 46h292M14 58h292M14 70h292M14 82h292"/>
        </g>
        <g fill="#1c2b24" opacity=".42">
          <ellipse cx="46" cy="74" rx="5.4" ry="4" transform="rotate(-22 46 74)"/><path d="M51 73V46" stroke="#1c2b24" stroke-opacity=".42" stroke-width="1.4"/>
          <ellipse cx="80" cy="58" rx="5.4" ry="4" transform="rotate(-22 80 58)"/><path d="M85 57V30" stroke="#1c2b24" stroke-opacity=".42" stroke-width="1.4"/>
          <ellipse cx="114" cy="64" rx="5.4" ry="4" transform="rotate(-22 114 64)"/><path d="M119 63V36" stroke="#1c2b24" stroke-opacity=".42" stroke-width="1.4"/>
          <ellipse cx="146" cy="48" rx="5.4" ry="4" transform="rotate(-22 146 48)" fill="#bd5b35" opacity=".8"/><path d="M151 47V20" stroke="#bd5b35" stroke-opacity=".8" stroke-width="1.4"/>
        </g>
        <g transform="translate(232 54)">
          <circle r="43" fill="#1c2b24"/>
          <circle r="33" fill="none" stroke="#f3ecdf" stroke-opacity=".22"/>
          <circle r="25" fill="none" stroke="#f3ecdf" stroke-opacity=".17"/>
          <circle r="17" fill="none" stroke="#f3ecdf" stroke-opacity=".13"/>
          <circle r="13" fill="#bd5b35"/>
          <circle r="3.6" fill="#f3ecdf"/>
          <path d="M-30 -30a43 43 0 0 1 28-12" stroke="#f3ecdf" stroke-opacity=".45" stroke-width="1.2" stroke-linecap="round"/>
        </g>
        <g fill="#bd5b35" opacity=".65"><circle cx="180" cy="94" r="2"/><circle cx="164" cy="22" r="1.6"/><circle cx="196" cy="102" r="1.4"/></g>
      </svg>`;
  }

  function emptyArchiveSvg() {
    return `
      <svg viewBox="0 0 320 150" fill="none" aria-hidden="true" focusable="false">
        <g stroke="#1c2b24" stroke-opacity=".13" stroke-width="1"><path d="M10 44h300M10 58h300M10 72h300M10 86h300M10 100h300"/></g>
        <g transform="rotate(-5 156 76)">
          <rect x="92" y="22" width="112" height="112" rx="4" fill="#1c2b24"/>
          <rect x="100" y="30" width="96" height="96" rx="2" fill="none" stroke="#f3ecdf" stroke-opacity=".22"/>
          <circle cx="148" cy="78" r="27" fill="none" stroke="#f3ecdf" stroke-opacity=".24"/>
          <circle cx="148" cy="78" r="18" fill="#bd5b35"/>
          <circle cx="148" cy="78" r="5" fill="#f3ecdf"/>
          <text x="110" y="46" fill="#f3ecdf" fill-opacity=".7" font-size="6.5" letter-spacing="2" font-family="Georgia, serif">MUSESMITH</text>
        </g>
        <g transform="translate(248 92)">
          <circle r="38" fill="#1c2b24"/>
          <circle r="28" fill="none" stroke="#f3ecdf" stroke-opacity=".22"/>
          <circle r="18" fill="none" stroke="#f3ecdf" stroke-opacity=".15"/>
          <circle r="11" fill="#bd5b35"/>
          <circle r="3" fill="#f3ecdf"/>
        </g>
        <g fill="#bd5b35" opacity=".6"><circle cx="54" cy="38" r="2.2"/><circle cx="72" cy="118" r="1.8"/><circle cx="290" cy="34" r="2"/></g>
        <g fill="#1c2b24" opacity=".4">
          <ellipse cx="42" cy="92" rx="5" ry="3.6" transform="rotate(-22 42 92)"/><path d="M47 91V66" stroke="#1c2b24" stroke-opacity=".4" stroke-width="1.3"/>
          <ellipse cx="64" cy="78" rx="5" ry="3.6" transform="rotate(-22 64 78)"/><path d="M69 77V52" stroke="#1c2b24" stroke-opacity=".4" stroke-width="1.3"/>
        </g>
      </svg>`;
  }

  /* ======================= 数据访问辅助 ======================= */
  function findStyle(id) {
    if (!state.boot || !Array.isArray(state.boot.styles)) return null;
    return state.boot.styles.find((s) => s && s.id === id) || null;
  }

  function currentStyle() {
    return findStyle(state.styleId);
  }

  function instrumentMeta(id) {
    if (!state.boot || !state.boot.instruments) return null;
    return state.boot.instruments[id] || null;
  }

  function styleAllowedInstruments(style) {
    if (!style) return [];
    const ids = Array.isArray(style.instruments) ? style.instruments : [];
    return ids.filter((id) => !!instrumentMeta(id));
  }

  function defaultInstrumentsFor(styleId) {
    const style = findStyle(styleId);
    if (!style) return [];
    const ids = Array.isArray(style.default_instruments) ? style.default_instruments : [];
    return ids.filter((id) => !!instrumentMeta(id));
  }

  function ensureSelectionValid() {
    const style = currentStyle();
    if (!style) { state.instruments = []; return; }
    const allowed = styleAllowedInstruments(style);
    state.instruments = state.instruments.filter((id) => allowed.includes(id));
    if (!state.instruments.length) state.instruments = defaultInstrumentsFor(state.styleId);
  }

  function primaryRole(inst) {
    const roles = inst && Array.isArray(inst.roles) ? inst.roles : [];
    for (const r of ROLE_ORDER) {
      if (roles.includes(r)) return r;
    }
    return 'lead';
  }

  function hasLeadInstrument() {
    return state.instruments.some((id) => {
      const meta = instrumentMeta(id);
      return !!(meta && Array.isArray(meta.roles) && meta.roles.includes('lead'));
    });
  }

  function instrumentName(id) {
    const meta = instrumentMeta(id);
    return meta && meta.name ? meta.name : id;
  }

  /* ---------- v1.2：类别 / 进阶设定 辅助 ---------- */
  function bootOptions() {
    return (state.boot && state.boot.options) || { keys: [], modes: [], emotionArcs: [], categories: [] };
  }
  function hasCategories() { return !!(state.boot && state.boot.hasCategories); }
  function hasAdvancedOptions() { return !!(state.boot && state.boot.hasAdvanced); }
  function styleCategories() { return bootOptions().categories || []; }
  function stylesForCategory(name) {
    const cat = styleCategories().find((c) => c.name === name);
    return cat ? cat.style_ids.map(findStyle).filter(Boolean) : [];
  }
  function categoryOfStyle(style) {
    if (!style) return null;
    if (hasCategories()) {
      const cat = styleCategories().find((c) => c.style_ids.includes(style.id));
      if (cat) return cat.name;
    }
    return style.category || null;
  }
  function clampBpm(n) {
    const v = Math.round(Number(n));
    if (!Number.isFinite(v)) return 96;
    return Math.max(50, Math.min(180, v));
  }
  function parseKeyLike(key) {
    const raw = String(key == null ? '' : key).trim();
    const m = raw.match(/^([A-Ga-g][#b♯♭]?)\s+([A-Za-z_]+)$/);
    if (m) return { tonic: m[1].charAt(0).toUpperCase() + m[1].slice(1), mode: m[2].toLowerCase() };
    const t = raw.match(/^([A-Ga-g][#b♯♭]?)$/);
    if (t) return { tonic: t[1].charAt(0).toUpperCase() + t[1].slice(1), mode: null };
    return { tonic: null, mode: null };
  }
  function keyDisplayLabel(tonic, modeId) {
    const t = tonic || '';
    const m = MODE_SHORT[modeId] || (modeId ? String(modeId) : '');
    return `${t}${m ? ` ${m}` : ''}`.trim() || '—';
  }
  function effectiveKeyInfo() {
    const style = currentStyle();
    const parsed = parseKeyLike(style && style.default_key);
    const tonic = state.key !== 'auto' ? state.key : (parsed.tonic || 'D');
    const modeId = state.mode !== 'auto' ? state.mode : (parsed.mode || 'major');
    return { tonic, modeId, display: keyDisplayLabel(tonic, modeId) };
  }
  function projectKeyDisplay(project) {
    if (!project) return '—';
    if (typeof project.key_display === 'string' && project.key_display.trim()) return project.key_display.trim();
    return formatKey(project.key).main;
  }
  function styleMetersOf(style) {
    const list = style && Array.isArray(style.meters) ? style.meters.filter((m) => typeof m === 'string' && m) : [];
    if (list.length) return list;
    if (style && style.default_meter) return [style.default_meter];
    return ['4/4'];
  }

  function normalizeBootstrap(data) {
    if (!data || typeof data !== 'object') throw new ApiError('服务返回的数据格式不正确。', 0, data);
    const styles = Array.isArray(data.styles) ? data.styles.filter((s) => s && s.id) : [];
    if (!styles.length) throw new ApiError('服务没有返回曲风资料，请确认后端数据文件完整。', 0, data);
    const styleIds = new Set(styles.map((s) => s.id));
    const rawInsts = data.instruments;
    const instArray = Array.isArray(rawInsts)
      ? rawInsts
      : (rawInsts && typeof rawInsts === 'object' ? Object.values(rawInsts) : []);
    const instruments = {};
    instArray.forEach((it) => { if (it && it.id) instruments[it.id] = it; });
    const lexicon = data.lexicon && typeof data.lexicon === 'object' ? data.lexicon : { title: '音乐小课堂', intro: '', terms: [], map: [] };
    const config = data.config && typeof data.config === 'object' ? data.config : {};
    const rawOpts = data.options && typeof data.options === 'object' ? data.options : {};
    const modes = Array.isArray(rawOpts.modes) ? rawOpts.modes.filter((m) => m && typeof m.id === 'string') : [];
    const keys = Array.isArray(rawOpts.keys) ? rawOpts.keys.filter((k) => typeof k === 'string' && k) : [];
    const emotionArcs = Array.isArray(rawOpts.emotion_arcs) ? rawOpts.emotion_arcs.filter((a) => a && typeof a.id === 'string') : [];
    // 类别：优先 options.categories；否则从 styles[].category 派生；旧后端两者都没有 → 沿用旧平面 8 风格
    const categories = [];
    if (Array.isArray(rawOpts.categories)) {
      rawOpts.categories.forEach((c) => {
        if (!c || typeof c.name !== 'string' || !c.name) return;
        const ids = (Array.isArray(c.style_ids) ? c.style_ids : []).filter((id) => styleIds.has(id));
        if (ids.length) categories.push({ name: c.name, style_ids: ids });
      });
    }
    if (!categories.length && styles.some((s) => s.category)) {
      styles.forEach((s) => {
        if (!s.category) return;
        let cat = categories.find((c) => c.name === s.category);
        if (!cat) { cat = { name: s.category, style_ids: [] }; categories.push(cat); }
        if (!cat.style_ids.includes(s.id)) cat.style_ids.push(s.id);
      });
    }
    if (categories.length) {
      const covered = new Set(categories.reduce((arr, c) => arr.concat(c.style_ids), []));
      const orphans = styles.filter((s) => !covered.has(s.id));
      if (orphans.length) {
        let other = categories.find((c) => c.name === '其他');
        if (!other) { other = { name: '其他', style_ids: [] }; categories.push(other); }
        orphans.forEach((s) => other.style_ids.push(s.id));
      }
    }
    const hasCategories = categories.length > 1 || (categories.length === 1 && styles.some((s) => s.category));
    const hasAdvanced = modes.length > 0 && keys.length > 0 && emotionArcs.length > 0;
    return {
      styles,
      instruments,
      lexicon: {
        title: typeof lexicon.title === 'string' ? lexicon.title : '音乐小课堂',
        intro: typeof lexicon.intro === 'string' ? lexicon.intro : '',
        terms: Array.isArray(lexicon.terms) ? lexicon.terms : [],
        map: Array.isArray(lexicon.map) ? lexicon.map : [],
      },
      config: {
        llm_configured: !!config.llm_configured,
        mode: config.mode === 'llm' ? 'llm' : 'local',
        base_url: typeof config.base_url === 'string' ? config.base_url : '',
        model: typeof config.model === 'string' ? config.model : '',
      },
      options: { keys, modes, emotionArcs, categories },
      hasCategories,
      hasAdvanced,
    };
  }

  /* ======================= DOM 引用 ======================= */
  function cacheEls() {
    els.hero = $('#studioHero');
    els.stepsBand = $('#stepsBand');
    els.inspiration = $('#inspiration');
    els.inspirationGrid = $('#inspirationGrid');
    els.categoryChips = $('#categoryChips');
    els.styleGrid = $('#styleGrid');
    els.styleNote = $('#styleNote');
    els.styleHint = $('#styleHint');
    els.advancedBox = $('#advancedBox');
    els.advMode = $('#advMode');
    els.advKey = $('#advKey');
    els.advMeter = $('#advMeter');
    els.advArc = $('#advArc');
    els.advModeHint = $('#advModeHint');
    els.advKeyHint = $('#advKeyHint');
    els.advMeterHint = $('#advMeterHint');
    els.advArcHint = $('#advArcHint');
    els.advBpmHint = $('#advBpmHint');
    els.advPreview = $('#advPreview');
    els.advSummaryBadge = $('#advSummaryBadge');
    els.bpmRange = $('#bpmRange');
    els.bpmNumber = $('#bpmNumber');
    els.bpmManualRow = $('#bpmManualRow');
    els.bpmToggle = $('#bpmToggle');
    els.arrangeRoot = $('#arrangeRoot');
    els.instChips = $('#instChips');
    els.instHint = $('#instHint');
    els.instNote = $('#instNote');
    els.moodInput = $('#moodInput');
    els.moodQuick = $('#moodQuick');
    els.durationSeg = $('#durationSeg');
    els.complexitySeg = $('#complexitySeg');
    els.generateBtn = $('#generateBtn');
    els.generateBtnLabel = $('#generateBtnLabel');
    els.generateNote = $('#generateNote');
    els.workspace = $('#studioWorkspace');
    els.settingsPanel = $('#settingsPanel');
    els.heroStart = $('#heroStart');
    els.timelinePanel = $('#timelinePanel');
    els.timelineStatusText = $('#timelineStatusText');
    els.timelineBody = $('#timelineBody');
    els.resultArea = $('#resultArea');
    els.askForm = $('#askForm');
    els.askInput = $('#askInput');
    els.askSend = $('#askSend');
    els.worksBody = $('#worksBody');
    els.worksRefresh = $('#worksRefresh');
    els.stylesList = $('#stylesList');
    els.stylesIndex = $('#stylesIndex');
    els.learnIntro = $('#learnIntro');
    els.termGrid = $('#termGrid');
    els.mapList = $('#mapList');
    els.termsCount = $('#termsCount');
    els.modeBadge = $('#modeBadge');
    els.modeBadgeText = $('#modeBadgeText');
    els.toasts = $('#toasts');
    els.openSettings = $('#openSettings');
    els.settingsDialog = $('#settingsDialog');
    els.closeSettings = $('#closeSettings');
    els.cancelSettings = $('#cancelSettings');
    els.saveSettings = $('#saveSettings');
    els.clearSettings = $('#clearSettings');
    els.testConnBtn = $('#testConnBtn');
    els.testStatus = $('#testStatus');
    els.presetRow = $('#presetRow');
    els.llmBase = $('#llmBase');
    els.llmModel = $('#llmModel');
    els.llmKey = $('#llmKey');
    els.keyToggle = $('#keyToggle');
    els.modeCardLocal = $('#modeCardLocal');
    els.modeCardLlm = $('#modeCardLlm');
    els.settingsModeStatus = $('#settingsModeStatus');
  }

  /* ======================= Toast ======================= */
  function toast(message, kind = 'info') {
    if (!els.toasts) return;
    const icon = kind === 'success' ? ICON.checkThin : kind === 'error' ? ICON.alert : ICON.info;
    const node = document.createElement('div');
    node.className = `toast is-${kind}`;
    node.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    node.innerHTML = `${icon}<span>${esc(message)}</span>`;
    els.toasts.appendChild(node);
    while (els.toasts.children.length > 3) els.toasts.firstElementChild.remove();
    window.setTimeout(() => {
      node.classList.add('is-leaving');
      window.setTimeout(() => node.remove(), 280);
    }, kind === 'error' ? 4800 : 3200);
  }

  /* ======================= 模式（本地 / 大模型） ======================= */
  function generateNoteText() {
    return llmModeActive() ? '大模型规划 · 需要联网 · 通常 20–60 秒' : '本地生成 · 无需联网 · 通常 10–30 秒';
  }

  function applyMode() {
    const local = isLlmConfigUsable(state.llm);
    const server = !!state.serverConfig.llm_configured;
    const active = local || server;
    if (els.modeBadge) {
      els.modeBadge.classList.toggle('is-llm', active);
      els.modeBadge.setAttribute('aria-label', active ? '当前为大模型模式，点击查看设置' : '当前为本地规划模式，点击查看设置');
      els.modeBadge.title = active ? '当前：大模型模式 · 点击查看设置' : '当前：本地规划模式 · 点击查看设置';
    }
    if (els.modeBadgeText) els.modeBadgeText.textContent = active ? '大模型模式' : '本地规划模式';
    if (els.modeCardLocal) els.modeCardLocal.classList.toggle('is-active', !active);
    if (els.modeCardLlm) els.modeCardLlm.classList.toggle('is-active', active);
    if (els.settingsModeStatus) {
      if (local) {
        els.settingsModeStatus.textContent = `当前：大模型模式 · 使用本机浏览器保存的接口${state.llm.api_key ? '' : '（未填写 API Key）'}${server ? '，优先于服务端配置' : ''}。`;
      } else if (server) {
        els.settingsModeStatus.textContent = `当前：大模型模式 · 使用服务端环境变量中的接口${state.serverConfig.model ? `（${state.serverConfig.model}）` : ''}。`;
      } else {
        els.settingsModeStatus.textContent = '当前：本地规划模式 · 无需 Key、无需联网，随时可用；填入下方接口并保存即可切换到大模型模式。';
      }
    }
    if (els.generateNote && !(state.run && state.run.active)) els.generateNote.textContent = generateNoteText();
  }

  /* ======================= 欢迎态：灵感卡 ======================= */
  function renderInspirations() {
    const grid = els.inspirationGrid;
    if (!grid) return;
    if (!state.boot) {
      if (state.bootError) {
        grid.innerHTML = `<div class="boot-error" style="grid-column:1/-1"><strong>灵感卡没加载出来</strong><p>${esc(state.bootError)}</p><button type="button" class="btn btn-outline btn-sm" data-action="retry-bootstrap">重新加载</button></div>`;
      } else {
        grid.innerHTML = Array.from({ length: 4 }, () => '<span class="insp-skeleton" aria-hidden="true"><span class="sk sk-art" style="display:block"></span><span class="sk sk-line" style="display:block"></span><span class="sk sk-line short" style="display:block"></span></span>').join('');
      }
      return;
    }
    const cards = [];
    INSPIRATIONS.forEach((conf, idx) => {
      let style = findStyle(conf.styleId);
      if (!style && conf.fallbackId) style = findStyle(conf.fallbackId);
      if (!style) return;
      const light = isLightColor(paletteOf(style)[0]);
      cards.push(`<button class="insp-card" type="button" data-inspiration="${esc(style.id)}" aria-label="用《${esc(conf.title)}》的灵感开始：${esc(style.name || style.id)}，${esc(conf.mood)}，${conf.duration} 秒">
        <span class="insp-art${light ? ' is-light' : ''}" aria-hidden="true">${styleArtWork(style, idx)}<span class="insp-no">${pad2(idx + 1)}</span><span class="insp-glyph">${esc(style.icon || '♪')}</span><span class="insp-en">${esc(style.name_en || style.name || '')}</span></span>
        <span class="insp-body">
          <span class="insp-title">${esc(conf.title)}</span>
          <span class="insp-tag">${esc(style.tagline || style.description || '')}</span>
          <span class="insp-foot"><span>${esc(style.name || style.id)} · ${conf.duration} 秒</span><span class="insp-go">就用这个${ICON.arrow}</span></span>
        </span>
      </button>`);
    });
    if (!cards.length) {
      grid.innerHTML = '<div class="boot-error" style="grid-column:1/-1"><strong>灵感卡暂时缺失</strong>后端没有返回示例所需的曲风。你仍然可以在下方直接创作。</div>';
    } else {
      grid.innerHTML = cards.join('');
    }
  }

  /* ======================= 创作设定面板 ======================= */
  function moodTokens(text) {
    return String(text || '').split(/[、,，/;；|\s]+/).map((s) => s.trim()).filter(Boolean);
  }

  function moodPlaceholder(style) {
    const words = style && Array.isArray(style.mood_words) ? style.mood_words.filter((w) => typeof w === 'string' && w).slice(0, 3) : [];
    return words.length ? `例如：${words.join('、')}` : '例如：雨夜、温暖、怀旧';
  }

  function styleNoteHtml(style) {
    const instNames = defaultInstrumentsFor(style.id).map(instrumentName);
    const bpm = Array.isArray(style.bpm_range) && style.bpm_range.length === 2 ? `${style.bpm_range[0]}–${style.bpm_range[1]} BPM` : (style.default_bpm ? `${style.default_bpm} BPM` : '—');
    const bpmSmall = style.default_bpm ? `默认 ${style.default_bpm}` : '';
    const meters = Array.isArray(style.meters) && style.meters.length ? style.meters.join(' / ') : (style.default_meter || '—');
    const key = formatKey(style.default_key);
    const catName = categoryOfStyle(style);
    return `${catName ? `<p class="sn-cat">${esc(catName)}${style.name_en ? ` · ${esc(style.name_en)}` : ''}</p>` : ''}<p class="sn-tagline">${esc(style.tagline || style.name || '')}</p>
      ${style.description ? `<p class="sn-desc">${esc(style.description)}</p>` : ''}
      <dl class="sn-facts">
        <div><dt>速度</dt><dd>${esc(bpm)}${bpmSmall ? `<small>${esc(bpmSmall)}</small>` : ''}</dd></div>
        <div><dt>调式</dt><dd>${esc(key.main)}${key.raw && key.raw !== key.main ? `<small>${esc(key.raw)}</small>` : ''}</dd></div>
        <div><dt>拍号</dt><dd>${esc(meters)}</dd></div>
        <div><dt>代表乐器</dt><dd>${esc(instNames.join(' · ') || '—')}</dd></div>
      </dl>
      ${style.caveat ? `<p class="sn-caveat"><b>注意</b>${esc(style.caveat)}</p>` : ''}
      <button type="button" class="sn-link" data-style-atlas="${esc(style.id)}">在图鉴里读完整故事 ${ICON.arrow}</button>`;
  }

  function renderStylePanel() {
    if (!els.styleGrid) return;
    if (!state.boot) {
      els.styleGrid.className = 'style-grid';
      if (state.bootError) {
        els.styleGrid.innerHTML = `<div class="boot-error" style="grid-column:1/-1"><strong>曲风资料没加载出来</strong><p>${esc(state.bootError)}</p><p>请确认后端已启动（在项目目录运行 <code>python app.py</code>），然后重试。</p><button type="button" class="btn btn-outline btn-sm" data-action="retry-bootstrap">重新加载</button></div>`;
      } else {
        els.styleGrid.innerHTML = Array.from({ length: 8 }, () => '<span class="sk sk-style" aria-hidden="true"></span>').join('');
      }
      if (els.categoryChips) els.categoryChips.innerHTML = '';
      if (els.styleNote) els.styleNote.innerHTML = '';
      if (els.styleHint) els.styleHint.textContent = '—';
      if (els.advancedBox) els.advancedBox.hidden = true;
      if (els.instChips) els.instChips.innerHTML = '';
      if (els.instHint) els.instHint.textContent = '—';
      if (els.instNote) { els.instNote.textContent = ''; els.instNote.classList.remove('is-warn'); }
      if (els.moodQuick) els.moodQuick.innerHTML = '';
      if (els.moodInput) {
        if (document.activeElement !== els.moodInput) els.moodInput.value = state.mood || '';
        els.moodInput.placeholder = '例如：雨夜、温暖、怀旧';
      }
      updateControls();
      return;
    }
    let style = currentStyle();
    if (!style) return;
    const withCats = hasCategories();
    const cats = withCats ? styleCategories() : [];
    if (withCats) {
      if (!state.category || !cats.some((c) => c.name === state.category)) state.category = categoryOfStyle(style);
      const list = stylesForCategory(state.category);
      if (list.length && !list.some((s) => s.id === state.styleId)) {
        state.styleId = list[0].id;
        state.instruments = defaultInstrumentsFor(state.styleId);
        ensureSelectionValid();
        style = currentStyle();
        if (!style) return;
      }
      if (els.categoryChips) {
        els.categoryChips.innerHTML = cats.map((c) => {
          const meta = CATEGORY_META[c.name] || {};
          return `<button class="cat-chip" type="button" data-category="${esc(c.name)}" aria-pressed="${c.name === state.category}" title="${esc(meta.blurb || c.name)}">${esc(c.name)}</button>`;
        }).join('');
      }
    } else if (els.categoryChips) {
      els.categoryChips.innerHTML = '';
    }

    if (withCats) {
      const list = stylesForCategory(state.category);
      els.styleGrid.className = 'substyle-list';
      els.styleGrid.innerHTML = list.map((s) => {
        const pal = paletteOf(s);
        const sub = [s.name_en || '', s.default_bpm != null ? `${s.default_bpm} BPM` : '', s.default_meter || ''].filter(Boolean).join(' · ');
        return `<button class="style-row" type="button" data-style="${esc(s.id)}" aria-pressed="${s.id === state.styleId}" title="${esc(s.tagline || s.name || '')}" style="--c1:${esc(pal[0])};--c2:${esc(pal[1])};--c3:${esc(pal[2])};--c4:${esc(pal[3])}">
          <span class="sr-bar" aria-hidden="true"></span><span class="sr-icon" aria-hidden="true">${esc(s.icon || '♪')}</span><span class="sr-text"><span class="sr-name">${esc(s.name || s.id)}</span><span class="sr-sub">${esc(sub)}</span></span><span class="sr-check" aria-hidden="true">${ICON.checkThin}</span>
        </button>`;
      }).join('');
    } else {
      const selected = state.styleId;
      els.styleGrid.className = 'style-grid';
      els.styleGrid.innerHTML = state.boot.styles.map((s) => {
        const pal = paletteOf(s);
        return `<button class="style-opt" type="button" data-style="${esc(s.id)}" aria-pressed="${s.id === selected}" title="${esc(s.tagline || s.name || '')}" style="--c1:${esc(pal[0])};--c2:${esc(pal[1])};--c3:${esc(pal[2])};--c4:${esc(pal[3])}">
          <span class="so-icon" aria-hidden="true">${esc(s.icon || '♪')}</span><span class="so-name">${esc(s.name || s.id)}</span><span class="so-check" aria-hidden="true">${ICON.checkThin}</span>
        </button>`;
      }).join('');
    }
    if (els.styleHint) els.styleHint.textContent = withCats ? `${state.boot.styles.length} 种风格 · ${cats.length} 大类` : `${state.boot.styles.length} 种风格`;
    els.styleNote.innerHTML = styleNoteHtml(style);
    renderInstruments();
    renderMoodQuick();
    if (els.moodInput) els.moodInput.placeholder = moodPlaceholder(style);
    syncRadios();
    renderAdvanced();
    updateControls();
  }

  /* ---------- v1.2：进阶设定渲染与 UI 同步 ---------- */
  function setSelectOptions(select, options, value) {
    if (!select) return;
    select.innerHTML = options.map((o) => `<option value="${esc(o.value)}"${o.value === value ? ' selected' : ''}>${esc(o.label)}</option>`).join('');
    select.value = options.some((o) => o.value === value) ? value : (options[0] ? options[0].value : '');
  }

  function renderAdvanced() {
    const box = els.advancedBox;
    if (!box) return;
    if (!state.boot || !hasAdvancedOptions() || !currentStyle()) { box.hidden = true; return; }
    box.hidden = false;
    const opts = bootOptions();
    const style = currentStyle() || {};
    const meters = styleMetersOf(style);
    if (state.mode !== 'auto' && !opts.modes.some((m) => m.id === state.mode)) state.mode = 'auto';
    if (state.key !== 'auto' && !opts.keys.includes(state.key)) state.key = 'auto';
    if (state.emotionArc !== 'auto' && !opts.emotionArcs.some((a) => a.id === state.emotionArc)) state.emotionArc = 'auto';
    if (state.meter !== 'auto' && !meters.includes(state.meter)) state.meter = 'auto';
    setSelectOptions(els.advMode, [{ value: 'auto', label: 'AI 自动（随曲风）' }].concat(opts.modes.map((m) => ({ value: m.id, label: m.name || m.id }))), state.mode);
    setSelectOptions(els.advKey, [{ value: 'auto', label: 'AI 自动' }].concat(opts.keys.map((k) => ({ value: k, label: k }))), state.key);
    setSelectOptions(els.advMeter, [{ value: 'auto', label: 'AI 自动' }].concat(meters.map((m) => ({ value: m, label: m }))), state.meter);
    setSelectOptions(els.advArc, [{ value: 'auto', label: 'AI 自动（平稳推进）' }].concat(opts.emotionArcs.map((a) => ({ value: a.id, label: a.name || a.id }))), state.emotionArc);
    syncAdvancedUI();
  }

  function updateAdvancedPreview() {
    if (!els.advPreview || !state.boot || !hasAdvancedOptions()) return;
    const opts = bootOptions();
    const style = currentStyle() || {};
    const meters = styleMetersOf(style);
    const tone = effectiveKeyInfo();
    const meter = state.meter !== 'auto' ? state.meter : (style.default_meter || meters[0] || '4/4');
    const bpm = state.bpm != null ? state.bpm : (Number(style.default_bpm) || 96);
    const arc = state.emotionArc !== 'auto' ? opts.emotionArcs.find((a) => a.id === state.emotionArc) : null;
    const steady = opts.emotionArcs.find((a) => a.id === 'steady');
    const arcName = (arc && arc.name) || (steady && steady.name) || '平稳推进';
    els.advPreview.innerHTML = `将生成：<b>${esc(tone.display)}</b> · <b>${esc(meter)}</b> 拍 · <b>${esc(String(bpm))} BPM</b> · 情绪走向 <b>${esc(arcName)}</b>`;
  }

  function syncAdvancedUI() {
    if (!els.advancedBox || els.advancedBox.hidden) return;
    const opts = bootOptions();
    const style = currentStyle() || {};
    const meters = styleMetersOf(style);
    const parsed = parseKeyLike(style.default_key);
    const defaultDisplay = keyDisplayLabel(parsed.tonic || 'D', parsed.mode || 'major');
    if (els.advMode) els.advMode.value = state.mode;
    if (els.advKey) els.advKey.value = state.key;
    if (els.advMeter) els.advMeter.value = state.meter;
    if (els.advArc) els.advArc.value = state.emotionArc;
    const modeObj = opts.modes.find((m) => m.id === state.mode);
    if (els.advModeHint) els.advModeHint.textContent = state.mode === 'auto' ? `随曲风：${defaultDisplay}` : (modeObj && modeObj.mood ? `听感：${modeObj.mood}` : '');
    if (els.advKeyHint) els.advKeyHint.textContent = state.key === 'auto' ? `随曲风主音：${parsed.tonic || '—'}` : '主音；与调式组合成最终调性';
    if (els.advMeterHint) els.advMeterHint.textContent = `本曲风可选：${meters.join(' / ')}`;
    const arcObj = opts.emotionArcs.find((a) => a.id === state.emotionArc);
    const steadyObj = opts.emotionArcs.find((a) => a.id === 'steady');
    if (els.advArcHint) {
      els.advArcHint.textContent = state.emotionArc === 'auto'
        ? (steadyObj && steadyObj.description ? steadyObj.description : '')
        : (arcObj && arcObj.description ? arcObj.description : '');
    }
    const styleBpm = Number(style.default_bpm) || 96;
    const manual = state.bpm != null;
    $$('input[name="bpmMode"]').forEach((input) => { input.checked = input.value === (manual ? 'manual' : 'auto'); });
    if (els.bpmManualRow) els.bpmManualRow.hidden = !manual;
    if (els.bpmRange) {
      els.bpmRange.disabled = !manual || !!(state.run && state.run.active);
      if (manual) els.bpmRange.value = String(state.bpm);
    }
    if (els.bpmNumber) {
      els.bpmNumber.disabled = !manual || !!(state.run && state.run.active);
      if (manual) els.bpmNumber.value = String(state.bpm);
    }
    if (els.advBpmHint) els.advBpmHint.textContent = manual ? '手动速度：50–180 BPM，完全按你设定的速度生成。' : `随曲风：${styleBpm} BPM（可切到手动，在 50–180 之间调整）`;
    const customCount = [state.mode !== 'auto', state.key !== 'auto', state.meter !== 'auto', state.emotionArc !== 'auto', state.bpm != null].filter(Boolean).length;
    if (els.advSummaryBadge) {
      els.advSummaryBadge.textContent = customCount ? `已自定义 ${customCount} 项` : 'AI 自动';
      els.advSummaryBadge.classList.toggle('is-custom', customCount > 0);
    }
    updateAdvancedPreview();
  }

  function openAdvancedBox(open) {
    if (els.advancedBox && !els.advancedBox.hidden) els.advancedBox.open = !!open;
  }

  function buildComposeParams() {
    const style = currentStyle();
    const params = {
      style_id: style ? style.id : null,
      instruments: state.instruments.slice(),
      mood: state.mood.trim(),
      duration_seconds: Number(state.duration) || 60,
      complexity: state.complexity === 'simple' ? 'simple' : 'standard',
    };
    if (hasAdvancedOptions()) {
      if (state.key && state.key !== 'auto') params.key = state.key;
      if (state.mode && state.mode !== 'auto') params.mode = state.mode;
      if (state.meter && state.meter !== 'auto') params.meter = state.meter;
      if (state.emotionArc && state.emotionArc !== 'auto') params.emotion_arc = state.emotionArc;
      if (state.bpm != null && Number.isFinite(Number(state.bpm))) params.bpm = clampBpm(state.bpm);
    }
    return params;
  }
  function hasCustomAdvanced() {
    return state.mode !== 'auto' || state.key !== 'auto' || state.meter !== 'auto' || state.emotionArc !== 'auto' || state.bpm != null;
  }

  function renderInstruments() {
    const style = currentStyle();
    if (!style || !els.instChips) return;
    const ids = styleAllowedInstruments(style);
    els.instChips.innerHTML = ids.map((id) => {
      const meta = instrumentMeta(id) || { name: id, icon: '♪', roles: [] };
      const role = primaryRole(meta);
      const on = state.instruments.includes(id);
      const titleBits = [];
      if (meta.name_en) titleBits.push(meta.name_en);
      if (Array.isArray(meta.roles) && meta.roles.length) titleBits.push(meta.roles.map((r) => ROLE_LABELS[r] || r).join('/'));
      if (meta.description) titleBits.push(meta.description);
      return `<button class="inst-chip" type="button" data-inst="${esc(id)}" aria-pressed="${on}" title="${esc(titleBits.join(' · '))}"><span class="ic-icon" aria-hidden="true">${esc(meta.icon || '♪')}</span><span>${esc(meta.name || id)}</span><span class="ic-role">${esc(ROLE_LABELS[role] || '')}</span></button>`;
    }).join('');
    const n = state.instruments.length;
    if (els.instHint) els.instHint.textContent = `已选 ${n} 件 · 建议 1–5 件`;
    let note = '编制里要含主旋律乐器（主奏）；建议选 1–5 件，给每件乐器留点呼吸的空间。';
    let warn = false;
    if (!ids.length) { note = '这个曲风暂时没有可用的乐器数据。'; warn = true; }
    else if (!hasLeadInstrument()) { note = '当前编制不含主旋律乐器，生成时会自动补上一件主奏乐器。'; warn = true; }
    else if (n > 5) { note = `已选 ${n} 件，编制偏满，可能会互相抢戏；建议精简到 5 件以内。`; warn = true; }
    if (els.instNote) { els.instNote.textContent = note; els.instNote.classList.toggle('is-warn', warn); }
  }

  function renderMoodQuick() {
    if (!els.moodQuick) return;
    const style = currentStyle();
    const words = style && Array.isArray(style.mood_words) ? style.mood_words.filter((w) => typeof w === 'string' && w) : [];
    if (!words.length) { els.moodQuick.innerHTML = ''; return; }
    const tokens = moodTokens(state.mood);
    els.moodQuick.innerHTML = words.map((w) => `<button class="mood-chip" type="button" data-mood="${esc(w)}" aria-pressed="${tokens.includes(w)}">${esc(w)}</button>`).join('');
  }

  function syncMoodChips() {
    if (!els.moodQuick) return;
    const tokens = moodTokens(state.mood);
    $$('.mood-chip', els.moodQuick).forEach((chip) => {
      chip.setAttribute('aria-pressed', String(tokens.includes(chip.dataset.mood || '')));
    });
  }

  function syncRadios() {
    $$('input[name="duration"]').forEach((input) => { input.checked = Number(input.value) === Number(state.duration); });
    $$('input[name="complexity"]').forEach((input) => { input.checked = input.value === state.complexity; });
  }

  function syncFormFromProject(project, { withAdvanced = false } = {}) {
    if (!project) return;
    const styleId = project.style && project.style.id;
    if (styleId && findStyle(styleId)) state.styleId = styleId;
    const style = currentStyle();
    state.category = categoryOfStyle(style);
    const allowed = style ? styleAllowedInstruments(style) : [];
    const projectInsts = Array.isArray(project.instruments) ? project.instruments.map((i) => (i && i.id) || i).filter((id) => typeof id === 'string') : [];
    let chosen = projectInsts.filter((id) => allowed.includes(id));
    if (!chosen.length) chosen = defaultInstrumentsFor(state.styleId);
    state.instruments = chosen;
    state.mood = typeof project.mood === 'string' ? project.mood : '';
    if (els.moodInput) els.moodInput.value = state.mood;
    const target = Number(project.target_duration || project.duration_seconds || 60);
    const opts = [30, 45, 60, 90];
    let best = 60;
    let bestDiff = Infinity;
    opts.forEach((o) => {
      const d = Math.abs(o - target);
      if (d < bestDiff) { bestDiff = d; best = o; }
    });
    state.duration = best;
    state.complexity = project.complexity === 'simple' ? 'simple' : 'standard';
    syncRadios();
    if (withAdvanced) {
      if (hasAdvancedOptions()) {
        const optionGroups = bootOptions();
        const parsed = parseKeyLike(project.key);
        const modeId = project.mode && optionGroups.modes.some((m) => m.id === project.mode)
          ? project.mode
          : (parsed.mode && optionGroups.modes.some((m) => m.id === parsed.mode) ? parsed.mode : 'auto');
        state.mode = modeId;
        const tonic = project.tonic || parsed.tonic;
        state.key = tonic && optionGroups.keys.includes(tonic) ? tonic : 'auto';
        const bpm = Number(project.bpm);
        state.bpm = Number.isFinite(bpm) && bpm >= 50 && bpm <= 180 ? Math.round(bpm) : null;
        if (state.bpm != null) state.bpmLastManual = state.bpm;
        const meters = styleMetersOf(style);
        state.meter = project.meter && meters.includes(project.meter) ? project.meter : 'auto';
        const arcId = project.emotion_arc && (project.emotion_arc.id || project.emotion_arc);
        state.emotionArc = arcId && optionGroups.emotionArcs.some((a) => a.id === arcId)
          ? arcId
          : (optionGroups.emotionArcs.some((a) => a.id === 'steady') ? 'steady' : 'auto');
      } else {
        state.mode = 'auto';
        state.key = 'auto';
        state.meter = 'auto';
        state.emotionArc = 'auto';
        state.bpm = null;
      }
      openAdvancedBox(true);
    }
  }

  function applyStyleSelection(styleId, { focus = false, silentMeter = false } = {}) {
    const style = findStyle(styleId);
    if (!style) return false;
    state.styleId = styleId;
    state.category = categoryOfStyle(style);
    state.instruments = defaultInstrumentsFor(styleId);
    ensureSelectionValid();
    const meters = styleMetersOf(style);
    if (state.meter !== 'auto' && !meters.includes(state.meter)) {
      state.meter = 'auto';
      if (!silentMeter) toast('这个曲风不支持所选拍号，已把拍号恢复为「自动」。', 'info');
    }
    renderStylePanel();
    if (focus) {
      const btn = Array.from(els.styleGrid.querySelectorAll('[data-style]')).find((b) => b.dataset.style === styleId);
      if (btn && !btn.disabled) btn.focus({ preventScroll: true });
    }
    return true;
  }

  function selectStyle(styleId, opts = {}) {
    if (!findStyle(styleId) || styleId === state.styleId) return;
    applyStyleSelection(styleId, opts);
  }

  function selectCategory(name) {
    if (!hasCategories() || name === state.category) return;
    const list = stylesForCategory(name);
    if (!list.length) return;
    state.category = name;
    const cur = currentStyle();
    if (cur && list.some((s) => s.id === cur.id)) {
      renderStylePanel();
    } else {
      applyStyleSelection(list[0].id);
    }
    const btn = Array.from(els.categoryChips ? els.categoryChips.querySelectorAll('.cat-chip') : []).find((b) => b.dataset.category === name);
    if (btn && !btn.disabled) btn.focus({ preventScroll: true });
  }

  function toggleInstrument(id) {
    const style = currentStyle();
    if (!style) return;
    if (!styleAllowedInstruments(style).includes(id)) return;
    const idx = state.instruments.indexOf(id);
    if (idx >= 0) {
      if (state.instruments.length <= 1) { toast('至少保留一件乐器，让歌有声音。', 'info'); return; }
      state.instruments.splice(idx, 1);
    } else {
      state.instruments.push(id);
    }
    renderInstruments();
    updateControls();
    const btn = Array.from(els.instChips.querySelectorAll('.inst-chip')).find((b) => b.dataset.inst === id);
    if (btn && !btn.disabled) btn.focus({ preventScroll: true });
  }

  function toggleMoodWord(word) {
    const tokens = moodTokens(state.mood);
    const idx = tokens.indexOf(word);
    if (idx >= 0) tokens.splice(idx, 1); else tokens.push(word);
    state.mood = tokens.join('、');
    if (els.moodInput) els.moodInput.value = state.mood;
    renderMoodQuick();
    const chip = Array.from(els.moodQuick.querySelectorAll('.mood-chip')).find((c) => c.dataset.mood === word);
    if (chip) chip.focus({ preventScroll: true });
  }

  function hideHero(hidden) {
    [els.hero, els.stepsBand, els.inspiration].forEach((el) => { if (el) el.hidden = !!hidden; });
    if (!hidden) renderInspirations();
  }

  /* ======================= 风格图鉴 ======================= */
  function atlasCardHtml(style, i) {
    const icon = style.icon || '♪';
    const bpmRange = Array.isArray(style.bpm_range) && style.bpm_range.length === 2 ? `${style.bpm_range[0]}–${style.bpm_range[1]}` : '';
    const bpm = bpmRange || (style.default_bpm ? String(style.default_bpm) : '—');
    const meters = Array.isArray(style.meters) && style.meters.length ? style.meters.join(' / ') : (style.default_meter || '—');
    const key = formatKey(style.default_key);
    const defaultNames = defaultInstrumentsFor(style.id).map(instrumentName);
    const repInsts = defaultNames.length ? defaultNames : (Array.isArray(style.default_instruments) ? style.default_instruments.map(instrumentName) : []);
    const focus = Array.isArray(style.focus_terms) ? style.focus_terms.filter(Boolean) : [];
    const sources = Array.isArray(style.sources)
      ? style.sources.map((s) => (typeof s === 'string' ? s : (s && (s.title || s.name || s.text)) || '')).filter(Boolean)
      : [];
    const section = (title, text) => (text ? `<section><h3>${title}</h3><p>${esc(text)}</p></section>` : '');
    const idAttr = esc(style.id);
    const lightArt = isLightColor(paletteOf(style)[0]);
    return `<article class="atlas-card" id="style-${idAttr}" aria-labelledby="style-${idAttr}-name" style="animation-delay:${Math.min(i * 45, 300)}ms">
      <div class="atlas-art${lightArt ? ' is-light' : ''}">${styleArtWork(style, i)}<span class="atlas-no">${pad2(i + 1)}</span><span class="atlas-glyph" aria-hidden="true">${esc(icon)}</span><span class="atlas-en">${esc(style.name_en || style.name || '')}</span></div>
      <div class="atlas-body">
        <div class="atlas-head"><h2 class="atlas-name" id="style-${idAttr}-name">${esc(style.name || style.id)}</h2></div>
        ${style.tagline ? `<p class="atlas-tagline">${esc(style.tagline)}</p>` : ''}
        ${style.description ? `<p class="atlas-desc">${esc(style.description)}</p>` : ''}
        <dl class="atlas-facts">
          <div><dt>速度 BPM</dt><dd>${esc(bpm)}${style.default_bpm ? `<small>默认 ${esc(String(style.default_bpm))}</small>` : ''}</dd></div>
          <div><dt>调式</dt><dd>${esc(key.main)}${key.raw && key.raw !== key.main ? `<small>${esc(key.raw)}</small>` : ''}</dd></div>
          <div><dt>拍号</dt><dd>${esc(meters)}</dd></div>
          <div class="fact-wide"><dt>代表乐器</dt><dd>${esc(repInsts.join(' · ') || '—')}</dd></div>
        </dl>
        <div class="atlas-sections">${section('来历', style.history)}${section('听感', style.sound)}${section('节奏', style.rhythm)}${section('乐器分工', style.instruments_guide)}</div>
        ${focus.length ? `<div class="atlas-terms"><span>关键词</span>${focus.map((t) => `<span class="term-chip">${esc(t)}</span>`).join('')}</div>` : ''}
        ${style.caveat ? `<aside class="atlas-caveat"><span class="cv-tag">小提醒</span><p>${esc(style.caveat)}</p></aside>` : ''}
        ${sources.length ? `<div class="atlas-sources"><span>参考来源</span><ul>${sources.map((s) => `<li>${esc(s)}</li>`).join('')}</ul></div>` : ''}
        <div class="atlas-foot"><button type="button" class="btn btn-primary" data-use-style="${idAttr}">用这个曲风创作 ${ICON.arrow}</button><span class="atlas-foot-note">默认编制：${esc(repInsts.join('、') || '已配好')}，进去还能再调</span></div>
      </div>
    </article>`;
  }

  function renderStylesView() {
    const list = els.stylesList;
    const index = els.stylesIndex;
    if (!list) return;
    if (!state.boot) {
      if (state.bootError) {
        list.innerHTML = `<div class="boot-error"><strong>曲风图鉴没能打开</strong><p>${esc(state.bootError)}</p><p>请确认后端已启动（在项目目录运行 <code>python app.py</code>），然后重试。</p><button type="button" class="btn btn-outline btn-sm" data-action="retry-bootstrap">重新加载</button></div>`;
      } else {
        list.innerHTML = '<div class="boot-banner"><span class="mini-spin" aria-hidden="true"></span>正在整理曲风图鉴……</div>';
      }
      if (index) index.innerHTML = '';
      return;
    }
    const styles = state.boot.styles;
    if (hasCategories()) {
      const cats = styleCategories();
      if (index) {
        index.innerHTML = cats.map((c, i) => {
          const meta = CATEGORY_META[c.name] || {};
          return `<button type="button" class="atlas-jump is-category" data-jump-category="${i}" title="${esc(meta.blurb || c.name)}"><i style="background:${esc(meta.color || '#bd5b35')}" aria-hidden="true"></i>${pad2(i + 1)} ${esc(c.name)}<em>${c.style_ids.length}</em></button>`;
        }).join('');
      }
      let globalIdx = 0;
      list.innerHTML = cats.map((c, i) => {
        const meta = CATEGORY_META[c.name] || {};
        const cards = c.style_ids.map((id) => findStyle(id)).filter(Boolean).map((s) => {
          const html = atlasCardHtml(s, globalIdx);
          globalIdx += 1;
          return html;
        }).join('');
        if (!cards) return '';
        return `<section class="atlas-category" id="atlas-cat-${i}" aria-labelledby="atlas-cat-${i}-title">
          <header class="atlas-cat-head">
            <span class="atlas-cat-no" aria-hidden="true">${pad2(i + 1)}</span>
            <div class="atlas-cat-info">
              <div class="atlas-cat-row"><h2 id="atlas-cat-${i}-title">${esc(c.name)}<em>${esc(meta.en || '')}</em></h2><span class="atlas-cat-count">${c.style_ids.length} 种风格</span></div>
              ${meta.blurb ? `<p class="atlas-cat-blurb">${esc(meta.blurb)}</p>` : ''}
            </div>
          </header>
          <div class="style-atlas">${cards}</div>
        </section>`;
      }).join('');
    } else {
      if (index) {
        index.innerHTML = styles.map((s, i) => {
          const pal = paletteOf(s);
          return `<button type="button" class="atlas-jump" data-jump-style="${esc(s.id)}" title="跳到 ${esc(s.name || s.id)}"><i style="background:${esc(pal[2])}" aria-hidden="true"></i>${pad2(i + 1)} ${esc(s.name || s.id)}<em>${esc(s.name_en || '')}</em></button>`;
        }).join('');
      }
      list.innerHTML = `<div class="style-atlas">${styles.map((s, i) => atlasCardHtml(s, i)).join('')}</div>`;
    }
  }

  function jumpToCategory(i) {
    const target = document.getElementById(`atlas-cat-${i}`);
    if (target) target.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  }

  function jumpToStyleCard(id) {
    const target = document.getElementById(`style-${id}`);
    if (target) target.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  }

  function useStyleFromAtlas(id) {
    if (state.run && state.run.active) {
      toast('制作人正在工作，等这首完成后再换设定吧。', 'info');
      return;
    }
    const style = findStyle(id);
    if (!style) return;
    state.category = categoryOfStyle(style);
    state.styleId = id;
    state.instruments = defaultInstrumentsFor(id);
    ensureSelectionValid();
    const meters = styleMetersOf(style);
    if (state.meter !== 'auto' && !meters.includes(state.meter)) state.meter = 'auto';
    renderStylePanel();
    navigate('studio');
    window.setTimeout(() => {
      const ws = document.getElementById('studioWorkspace');
      if (ws) ws.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
    }, 90);
    toast(`已选好「${style.name || style.id}」，写一句心情就可以开始。`, 'success');
  }

  /* ======================= 音乐小课堂 ======================= */
  function termCardHtml(t, i) {
    const name = t.name || t.id || '术语';
    const en = t.name_en || '';
    return `<article class="term-card" style="animation:fadeUp .4s ${Math.min(i * 28, 240)}ms var(--ease) both">
      <div class="term-head"><span class="term-no">${pad2(i + 1)}</span><h3 class="term-name">${esc(name)}</h3>${en ? `<span class="term-en">${esc(en)}</span>` : ''}</div>
      <p class="term-plain">${esc(t.plain || '')}</p>
      ${t.example ? `<div class="term-block is-example"><span>举个例子</span><p>${esc(t.example)}</p></div>` : ''}
      ${t.in_this_app ? `<div class="term-block is-app"><span>在 MuseSmith 里</span><p>${esc(t.in_this_app)}</p></div>` : ''}
    </article>`;
  }

  function mapRowHtml(family, i) {
    const letter = String.fromCharCode(65 + (i % 26));
    const items = Array.isArray(family.items) ? family.items.filter(Boolean) : [];
    return `<div class="map-row">
      <div class="map-family"><span class="map-letter" aria-hidden="true">${letter}</span><h3>${esc(family.family || '')}</h3></div>
      <div class="map-items">${items.map((it) => `<div class="map-item"><span class="map-item-name">${esc(it.name || '')}</span>${it.note ? `<span class="map-item-note">${esc(it.note)}</span>` : ''}</div>`).join('')}</div>
    </div>`;
  }

  function renderLearnView() {
    const grid = els.termGrid;
    const map = els.mapList;
    if (!grid || !map) return;
    const lex = state.boot ? state.boot.lexicon : null;
    if (!lex) {
      if (els.learnIntro) els.learnIntro.textContent = state.bootError ? '讲义没加载出来。' : '正在整理讲义……';
      if (state.bootError) {
        grid.innerHTML = `<div class="boot-error" style="grid-column:1/-1"><strong>音乐小课堂没能打开</strong><p>${esc(state.bootError)}</p><p>请确认后端已启动（在项目目录运行 <code>python app.py</code>），然后重试。</p><button type="button" class="btn btn-outline btn-sm" data-action="retry-bootstrap">重新加载</button></div>`;
        map.innerHTML = '';
      } else {
        grid.innerHTML = '<div class="boot-banner" style="grid-column:1/-1"><span class="mini-spin" aria-hidden="true"></span>正在整理讲义与术语卡…</div>';
        map.innerHTML = '';
      }
      if (els.termsCount) els.termsCount.textContent = '每张卡都按「人话解释 → 听个例子 → 在这里怎么用」来写。';
      return;
    }
    if (els.learnIntro) els.learnIntro.textContent = lex.intro || '音乐没那么玄。先认识几个词，再听几首歌，你就能和别人聊编曲了。';
    const terms = Array.isArray(lex.terms) ? lex.terms.filter((t) => t && (t.name || t.plain)) : [];
    if (els.termsCount) els.termsCount.textContent = `共 ${terms.length} 个词条 · 每张卡按「人话解释 → 听个例子 → 在这里怎么用」来写。`;
    grid.innerHTML = terms.length
      ? terms.map((t, i) => termCardHtml(t, i)).join('')
      : '<div class="boot-banner" style="grid-column:1/-1">讲义里的术语卡还没准备好，先去风格图鉴逛逛吧。</div>';
    const fams = Array.isArray(lex.map) ? lex.map.filter((f) => f && (f.family || (f.items && f.items.length))) : [];
    map.innerHTML = fams.length ? fams.map((f, i) => mapRowHtml(f, i)).join('') : '<div class="boot-banner">音乐地图还没准备好，稍后再来看看。</div>';
  }

  /* ======================= 时间线渲染 ======================= */
  const SECTION_LABELS = { intro: '前奏', A: 'A 段', A2: 'A′ 段', B: 'B 段', A3: 'A″ 段', outro: '尾奏' };

  function sectionLabel(id) {
    if (!id) return '';
    return SECTION_LABELS[id] || `${id}`;
  }

  function idleHtml() {
    return `<div class="desk-idle">
      <div class="desk-idle-art">${idleSvg()}</div>
      <p class="desk-idle-kicker">STANDBY · 制作台已就绪</p>
      <h3>等你的第一个念头。</h3>
      <p>在左侧选好曲风、乐器和心情，点「生成我的歌」。这里会实时出现制作人的计划、每一次工具调用、质量校验与修改记录。</p>
      <div class="idle-legend"><span><b>01</b>计划</span><span><b>02</b>作曲</span><span><b>03</b>校验</span><span><b>04</b>修正</span><span><b>05</b>渲染</span><span><b>06</b>封面</span><span><b>07</b>打包</span></div>
    </div>`;
  }

  function loadedNoteHtml(title) {
    return `<div class="loaded-note">${ICON.info}<div><b>已从作品集载入《${esc(title || '未命名作品')}》</b>。制作过程不会随作品保存，但你仍然可以在下面继续提问、修改或下载这一包文件。</div></div>`;
  }

  function setTimelineState(kind, text) {
    if (!els.timelinePanel) return;
    els.timelinePanel.classList.remove('is-idle', 'is-running', 'is-done', 'is-error', 'is-loaded');
    els.timelinePanel.classList.add(`is-${kind}`);
    els.timelinePanel.setAttribute('aria-busy', kind === 'running' ? 'true' : 'false');
    if (els.timelineStatusText) els.timelineStatusText.textContent = text;
  }

  function resetTimeline({ placeholder = 'none', loadedTitle = '' } = {}) {
    state.timeline = [];
    state.pendingTools = {};
    state.followTimeline = true;
    const body = els.timelineBody;
    if (!body) return;
    if (placeholder === 'idle') {
      body.innerHTML = idleHtml();
      setTimelineState('idle', '制作台待命');
    } else if (placeholder === 'note') {
      body.innerHTML = loadedNoteHtml(loadedTitle);
      setTimelineState('loaded', '已载入作品');
    } else {
      body.innerHTML = '';
    }
    body.scrollTop = 0;
  }

  function appendEntryEl(el) {
    const body = els.timelineBody;
    if (!body || !el) return;
    const idle = body.querySelector('.desk-idle');
    if (idle) idle.remove();
    body.appendChild(el);
    if (state.followTimeline) body.scrollTop = body.scrollHeight;
  }

  function appendRunDivider(kind, text) {
    const label = kind === 'ask' ? '问制作人' : kind === 'revision' ? '修改' : '新任务';
    const el = document.createElement('div');
    el.className = 'tl-divider';
    el.innerHTML = `<span><b>${label}</b>${esc(truncate(text || '', 48))}</span>`;
    appendEntryEl(el);
  }

  function makeErrorEntry(message) {
    const item = document.createElement('div');
    item.className = 'tl-item tl-error';
    item.innerHTML = `<div class="tl-rail"><span class="tl-dot is-fail"></span></div>
      <div class="tl-error-card">
        <div class="err-title">${ICON.alert}<span>出了点小问题</span></div>
        <p class="err-msg">${esc(message || '请稍后再试。')}</p>
        <div class="err-actions" hidden></div>
      </div>`;
    return item;
  }

  function attachErrorActions(item, html) {
    if (!item) return;
    const box = item.querySelector('.err-actions');
    if (!box) return;
    box.innerHTML = html || '';
    box.hidden = !html;
  }

  function appendPlan(ev) {
    const raw = Array.isArray(ev.steps) ? ev.steps : [];
    const steps = raw.map((s) => (typeof s === 'string' ? { label: s } : s)).filter((s) => s && (s.label || s.id));
    if (!steps.length) return;
    const mode = ev.mode === 'llm' ? '大模型规划' : ev.mode === 'local' ? '本地规划' : '制作人';
    const el = document.createElement('div');
    el.className = 'tl-item tl-plan';
    el.innerHTML = `<div class="tl-rail"><span class="tl-dot is-ink"></span></div>
      <div class="plan-card">
        <div class="plan-head"><span class="plan-label">制作计划 · ${steps.length} 步</span><span class="plan-mode">${esc(mode)}</span></div>
        <ol class="plan-steps">${steps.map((s, i) => `<li><span class="plan-no">${pad2(i + 1)}</span><span class="plan-text">${esc(s.label || s.id)}</span></li>`).join('')}</ol>
      </div>`;
    appendEntryEl(el);
  }

  function appendNarration(ev) {
    const text = ev.text || ev.message;
    if (!text) return;
    const el = document.createElement('div');
    el.className = 'tl-item tl-narration';
    el.innerHTML = `<div class="tl-rail"><span class="tl-dot is-accent"></span></div>
      <div class="narration"><span class="narration-from">制作人</span><p>${esc(text)}</p></div>`;
    appendEntryEl(el);
  }

  function renderToolMore(card) {
    const oldToggle = card.querySelector('.tool-toggle');
    const oldMore = card.querySelector('.tool-more');
    const wasOpen = oldToggle ? oldToggle.getAttribute('aria-expanded') === 'true' : false;
    if (oldToggle) oldToggle.remove();
    if (oldMore) oldMore.remove();
    const args = card._args;
    const detail = card._detail;
    const isEmptyObj = (v) => v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).length === 0;
    const hasArgs = args !== undefined && args !== null && !isEmptyObj(args);
    const hasDetail = detail !== undefined && detail !== null && !isEmptyObj(detail);
    if (!hasArgs && !hasDetail) return;
    const argsTitle = card._argsTitle || '调用参数 args';
    const detailTitle = card._detailTitle || '返回摘要 detail';
    const toggleLabel = card._toggleLabel || '查看参数与结果';
    const blocks = [];
    if (hasArgs) blocks.push(`<div><h4>${esc(argsTitle)}</h4><pre>${esc(prettyJson(args))}</pre></div>`);
    if (hasDetail) blocks.push(`<div><h4>${esc(detailTitle)}</h4><pre>${esc(prettyJson(detail))}</pre></div>`);
    const wrap = document.createElement('div');
    wrap.innerHTML = `<button type="button" class="tool-toggle" aria-expanded="${wasOpen}">${esc(toggleLabel)} ${ICON.chevron}</button><div class="tool-more"${wasOpen ? '' : ' hidden'}>${blocks.join('')}</div>`;
    while (wrap.firstChild) card.appendChild(wrap.firstChild);
  }

  function appendToolStart(ev) {
    const tool = ev.tool || 'tool';
    const label = ev.label || TOOL_LABELS[tool] || tool;
    const item = document.createElement('div');
    item.className = 'tl-item tl-tool';
    item.innerHTML = `<div class="tl-rail"><span class="tl-dot is-accent"></span></div>
      <div class="tool-card is-running" data-tool="${esc(tool)}">
        <div class="tool-top"><span class="tool-ico" aria-hidden="true"><span class="mini-spin"></span></span><span class="tool-label">${esc(label)}</span><span class="tool-name">${esc(tool)}</span><span class="tool-state">进行中</span></div>
        <p class="tool-summary">${esc(ev.summary || '正在执行…')}</p>
      </div>`;
    const card = item.querySelector('.tool-card');
    card._args = ev.args;
    card._detail = undefined;
    appendEntryEl(item);
    renderToolMore(card);
    const q = state.pendingTools[tool] || (state.pendingTools[tool] = []);
    q.push(card);
    return card;
  }

  function finishToolCard(card, ev) {
    const ok = ev.ok !== false;
    card.classList.remove('is-running');
    card.classList.add(ok ? 'is-done' : 'is-fail');
    const item = card.closest('.tl-item');
    if (item) {
      const dot = item.querySelector('.tl-dot');
      if (dot) dot.className = `tl-dot ${ok ? 'is-ok' : 'is-fail'}`;
    }
    const ico = card.querySelector('.tool-ico');
    if (ico) ico.innerHTML = ok ? ICON.check : ICON.x;
    const labelEl = card.querySelector('.tool-label');
    if (labelEl && ev.label) labelEl.textContent = ev.label;
    const stateEl = card.querySelector('.tool-state');
    if (stateEl) stateEl.textContent = ok ? '完成' : '未成功';
    const summaryEl = card.querySelector('.tool-summary');
    if (summaryEl) summaryEl.textContent = ev.summary || (ok ? '已完成' : '执行失败');
    if (ev.args !== undefined) card._args = ev.args;
    if (ev.detail !== undefined) card._detail = ev.detail;
    renderToolMore(card);
  }

  function appendToolEnd(ev, run) {
    const tool = ev.tool || 'tool';
    if (run && tool === 'revise_song' && ev.ok !== false) run.sawRevision = true;
    const q = state.pendingTools[tool] || [];
    const card = q.shift();
    if (card && card.isConnected) { finishToolCard(card, ev); return; }
    const ok = ev.ok !== false;
    const label = ev.label || TOOL_LABELS[tool] || tool;
    const item = document.createElement('div');
    item.className = 'tl-item tl-tool';
    item.innerHTML = `<div class="tl-rail"><span class="tl-dot ${ok ? 'is-ok' : 'is-fail'}"></span></div>
      <div class="tool-card ${ok ? 'is-done' : 'is-fail'}" data-tool="${esc(tool)}">
        <div class="tool-top"><span class="tool-ico" aria-hidden="true">${ok ? ICON.check : ICON.x}</span><span class="tool-label">${esc(label)}</span><span class="tool-name">${esc(tool)}</span><span class="tool-state">${ok ? '完成' : '未成功'}</span></div>
        <p class="tool-summary">${esc(ev.summary || (ok ? '已完成' : '执行失败'))}</p>
      </div>`;
    const c = item.querySelector('.tool-card');
    c._args = ev.args;
    c._detail = ev.detail;
    appendEntryEl(item);
    renderToolMore(c);
  }

  function normalizeIssue(issue) {
    if (typeof issue === 'string') return { severity: 'warning', message: issue, code: '', section: null, track: null };
    const obj = issue && typeof issue === 'object' ? issue : {};
    return {
      severity: obj.severity === 'error' ? 'error' : 'warning',
      message: obj.message || obj.code || '需要修正',
      code: obj.code || '',
      section: obj.section || null,
      track: obj.track || null,
    };
  }

  function issueHtml(issue) {
    const meta = [issue.section ? sectionLabel(issue.section) : '', issue.track ? truncate(String(issue.track), 24) : ''].filter(Boolean).join(' · ');
    return `<li class="issue"${issue.code ? ` title="${esc(issue.code)}"` : ''}><span class="issue-sev is-${issue.severity}">${issue.severity === 'error' ? '错误' : '提醒'}</span><span class="issue-msg">${esc(issue.message)}</span>${meta ? `<span class="issue-meta">${esc(meta)}</span>` : ''}</li>`;
  }

  function appendValidation(ev, run) {
    const ok = ev.ok === true;
    const issues = Array.isArray(ev.issues) ? ev.issues.map(normalizeIssue) : [];
    let attempt = Number(ev.attempt);
    if (!Number.isFinite(attempt) || attempt <= 0) attempt = (run ? (run.validationCount || 0) : 0) + 1;
    let priorFail = 0;
    if (run) {
      run.validationCount = Math.max(run.validationCount || 0, attempt);
      if (!ok) {
        run.pendingFailIssues = issues.length;
        run.failRounds = (run.failRounds || 0) + 1;
      } else {
        priorFail = run.pendingFailIssues || 0;
        run.pendingFailIssues = 0;
      }
    }
    const errors = issues.filter((i) => i.severity === 'error').length;
    let badge;
    let summary;
    let body = '';
    if (!ok) {
      badge = issues.length ? `发现 ${issues.length} 个问题` : '未通过';
      if (issues.length) {
        summary = errors
          ? `发现 ${issues.length} 个待处理问题，其中 ${errors} 个是结构性问题；制作人正在修正，修完会再检查一遍。`
          : `发现 ${issues.length} 处可以改进的地方，制作人会把它们修好，再检查一遍。`;
      } else {
        summary = '这一轮校验没有通过，制作人正在重试。';
      }
      body += `<p class="val-summary">${esc(summary)}</p>`;
      if (issues.length) body += `<ul class="issue-list">${issues.map(issueHtml).join('')}</ul>`;
    } else {
      badge = '通过';
      summary = priorFail
        ? `上一轮发现的 ${priorFail} 处问题已经处理完，复查全部通过。`
        : '所有检查项通过，没有需要修正的问题。';
      body += `<p class="val-summary">${esc(summary)}</p>`;
      body += `<div class="val-flow">${priorFail
        ? `<span class="flow-step is-warn">发现 ${priorFail} 处问题</span><span class="flow-arrow">→</span><span class="flow-step is-done">已修正</span><span class="flow-arrow">→</span><span class="flow-step is-done">通过</span>`
        : '<span class="flow-step is-done">初稿校验</span><span class="flow-arrow">→</span><span class="flow-step is-done">全部通过</span>'}</div>`;
    }
    const el = document.createElement('div');
    el.className = 'tl-item tl-validation';
    el.innerHTML = `<div class="tl-rail"><span class="tl-dot ${ok ? 'is-ok' : 'is-fail'}"></span></div>
      <div class="val-card ${ok ? 'is-pass' : 'is-fail'}">
        <div class="val-head"><span class="val-ico" aria-hidden="true">${ok ? ICON.check : ICON.warn}</span><span class="val-title">质量校验 · 第 ${attempt} 轮</span><span class="val-badge">${esc(badge)}</span></div>
        ${body}
      </div>`;
    appendEntryEl(el);
  }

  function actionLabel(a) {
    if (!a) return '';
    if (typeof a === 'string') return ACTION_LABELS[a] || a;
    if (typeof a === 'object') return ACTION_LABELS[a.type] || a.type || '';
    return '';
  }

  function appendRevision(ev, run) {
    const ok = ev.ok !== false;
    if (run && ok) run.sawRevision = true;
    const actions = Array.isArray(ev.actions) ? ev.actions : [];
    const summary = ev.summary || (ok ? '修改已应用。' : '这次修改没有生效。');
    const tags = [];
    actions.forEach((a) => {
      const label = actionLabel(a);
      if (label && !tags.includes(label)) tags.push(label);
    });
    const el = document.createElement('div');
    el.className = 'tl-item tl-revision';
    el.innerHTML = `<div class="tl-rail"><span class="tl-dot ${ok ? 'is-warn' : 'is-fail'}"></span></div>
      <div class="tl-card rev-card">
        <div class="rev-top"><span class="rev-ico" aria-hidden="true">${ICON.rev}</span><span class="rev-title">${ok ? '修改已应用' : '修改没有生效'}</span><span class="rev-state">${ok ? '已记入修订历史' : '未改动'}</span></div>
        <p class="rev-summary">${esc(summary)}</p>
        ${tags.length ? `<div class="rev-actions">${tags.map((t) => `<span class="rev-tag">${esc(t)}</span>`).join('')}</div>` : ''}
      </div>`;
    if (actions.length) {
      const card = el.querySelector('.rev-card');
      card._args = undefined;
      card._detail = actions;
      card._detailTitle = '动作明细 actions';
      card._toggleLabel = '查看动作明细';
      renderToolMore(card);
    }
    appendEntryEl(el);
  }

  function appendWarning(ev) {
    const text = ev.text || ev.message;
    if (!text) return;
    const el = document.createElement('div');
    el.className = 'tl-item tl-warning';
    el.innerHTML = `<div class="tl-rail"><span class="tl-dot is-warn"></span></div><div class="tl-note">${ICON.warn}<span>${esc(text)}</span></div>`;
    appendEntryEl(el);
  }

  function appendResultCard(message, run, isAnswer) {
    const body = renderMarkdown(message || '') || `<p>${esc(message || '（没有附加说明）')}</p>`;
    const kicker = isAnswer ? '制作人回答' : (run && run.kind === 'revision' ? '修改完成' : '交付说明');
    const el = document.createElement('div');
    el.className = 'tl-item tl-result';
    el.innerHTML = `<div class="tl-rail"><span class="tl-dot ${isAnswer ? 'is-ok' : 'is-ink'}"></span></div>
      <div class="tl-result-card${isAnswer ? ' is-answer' : ''}"><p class="tl-result-kicker">${esc(kicker)}</p><div class="md-body">${body}</div></div>`;
    appendEntryEl(el);
  }

  function appendEvent(ev, run) {
    if (!ev || typeof ev !== 'object') return;
    const type = ev.type;
    if (type === 'plan') { appendPlan(ev); return; }
    if (type === 'narration') { appendNarration(ev); return; }
    if (type === 'tool_start') { appendToolStart(ev); return; }
    if (type === 'tool_end') { appendToolEnd(ev, run); return; }
    if (type === 'validation') { appendValidation(ev, run); return; }
    if (type === 'revision') { appendRevision(ev, run); return; }
    if (type === 'warning') { appendWarning(ev); return; }
    if (type === 'knowledge') {
      if (run) { run.answerText = ev.answer || ev.message || run.answerText || ''; }
      appendResultCard(ev.answer || ev.message || '', run, true);
      return;
    }
    if (type === 'result') {
      if (run) {
        run.sawResult = true;
        run.resultProjectId = ev.project_id == null ? null : ev.project_id;
        run.resultMessage = typeof ev.message === 'string' ? ev.message : '';
        if (ev.answer) run.answerText = ev.answer;
        if (ev.message && !run.answerText) run.answerText = ev.message;
      }
      // 问制作人永远是「回答」；修改流程若最终没有改动谱面（纯知识问答 / 无法解析 / 无变化），
      // 后端的 result 也是回复而不是「修改完成」。
      const isAnswer = !!(run && (run.kind === 'ask' || (run.kind === 'revision' && !run.sawRevision)));
      appendResultCard(ev.message || ev.answer || '', run, isAnswer);
      return;
    }
    if (type === 'error') {
      if (run) { run.sawError = true; run.errorMessage = ev.message || ''; }
      const item = makeErrorEntry(ev.message || '制作过程中出了点问题。');
      appendEntryEl(item);
      if (run) run.errorEl = item;
      return;
    }
    // 未知类型安静忽略，保持向后兼容
  }

  /* ======================= 结果作品卡渲染 ======================= */
  const RESULT_TABS = [
    { id: 'package', label: '制作包' },
    { id: 'guide', label: '制作指南' },
    { id: 'score', label: '简谱与和弦' },
    { id: 'cover', label: '封面与标题' },
    { id: 'versions', label: '多版本' },
  ];

  function fileUrlFor(id, path) {
    const safePath = String(path || '').split('/').map((seg) => encodeURIComponent(seg)).join('/');
    return `/files/${encodeURIComponent(id)}/${safePath}`;
  }

  /* 按 path 去重（保留第一次出现的更友好中文标签），避免后端旧版本重复列出分轨 */
  function dedupeFiles(list) {
    const out = [];
    const seen = new Set();
    (Array.isArray(list) ? list : []).forEach((f) => {
      if (!f || !f.path || seen.has(f.path)) return;
      seen.add(f.path);
      out.push(f);
    });
    return out;
  }

  function mediaFor(detail) {
    const project = (detail && detail.project) || {};
    const id = project.id || '';
    const files = dedupeFiles(detail && detail.files);
    const ver = String(project.updated_at || project.created_at || Date.now());
    const urlFor = (path) => {
      const f = files.find((x) => x.path === path);
      const raw = localUrl(f && f.url) || fileUrlFor(id, path);
      return withQuery(raw, { v: ver });
    };
    const preview = files.find((f) => f.path === 'preview.wav');
    const audioUrl = preview ? withQuery(localUrl(preview.url) || fileUrlFor(id, 'preview.wav'), { v: ver }) : null;
    return {
      audioUrl,
      coverUrl: urlFor('cover.png'),
      zipUrl: localUrl(detail && detail.zip_url) || `/api/projects/${encodeURIComponent(id)}/package.zip`,
      ver,
    };
  }

  function registerCopy(text) {
    state.copySeq += 1;
    const id = `c${state.copySeq}`;
    state.copyStore.set(id, String(text == null ? '' : text));
    return id;
  }

  function copyBtnHtml(text) {
    const ref = registerCopy(text);
    return `<button type="button" class="copy-btn" data-copy-ref="${ref}" aria-label="复制这段文本">${ICON.copy}<span>复制</span></button>`;
  }

  function fileExt(path) {
    const base = String(path || '').split('/').pop() || '';
    const idx = base.lastIndexOf('.');
    return idx >= 0 ? base.slice(idx + 1).toLowerCase() : '';
  }

  function fileKind(path) {
    const ext = fileExt(path);
    if (['wav', 'mp3', 'ogg', 'flac', 'm4a'].includes(ext)) return 'audio';
    if (['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext)) return 'image';
    if (['mid', 'midi'].includes(ext)) return 'midi';
    if (['md', 'txt'].includes(ext)) return 'doc';
    if (ext === 'zip') return 'zip';
    return 'code';
  }

  function labelForFile(file) {
    const path = file.path || '';
    const base = path.split('/').pop() || path;
    if (file.label) return file.label;
    if (FILE_LABELS[path]) return FILE_LABELS[path];
    if (FILE_LABELS[base]) return FILE_LABELS[base];
    if (path.startsWith('tracks/')) return `分轨 MIDI · ${base.replace(/\.midi?$/i, '')}`;
    return base || '文件';
  }

  function downloadHref(file, id) {
    const raw = localUrl(file && file.url) || fileUrlFor(id, file && file.path);
    return withQuery(raw, { download: 1 });
  }

  function fileRowHtml(file, id) {
    const path = file.path || '';
    const ext = fileExt(path);
    const kind = fileKind(path);
    const label = labelForFile(file);
    const size = formatBytes(file.size);
    return `<li class="file-row">
      <span class="file-badge" data-kind="${kind}" aria-hidden="true">${esc(ext ? ext.toUpperCase().slice(0, 4) : 'FILE')}</span>
      <div class="file-info"><div class="file-label">${esc(label)}</div><div class="file-path">${esc(path)}</div></div>
      ${size ? `<span class="file-size">${esc(size)}</span>` : ''}
      <a class="file-dl" href="${esc(downloadHref(file, id))}" download aria-label="下载 ${esc(label)}">${ICON.download}</a>
    </li>`;
  }

  function zipRowHtml(cur) {
    const zip = cur.media.zipUrl;
    return `<li class="file-row is-zip">
      <span class="file-badge" data-kind="zip" aria-hidden="true">ZIP</span>
      <div class="file-info"><div class="file-label">完整制作包</div><div class="file-path">package.zip · 全部文件一次带走</div></div>
      <span class="file-size"></span>
      <a class="file-dl" href="${esc(zip)}" download aria-label="下载完整制作包 zip">${ICON.download}</a>
    </li>`;
  }

  function packagePanelHtml(cur) {
    const id = cur.project.id;
    const files = (cur.files || []).filter((f) => f && f.path && f.path !== 'package.zip');
    const rows = files.map((f) => fileRowHtml(f, id)).join('');
    const total = files.reduce((sum, f) => sum + (Number(f.size) || 0), 0);
    return `<div class="panel-head-row">
      <h3 class="panel-subtitle">制作包 <small>${files.length + 1} 个文件${total ? ` · 约 ${formatBytes(total)}` : ''}</small></h3>
      <div class="panel-tools"><a class="text-link" href="${esc(cur.media.zipUrl)}" download>${ICON.download} 下载 zip</a></div>
    </div>
    <p class="pack-note">${ICON.info}<span>先听 <b>preview.wav</b>；再把 tracks 里的分轨 MIDI 拖进 BandLab 或库乐队，跟着「制作指南」一步步换成真实乐器。也可以整包下载后慢慢挑。</span></p>
    ${files.length
      ? `<ul class="file-list">${rows}${zipRowHtml(cur)}</ul>`
      : `<div class="panel-empty"><strong>这一包文件还没生成齐</strong>可以回到制作台再生成一次，或者稍后刷新作品。</div><ul class="file-list">${zipRowHtml(cur)}</ul>`}`;
  }

  function guidePanelHtml(cur) {
    const guideFile = (cur.files || []).find((f) => f && f.path === 'guide.md');
    const has = !!(cur.guide && cur.guide.trim());
    return `<div class="panel-head-row">
      <h3 class="panel-subtitle">制作指南 <small>GUIDE</small></h3>
      ${guideFile ? `<div class="panel-tools"><a class="text-link" href="${esc(downloadHref(guideFile, cur.project.id))}" download>${ICON.download} 下载 guide.md</a></div>` : ''}
    </div>
    ${has ? `<div class="md-body">${renderMarkdown(cur.guide)}</div>` : '<div class="panel-empty"><strong>指南还在路上</strong>这次没有取到制作指南，可以重新生成一遍。</div>'}`;
  }

  function scoreGlanceHtml(project) {
    const form = Array.isArray(project.form) ? project.form : [];
    if (!form.length) return '';
    const chords = Array.isArray(project.chords) ? project.chords : [];
    const segs = form.map((s) => {
      const bars = Math.max(1, Number(s.bars) || 1);
      const energy = Number(s.energy);
      const pct = Number.isFinite(energy) ? Math.round(Math.max(0, Math.min(1, energy)) * 100) : 50;
      return `<div class="form-seg" style="--bars:${bars};--e:${pct}%" title="${esc(s.description || s.name || '')}">
        <span class="form-seg-name">${esc(s.name || s.id || '')}</span>
        <span class="form-seg-bars">${bars} 小节 · 能量 ${pct}%</span>
        <span class="form-energy" aria-hidden="true"><i></i></span>
      </div>`;
    }).join('');
    let groups = '';
    if (chords.length) {
      const byBar = new Map();
      chords.forEach((c) => {
        if (c && Number.isFinite(Number(c.bar))) byBar.set(Number(c.bar), c.symbol || c.name || '');
      });
      const parts = [];
      form.forEach((s) => {
        const start = Number(s.start_bar);
        const bars = Number(s.bars) || 0;
        if (!Number.isFinite(start) || !bars) return;
        const pills = [];
        for (let b = start; b < start + bars; b++) {
          const sym = byBar.get(b);
          if (sym) pills.push(`<span class="chord-pill">${esc(sym)}</span>`);
        }
        if (pills.length) parts.push(`<div class="chord-group"><span class="chord-group-label">${esc(s.name || s.id || '')}</span>${pills.join('')}</div>`);
      });
      if (parts.length) groups = `<div class="chord-groups">${parts.join('')}</div>`;
    }
    const key = formatKey(project.key);
    const keyText = projectKeyDisplay(project);
    return `<div class="score-glance" aria-label="曲式与和弦速览">
      <div class="glance-label"><span>曲式速览 · 能量曲线</span><em>${esc(keyText)} · ${esc(project.meter || '')} · ${esc(String(project.bpm != null ? project.bpm : '—'))} BPM</em></div>
      <div class="form-strip">${segs}</div>
      ${groups}
    </div>`;
  }

  function coverPanelHtml(cur) {
    const p = cur.project || {};
    const cover = p.cover && typeof p.cover === 'object' ? p.cover : {};
    const suno = p.suno && typeof p.suno === 'object' ? p.suno : {};
    const title = p.title || '未命名作品';
    const opts = [];
    if (title) opts.push(title);
    (Array.isArray(p.title_options) ? p.title_options : []).forEach((t) => {
      if (typeof t === 'string' && t && !opts.includes(t)) opts.push(t);
    });
    const titleButtons = opts.map((t) => {
      const curTitle = t === title;
      return `<button type="button" class="title-opt${curTitle ? ' is-current' : ''}" data-title-option="${esc(t)}"${curTitle ? ' disabled aria-current="true"' : ''}><span>${esc(t)}</span><span class="to-state">${curTitle ? `${ICON.checkThin} 当前` : `换成这个 ${ICON.arrow}`}</span></button>`;
    }).join('');
    const style = findStyle(p.style && p.style.id);
    const palette = Array.isArray(cover.palette) && cover.palette.length ? cover.palette : paletteOf(style || {});
    const swatches = palette.map((c) => `<span class="palette-swatch" style="background:${esc(c)}" title="${esc(c)}"></span>`).join('');
    const facts = [];
    if (cover.scene) facts.push(`<div><dt>画面</dt><dd>${esc(cover.scene)}</dd></div>`);
    if (cover.tagline) facts.push(`<div><dt>题记</dt><dd>${esc(cover.tagline)}</dd></div>`);
    facts.push(`<div><dt>色板</dt><dd><span class="palette-row">${swatches}</span></dd></div>`);
    const coverPrompt = typeof cover.prompt === 'string' ? cover.prompt : '';
    const sunoParts = [];
    const addPrompt = (label, text) => {
      if (!text) return;
      sunoParts.push(`<div class="prompt-block"><div class="prompt-head"><h3>${esc(label)}</h3>${copyBtnHtml(text)}</div><pre class="prompt-text">${esc(text)}</pre></div>`);
    };
    addPrompt('风格提示词 Style', suno.style_prompt || '');
    addPrompt('歌词 Lyrics', suno.lyrics || '');
    addPrompt('排除项 Exclude', suno.exclude || '');
    return `<div class="cover-tab">
      <div class="cover-preview">
        <img id="coverTabImg" alt="${esc(title)} 的封面预览" loading="lazy">
        <div class="cover-preview-fallback" id="coverTabFallback" hidden><span>${esc(title)}</span></div>
      </div>
      <div class="cover-info">
        <div class="cover-block">
          <h3>标题备选</h3>
          <p class="cover-hint">点一下，让制作人把标题换成它；封面、文件名与制作包都会一起更新。</p>
          <div class="title-opts">${titleButtons || '<div class="panel-empty" style="padding:12px 0">这次没有标题备选。</div>'}</div>
        </div>
        <dl class="cover-facts">${facts.join('')}</dl>
        ${coverPrompt ? `<div class="prompt-block"><div class="prompt-head"><h3>封面提示词 Cover prompt</h3>${copyBtnHtml(coverPrompt)}</div><pre class="prompt-text">${esc(coverPrompt)}</pre></div>` : ''}
      </div>
    </div>
    <div class="suno-block">
      <h3>Suno AI 提示词 <span style="font-weight:400;color:var(--text-mute);font-family:Georgia,serif;font-style:italic;margin-left:4px">让 AI 唱出来</span></h3>
      ${sunoParts.length ? sunoParts.join('') : '<div class="panel-empty" style="padding:12px 6px">这次没有生成 Suno 提示词。</div>'}
    </div>`;
  }

  function metaHtml(project) {
    const styleName = (project.style && project.style.name) || '—';
    const styleEn = (project.style && project.style.name_en) || '';
    const styleCat = (project.style && project.style.category) || (project.style && findStyle(project.style.id) && findStyle(project.style.id).category) || '';
    const styleSmall = [styleCat, styleEn].filter(Boolean).join(' · ');
    const keyDisplay = projectKeyDisplay(project);
    const keyRaw = typeof project.key === 'string' ? project.key.trim() : '';
    const bpm = project.bpm != null ? String(project.bpm) : '—';
    const meter = project.meter || '—';
    const dur = Number(project.duration_seconds) || Number(project.target_duration) || 0;
    const target = Number(project.target_duration) || 0;
    const mood = typeof project.mood === 'string' ? project.mood.trim() : '';
    const arcObj = project.emotion_arc && typeof project.emotion_arc === 'object' ? project.emotion_arc : null;
    const arcName = arcObj ? (arcObj.name || arcObj.id || '') : (typeof project.emotion_arc === 'string' ? project.emotion_arc : '');
    const insts = Array.isArray(project.instruments) ? project.instruments.filter(Boolean) : [];
    const instParts = insts.map((it) => {
      const meta = instrumentMeta(it.id) || {};
      const role = ROLE_LABELS[it.role] || ROLE_LABELS[primaryRole(meta)] || '';
      return `<span>${esc(it.icon || meta.icon || '♪')} ${esc(it.name || meta.name || it.id || '')}${role ? `<span class="mi-role">${role}</span>` : ''}</span>`;
    });
    const durSmall = target && dur && Math.abs(target - dur) > 1 ? `目标 ${target} 秒` : '';
    return `<dl class="meta-grid">
      <div class="meta-item"><dt class="meta-k">曲风</dt><dd class="meta-v">${esc(styleName)}${styleSmall ? `<small>${esc(styleSmall)}</small>` : ''}</dd></div>
      <div class="meta-item"><dt class="meta-k">情绪</dt><dd class="meta-v">${mood ? esc(mood) : '未指定'}</dd></div>
      <div class="meta-item"><dt class="meta-k">速度</dt><dd class="meta-v">${esc(bpm)} BPM</dd></div>
      <div class="meta-item"><dt class="meta-k">调式</dt><dd class="meta-v">${esc(keyDisplay)}${keyRaw && keyRaw !== keyDisplay ? `<small>${esc(keyRaw)}</small>` : ''}</dd></div>
      <div class="meta-item"><dt class="meta-k">拍号</dt><dd class="meta-v">${esc(meter)}</dd></div>
      <div class="meta-item"><dt class="meta-k">时长</dt><dd class="meta-v">${dur ? `约 ${formatDuration(dur)}` : '—'}${durSmall ? `<small>${esc(durSmall)}</small>` : ''}</dd></div>
      ${arcName ? `<div class="meta-item meta-wide"><dt class="meta-k">情绪走向</dt><dd class="meta-v">${esc(arcName)}</dd></div>` : ''}
      <div class="meta-item meta-wide"><dt class="meta-k">乐器</dt><dd class="meta-v meta-insts">${instParts.join('') || '—'}</dd></div>
    </dl>`;
  }

  function reviseChipsFor(project) {
    const style = findStyle(project && project.style && project.style.id) || currentStyle();
    const allowed = style ? styleAllowedInstruments(style) : [];
    const projectInsts = Array.isArray(project.instruments) ? project.instruments.map((i) => (i && i.id) || i).filter((id) => typeof id === 'string') : [];
    const leadTrack = (Array.isArray(project.tracks) ? project.tracks : []).find((t) => t && t.role === 'lead');
    const leadId = leadTrack ? leadTrack.instrument_id : projectInsts.find((id) => {
      const m = instrumentMeta(id);
      return !!(m && Array.isArray(m.roles) && m.roles.includes('lead'));
    });
    let addLabel = null;
    let swapLabel = null;
    if (allowed.includes('fiddle') && instrumentMeta('fiddle')) {
      addLabel = '加一把小提琴';
      swapLabel = '换成小提琴主奏';
    } else {
      const candidates = allowed.filter((id) => {
        const m = instrumentMeta(id);
        return !!(m && Array.isArray(m.roles) && m.roles.includes('lead') && id !== leadId);
      });
      const target = candidates.find((id) => !projectInsts.includes(id)) || candidates[0];
      if (target) {
        const nm = instrumentMeta(target).name || target;
        addLabel = `加一件${nm}`;
        swapLabel = `换成${nm}主奏`;
      }
    }
    const chips = ['B 段更活泼', '节奏快一点'];
    if (addLabel) chips.push(addLabel);
    if (swapLabel) chips.push(swapLabel);
    chips.push('重新生成 B 段', '换一个标题');
    return chips;
  }

  function resultCardHtml(cur) {
    const p = cur.project || {};
    const id = p.id || '';
    const rev = p.revision && typeof p.revision === 'object' ? p.revision : {};
    const revCount = Number(rev.count) || 0;
    const history = Array.isArray(rev.history) ? rev.history : [];
    const lastRev = revCount ? (history[history.length - 1] && history[history.length - 1].summary) || '' : '';
    const cover = p.cover && typeof p.cover === 'object' ? p.cover : {};
    const title = p.title || '未命名作品';
    const tagline = cover.tagline || '';
    const durSec = Number(p.duration_seconds) || Number(p.target_duration) || 0;
    const chips = reviseChipsFor(p);
    const activeTab = RESULT_TABS.some((t) => t.id === state.tab) ? state.tab : 'package';
    const panels = {
      package: packagePanelHtml(cur),
      guide: guidePanelHtml(cur),
      score: `<div class="panel-head-row"><h3 class="panel-subtitle">简谱与和弦 <small>SCORE</small></h3>${(cur.files || []).some((f) => f && f.path === 'score.md') ? `<div class="panel-tools"><a class="text-link" href="${esc(downloadHref(cur.files.find((f) => f.path === 'score.md'), id))}" download>${ICON.download} 下载 score.md</a></div>` : ''}</div>${scoreGlanceHtml(p)}${cur.score && cur.score.trim() ? `<div class="md-body">${renderMarkdown(cur.score)}</div>` : '<div class="panel-empty"><strong>简谱还在路上</strong>这次没有取到简谱与和弦，可以重新生成一遍。</div>'}`,
      cover: coverPanelHtml(cur),
      versions: versionsPanelHtml(),
    };
    return `<article class="result-card" id="resultCard" aria-labelledby="resultTitle">
      <div class="result-hero">
        <div class="result-cover-wrap">
          <span class="sleeve-disc" aria-hidden="true"></span>
          <div class="sleeve">
            <div class="sleeve-cover">
              <div class="cover-loading" id="coverLoading" aria-hidden="true"><span class="mini-spin"></span></div>
              <img id="coverImg" alt="${esc(title)} 的专辑封面" decoding="async">
              <div class="sleeve-fallback" id="coverFallback" hidden><span>${esc(title)}</span><small>MUSESMITH · ${catalogNo(id)}</small></div>
            </div>
            <div class="sleeve-tag"><span>MUSESMITH RECORDS</span><span>${esc((p.style && p.style.name_en) || 'SINGLE')}</span></div>
          </div>
        </div>
        <div class="result-main">
          <div class="result-kicker-row">
            <p class="kicker"><span class="kicker-line" aria-hidden="true"></span>单曲制作包 · No. ${catalogNo(id)}</p>
            ${revCount > 0 ? `<span class="result-rev"${lastRev ? ` title="${esc(lastRev)}"` : ''}>${ICON.rev} 已修订 ${revCount} 次</span>` : ''}
          </div>
          <h2 class="result-title" id="resultTitle">${esc(title)}</h2>
          <p class="result-tagline">${esc(tagline)}</p>
          ${metaHtml(p)}
          <div class="player is-loading" id="player" data-state="loading">
            <button class="play-btn" id="playBtn" type="button" aria-label="播放试听" title="播放 / 暂停试听">${ICON.play}${ICON.pause}</button>
            <div class="player-main">
              <div class="player-top"><span class="player-name">试听小样 <small>preview.wav</small></span><span class="player-time" id="playerTime">0:00 / ${formatTime(durSec)}</span></div>
              <div class="player-track"><div class="wave" id="wave" aria-hidden="true"></div><input class="seek" id="seek" type="range" min="0" max="1000" step="1" value="0" aria-label="试听进度"></div>
              <p class="player-msg" id="playerMsg"></p>
            </div>
            <audio id="audioEl" preload="metadata"></audio>
          </div>
          <div class="result-actions">
            <a class="btn btn-primary" id="zipBtn" href="${esc(cur.media.zipUrl)}" download>下载完整制作包 <span class="btn-ext">ZIP</span></a>
            <button class="btn btn-outline" type="button" id="openArrangeBtn" title="进入编曲台：分轨试听、静音/独奏/音量、看谱与写谱">${ICON.arrange} 打开编曲台</button>
            <button class="btn btn-outline" type="button" id="focusRevise">${ICON.pen} 继续修改</button>
            <button class="btn btn-ghost btn-ghost-line" type="button" id="againBtn">${ICON.plus} 再做一首</button>
          </div>
        </div>
      </div>
      <div class="result-tabs">
        <div class="tabs" role="tablist" aria-label="作品内容">
          ${RESULT_TABS.map((t) => `<button class="tab" type="button" role="tab" id="tab-${t.id}" aria-selected="${t.id === activeTab}" aria-controls="panel-${t.id}" tabindex="${t.id === activeTab ? '0' : '-1'}" data-tab="${t.id}">${esc(t.label)}${t.id === 'package' ? `<span class="tab-count">${(cur.files || []).length + 1}</span>` : ''}</button>`).join('')}
        </div>
        ${RESULT_TABS.map((t) => `<section class="tab-panel" id="panel-${t.id}" role="tabpanel" aria-labelledby="tab-${t.id}" tabindex="0"${t.id === activeTab ? '' : ' hidden'}>${panels[t.id] || ''}</section>`).join('')}
      </div>
      <section class="revise-box" id="reviseBox" aria-labelledby="reviseTitle">
        <div class="revise-head">
          <div><p class="panel-kicker">继续打磨 <i>/</i> REVISE</p><h3 id="reviseTitle">想改哪里？直接说。</h3></div>
          <p class="revise-tip">只改你提到的地方，其余保持原样；改完会自动重新试听、更新封面并重新打包。</p>
        </div>
        <form class="revise-form" id="reviseForm" autocomplete="off">
          <label class="sr-only" for="reviseInput">修改指令</label>
          <input class="text-input" id="reviseInput" type="text" maxlength="300" placeholder="例如：B 段更活泼，加一把小提琴" autocomplete="off">
          <button class="btn btn-ink" id="reviseSend" type="submit"><span class="btn-spinner" aria-hidden="true"></span><span class="btn-label">交给制作人</span>${ICON.arrow}</button>
        </form>
        <div class="revise-chips" id="reviseChips">${chips.map((c) => `<button type="button" class="chip-action" data-revise="${esc(c)}">${esc(c)}</button>`).join('')}</div>
        <p class="revise-examples">也可以试试：「把竖琴换成钢琴」「节奏慢一点」「情绪改成夏夜、微醺」「A 段再温柔些」。</p>
      </section>
    </article>`;
  }

  /* ======================= 多版本（v1.2） ======================= */
  function versionsKey(project) {
    if (!project || !project.id) return '';
    return `${project.id}@${project.updated_at || project.created_at || ''}`;
  }

  function freshVersions(key) {
    return { key, loaded: false, stale: false, versions: null, generatedAt: null, loading: false, mode: null, error: null, errorKind: null };
  }

  function pauseVersionAudios() {
    if (!els.resultArea) return;
    $$('.version-audio', els.resultArea).forEach((a) => { try { a.pause(); } catch (err) { /* ignore */ } });
  }

  function versionCardHtml(entry, idx) {
    const v = entry && typeof entry === 'object' ? entry : {};
    const id = String(v.id || `v${idx}`);
    const name = v.name || VERSION_NAMES[id] || '版本';
    const url = localUrl(v.url);
    const available = v.available !== false && !!url;
    const dur = Number(v.duration_seconds);
    const desc = typeof v.description === 'string' ? v.description : '';
    let body = '';
    if (available) {
      body += `<audio class="version-audio" controls preload="none" src="${esc(url)}" aria-label="试听 ${esc(name)}"></audio>`;
      body += `<div class="version-actions"><a class="btn btn-outline btn-sm" href="${esc(withQuery(url, { download: 1 }))}" download>${ICON.download} 下载 WAV</a>${id === 'full' ? '<span class="version-tag">与上方主试听相同</span>' : ''}</div>`;
      const mids = Array.isArray(v.midi_files) ? v.midi_files.filter((m) => m && localUrl(m.url)) : [];
      if (mids.length) {
        body += `<div class="version-midi"><span>附分轨 MIDI</span>${mids.slice(0, 8).map((m) => {
          const mu = localUrl(m.url);
          const base = String(m.path || mu).split('/').pop() || 'MIDI';
          return `<a href="${esc(withQuery(mu, { download: 1 }))}" download title="${esc(m.path || base)}">${esc(base)}</a>`;
        }).join('')}</div>`;
      }
    } else {
      body += `<div class="version-unavailable">${ICON.info}<span>${esc(v.reason || '这一版暂时不可用（这首曲子没有对应的音轨）。')}</span></div>`;
    }
    return `<article class="version-card${id === 'full' ? ' is-full' : ''}" data-version-id="${esc(id)}">
      <div class="version-top"><h4 class="version-name"><span class="v-idx">${pad2(idx + 1)}</span>${esc(name)}</h4>${dur ? `<span class="version-dur">${esc(formatDuration(dur))}</span>` : ''}</div>
      ${desc ? `<p class="version-desc">${esc(desc)}</p>` : ''}
      ${body}
    </article>`;
  }

  function versionsPanelHtml() {
    const cur = state.current;
    if (!cur || !cur.project) return '';
    const key = versionsKey(cur.project);
    const v = state.versions && state.versions.key === key ? state.versions : freshVersions(key);
    const generating = !!(v.loading && v.mode === 'generating');
    const loading = !!(v.loading && v.mode !== 'generating');
    const hasVersions = Array.isArray(v.versions) && v.versions.length > 0;
    let body = '';
    if (v.error) {
      body += `<div class="versions-error" role="alert">${ICON.alert}<span>${esc(v.error)}</span><button type="button" class="text-link" data-action="versions-retry">再试一次</button></div>`;
    }
    if (generating) {
      body += `<div class="versions-loading" role="status"><span class="mini-spin" aria-hidden="true"></span><div><strong>正在生成 5 个版本…</strong><p>完整版、精简版、纯伴奏、无鼓版、高潮切片，一次做好。通常需要 5–20 秒，请稍候。</p></div></div><div class="versions-grid">${Array.from({ length: 4 }, () => '<div class="sk version-skeleton" aria-hidden="true"></div>').join('')}</div>`;
    } else if (loading) {
      body += `<div class="versions-loading" role="status"><span class="mini-spin" aria-hidden="true"></span><div><strong>正在看看有没有现成的版本…</strong><p>马上就好。</p></div></div>`;
    } else if (hasVersions) {
      const okCount = v.versions.filter((x) => x && x.available !== false).length;
      const when = v.generatedAt ? formatDateTime(v.generatedAt) : '';
      body += `<div class="versions-meta">共 ${v.versions.length} 个版本 · ${okCount} 个可试听${when ? ` · 生成于 ${esc(when)}` : ''}${v.stale ? ' · 作品已更新，可重新生成' : ''}</div><div class="versions-grid">${v.versions.map((entry, i) => versionCardHtml(entry, i)).join('')}</div>`;
    } else if (v.loaded) {
      body += v.stale
        ? '<div class="versions-empty"><strong>作品刚刚更新过</strong>之前生成的多版本已经对不上新版本了；重新生成一次，就能听到新音频的 5 个版本。</div>'
        : '<div class="versions-empty"><strong>还没有生成过多版本</strong>点右上角「生成多版本」，制作人会基于这首歌做出 5 个版本：完整版、精简版、纯伴奏、无鼓版、高潮切片。同一首曲子，让耳朵先替你做决定。</div>';
    } else {
      body += '<div class="versions-loading"><span class="mini-spin" aria-hidden="true"></span><div><strong>正在准备多版本…</strong></div></div>';
    }
    return `<div class="panel-head-row">
      <h3 class="panel-subtitle">多版本 <small>VERSIONS</small></h3>
      <div class="panel-tools"><button class="btn btn-primary btn-sm${v.loading ? ' is-loading' : ''}" id="versionsGenerateBtn" type="button"${v.loading ? ' disabled' : ''}><span class="btn-spinner" aria-hidden="true"></span><span class="btn-label">${generating ? '正在生成…' : (hasVersions ? '重新生成多版本' : '生成多版本')}</span></button></div>
    </div>
    <p class="versions-intro">${ICON.info}<span>同一首曲子的多个版本：<b>完整版、精简版、纯伴奏、无鼓版、高潮切片</b>。试听后挑一个最合心意的，下载 WAV 带走；作品修改或手写编辑后，旧版本会自动失效，重新生成即可。</span></p>
    ${body}`;
  }

  function renderVersionsPanel() {
    const panel = document.getElementById('panel-versions');
    if (panel) panel.innerHTML = versionsPanelHtml();
  }

  function ensureVersionsLoaded() {
    const cur = state.current;
    if (!cur || !cur.project) return;
    const key = versionsKey(cur.project);
    if (!state.versions || state.versions.key !== key) state.versions = freshVersions(key);
    const v = state.versions;
    if (v.loading || v.loaded) return;
    loadVersions();
  }

  async function loadVersions() {
    const cur = state.current;
    if (!cur || !cur.project) return;
    const id = cur.project.id;
    const key = versionsKey(cur.project);
    if (!state.versions || state.versions.key !== key) state.versions = freshVersions(key);
    const v = state.versions;
    if (v.loading) return;
    v.loading = true;
    v.mode = 'loading';
    v.error = null;
    v.errorKind = null;
    renderVersionsPanel();
    try {
      const res = await api(`/api/projects/${encodeURIComponent(id)}/variants`, { timeout: 30000 });
      if (versionsKey(state.current && state.current.project) !== key) return;
      v.versions = Array.isArray(res.versions) ? res.versions : [];
      v.stale = !!res.stale;
      v.generatedAt = res.generated_at || null;
      v.loaded = true;
      v.loading = false;
      v.mode = null;
      v.error = null;
      renderVersionsPanel();
    } catch (err) {
      if (versionsKey(state.current && state.current.project) !== key) return;
      v.loading = false;
      v.mode = null;
      v.errorKind = 'load';
      v.error = `查看多版本时出了点问题：${(err && err.message) || '请稍后再试。'}`;
      renderVersionsPanel();
    }
  }

  async function generateVersions() {
    const cur = state.current;
    if (!cur || !cur.project) return;
    const id = cur.project.id;
    const key = versionsKey(cur.project);
    if (!state.versions || state.versions.key !== key) state.versions = freshVersions(key);
    const v = state.versions;
    if (v.loading) return;
    v.loading = true;
    v.mode = 'generating';
    v.error = null;
    v.errorKind = null;
    renderVersionsPanel();
    try {
      const res = await api(`/api/projects/${encodeURIComponent(id)}/variants`, { method: 'POST', body: {}, timeout: 200000 });
      if (versionsKey(state.current && state.current.project) !== key) return;
      v.versions = Array.isArray(res.versions) ? res.versions : [];
      v.generatedAt = res.generated_at || null;
      v.loaded = true;
      v.stale = false;
      v.loading = false;
      v.mode = null;
      v.error = null;
      renderVersionsPanel();
      const okCount = v.versions.filter((x) => x && x.available !== false).length;
      toast(`多版本已生成：${okCount} 个版本可以试听。`, 'success');
    } catch (err) {
      if (versionsKey(state.current && state.current.project) !== key) return;
      v.loading = false;
      v.mode = null;
      v.errorKind = 'generate';
      v.error = `生成多版本失败：${(err && err.message) || '请稍后再试。'}`;
      renderVersionsPanel();
      toast('生成多版本失败，请稍后再试一次。', 'error');
    }
  }

  function retryVersions() {
    const v = state.versions;
    if (!v) { loadVersions(); return; }
    if (v.errorKind === 'generate') { v.error = null; generateVersions(); }
    else { v.error = null; v.errorKind = null; v.loaded = false; loadVersions(); }
  }

  function selectTab(tab) {
    if (!RESULT_TABS.some((t) => t.id === tab)) return;
    state.tab = tab;
    const area = els.resultArea;
    if (!area) return;
    if (tab !== 'versions') pauseVersionAudios();
    $$('.tabs .tab', area).forEach((btn) => {
      const on = btn.dataset.tab === tab;
      btn.setAttribute('aria-selected', String(on));
      btn.tabIndex = on ? 0 : -1;
    });
    $$('.tab-panel', area).forEach((panel) => { panel.hidden = panel.id !== `panel-${tab}`; });
    if (tab === 'versions') ensureVersionsLoaded();
  }

  function renderResult() {
    const area = els.resultArea;
    if (!area) return;
    stopAudio();
    pauseVersionAudios();
    state.audioRetry = 0;
    const cur = state.current;
    if (!cur || !cur.project) {
      area.innerHTML = '';
      state.versions = null;
      return;
    }
    if (!cur.media) cur.media = mediaFor({ project: cur.project, files: cur.files, zip_url: cur.zip_url });
    if (!RESULT_TABS.some((t) => t.id === state.tab)) state.tab = 'package';
    // 多版本缓存按 工程 id + updated_at 失效：作品修改/手写编辑/重新载入后自动重置
    const vKey = versionsKey(cur.project);
    if (!state.versions || state.versions.key !== vKey) state.versions = freshVersions(vKey);
    state.copyStore = new Map();
    state.copySeq = 0;
    area.innerHTML = resultCardHtml(cur);
    const media = cur.media;
    const img = document.getElementById('coverImg');
    const fb = document.getElementById('coverFallback');
    const loading = document.getElementById('coverLoading');
    if (img) {
      img.addEventListener('load', () => {
        img.classList.add('is-loaded');
        if (loading) loading.remove();
      });
      img.addEventListener('error', () => {
        if (loading) loading.remove();
        if (fb) fb.hidden = false;
        img.style.display = 'none';
      });
      img.src = media.coverUrl;
    }
    const tabImg = document.getElementById('coverTabImg');
    const tabFb = document.getElementById('coverTabFallback');
    if (tabImg) {
      tabImg.addEventListener('error', () => {
        tabImg.style.display = 'none';
        if (tabFb) tabFb.hidden = false;
      });
      tabImg.src = media.coverUrl;
    }
    initPlayer();
    updateControls();
    if (state.tab === 'versions') ensureVersionsLoaded();
  }

  /* ======================= 音频播放器 ======================= */
  function hashSeed(str) {
    let h = 2166136261;
    const s = String(str || 'muse');
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function buildWave(container, seedStr) {
    if (!container) return [];
    const total = 44;
    const rnd = mulberry32(hashSeed(seedStr));
    const bars = [];
    container.innerHTML = '';
    for (let i = 0; i < total; i++) {
      const env = Math.pow(Math.sin(((i + 0.5) / total) * Math.PI), 0.55);
      const h = Math.round(14 + env * (36 + 36 * rnd()) + rnd() * 8);
      const bar = document.createElement('i');
      bar.style.setProperty('--h', String(Math.min(98, Math.max(12, h))));
      bar.setAttribute('aria-hidden', 'true');
      container.appendChild(bar);
      bars.push(bar);
    }
    return bars;
  }

  function stopAudio() {
    const a = state.audio;
    if (a) {
      a.torn = true;
      if (a.loadTimer) window.clearTimeout(a.loadTimer);
      if (a.el) { try { a.el.pause(); } catch (err) { /* ignore */ } }
      const card = document.getElementById('resultCard');
      if (card) card.classList.remove('is-playing');
    }
    state.audio = null;
  }

  function initPlayer() {
    stopAudio();
    const player = document.getElementById('player');
    if (!player) return;
    const card = document.getElementById('resultCard');
    const oldAudio = document.getElementById('audioEl');
    let audio = oldAudio;
    if (oldAudio) {
      audio = oldAudio.cloneNode(false);
      oldAudio.replaceWith(audio);
    }
    const playBtn = document.getElementById('playBtn');
    const seek = document.getElementById('seek');
    const timeEl = document.getElementById('playerTime');
    const msgEl = document.getElementById('playerMsg');
    const cur = state.current;
    if (!cur || !audio || !playBtn || !seek || !timeEl) return;
    const audioUrl = cur.media ? cur.media.audioUrl : null;
    const fallbackDur = Number(cur.project && cur.project.duration_seconds) || Number(cur.project && cur.project.target_duration) || 0;
    const waveBars = buildWave(player.querySelector('#wave'), (cur.project && cur.project.id) || 'muse');
    const ctx = { el: audio, player, playBtn, seek, timeEl, msgEl, card, waveBars, duration: fallbackDur, loading: true, torn: false, loadTimer: null, error: false };
    state.audio = ctx;
    const setWave = (ratio) => {
      const r = Math.max(0, Math.min(1, ratio || 0));
      waveBars.forEach((bar, i) => bar.classList.toggle('is-on', (i + 0.5) / waveBars.length <= r));
    };
    const showError = (message) => {
      if (ctx.torn) return;
      ctx.loading = false;
      ctx.error = true;
      if (ctx.loadTimer) { window.clearTimeout(ctx.loadTimer); ctx.loadTimer = null; }
      player.classList.remove('is-loading', 'is-playing');
      if (card) card.classList.remove('is-playing');
      player.classList.add('is-error');
      player.dataset.state = 'error';
      playBtn.disabled = true;
      seek.disabled = true;
      if (msgEl) msgEl.innerHTML = `${esc(message)} ${audioUrl ? '<button type="button" class="text-link" data-action="retry-audio">重试</button>' : ''}`;
      timeEl.textContent = `0:00 / ${formatTime(ctx.duration || fallbackDur)}`;
    };
    const safeDuration = () => {
      const d = audio.duration;
      if (Number.isFinite(d) && d > 0) ctx.duration = d;
      return ctx.duration || fallbackDur || 0;
    };
    const onProgress = () => {
      if (ctx.torn) return;
      const dur = ctx.duration || fallbackDur || 0;
      const curT = Math.min(audio.currentTime || 0, dur || 0);
      const ratio = dur > 0 ? curT / dur : 0;
      seek.value = String(Math.round(ratio * 1000));
      seek.setAttribute('aria-valuetext', `${formatTime(curT)}，共 ${formatTime(dur)}`);
      setWave(ratio);
      timeEl.textContent = `${formatTime(curT)} / ${formatTime(dur)}`;
    };
    const onReady = () => {
      if (ctx.torn) return;
      ctx.loading = false;
      if (ctx.loadTimer) { window.clearTimeout(ctx.loadTimer); ctx.loadTimer = null; }
      player.classList.remove('is-loading');
      player.dataset.state = 'ready';
      safeDuration();
      onProgress();
    };
    audio.addEventListener('loadedmetadata', onReady);
    audio.addEventListener('durationchange', () => { if (!ctx.torn) { safeDuration(); onProgress(); } });
    audio.addEventListener('canplay', onReady);
    audio.addEventListener('loadeddata', onReady);
    audio.addEventListener('waiting', () => { if (!ctx.torn && !ctx.error) player.classList.add('is-loading'); });
    audio.addEventListener('playing', () => {
      if (ctx.torn) return;
      ctx.loading = false;
      player.classList.remove('is-loading');
      player.classList.add('is-playing');
      if (card) card.classList.add('is-playing');
      playBtn.setAttribute('aria-label', '暂停试听');
    });
    audio.addEventListener('pause', () => {
      if (ctx.torn) return;
      player.classList.remove('is-playing');
      if (card) card.classList.remove('is-playing');
      playBtn.setAttribute('aria-label', '播放试听');
    });
    audio.addEventListener('ended', () => {
      if (ctx.torn) return;
      player.classList.remove('is-playing');
      if (card) card.classList.remove('is-playing');
      playBtn.setAttribute('aria-label', '播放试听');
      seek.value = '1000';
      setWave(1);
      const dur = ctx.duration || fallbackDur;
      timeEl.textContent = `${formatTime(dur)} / ${formatTime(dur)}`;
    });
    audio.addEventListener('timeupdate', onProgress);
    audio.addEventListener('error', () => {
      if (ctx.torn) return;
      showError('试听音频加载失败：可能文件还没准备好，或浏览器无法解码。');
    });
    if (!audioUrl) {
      player.classList.remove('is-loading');
      player.classList.add('is-error');
      player.dataset.state = 'error';
      playBtn.disabled = true;
      seek.disabled = true;
      if (msgEl) msgEl.textContent = '这一包作品里没有找到试听音频（preview.wav）。可以重新生成一遍，或先到「制作包」下载其他文件。';
      timeEl.textContent = `0:00 / ${formatTime(fallbackDur)}`;
      waveBars.forEach((b) => b.classList.remove('is-on'));
      return;
    }
    player.classList.remove('is-error');
    player.classList.add('is-loading');
    player.dataset.state = 'loading';
    playBtn.disabled = false;
    playBtn.setAttribute('aria-label', '播放试听');
    seek.disabled = false;
    seek.value = '0';
    if (msgEl) msgEl.innerHTML = '';
    timeEl.textContent = `0:00 / ${formatTime(ctx.duration || fallbackDur)}`;
    setWave(0);
    playBtn.onclick = async () => {
      if (ctx.torn || ctx.error) return;
      try {
        if (audio.paused || !audio.src) {
          if (audio.ended) audio.currentTime = 0;
          await audio.play();
        } else {
          audio.pause();
        }
      } catch (err) {
        showError('浏览器没能开始播放。点「重试」再试一次；也可以到「制作包」里下载 WAV 直接听。');
      }
    };
    seek.oninput = () => {
      if (ctx.torn) return;
      const dur = safeDuration();
      if (!dur) return;
      const ratio = Number(seek.value) / 1000;
      try { audio.currentTime = Math.max(0, Math.min(ratio * dur, dur - 0.02)); } catch (err) { /* ignore */ }
      onProgress();
    };
    let src = audioUrl;
    if (state.audioRetry > 0) src = withQuery(src, { r: state.audioRetry });
    ctx.loadTimer = window.setTimeout(() => {
      if (!ctx.torn && ctx.loading) showError('试听音频加载超时了，可能是文件较大或服务正忙。');
    }, 15000);
    audio.preload = 'metadata';
    audio.src = src;
    try { audio.load(); } catch (err) { /* ignore */ }
  }

  /* ======================= 作品集 ======================= */
  function worksSkeletonHtml() {
    return `<div class="works-skeleton" aria-hidden="true">${Array.from({ length: 4 }, () => '<div class="sk-card"><div class="sk sk-cover"></div><div class="sk-body"><div class="sk sk-title"></div><div class="sk sk-meta"></div></div></div>').join('')}</div>`;
  }

  function workCardHtml(p, idx) {
    const style = findStyle(p.style_id);
    const coverUrl = localUrl(p.cover_url);
    const cover = coverUrl ? withQuery(coverUrl, { v: p.updated_at || p.created_at || '' }) : '';
    const styleName = p.style_name || (style && style.name) || '未分类';
    const title = p.title || '未命名作品';
    const rev = Number(p.revision_count) || 0;
    const dur = Number(p.duration_seconds) || 0;
    const when = formatDateTime(p.updated_at || p.created_at);
    const bpm = p.bpm != null ? p.bpm : '—';
    const fallback = styleArtWork(style || { id: p.style_id || '' }, idx);
    const instNames = Array.isArray(p.instrument_names) ? p.instrument_names.filter(Boolean) : [];
    return `<button class="work-card" type="button" data-work-id="${esc(p.id)}" aria-label="打开作品《${esc(title)}》，${esc(styleName)}，${esc(String(bpm))} BPM，${esc(formatDuration(dur) || '时长未知')}" style="animation-delay:${Math.min(idx * 35, 210)}ms">
      <span class="work-cover">
        ${cover ? `<img src="${esc(cover)}" alt="" loading="lazy" decoding="async">` : ''}
        <span class="work-cover-fallback"${cover ? ' hidden' : ''}>${fallback}</span>
        <span class="work-cover-shade" aria-hidden="true"></span>
        <span class="work-tag">${esc(styleName)}</span>
        ${rev > 0 ? `<span class="work-tag is-rev">修订 ${rev}</span>` : ''}
        <span class="work-open">打开并继续修改 ${ICON.arrow}</span>
      </span>
      <span class="work-body">
        <span class="work-title">${esc(title)}</span>
        <span class="work-meta"><b>${esc(String(bpm))} BPM</b><span class="sep">/</span><span>${esc(formatDuration(dur))}</span>${instNames.length ? `<span class="sep">/</span><span>${esc(instNames.slice(0, 3).join('、'))}</span>` : ''}</span>
        ${p.mood ? `<span class="work-mood">${esc(p.mood)}</span>` : ''}
        <span class="work-foot"><span>${esc(when || '刚刚')}</span><span class="wf-go">继续打磨 ${ICON.arrow}</span></span>
      </span>
      <span class="work-loading-label"><span class="mini-spin" aria-hidden="true"></span>正在载入作品…</span>
    </button>`;
  }

  function bindWorkCoverImages() {
    if (!els.worksBody) return;
    $$('.work-cover img', els.worksBody).forEach((img) => {
      img.addEventListener('error', () => {
        img.style.display = 'none';
        const fb = img.parentElement && img.parentElement.querySelector('.work-cover-fallback');
        if (fb) fb.hidden = false;
      });
    });
  }

  function renderWorks() {
    const body = els.worksBody;
    if (!body) return;
    if (state.worksLoading) {
      body.innerHTML = worksSkeletonHtml();
      return;
    }
    if (state.worksError) {
      body.innerHTML = `<div class="works-error"><strong>作品集没能加载出来</strong><p>${esc(state.worksError)}</p><button type="button" class="btn btn-outline btn-sm" data-action="retry-works">${ICON.refresh} 再试一次</button></div>`;
      return;
    }
    const list = state.works || [];
    if (!list.length) {
      body.innerHTML = `<div class="works-empty">
        <div class="works-empty-art">${emptyArchiveSvg()}</div>
        <h2>还没有作品，等你来录第一首。</h2>
        <p>选一个曲风，写一句心情，制作人会把整首歌连同封面、分轨和指南一起装进一个制作包。完成之后，它就会出现在这张唱片架上。</p>
        <button type="button" class="btn btn-primary" data-action="go-create">去制作第一首 ${ICON.arrow}</button>
      </div>`;
      return;
    }
    body.innerHTML = `<p class="works-summary"><span>ARCHIVE</span>共 ${list.length} 首作品 · 按最近修改排序 · 点击任意一张继续</p><div class="works-grid">${list.map((p, i) => workCardHtml(p, i)).join('')}</div>`;
    bindWorkCoverImages();
  }

  async function loadWorks(force = false) {
    if (state.worksLoading) return;
    if (state.works && !force && !state.worksError) { renderWorks(); return; }
    state.worksLoading = true;
    state.worksError = null;
    renderWorks();
    try {
      const data = await api('/api/projects', { timeout: 20000 });
      const projects = Array.isArray(data.projects) ? data.projects.filter((p) => p && p.id) : [];
      projects.sort((a, b) => {
        const ta = Date.parse(a.updated_at || a.created_at || '') || 0;
        const tb = Date.parse(b.updated_at || b.created_at || '') || 0;
        return tb - ta;
      });
      state.works = projects;
      state.worksError = null;
    } catch (err) {
      state.worksError = (err && err.message) || '作品集加载失败。';
    } finally {
      state.worksLoading = false;
    }
    if (state.view === 'works') renderWorks();
  }

  function applyProjectDetail(detail) {
    if (!detail || !detail.project || typeof detail.project !== 'object' || !detail.project.id) {
      throw new ApiError('作品数据不完整，无法载入。', 0, detail);
    }
    const project = detail.project;
    const files = dedupeFiles(detail.files);
    const current = {
      project,
      files,
      zip_url: localUrl(detail.zip_url) || `/api/projects/${encodeURIComponent(project.id)}/package.zip`,
      guide: typeof detail.guide === 'string' ? detail.guide : '',
      score: typeof detail.score === 'string' ? detail.score : '',
    };
    current.media = mediaFor({ project, files, zip_url: current.zip_url });
    state.current = current;
    state.audioRetry = 0;
    hideHero(true);
    return current;
  }

  async function openWork(id, card) {
    if (!id) return;
    if (state.run && state.run.active) {
      toast('制作人正在工作，等这首完成后再打开其他作品吧。', 'info');
      return;
    }
    if (card) card.classList.add('is-loading');
    try {
      const detail = await api(`/api/projects/${encodeURIComponent(id)}`, { timeout: 25000 });
      const cur = applyProjectDetail(detail);
      syncFormFromProject(cur.project, { withAdvanced: true });
      state.versions = null;
      state.tab = 'package';
      resetTimeline({ placeholder: 'note', loadedTitle: cur.project.title || '未命名作品' });
      renderStylePanel();
      renderResult();
      navigate('studio');
      window.scrollTo({ top: 0, behavior: 'auto' });
    } catch (err) {
      toast(`载入作品失败：${(err && err.message) || '请稍后再试。'}`, 'error');
    } finally {
      if (card) card.classList.remove('is-loading');
    }
  }

  /* ======================= 滚动与界面控制 ======================= */
  function scrollToWorkspace() {
    const ws = document.getElementById('studioWorkspace');
    if (ws) ws.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  }

  function scrollToResult() {
    const card = document.getElementById('resultCard');
    if (card) card.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  }

  function scrollToTimeline() {
    if (els.timelinePanel) els.timelinePanel.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  }

  function ensureTimelineVisible() {
    if (!els.timelinePanel) return;
    const r = els.timelinePanel.getBoundingClientRect();
    if (r.top < 70 || r.top > window.innerHeight * 0.5) scrollToTimeline();
  }

  function updateControls() {
    const run = state.run;
    const busy = !!(run && run.active);
    const bootReady = !!(state.boot && !state.bootLoading && !state.bootError);
    const lockForm = busy || !bootReady;
    $$('#categoryChips .cat-chip, #styleGrid .style-opt, #styleGrid .style-row, #instChips .inst-chip, #moodQuick .mood-chip').forEach((b) => { b.disabled = lockForm; });
    if (els.moodInput) els.moodInput.disabled = lockForm;
    $$('input[name="duration"], input[name="complexity"]').forEach((i) => { i.disabled = lockForm; });
    $$('#advancedBox select, #advancedBox input[name="bpmMode"]').forEach((el) => { el.disabled = lockForm; });
    const bpmManual = state.bpm != null;
    if (els.bpmRange) els.bpmRange.disabled = lockForm || !bpmManual;
    if (els.bpmNumber) els.bpmNumber.disabled = lockForm || !bpmManual;
    if (els.generateBtn) {
      els.generateBtn.disabled = lockForm;
      els.generateBtn.classList.toggle('is-loading', busy && run.kind === 'compose');
      els.generateBtn.setAttribute('aria-busy', String(busy && run.kind === 'compose'));
    }
    if (els.generateBtnLabel) els.generateBtnLabel.textContent = busy && run.kind === 'compose' ? '正在编曲…' : '生成我的歌';
    if (els.generateNote) {
      if (busy && run.kind === 'compose') {
        els.generateNote.textContent = '制作人正在工作，制作过程见右侧 →';
        els.generateNote.classList.add('is-busy');
      } else if (busy) {
        els.generateNote.textContent = '制作人正在忙，完成后再开始新的一首。';
        els.generateNote.classList.add('is-busy');
      } else {
        els.generateNote.textContent = generateNoteText();
        els.generateNote.classList.remove('is-busy');
      }
    }
    if (els.askInput) els.askInput.disabled = busy;
    if (els.askSend) {
      els.askSend.disabled = busy;
      const askRunning = busy && run.kind === 'ask';
      els.askSend.classList.toggle('is-loading', askRunning);
      const lbl = els.askSend.querySelector('.btn-label');
      if (lbl) lbl.textContent = askRunning ? '提问中' : '提问';
    }
    const revising = busy && run.kind === 'revision';
    const revInput = document.getElementById('reviseInput');
    const revBtn = document.getElementById('reviseSend');
    if (revInput) revInput.disabled = busy;
    if (revBtn) {
      revBtn.disabled = busy;
      revBtn.classList.toggle('is-loading', revising);
      const lbl = revBtn.querySelector('.btn-label');
      if (lbl) lbl.textContent = revising ? '修改中' : '交给制作人';
    }
    $$('.revise-chips .chip-action').forEach((b) => { b.disabled = busy; });
    $$('.title-opt').forEach((b) => { b.disabled = busy || b.classList.contains('is-current'); });
    const card = document.getElementById('resultCard');
    if (card) card.classList.toggle('is-updating', revising);
    const again = document.getElementById('againBtn');
    if (again) again.disabled = busy;
    const focusRev = document.getElementById('focusRevise');
    if (focusRev) focusRev.disabled = busy;
  }

  /* ======================= Agent 运行引擎 ======================= */
  function cleanupRun(run) {
    if (!run) return;
    if (run.pollTimer) { window.clearTimeout(run.pollTimer); run.pollTimer = null; }
    if (run.elapsedTimer) { window.clearInterval(run.elapsedTimer); run.elapsedTimer = null; }
  }

  function setRunUI(run) {
    setTimelineState('running', '制作人正在工作 · 0s');
    if (run.elapsedTimer) window.clearInterval(run.elapsedTimer);
    run.elapsedTimer = window.setInterval(() => {
      if (state.run !== run || !run.active) {
        window.clearInterval(run.elapsedTimer);
        return;
      }
      const secs = Math.floor((Date.now() - run.startedAt) / 1000);
      const busy = document.getElementById('timelineStatusText');
      if (busy) busy.textContent = `制作人正在工作 · ${secs}s`;
    }, 1000);
  }

  async function launchRun({ kind, message = '', params = null, projectId = null, divider = null }) {
    if (state.run && state.run.active) return;
    const run = {
      active: true,
      kind,
      jobId: null,
      message,
      params,
      projectId,
      startedAt: Date.now(),
      timeoutMs: kind === 'ask' ? ASK_TIMEOUT_MS : RUN_TIMEOUT_MS,
      seen: 0,
      failCount: 0,
      pollTimer: null,
      elapsedTimer: null,
      tick: null,
      pendingFailIssues: 0,
      failRounds: 0,
      validationCount: 0,
      sawResult: false,
      resultProjectId: null,
      resultMessage: '',
      answerText: '',
      sawRevision: false,
      sawError: false,
      errorEl: null,
      errorMessage: '',
    };
    state.run = run;
    state.lastFailed = null;
    state.followTimeline = true;
    if (kind === 'ask') hideHero(true);
    if (divider) appendRunDivider(divider.kind, divider.text);
    setRunUI(run);
    updateControls();
    requestAnimationFrame(() => scrollToTimeline());
    const payload = { message: message || '', params: params || null, project_id: projectId || null };
    const llm = getLlmForRequest();
    if (llm) payload.llm = llm;
    try {
      const res = await api('/api/agent/run', { method: 'POST', body: payload, timeout: 25000 });
      if (state.run !== run) return;
      const jobId = res && (res.job_id || (res.job && res.job.job_id));
      if (!jobId) throw new ApiError('后端没有返回任务编号，请稍后再试。', 0, res);
      run.jobId = jobId;
      schedulePoll(run);
    } catch (err) {
      if (state.run === run) failRun(run, (err && err.message) || '发起任务失败，请稍后再试。', {});
    }
  }

  function schedulePoll(run) {
    const tick = async () => {
      if (state.run !== run || !run.active || !run.jobId) return;
      if (Date.now() - run.startedAt > run.timeoutMs) {
        const msg = run.kind === 'ask'
          ? '制作人想了很久还没回答，先停在这里。可以换个简短的问题再试。'
          : '等了很久还没有完成，先停在这里。任务可能仍在后台继续，完成后可以到「作品集」看看，或者点「再试一次」。';
        failRun(run, msg, {});
        return;
      }
      let res;
      try {
        res = await api(`/api/jobs/${encodeURIComponent(run.jobId)}`, { timeout: POLL_TIMEOUT_MS });
        run.failCount = 0;
      } catch (err) {
        run.failCount += 1;
        if (run.failCount >= POLL_MAX_FAILS) {
          failRun(run, `和制作台的连接中断了（${(err && err.message) || '网络异常'}）。任务可能仍在后台运行，稍后可以到「作品集」看看，或点「再试一次」。`, {});
          return;
        }
        run.pollTimer = window.setTimeout(tick, Math.min(2000, 400 * run.failCount));
        return;
      }
      if (state.run !== run || !run.active) return;
      handleJobSnapshot(run, res);
    };
    run.tick = tick;
    run.pollTimer = window.setTimeout(tick, 40);
  }

  function handleJobSnapshot(run, res) {
    const events = res && Array.isArray(res.events) ? res.events : [];
    while (run.seen < events.length) {
      const ev = events[run.seen];
      run.seen += 1;
      if (ev && typeof ev === 'object') appendEvent(ev, run);
    }
    if (state.run !== run || !run.active) return;
    const status = res && res.status;
    if (status === 'done') {
      finishRunDone(run, res).catch((err) => {
        if (state.run === run) failRun(run, (err && err.message) || '整理结果时出了点问题，请再试一次。', {});
      });
      return;
    }
    if (status === 'error') {
      const errEv = [...events].reverse().find((e) => e && e.type === 'error');
      const msg = (errEv && errEv.message) || (res && res.error) || '制作过程中出了点问题，请再试一次。';
      if (!errEv) {
        const item = makeErrorEntry(msg);
        appendEntryEl(item);
        run.errorEl = item;
        run.sawError = true;
      }
      failRun(run, msg, { alreadyShown: true });
      return;
    }
    run.pollTimer = window.setTimeout(run.tick, POLL_MS);
  }

  async function finishRunDone(run, res) {
    if (state.run !== run || !run.active) return;
    const result = (res && res.result) || {};
    let pid = result.project_id == null ? null : result.project_id;
    const message = typeof result.message === 'string' ? result.message : '';
    if (!run.sawResult && (pid != null || message)) {
      appendEvent({ type: 'result', project_id: pid, message }, run);
    }
    if (pid == null && run.sawResult) pid = run.resultProjectId;
    if (run.sawError && pid == null && run.kind !== 'ask') {
      failRun(run, run.errorMessage || '制作过程中出了点问题，请再试一次。', { alreadyShown: true });
      return;
    }
    const isAsk = run.kind === 'ask';
    const isRevision = run.kind === 'revision';
    // 问制作人：任何时候都是一次「回答」。
    // 修改流程：只有真的改动了谱面（后端发出了 revision 事件或成功调用了 revise_song）才算修改；
    // 否则（在修改框里问知识、指令无法解析、改动无效果）后端会把原工程 id 带回来，此时只是回复，
    // 不能重新载入作品、更不能提示“已更新”。
    const answerOnly = isAsk || (isRevision && !run.sawRevision);
    const currentId = state.current && state.current.project ? state.current.project.id : null;
    const keepsCurrent = pid == null || pid === currentId;
    if (answerOnly && keepsCurrent) {
      if (!run.sawResult && !run.answerText && !message) {
        const emptyMsg = isAsk ? '制作人这次没有给出回答，换个问法再试试。' : '这次没有识别出修改指令，可以换一种说法再试。';
        const item = makeErrorEntry(emptyMsg);
        appendEntryEl(item);
        run.errorEl = item;
        failRun(run, emptyMsg, { alreadyShown: true });
        return;
      }
      finishRunSuccess(run, { answer: true });
      if (isAsk && pid != null) toast('回答已显示在制作过程里，当前作品保持不变。', 'info');
      else if (isRevision) toast('这次没有改动谱面，制作人的回复已显示在制作过程里。', 'info');
      return;
    }
    if (pid == null) {
      failRun(run, '制作人这次没有返回可用的作品，请再试一次。', {});
      return;
    }
    // 新作品：新歌、真正改动了谱面的修改，或提问被制作人做成了一首歌 → 重新载入
    setTimelineState('running', '正在整理作品…');
    try {
      const detail = await api(`/api/projects/${encodeURIComponent(pid)}`, { timeout: 25000 });
      if (state.run !== run) return;
      const cur = applyProjectDetail(detail);
      stopAudio();
      syncFormFromProject(cur.project);
      if (run.kind === 'compose') state.tab = 'package';
      else if (!RESULT_TABS.some((t) => t.id === state.tab)) state.tab = 'package';
      renderStylePanel();
      renderResult();
      finishRunSuccess(run, { loaded: true });
      if (isRevision) toast('已按你的要求更新，听一听新版吧。', 'success');
      else if (isAsk) toast('制作人把它做成了一首歌，已经放进作品集。', 'info');
    } catch (err) {
      if (state.run !== run) return;
      const msg = `作品已经生成，但载入预览时出了点问题：${(err && err.message) || '请稍后再试。'}`;
      const item = makeErrorEntry(msg);
      appendEntryEl(item);
      run.errorEl = item;
      failRun(run, msg, { alreadyShown: true, retryProjectId: pid });
    }
  }

  function finishRunSuccess(run, info = {}) {
    if (state.run !== run) return;
    cleanupRun(run);
    run.active = false;
    state.run = null;
    state.lastFailed = null;
    const secs = Math.max(0, Math.round((Date.now() - run.startedAt) / 1000));
    setTimelineState('done', info.answer ? `已回答 · 用时 ${secs}s` : `已完成 · 用时 ${secs}s`);
    if (info.loaded) state.works = null;
    updateControls();
    if (info.loaded) {
      requestAnimationFrame(() => scrollToResult());
    } else if (info.answer) {
      requestAnimationFrame(() => {
        const body = els.timelineBody;
        if (body) body.scrollTop = body.scrollHeight;
        ensureTimelineVisible();
      });
    }
  }

  function failRun(run, message, opts = {}) {
    if (state.run !== run) return;
    cleanupRun(run);
    run.active = false;
    state.run = null;
    state.lastFailed = { kind: run.kind, message: run.message, projectId: run.projectId };
    setTimelineState('error', run.kind === 'ask' ? '回答中断' : '制作中断');
    let el = run.errorEl;
    if (!el) {
      el = makeErrorEntry(message);
      appendEntryEl(el);
      run.errorEl = el;
    }
    const retryLabel = run.kind === 'compose' ? '再生成一次' : run.kind === 'revision' ? '重新发送修改' : '重新提问';
    let actions = '';
    if (opts.retryProjectId) actions += `<button type="button" class="btn btn-outline btn-sm" data-action="retry-project-load" data-project-id="${esc(opts.retryProjectId)}">重新载入作品</button>`;
    actions += `<button type="button" class="btn btn-outline btn-sm" data-action="retry-last-run">${ICON.refresh} ${retryLabel}</button>`;
    attachErrorActions(el, actions);
    updateControls();
    toast(truncate(message, 160), 'error');
    state.works = null;
    const body = els.timelineBody;
    if (body && state.followTimeline) body.scrollTop = body.scrollHeight;
  }

  function startCompose() {
    if (state.run && state.run.active) return;
    if (!state.boot) {
      if (state.bootError) { toast('曲风资料还没加载出来，先点「重新加载」试试。', 'error'); loadBootstrap(); }
      else toast('资料还在加载，稍等一下再试。', 'info');
      return;
    }
    const style = currentStyle();
    if (!style) return;
    ensureSelectionValid();
    if (!state.instruments.length) {
      toast('这个曲风暂时没有可用乐器，换一个曲风试试。', 'error');
      return;
    }
    const params = buildComposeParams();
    stopAudio();
    state.current = null;
    state.versions = null;
    state.tab = 'package';
    hideHero(true);
    resetTimeline({ placeholder: 'none' });
    renderResult();
    launchRun({ kind: 'compose', message: '请帮我做一首新歌。', params, projectId: null });
  }

  function applyInspiration(styleId) {
    if (state.run && state.run.active) { toast('制作人正在工作，稍等片刻再试。', 'info'); return; }
    if (!state.boot) { toast('资料还在加载，稍等一下再试。', 'info'); return; }
    const style = findStyle(styleId);
    if (!style) return;
    const conf = INSPIRATIONS.find((c) => c.styleId === styleId || c.fallbackId === styleId) || { mood: '', duration: 60, complexity: 'standard' };
    state.styleId = styleId;
    state.category = categoryOfStyle(style);
    state.instruments = defaultInstrumentsFor(styleId);
    state.mood = conf.mood || '';
    state.duration = conf.duration || 60;
    state.complexity = conf.complexity || 'standard';
    // 灵感卡代表一个完整的「新点子」：进阶设定回到自动，跟随该曲风最本真的听感
    state.mode = 'auto';
    state.key = 'auto';
    state.meter = 'auto';
    state.emotionArc = 'auto';
    state.bpm = null;
    state.bpmLastManual = null;
    if (els.moodInput) els.moodInput.value = state.mood;
    renderStylePanel();
    startCompose();
  }

  function sendRevision(text) {
    const msg = String(text == null ? '' : text).trim();
    if (!msg) { toast('想改哪里？先说一句吧。', 'info'); return; }
    if (state.run && state.run.active) return;
    if (!state.current || !state.current.project || !state.current.project.id) {
      toast('先有一首作品，才能继续修改。', 'info');
      return;
    }
    const input = document.getElementById('reviseInput');
    if (input) input.value = '';
    launchRun({
      kind: 'revision',
      message: msg,
      params: null,
      projectId: state.current.project.id,
      divider: { kind: 'revision', text: msg },
    });
  }

  function sendAsk(text) {
    const msg = String(text == null ? '' : text).trim();
    if (!msg) { toast('想问问什么？先写下来吧。', 'info'); return; }
    if (state.run && state.run.active) return;
    if (els.askInput) els.askInput.value = '';
    launchRun({
      kind: 'ask',
      message: msg,
      params: null,
      projectId: null,
      divider: { kind: 'ask', text: msg },
    });
  }

  function retryLastRun() {
    if (state.run && state.run.active) return;
    const f = state.lastFailed;
    if (!f) return;
    if (f.kind === 'compose') { startCompose(); return; }
    if (f.kind === 'revision') {
      if (!state.current || !state.current.project || !state.current.project.id) {
        toast('原作品不在了，先重新生成或载入一首吧。', 'error');
        return;
      }
      launchRun({
        kind: 'revision',
        message: f.message,
        params: null,
        projectId: state.current.project.id,
        divider: { kind: 'revision', text: f.message },
      });
      return;
    }
    launchRun({
      kind: 'ask',
      message: f.message,
      params: null,
      projectId: null,
      divider: { kind: 'ask', text: f.message },
    });
  }

  async function retryProjectLoad(pid, triggerEl) {
    if (!pid || (state.run && state.run.active)) return;
    try {
      const detail = await api(`/api/projects/${encodeURIComponent(pid)}`, { timeout: 25000 });
      const cur = applyProjectDetail(detail);
      stopAudio();
      syncFormFromProject(cur.project, { withAdvanced: true });
      state.versions = null;
      state.tab = 'package';
      renderStylePanel();
      renderResult();
      state.works = null;
      state.lastFailed = null;
      setTimelineState('done', '已完成');
      updateControls();
      if (triggerEl) {
        const errItem = triggerEl.closest('.tl-error');
        if (errItem) {
          const div = document.createElement('div');
          div.className = 'tl-divider';
          div.innerHTML = '<span><b>完成</b>作品已重新载入</span>';
          errItem.replaceWith(div);
        }
      }
      requestAnimationFrame(() => scrollToResult());
      toast('作品已重新载入。', 'success');
    } catch (err) {
      toast(`还是没能载入：${(err && err.message) || '请稍后再试。'}`, 'error');
    }
  }

  function againStart() {
    if (state.run && state.run.active) return;
    stopAudio();
    state.current = null;
    state.tab = 'package';
    state.lastFailed = null;
    resetTimeline({ placeholder: 'idle' });
    renderResult();
    hideHero(false);
    updateControls();
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  /* ======================= 设置弹窗 ======================= */
  function renderPresets() {
    if (!els.presetRow) return;
    const buttons = PRESETS.map((p) => {
      const tip = [p.base_url, p.model].filter(Boolean).join(' · ');
      return `<button type="button" class="preset" data-preset="${esc(p.id)}" title="${esc(tip)}">${esc(p.name)}</button>`;
    });
    buttons.push(`<button type="button" class="preset preset-custom" data-preset="custom" title="${esc(CUSTOM_PRESET.tip)}">${esc(CUSTOM_PRESET.name)}</button>`);
    els.presetRow.innerHTML = buttons.join('');
    syncPresetActive();
  }

  function syncPresetActive() {
    if (!els.presetRow) return;
    const base = els.llmBase ? els.llmBase.value.trim() : '';
    const model = els.llmModel ? els.llmModel.value.trim() : '';
    let providerMatched = false;
    $$('[data-preset]', els.presetRow).forEach((btn) => {
      const p = PRESETS.find((x) => x.id === btn.dataset.preset);
      const active = !!p && p.base_url === base && p.model === model;
      if (active) providerMatched = true;
      btn.classList.toggle('is-active', active);
    });
    if (providerMatched) state.customPreset = false;
    const customBtn = els.presetRow.querySelector('[data-preset="custom"]');
    if (customBtn) customBtn.classList.toggle('is-active', !providerMatched && (state.customPreset || !!(base || model)));
  }

  function setTestStatus(text, kind = '') {
    if (!els.testStatus) return;
    els.testStatus.textContent = text || '';
    els.testStatus.className = `test-status${kind ? ` is-${kind}` : ''}`;
  }

  function readSettingsForm() {
    return {
      base_url: els.llmBase ? els.llmBase.value.trim() : '',
      model: els.llmModel ? els.llmModel.value.trim() : '',
      api_key: els.llmKey ? els.llmKey.value.trim() : '',
    };
  }

  function openSettings() {
    const dlg = els.settingsDialog;
    if (!dlg) return;
    const cfg = state.llm || { base_url: '', model: '', api_key: '' };
    if (els.llmBase) els.llmBase.value = cfg.base_url || '';
    if (els.llmModel) els.llmModel.value = cfg.model || '';
    if (els.llmKey) { els.llmKey.value = cfg.api_key || ''; els.llmKey.type = 'password'; }
    if (els.keyToggle) {
      els.keyToggle.setAttribute('aria-pressed', 'false');
      els.keyToggle.setAttribute('aria-label', '显示 API Key');
    }
    if (els.clearSettings) els.clearSettings.disabled = false;
    state.customPreset = false;
    renderPresets();
    setTestStatus('', '');
    applyMode();
    document.body.classList.add('modal-open');
    if (typeof dlg.showModal === 'function') {
      if (!dlg.open) {
        try { dlg.showModal(); } catch (err) { dlg.setAttribute('open', ''); }
      }
    } else {
      dlg.setAttribute('open', '');
    }
    window.setTimeout(() => { if (els.llmBase) els.llmBase.focus({ preventScroll: true }); }, 50);
  }

  function closeSettingsDialog() {
    const dlg = els.settingsDialog;
    if (!dlg) return;
    if (typeof dlg.close === 'function' && dlg.open) {
      try { dlg.close(); } catch (err) { dlg.removeAttribute('open'); }
    } else {
      dlg.removeAttribute('open');
    }
    document.body.classList.remove('modal-open');
  }

  function applyPreset(id) {
    if (id === 'custom') {
      const base = els.llmBase ? els.llmBase.value.trim() : '';
      const model = els.llmModel ? els.llmModel.value.trim() : '';
      const matched = PRESETS.some((p) => p.base_url === base && p.model === model);
      if (matched) {
        if (els.llmBase) els.llmBase.value = '';
        if (els.llmModel) els.llmModel.value = '';
      }
      state.customPreset = true;
      syncPresetActive();
      setTestStatus(CUSTOM_PRESET.tip, '');
      if (els.llmBase) {
        els.llmBase.focus();
        if (typeof els.llmBase.select === 'function') els.llmBase.select();
      }
      return;
    }
    const preset = PRESETS.find((p) => p.id === id);
    if (!preset) return;
    state.customPreset = false;
    if (els.llmBase) els.llmBase.value = preset.base_url;
    if (els.llmModel) els.llmModel.value = preset.model;
    syncPresetActive();
    setTestStatus(`已填入 ${preset.name} 的接口地址与模型，接着填你的 API Key。`, '');
    if (els.llmKey) els.llmKey.focus();
  }

  async function testConnection() {
    if (state.testInFlight) return;
    const cfg = readSettingsForm();
    if (!cfg.base_url || !cfg.model) {
      setTestStatus('先填好接口地址和模型名，再测试连接。', 'err');
      (cfg.base_url ? els.llmModel : els.llmBase).focus();
      return;
    }
    if (!/^https?:\/\//i.test(cfg.base_url)) {
      setTestStatus('接口地址需要以 http:// 或 https:// 开头。', 'err');
      els.llmBase.focus();
      return;
    }
    state.testInFlight = true;
    const btn = els.testConnBtn;
    const lbl = btn ? btn.querySelector('.btn-label') : null;
    if (btn) { btn.classList.add('is-loading'); btn.disabled = true; }
    if (lbl) lbl.textContent = '测试中…';
    setTestStatus('正在向模型服务发送一条测试消息…（最多等 25 秒）', '');
    try {
      const res = await api('/api/config/test', {
        method: 'POST',
        body: { base_url: cfg.base_url, api_key: cfg.api_key, model: cfg.model },
        timeout: 25000,
      });
      if (res && res.ok) {
        const text = res.message || '连接成功';
        setTestStatus(text.includes('成功') ? text : `连接成功：${text}`, 'ok');
      } else {
        const errText = (res && res.error) || '接口没有返回成功，请检查接口地址、模型名与 API Key。';
        setTestStatus(errText, 'err');
      }
    } catch (err) {
      setTestStatus(`连接失败：${(err && err.message) || '请检查网络与接口配置。'}`, 'err');
    } finally {
      state.testInFlight = false;
      if (btn) { btn.classList.remove('is-loading'); btn.disabled = false; }
      if (lbl) lbl.textContent = '测试连接';
    }
  }

  function saveSettings() {
    const cfg = readSettingsForm();
    if (!cfg.base_url && !cfg.model && !cfg.api_key) {
      setTestStatus('还没有填写内容。想继续用本地规划模式的话，点「清除设置」即可。', 'err');
      if (els.llmBase) els.llmBase.focus();
      return;
    }
    if (!cfg.base_url || !cfg.model) {
      setTestStatus('接口地址和模型名都要填写，才能切换到大模型模式。', 'err');
      (cfg.base_url ? els.llmModel : els.llmBase).focus();
      return;
    }
    if (!/^https?:\/\//i.test(cfg.base_url)) {
      setTestStatus('接口地址需要以 http:// 或 https:// 开头。', 'err');
      if (els.llmBase) els.llmBase.focus();
      return;
    }
    const stored = writeStoredLlm(cfg);
    state.llm = cfg;
    state.testInFlight = false;
    closeSettingsDialog();
    applyMode();
    updateControls();
    if (!stored) toast('浏览器禁止了本地存储，本次设置只在当前页面生效，刷新后需要重新填写。', 'info');
    else if (!cfg.api_key) toast('设置已保存。没有填 API Key，部分模型服务可能无法调用。', 'info');
    else toast('设置已保存，已切换到大模型模式。', 'success');
  }

  function clearSettings() {
    clearStoredLlm();
    state.llm = null;
    state.customPreset = false;
    if (els.llmBase) els.llmBase.value = '';
    if (els.llmModel) els.llmModel.value = '';
    if (els.llmKey) { els.llmKey.value = ''; els.llmKey.type = 'password'; }
    if (els.keyToggle) {
      els.keyToggle.setAttribute('aria-pressed', 'false');
      els.keyToggle.setAttribute('aria-label', '显示 API Key');
    }
    setTestStatus('', '');
    syncPresetActive();
    applyMode();
    updateControls();
    const server = !!state.serverConfig.llm_configured;
    toast(server ? '已清除本机配置；仍然使用服务端环境变量中的大模型接口。' : '已清除本机保存的大模型配置，回到本地规划模式。', 'info');
  }

  function bindSettingsEvents() {
    const dlg = els.settingsDialog;
    if (!dlg) return;
    if (els.closeSettings) els.closeSettings.addEventListener('click', closeSettingsDialog);
    if (els.cancelSettings) els.cancelSettings.addEventListener('click', closeSettingsDialog);
    if (els.saveSettings) els.saveSettings.addEventListener('click', saveSettings);
    if (els.clearSettings) els.clearSettings.addEventListener('click', clearSettings);
    if (els.testConnBtn) els.testConnBtn.addEventListener('click', testConnection);
    if (els.keyToggle) {
      els.keyToggle.addEventListener('click', () => {
        if (!els.llmKey) return;
        const show = els.llmKey.type === 'password';
        els.llmKey.type = show ? 'text' : 'password';
        els.keyToggle.setAttribute('aria-pressed', String(show));
        els.keyToggle.setAttribute('aria-label', show ? '隐藏 API Key' : '显示 API Key');
      });
    }
    [els.llmBase, els.llmModel, els.llmKey].forEach((input) => {
      if (!input) return;
      input.addEventListener('input', () => {
        syncPresetActive();
        if (!state.testInFlight) setTestStatus('', '');
      });
    });
    if (els.presetRow) {
      els.presetRow.addEventListener('click', (e) => {
        const btn = e.target instanceof Element ? e.target.closest('[data-preset]') : null;
        if (btn) applyPreset(btn.dataset.preset);
      });
    }
    dlg.addEventListener('close', () => { document.body.classList.remove('modal-open'); });
    dlg.addEventListener('cancel', () => { document.body.classList.remove('modal-open'); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) closeSettingsDialog(); });
  }

  /* ======================= 事件 ======================= */
  function handleAction(el) {
    const action = el.dataset.action;
    if (!action) return;
    if (action === 'retry-bootstrap') {
      if (!state.bootLoading) loadBootstrap();
      return;
    }
    if (action === 'retry-works') { loadWorks(true); return; }
    if (action === 'retry-audio') {
      state.audioRetry += 1;
      initPlayer();
      return;
    }
    if (action === 'retry-last-run') { retryLastRun(); return; }
    if (action === 'retry-project-load') { retryProjectLoad(el.dataset.projectId, el); return; }
    if (action === 'versions-retry') { retryVersions(); return; }
    if (action === 'arrange-go-studio') {
      navigate('studio');
      window.setTimeout(scrollToWorkspace, 110);
      return;
    }
    if (action === 'arrange-go-works') { navigate('works'); return; }
    if (action === 'arrange-retry') { enterArrange(); return; }
    if (action === 'go-create') {
      navigate('studio');
      window.setTimeout(() => {
        scrollToWorkspace();
        const btn = els.styleGrid && els.styleGrid.querySelector('.style-opt, .style-row');
        if (btn && !btn.disabled) btn.focus({ preventScroll: true });
      }, 120);
    }
  }

  async function handleCopy(btn) {
    const ref = btn.dataset.copyRef;
    const text = state.copyStore.get(ref);
    if (text == null) return;
    const ok = await copyText(text);
    if (!ok) { toast('复制失败，可以手动选中文本复制。', 'error'); return; }
    const original = btn.innerHTML;
    btn.classList.add('is-copied');
    btn.innerHTML = `${ICON.checkThin}<span>已复制</span>`;
    toast('已复制到剪贴板。', 'success');
    window.setTimeout(() => {
      if (btn.isConnected) {
        btn.classList.remove('is-copied');
        btn.innerHTML = original;
      }
    }, 1600);
  }

  function onDocumentClick(e) {
    const target = e.target instanceof Element ? e.target : null;
    if (!target) return;

    // 同视图锚点：滚回顶部（不同视图交给 hashchange）
    const anchor = target.closest('a[href^="#"]');
    if (anchor) {
      const dest = (anchor.getAttribute('href') || '').replace(/^#\/?/, '');
      if (VIEWS.includes(dest) && dest === state.view) {
        e.preventDefault();
        window.scrollTo({ top: 0, behavior: scrollBehavior() });
        if (dest === 'works' && state.works === null && !state.worksLoading) loadWorks();
        return;
      }
    }

    const toggle = target.closest('.tool-toggle');
    if (toggle) {
      const more = toggle.nextElementSibling;
      if (more && more.classList.contains('tool-more')) {
        const open = toggle.getAttribute('aria-expanded') === 'true';
        toggle.setAttribute('aria-expanded', String(!open));
        more.hidden = open;
      }
      return;
    }

    const tabBtn = target.closest('[data-tab]');
    if (tabBtn && tabBtn.closest('.tabs')) {
      selectTab(tabBtn.dataset.tab);
      return;
    }

    const focusRev = target.closest('#focusRevise');
    if (focusRev) {
      const box = document.getElementById('reviseBox');
      const input = document.getElementById('reviseInput');
      if (box) box.scrollIntoView({ behavior: scrollBehavior(), block: 'center' });
      if (input && !input.disabled) window.setTimeout(() => input.focus({ preventScroll: true }), prefersReducedMotion() ? 0 : 360);
      return;
    }

    const again = target.closest('#againBtn');
    if (again) { againStart(); return; }

    const openArrange = target.closest('#openArrangeBtn');
    if (openArrange) { navigate('arrange'); return; }

    const versionsBtn = target.closest('#versionsGenerateBtn');
    if (versionsBtn) {
      if (!versionsBtn.disabled) generateVersions();
      return;
    }

    const catBtn = target.closest('[data-category]');
    if (catBtn && catBtn.closest('#categoryChips')) {
      if (!catBtn.disabled) selectCategory(catBtn.dataset.category);
      return;
    }

    const styleBtn = target.closest('[data-style]');
    if (styleBtn && styleBtn.closest('#styleGrid')) {
      if (!styleBtn.disabled) selectStyle(styleBtn.dataset.style, { focus: true });
      return;
    }

    const instBtn = target.closest('[data-inst]');
    if (instBtn && instBtn.closest('#instChips')) {
      if (!instBtn.disabled) toggleInstrument(instBtn.dataset.inst);
      return;
    }

    const moodBtn = target.closest('[data-mood]');
    if (moodBtn && moodBtn.closest('#moodQuick')) {
      if (!moodBtn.disabled) toggleMoodWord(moodBtn.dataset.mood);
      return;
    }

    const inspCard = target.closest('[data-inspiration]');
    if (inspCard) { applyInspiration(inspCard.dataset.inspiration); return; }

    const useStyleBtn = target.closest('[data-use-style]');
    if (useStyleBtn) { useStyleFromAtlas(useStyleBtn.dataset.useStyle); return; }

    const jumpCatBtn = target.closest('[data-jump-category]');
    if (jumpCatBtn) { jumpToCategory(Number(jumpCatBtn.dataset.jumpCategory)); return; }

    const jumpBtn = target.closest('[data-jump-style]');
    if (jumpBtn) { jumpToStyleCard(jumpBtn.dataset.jumpStyle); return; }

    const atlasLink = target.closest('[data-style-atlas]');
    if (atlasLink) {
      state.pendingStyleFocus = atlasLink.dataset.styleAtlas;
      navigate('styles');
      return;
    }

    const chip = target.closest('[data-revise]');
    if (chip) {
      if (!chip.disabled) sendRevision(chip.dataset.revise);
      return;
    }

    const titleOpt = target.closest('[data-title-option]');
    if (titleOpt) {
      if (!titleOpt.disabled && state.current && state.current.project) {
        const title = titleOpt.dataset.titleOption || '';
        if (title && title !== state.current.project.title) sendRevision(`标题改成「${title}」`);
      }
      return;
    }

    const copyBtn = target.closest('[data-copy-ref]');
    if (copyBtn) { handleCopy(copyBtn); return; }

    const workCard = target.closest('[data-work-id]');
    if (workCard) { openWork(workCard.dataset.workId, workCard); return; }

    const actionEl = target.closest('[data-action]');
    if (actionEl) { handleAction(actionEl); return; }
  }

  function onDocumentSubmit(e) {
    const form = e.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.id === 'askForm') {
      e.preventDefault();
      if (state.run && state.run.active) return;
      sendAsk(els.askInput ? els.askInput.value : '');
    } else if (form.id === 'reviseForm') {
      e.preventDefault();
      if (state.run && state.run.active) return;
      const input = document.getElementById('reviseInput');
      sendRevision(input ? input.value : '');
    }
  }

  function onDocumentChange(e) {
    const t = e.target;
    if (t instanceof HTMLSelectElement) {
      if (t.id === 'advMode') state.mode = t.value || 'auto';
      else if (t.id === 'advKey') state.key = t.value || 'auto';
      else if (t.id === 'advMeter') state.meter = t.value || 'auto';
      else if (t.id === 'advArc') state.emotionArc = t.value || 'auto';
      else return;
      syncAdvancedUI();
      return;
    }
    if (!(t instanceof HTMLInputElement)) return;
    if (t.name === 'duration') { state.duration = Number(t.value) || 60; return; }
    if (t.name === 'complexity') { state.complexity = t.value === 'simple' ? 'simple' : 'standard'; return; }
    if (t.name === 'bpmMode') {
      if (t.value === 'manual') {
        const style = currentStyle() || {};
        const fallback = clampBpm(Number(style.default_bpm) || 96);
        const v = state.bpmLastManual != null ? clampBpm(state.bpmLastManual) : fallback;
        state.bpm = v;
        state.bpmLastManual = v;
      } else {
        state.bpm = null;
      }
      syncAdvancedUI();
    }
  }

  function onDocumentKeydown(e) {
    const t = e.target;
    if (!(t instanceof Element)) return;
    const tab = t.closest('.tab');
    if (tab && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) {
      e.preventDefault();
      const tabs = $$('.tabs .tab', els.resultArea || document);
      const idx = tabs.indexOf(tab);
      if (idx < 0) return;
      let next = idx;
      if (e.key === 'ArrowLeft') next = (idx - 1 + tabs.length) % tabs.length;
      else if (e.key === 'ArrowRight') next = (idx + 1) % tabs.length;
      else if (e.key === 'Home') next = 0;
      else if (e.key === 'End') next = tabs.length - 1;
      const nextTab = tabs[next];
      if (!nextTab) return;
      selectTab(nextTab.dataset.tab);
      nextTab.focus();
    }
  }

  function bindEvents() {
    if (els.heroStart) {
      els.heroStart.addEventListener('click', () => {
        scrollToWorkspace();
        window.setTimeout(() => {
          const btn = els.styleGrid && els.styleGrid.querySelector('.style-opt, .style-row');
          if (btn && !btn.disabled) btn.focus({ preventScroll: true });
        }, prefersReducedMotion() ? 0 : 450);
      });
    }
    if (els.generateBtn) els.generateBtn.addEventListener('click', startCompose);
    if (els.bpmRange) {
      els.bpmRange.addEventListener('input', () => {
        if (state.bpm == null || (state.run && state.run.active)) return;
        const v = clampBpm(Number(els.bpmRange.value));
        state.bpm = v;
        state.bpmLastManual = v;
        if (els.bpmNumber) els.bpmNumber.value = String(v);
        updateAdvancedPreview();
      });
    }
    if (els.bpmNumber) {
      els.bpmNumber.addEventListener('input', () => {
        if (state.bpm == null) return;
        const raw = els.bpmNumber.value;
        if (raw === '') return;
        const n = Number(raw);
        if (Number.isFinite(n) && n >= 50 && n <= 180) {
          state.bpm = Math.round(n);
          state.bpmLastManual = state.bpm;
          if (els.bpmRange) els.bpmRange.value = String(state.bpm);
          updateAdvancedPreview();
        }
      });
      els.bpmNumber.addEventListener('change', () => {
        if (state.bpm == null) return;
        const style = currentStyle() || {};
        const fallback = clampBpm(Number(style.default_bpm) || 96);
        const base = els.bpmNumber.value === '' ? (state.bpmLastManual != null ? state.bpmLastManual : fallback) : Number(els.bpmNumber.value);
        const v = clampBpm(Number.isFinite(base) ? base : fallback);
        state.bpm = v;
        state.bpmLastManual = v;
        syncAdvancedUI();
      });
    }
    if (els.advancedBox) {
      els.advancedBox.addEventListener('toggle', () => { if (els.advancedBox.open) syncAdvancedUI(); });
    }
    if (els.moodInput) {
      els.moodInput.addEventListener('input', () => {
        state.mood = els.moodInput.value;
        syncMoodChips();
      });
      els.moodInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.isComposing) {
          e.preventDefault();
          if (!(state.run && state.run.active)) startCompose();
        }
      });
    }
    if (els.timelineBody) {
      els.timelineBody.addEventListener('scroll', () => {
        const b = els.timelineBody;
        state.followTimeline = (b.scrollHeight - b.scrollTop - b.clientHeight) < 48;
      }, { passive: true });
    }
    if (els.worksRefresh) els.worksRefresh.addEventListener('click', () => loadWorks(true));
    if (els.modeBadge) els.modeBadge.addEventListener('click', openSettings);
    if (els.openSettings) els.openSettings.addEventListener('click', openSettings);
    bindSettingsEvents();
    document.addEventListener('click', onDocumentClick);
    document.addEventListener('submit', onDocumentSubmit);
    document.addEventListener('change', onDocumentChange);
    document.addEventListener('keydown', onDocumentKeydown);
    window.addEventListener('hashchange', onHistoryChange);
    window.addEventListener('popstate', onHistoryChange);
  }

  /* ======================= 路由 ======================= */
  function viewFromHash() {
    const raw = (window.location.hash || '').replace(/^#\/?/, '').trim();
    return VIEWS.includes(raw) ? raw : 'studio';
  }

  function onHistoryChange() {
    const next = viewFromHash();
    if (next !== state.view) applyView(next);
  }

  /* ======================= 编曲台（v1.2，模块由 /static/arrange.js 提供） ======================= */
  function renderArrangeFallback(kind, detail) {
    const root = document.getElementById('arrangeRoot');
    if (!root) return;
    let title = '';
    let text = '';
    let actions = '';
    let art = '';
    if (kind === 'empty') {
      title = '编曲台还空着。';
      text = '先做一首歌，或到作品集挑一首已完成的单曲，再回来这里：你能看到每条轨的音符、静音 / 独奏 / 调音量、逐轨听分轨音频，还能直接在乐谱上写谱。';
      art = idleSvg();
      actions = `<button type="button" class="btn btn-primary" data-action="arrange-go-studio">去制作一首 ${ICON.arrow}</button><button type="button" class="btn btn-outline" data-action="arrange-go-works">从作品集挑一首</button>`;
    } else if (kind === 'missing') {
      title = '编曲台模块还没加载。';
      text = '页面没有拿到编曲台模块（/static/arrange.js 与 /static/notation.js），或它们暂时不可用。请确认后端已提供这两个文件后刷新页面；制作台、风格图鉴、作品集等其它功能不受影响。';
      actions = '<button type="button" class="btn btn-primary" data-action="arrange-retry">重新加载编曲台</button><button type="button" class="btn btn-outline" data-action="arrange-go-studio">回到制作台</button>';
    } else {
      title = '编曲台没能打开。';
      text = `载入编曲台时出了点问题${detail ? `（${String(detail).slice(0, 160)}）` : ''}。你的作品仍在作品集里，不会丢失。`;
      actions = '<button type="button" class="btn btn-primary" data-action="arrange-retry">再试一次</button><button type="button" class="btn btn-outline" data-action="arrange-go-studio">回到制作台</button>';
    }
    root.innerHTML = `<div class="arrange-fallback-wrap"><div class="arrange-fallback"><div class="arrange-fallback-art" aria-hidden="true">${art}</div><p class="arrange-fallback-kicker">编曲台 / ARRANGE</p><h1>${esc(title)}</h1><p>${esc(text)}</p><div class="arrange-fallback-actions">${actions}</div></div></div>`;
  }

  function enterArrange() {
    const root = document.getElementById('arrangeRoot');
    if (!root) return;
    if (state.arrangeCtrl) {
      try { state.arrangeCtrl.destroy(); } catch (err) { /* ignore */ }
      state.arrangeCtrl = null;
    }
    const cur = state.current;
    const pid = cur && cur.project && cur.project.id;
    if (!pid) {
      state.arrangeProjectId = null;
      renderArrangeFallback('empty');
      return;
    }
    const mod = window.MuseArrange;
    state.arrangeProjectId = pid;
    if (!mod || typeof mod.mount !== 'function') {
      renderArrangeFallback('missing');
      return;
    }
    root.innerHTML = '';
    const instrumentsMeta = state.boot && state.boot.instruments ? Object.values(state.boot.instruments) : undefined;
    try {
      const ctrl = mod.mount(root, {
        projectId: pid,
        instruments: instrumentsMeta,
        onBack: backFromArrange,
        onToast: (msg, type) => { if (msg) toast(String(msg), type === 'error' || type === 'success' ? type : 'info'); },
        onProjectUpdated: (project) => { handleArrangeProjectUpdated(project); },
      });
      if (ctrl && typeof ctrl.then === 'function') {
        ctrl.then((c) => {
          if (state.view === 'arrange' && state.arrangeProjectId === pid) state.arrangeCtrl = c || null;
        }).catch((err) => {
          if (state.view === 'arrange' && state.arrangeProjectId === pid) {
            state.arrangeCtrl = null;
            renderArrangeFallback('error', err && err.message);
          }
        });
        state.arrangeCtrl = null;
      } else {
        state.arrangeCtrl = ctrl || null;
      }
    } catch (err) {
      state.arrangeCtrl = null;
      renderArrangeFallback('error', err && err.message);
    }
  }

  function leaveArrange() {
    if (state.arrangeCtrl) {
      try { state.arrangeCtrl.destroy(); } catch (err) { /* ignore */ }
      state.arrangeCtrl = null;
    }
    const root = document.getElementById('arrangeRoot');
    if (root) root.innerHTML = '';
    state.arrangeProjectId = null;
    if (state.arrangeDirty) refreshCurrentFromServer();
  }

  function backFromArrange() {
    navigate('studio');
    const wait = state.arrangeDirty ? refreshCurrentFromServer() : Promise.resolve(true);
    Promise.resolve(wait).then(() => {
      window.setTimeout(() => { if (state.current && state.current.project) scrollToResult(); }, 90);
    });
  }

  async function refreshCurrentFromServer() {
    const cur = state.current;
    if (!cur || !cur.project || !cur.project.id) { state.arrangeDirty = false; return false; }
    if (state.arrangeRefreshing) return state.arrangeRefreshing;
    const id = cur.project.id;
    state.arrangeRefreshing = (async () => {
      try {
        const detail = await api(`/api/projects/${encodeURIComponent(id)}`, { timeout: 25000 });
        if (!state.current || !state.current.project || state.current.project.id !== id) return false;
        applyProjectDetail(detail);
        renderResult();
        state.works = null;
        state.arrangeDirty = false;
        return true;
      } catch (err) {
        return false;
      } finally {
        state.arrangeRefreshing = null;
      }
    })();
    return state.arrangeRefreshing;
  }

  async function handleArrangeProjectUpdated(project) {
    if (!project || !project.id) return;
    const cur = state.current;
    if (!cur || !cur.project || cur.project.id !== project.id) return;
    state.arrangeDirty = true;
    cur.project = Object.assign({}, cur.project, project);
    cur.media = mediaFor({ project: cur.project, files: cur.files, zip_url: cur.zip_url });
    renderResult();
    await refreshCurrentFromServer();
  }

  function applyView(view, { scroll = true } = {}) {
    if (!VIEWS.includes(view)) view = 'studio';
    if (state.view === 'arrange' && view !== 'arrange') leaveArrange();
    state.view = view;
    document.body.dataset.view = view;
    VIEWS.forEach((v) => {
      const section = document.getElementById(`view-${v}`);
      if (section) section.hidden = v !== view;
    });
    $$('#mainNav .nav-link').forEach((a) => {
      if (a.dataset.view === view) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
    document.title = `${VIEW_TITLES[view]} · 谱梦师 MuseSmith`;
    if (view === 'arrange') {
      enterArrange();
    } else if (view === 'styles') {
      renderStylesView();
      if (state.pendingStyleFocus && state.boot) {
        const id = state.pendingStyleFocus;
        state.pendingStyleFocus = null;
        requestAnimationFrame(() => jumpToStyleCard(id));
        return;
      }
    } else if (view === 'learn') {
      renderLearnView();
    } else if (view === 'works') {
      if (state.works === null && !state.worksLoading) loadWorks();
      else renderWorks();
    }
    if (scroll) window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function navigate(view, opts = {}) {
    if (!VIEWS.includes(view)) view = 'studio';
    const hash = `#${view}`;
    if (window.location.hash !== hash) {
      try { window.history.pushState(null, '', hash); } catch (err) { window.location.hash = hash; }
    }
    applyView(view, { scroll: opts.scroll !== false });
  }

  /* ======================= 初始化 ======================= */
  async function loadBootstrap() {
    const token = (state.bootToken || 0) + 1;
    state.bootToken = token;
    state.bootLoading = true;
    state.bootError = null;
    if (!state.boot) {
      renderStylePanel();
      renderInspirations();
      renderStylesView();
      renderLearnView();
      updateControls();
    } else {
      updateControls();
    }
    try {
      const data = await api('/api/bootstrap', { timeout: 15000 });
      if (state.bootToken !== token) return;
      const boot = normalizeBootstrap(data);
      state.boot = boot;
      state.serverConfig = {
        llm_configured: !!boot.config.llm_configured,
        mode: boot.config.mode,
        base_url: boot.config.base_url || '',
        model: boot.config.model || '',
      };
      state.bootLoading = false;
      state.bootError = null;
      if (!state.styleId || !findStyle(state.styleId)) {
        state.styleId = findStyle('celtic') ? 'celtic' : boot.styles[0].id;
        state.instruments = defaultInstrumentsFor(state.styleId);
        if (els.moodInput) els.moodInput.value = state.mood || '';
      } else {
        ensureSelectionValid();
      }
      if (!hasAdvancedOptions()) {
        state.mode = 'auto';
        state.key = 'auto';
        state.meter = 'auto';
        state.emotionArc = 'auto';
        state.bpm = null;
      }
      state.category = categoryOfStyle(currentStyle());
      applyMode();
      renderStylePanel();
      renderInspirations();
      renderStylesView();
      renderLearnView();
      if (state.view === 'works' && state.works) renderWorks();
      if (state.pendingStyleFocus && state.view === 'styles') {
        const id = state.pendingStyleFocus;
        state.pendingStyleFocus = null;
        requestAnimationFrame(() => jumpToStyleCard(id));
      }
      updateControls();
    } catch (err) {
      if (state.bootToken !== token) return;
      state.boot = null;
      state.bootLoading = false;
      state.bootError = (err && err.message) || '加载曲风资料失败。';
      applyMode();
      renderStylePanel();
      renderInspirations();
      renderStylesView();
      renderLearnView();
      updateControls();
    }
  }

  function init() {
    cacheEls();
    state.llm = readStoredLlm();
    bindEvents();
    renderPresets();
    resetTimeline({ placeholder: 'idle' });
    renderStylePanel();
    renderInspirations();
    renderStylesView();
    renderLearnView();
    applyMode();
    updateControls();
    const view = viewFromHash();
    applyView(view, { scroll: false });
    state.initialized = true;
    loadBootstrap();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
