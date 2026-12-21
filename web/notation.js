/*!
 * MuseSmith 编曲台 · 乐谱渲染与手写编辑模块 (web/notation.js)
 * 纯原生 JS + SVG，无外部依赖、无构建、无网络请求；可完全离线运行。
 *
 * 对外：window.MuseNotation.mount(container, options) -> controller
 *      options: { project, track, instrument, editable, onChange, onError }
 *      视图：staff(五线谱) / tab(六线谱/四线谱) / jianpu(简谱) / roll(钢琴卷帘) / drum(鼓谱)
 * Node（纯函数测试）：const MuseNotation = require('../web/notation.js'); MuseNotation._internals
 */
var MuseNotation = (function (global) {
  'use strict';

  /* ======================================================================
   * 0. 常量与基础工具
   * ==================================================================== */

  var EPS = 1e-6;
  var SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  var LETTERS = ['C', 'D', 'E', 'F', 'G', 'A', 'B'];
  var LETTER_INDEX = { C: 0, D: 1, E: 2, F: 3, G: 4, A: 5, B: 6 };
  var LETTER_PC = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

  var MODE_INTERVALS = {
    major: [0, 2, 4, 5, 7, 9, 11],
    minor: [0, 2, 3, 5, 7, 8, 10],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    phrygian: [0, 1, 3, 5, 7, 8, 10],
    lydian: [0, 2, 4, 6, 7, 9, 11],
    mixolydian: [0, 2, 4, 5, 7, 9, 10],
    locrian: [0, 1, 3, 5, 6, 8, 10],
    harmonic_minor: [0, 2, 3, 5, 7, 8, 11],
    phrygian_dominant: [0, 1, 4, 5, 7, 8, 10]
  };
  var MODE_CN = {
    major: '大调',
    minor: '小调',
    dorian: '多利亚调式',
    phrygian: '弗里吉亚调式',
    lydian: '利底亚调式',
    mixolydian: '混合利底亚调式',
    locrian: '洛克里亚调式',
    harmonic_minor: '和声小调',
    phrygian_dominant: '弗里吉亚属'
  };
  var MODE_ALIASES = {
    major: 'major', ionian: 'major', maj: 'major',
    minor: 'minor', aeolian: 'minor', natural_minor: 'minor', min: 'minor',
    dorian: 'dorian',
    phrygian: 'phrygian',
    lydian: 'lydian',
    mixolydian: 'mixolydian',
    locrian: 'locrian',
    harmonic_minor: 'harmonic_minor', 'harmonicminor': 'harmonic_minor', 'harmonic': 'harmonic_minor',
    phrygian_dominant: 'phrygian_dominant', 'phrygiandominant': 'phrygian_dominant', hijaz: 'phrygian_dominant', 'phrygian_dom': 'phrygian_dominant'
  };

  /* 工具条可选的写谱时值（拍，以四分音符为一拍） */
  var DURATION_OPTIONS = [
    { value: 0.25, label: '十六分', title: '十六分音符 · 0.25 拍' },
    { value: 0.5, label: '八分', title: '八分音符 · 0.5 拍' },
    { value: 0.75, label: '附点八分', title: '附点八分音符 · 0.75 拍' },
    { value: 1, label: '四分', title: '四分音符 · 1 拍' },
    { value: 1.5, label: '附点四分', title: '附点四分音符 · 1.5 拍' },
    { value: 2, label: '二分', title: '二分音符 · 2 拍' },
    { value: 4, label: '全音符', title: '全音符 · 4 拍' }
  ];

  /* 吉他 / 贝斯标准调弦（低音弦 → 高音弦） */
  var GUITAR_TUNING = [40, 45, 50, 55, 59, 64]; /* E2 A2 D3 G3 B3 E4 */
  var GUITAR_STRING_NAMES = ['E2', 'A2', 'D3', 'G3', 'B3', 'E4'];
  var BASS_TUNING = [28, 33, 38, 43]; /* E1 A1 D2 G2 */
  var BASS_STRING_NAMES = ['E1', 'A1', 'D2', 'G2'];
  var DEFAULT_MAX_FRET = 24;

  /* GM 鼓键位映射（中文名 / 英文名 / 分组） */
  var DRUM_DEFS = {
    35: { name: '底鼓', en: 'Acoustic Bass Drum', group: 'kick' },
    36: { name: '底鼓', en: 'Bass Drum 1', group: 'kick' },
    37: { name: '边击', en: 'Side Stick', group: 'snare' },
    38: { name: '军鼓', en: 'Snare', group: 'snare' },
    39: { name: '拍手', en: 'Hand Clap', group: 'perc' },
    40: { name: '电子军鼓', en: 'Electric Snare', group: 'snare' },
    41: { name: '落地通鼓（低）', en: 'Low Floor Tom', group: 'tom' },
    42: { name: '闭镲', en: 'Closed Hi-Hat', group: 'hat' },
    43: { name: '落地通鼓（高）', en: 'High Floor Tom', group: 'tom' },
    44: { name: '踩镲（脚）', en: 'Pedal Hi-Hat', group: 'hat' },
    45: { name: '低通鼓', en: 'Low Tom', group: 'tom' },
    46: { name: '开镲', en: 'Open Hi-Hat', group: 'hat' },
    47: { name: '中低通鼓', en: 'Low-Mid Tom', group: 'tom' },
    48: { name: '中高通鼓', en: 'Hi-Mid Tom', group: 'tom' },
    49: { name: '吊镲', en: 'Crash Cymbal 1', group: 'cymbal' },
    50: { name: '高通鼓', en: 'High Tom', group: 'tom' },
    51: { name: '叮叮镲', en: 'Ride Cymbal 1', group: 'cymbal' },
    52: { name: '中国镲', en: 'Chinese Cymbal', group: 'cymbal' },
    53: { name: '镲铃', en: 'Ride Bell', group: 'cymbal' },
    54: { name: '铃鼓', en: 'Tambourine', group: 'perc' },
    55: { name: '水镲', en: 'Splash Cymbal', group: 'cymbal' },
    56: { name: '牛铃', en: 'Cowbell', group: 'perc' },
    57: { name: '吊镲 2', en: 'Crash Cymbal 2', group: 'cymbal' },
    59: { name: '叮叮镲 2', en: 'Ride Cymbal 2', group: 'cymbal' },
    70: { name: '沙锤', en: 'Maracas', group: 'perc' },
    75: { name: '响板', en: 'Claves', group: 'perc' },
    76: { name: '木鱼（高）', en: 'Hi Wood Block', group: 'perc' },
    77: { name: '木鱼（低）', en: 'Low Wood Block', group: 'perc' },
    80: { name: '方波', en: 'Square Click', group: 'perc' },
    81: { name: '三角铁', en: 'Open Triangle', group: 'perc' },
    82: { name: '三角铁（闷）', en: 'Mute Triangle', group: 'perc' }
  };
  var DRUM_GROUP_ORDER = { cymbal: 0, hat: 1, perc: 2, snare: 3, tom: 4, kick: 5, unknown: 9 };
  var DRUM_GROUP_COLOR = {
    kick: '#bd5b35',
    snare: '#c99a45',
    hat: '#3f6b54',
    cymbal: '#7e957f',
    tom: '#a34826',
    perc: '#34493e',
    unknown: '#6e7266'
  };
  var DRUM_GRID_STEP = 0.25;

  /* 色板（与 styles.css 视觉体系一致，自带 fallback；SVG 中使用绝对值以保证下载 SVG 独立可读） */
  var COL = {
    paper: '#faf5ec',
    paperSoft: '#f8f3ea',
    paper2: '#ebe2d1',
    ink: '#1c2b24',
    ink2: '#263b31',
    ink3: '#34493e',
    accent: '#bd5b35',
    accent2: '#a34826',
    accentSoft: '#f2ddcd',
    ochre: '#c99a45',
    green: '#3f6b54',
    sage: '#7e957f',
    sageSoft: '#e2e8dc',
    mute: '#6e7266',
    charcoal: '#23241f',
    line: 'rgba(28,43,36,0.13)',
    line2: 'rgba(28,43,36,0.23)',
    line3: 'rgba(28,43,36,0.42)'
  };
  var SERIF = "'Songti SC', STSong, SimSun, 'Noto Serif SC', Georgia, 'Times New Roman', serif";
  var SANS = "'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', 'Hiragino Sans GB', system-ui, sans-serif";
  var MONO = "Consolas, 'Liberation Mono', Menlo, monospace";
  var MUSIC_FONT = "'Segoe UI Symbol', 'Cambria Math', 'Apple Symbols', 'Noto Music', 'Noto Sans Symbols 2', 'Arial Unicode MS', serif";

  function isNum(v) {
    return typeof v === 'number' ? isFinite(v) : (typeof v === 'string' && v.trim() !== '' && isFinite(Number(v)));
  }
  function toNum(v, d) {
    return isNum(v) ? Number(v) : d;
  }
  function round6(v) {
    var r = Math.round(Number(v) * 1e6) / 1e6;
    return r === 0 ? 0 : r;
  }
  function clamp(v, lo, hi) {
    return v < lo ? lo : (v > hi ? hi : v);
  }
  function clampInt(v, lo, hi) {
    return clamp(Math.round(v), lo, hi);
  }
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }
  function fnum(n) {
    var v = Number(n);
    if (!isFinite(v)) return '0';
    var r = Math.round(v * 100) / 100;
    return String(r === 0 ? 0 : r);
  }
  function repeatStr(s, n) {
    var out = '';
    for (var i = 0; i < n; i++) out += s;
    return out;
  }
  function fmtBeat(v) {
    var n = round6(Number(v));
    if (!isFinite(n)) return '?';
    return String(n);
  }

  /* ======================================================================
   * 1. 音名 / MIDI / 调性
   * ==================================================================== */

  function midiToName(midi) {
    var m = Math.round(toNum(midi, 60));
    var pc = ((m % 12) + 12) % 12;
    return SHARP_NAMES[pc] + (Math.floor(m / 12) - 1);
  }

  function parseNoteName(name) {
    if (typeof name !== 'string') return null;
    var m = /^\s*([A-Ga-g])([#b♯♭]?)(-?\d+)?\s*$/.exec(name);
    if (!m) return null;
    var letter = m[1].toUpperCase();
    var acc = m[2] === '♯' ? '#' : (m[2] === '♭' ? 'b' : (m[2] || ''));
    var octave = m[3] !== undefined ? parseInt(m[3], 10) : null;
    var pc = (((LETTER_PC[letter] + (acc === '#' ? 1 : (acc === 'b' ? -1 : 0))) % 12) + 12) % 12;
    return {
      letter: letter,
      accidental: acc,
      octave: octave,
      pc: pc,
      midi: octave === null ? null : (octave + 1) * 12 + pc
    };
  }

  function nameToMidi(name) {
    var p = parseNoteName(name);
    return p && p.octave !== null ? p.midi : null;
  }

  function parseKey(key) {
    var raw = String(key == null ? '' : key).trim();
    var tonicName = 'C';
    var tonicPc = 0;
    var mode = 'major';
    var hasTonic = false;
    var hasMode = false;
    if (raw) {
      var parts = raw.split(/\s+/);
      var tp = parseNoteName(parts[0]);
      if (tp && tp.octave === null) {
        tonicPc = tp.pc;
        tonicName = SHARP_NAMES[tonicPc];
        hasTonic = true;
      }
      if (parts.length > 1) {
        var rest = parts.slice(1).join(' ').toLowerCase().replace(/[\s\-]+/g, '_');
        if (MODE_ALIASES[rest]) {
          mode = MODE_ALIASES[rest];
          hasMode = true;
        }
      }
    }
    return {
      raw: raw,
      tonicPc: tonicPc,
      tonicName: tonicName,
      mode: mode,
      hasTonic: hasTonic,
      hasMode: hasMode,
      modeLabel: MODE_CN[mode] || mode,
      key: tonicName + ' ' + mode
    };
  }

  /**
   * 由主音与调式推出音阶拼写（音名字母按调式级数排列，如 A 弗里吉亚→A Bb C D E F G、
   * D 弗里吉亚属→D Eb F# G A Bb C）；遇到需要重升/重降的极端调（如 D# 大调）则退回升号拼写。
   */
  function scaleNamesFromKey(parsed) {
    var intervals = MODE_INTERVALS[parsed.mode] || MODE_INTERVALS.major;
    var tonicLetterIdx = LETTER_INDEX[SHARP_NAMES[parsed.tonicPc].charAt(0)];
    var names = [];
    var ok = true;
    for (var i = 0; i < intervals.length; i++) {
      var letter = LETTERS[(tonicLetterIdx + i) % 7];
      var pc = (parsed.tonicPc + intervals[i]) % 12;
      var diff = pc - LETTER_PC[letter];
      while (diff > 6) diff -= 12;
      while (diff < -6) diff += 12;
      if (diff > 1 || diff < -1) { ok = false; break; }
      names.push(letter + (diff === 1 ? '#' : (diff === -1 ? 'b' : '')));
    }
    if (!ok) {
      names = intervals.map(function (semi) {
        return SHARP_NAMES[(parsed.tonicPc + semi) % 12];
      });
    }
    return names;
  }

  /**
   * 读取工程的调性信息：tonic / mode / key_display / scale_notes / 1= 主音。
   * project.key（完整调性，如 "D dorian"）优先；key 缺主音/调式时再由 project.tonic / project.mode 补齐；
   * 缺 key、缺 scale_notes 时按调式推导。scale_notes 始终以主音开头（1=主音）。
   */
  function keyInfo(project) {
    project = project || {};
    var parsed = parseKey(project.key || '');
    if (!parsed.hasTonic && project.tonic) {
      var tp = parseNoteName(String(project.tonic));
      if (tp && tp.octave === null) {
        parsed.tonicPc = tp.pc;
        parsed.tonicName = SHARP_NAMES[tp.pc];
      }
    }
    if (!parsed.hasMode && project.mode) {
      var mkey = String(project.mode).toLowerCase().replace(/[\s\-]+/g, '_');
      if (MODE_ALIASES[mkey]) parsed.mode = MODE_ALIASES[mkey];
    }
    var scaleNames = [];
    if (Array.isArray(project.scale_notes)) {
      scaleNames = project.scale_notes.map(function (s) {
        var p = parseNoteName(String(s));
        return p ? p.letter + p.accidental : null;
      }).filter(Boolean);
    }
    if (scaleNames.length !== 7) scaleNames = scaleNamesFromKey(parsed);
    var scalePcs = scaleNames.map(function (s) { return parseNoteName(s).pc; });
    var idx = scalePcs.indexOf(parsed.tonicPc);
    if (idx < 0) {
      scaleNames = scaleNamesFromKey(parsed);
      scalePcs = scaleNames.map(function (s) { return parseNoteName(s).pc; });
    } else if (idx > 0) {
      scaleNames = scaleNames.slice(idx).concat(scaleNames.slice(0, idx));
      scalePcs = scalePcs.slice(idx).concat(scalePcs.slice(0, idx));
    }
    var modeLabel = MODE_CN[parsed.mode] || parsed.mode;
    var keyLabel = (typeof project.key_display === 'string' && project.key_display.trim())
      ? project.key_display.trim()
      : (parsed.tonicName + ' ' + modeLabel);
    return {
      tonicName: parsed.tonicName,
      tonicPc: parsed.tonicPc,
      mode: parsed.mode,
      modeLabel: modeLabel,
      keyLabel: keyLabel,
      key: parsed.tonicName + ' ' + parsed.mode,
      scaleNames: scaleNames,
      scalePcs: scalePcs,
      tonicMidi: 60 + parsed.tonicPc,
      oneLabel: '1=' + parsed.tonicName
    };
  }

  function scaleSpellings(info) {
    var byLetter = {};
    var byPc = {};
    (info.scaleNames || []).forEach(function (name) {
      var p = parseNoteName(name);
      if (!p) return;
      byLetter[p.letter] = { name: name, letter: p.letter, accidental: p.accidental, pc: p.pc };
      if (byPc[p.pc] === undefined) byPc[p.pc] = { name: name, letter: p.letter, accidental: p.accidental, pc: p.pc };
    });
    return { byLetter: byLetter, byPc: byPc };
  }

  /* ======================================================================
   * 2. 拍号 / 段落 / 吸附 / 网格
   * ==================================================================== */

  function parseMeter(meter) {
    var m = /^\s*(\d+)\s*\/\s*(\d+)\s*$/.exec(String(meter == null ? '' : meter));
    if (!m) return { num: 4, den: 4, beatsPerBar: 4, label: '4/4' };
    var num = parseInt(m[1], 10);
    var den = parseInt(m[2], 10);
    if (!num || !den) return { num: 4, den: 4, beatsPerBar: 4, label: '4/4' };
    return { num: num, den: den, beatsPerBar: num * 4 / den, label: num + '/' + den };
  }

  function beatsPerBar(meter) {
    return parseMeter(meter).beatsPerBar;
  }

  function resolveForm(x) {
    if (Array.isArray(x)) return x;
    if (x && Array.isArray(x.form)) return x.form;
    return [];
  }

  function resolveTotalBeats(project, form, notes) {
    if (project && !Array.isArray(project)) {
      var tb = toNum(project.total_beats, NaN);
      if (isFinite(tb) && tb > 0) return tb;
    }
    var f = form || resolveForm(project);
    if (f && f.length) {
      var last = f[f.length - 1];
      var end = toNum(last.start_beat, 0) + toNum(last.duration_beats, 0);
      if (end > 0) return end;
    }
    var maxEnd = 0;
    (notes || []).forEach(function (n) {
      var e = toNum(n.start, 0) + toNum(n.dur, 0);
      if (e > maxEnd) maxEnd = e;
    });
    return maxEnd;
  }

  /** 按拍数找段落：start <= beat < end（边界归下一段；全曲末尾返回 null）。 */
  function findSection(formOrProject, beat) {
    var form = resolveForm(formOrProject);
    var b = toNum(beat, NaN);
    if (!isFinite(b)) return null;
    for (var i = 0; i < form.length; i++) {
      var sec = form[i];
      var st = toNum(sec.start_beat, 0);
      var du = toNum(sec.duration_beats, 0);
      if (b >= st - EPS && b < st + du - EPS) return sec;
    }
    return null;
  }

  /** 吸附到最近的 grid 网格（默认 0.25 拍），避免浮点毛刺。 */
  function snap(value, grid) {
    var g = toNum(grid, 0.25);
    if (!isFinite(g) || g <= 0) g = 0.25;
    var v = Number(value);
    if (!isFinite(v)) return 0;
    return round6(Math.round(v / g) * g);
  }

  function barCount(totalBeats, bpb) {
    var n = Math.ceil((toNum(totalBeats, 0) - EPS) / bpb);
    return Math.max(1, n);
  }

  function buildBars(totalBeats, bpb, form) {
    var n = barCount(totalBeats, bpb);
    var bars = [];
    for (var i = 0; i < n; i++) {
      var start = round6(i * bpb);
      var end = round6((i + 1) * bpb);
      var sec = findSection(form, start + 1e-5);
      bars.push({
        index: i,
        number: i + 1,
        startBeat: start,
        endBeat: end,
        section: sec ? (sec.id || sec.name || null) : null
      });
    }
    return bars;
  }

  /* ======================================================================
   * 3. 吉他 / 贝斯指板映射
   * ==================================================================== */

  function mapToTuning(midi, tuning, opts) {
    opts = opts || {};
    var maxFret = opts.maxFret === undefined ? DEFAULT_MAX_FRET : toNum(opts.maxFret, DEFAULT_MAX_FRET);
    if (!(maxFret >= 0)) maxFret = DEFAULT_MAX_FRET;
    var pitch = Math.round(toNum(midi, NaN));
    if (!isFinite(pitch)) {
      return { playable: false, string: -1, fret: null, midi: pitch, reason: '无效音高', maxFret: maxFret };
    }
    var prev = toNum(opts.prevFret, NaN);
    var best = null;
    for (var s = 0; s < tuning.length; s++) {
      var fret = pitch - tuning[s];
      if (fret < 0 || fret > maxFret) continue;
      var score = fret;
      if (isFinite(prev)) score += 0.35 * Math.abs(fret - prev);
      if (!best || score < best.score - 1e-9 || (Math.abs(score - best.score) < 1e-9 && fret < best.fret)) {
        best = { string: s, fret: fret, score: score };
      }
    }
    if (!best) {
      return {
        playable: false,
        string: -1,
        fret: null,
        midi: pitch,
        reason: pitch < tuning[0] ? '低于最低空弦' : '高于可演奏品位',
        maxFret: maxFret
      };
    }
    return { playable: true, string: best.string, fret: best.fret, midi: pitch, reason: '', maxFret: maxFret };
  }

  function mapToGuitar(midi, opts) {
    var r = mapToTuning(midi, GUITAR_TUNING, opts);
    r.instrument = 'guitar';
    r.kind = 'guitar';
    r.stringName = r.string >= 0 ? GUITAR_STRING_NAMES[r.string] : null;
    return r;
  }

  function mapToBass(midi, opts) {
    var r = mapToTuning(midi, BASS_TUNING, opts);
    r.instrument = 'bass';
    r.kind = 'bass';
    r.stringName = r.string >= 0 ? BASS_STRING_NAMES[r.string] : null;
    return r;
  }

  function isBassInstrument(instrumentId) {
    return String(instrumentId || '') === 'bass';
  }

  function tabTuning(instrumentId) {
    if (isBassInstrument(instrumentId)) {
      return {
        kind: 'bass',
        tuning: BASS_TUNING.slice(),
        names: BASS_STRING_NAMES.slice(),
        nStrings: 4,
        label: '贝斯四线谱',
        tuningLabel: 'E A D G',
        rangeText: 'E1–G4'
      };
    }
    return {
      kind: 'guitar',
      tuning: GUITAR_TUNING.slice(),
      names: GUITAR_STRING_NAMES.slice(),
      nStrings: 6,
      label: '吉他六线谱',
      tuningLabel: 'E A D G B E',
      rangeText: 'E2–E6'
    };
  }

  function mapToTab(midi, instrumentId, opts) {
    return isBassInstrument(instrumentId) ? mapToBass(midi, opts) : mapToGuitar(midi, opts);
  }

  /* ======================================================================
   * 4. 时值 / 简谱音级
   * ==================================================================== */

  /* 五线谱音符符头/符干/符尾的近似表示（非标准时值取最接近的标准形） */
  var STAFF_GLYPHS = [
    { value: 8, base: 8, dots: 0 },
    { value: 6, base: 4, dots: 1 },
    { value: 4, base: 4, dots: 0 },
    { value: 3, base: 2, dots: 1 },
    { value: 2, base: 2, dots: 0 },
    { value: 1.5, base: 1, dots: 1 },
    { value: 1, base: 1, dots: 0 },
    { value: 0.75, base: 0.5, dots: 1 },
    { value: 0.5, base: 0.5, dots: 0 },
    { value: 0.375, base: 0.25, dots: 1 },
    { value: 0.25, base: 0.25, dots: 0 },
    { value: 0.125, base: 0.125, dots: 0 }
  ];

  function staffDurationGlyph(dur) {
    var d = toNum(dur, 1);
    if (!isFinite(d) || d <= 0) d = 1;
    var best = null;
    for (var i = 0; i < STAFF_GLYPHS.length; i++) {
      var g = STAFF_GLYPHS[i];
      var diff = Math.abs(g.value - d);
      if (!best || diff < best.diff - 1e-9 || (Math.abs(diff - best.diff) < 1e-9 && g.value < best.g.value)) {
        best = { g: g, diff: diff };
      }
    }
    var pick = best.g;
    var base = pick.base;
    var info = {
      value: pick.value,
      base: base,
      dots: pick.dots,
      exact: Math.abs(pick.value - d) < 1e-9,
      approx: Math.abs(pick.value - d) > 1e-9
    };
    if (base >= 4) {
      info.stem = false;
      info.filled = false;
      info.flags = 0;
    } else if (base >= 2) {
      info.stem = true;
      info.filled = false;
      info.flags = 0;
    } else {
      info.stem = true;
      info.filled = true;
      info.flags = base === 1 ? 0 : (base === 0.5 ? 1 : (base === 0.25 ? 2 : 3));
    }
    return info;
  }

  var FRACTION_LABELS = {
    '0.125': '⅛', '0.25': '¼', '0.375': '⅜', '0.5': '½', '0.625': '⅝', '0.75': '¾', '0.875': '⅞',
    '1.25': '1¼', '1.5': '1½', '1.75': '1¾', '2.25': '2¼', '2.5': '2½', '2.75': '2¾', '3.5': '3½'
  };
  function formatBeats(v) {
    var n = round6(Number(v));
    if (!isFinite(n)) return '?';
    return FRACTION_LABELS[String(n)] || String(n);
  }

  /** 简谱节奏记号：下划线数（八分/十六分…）、附点、增时线（–）以及非标准时值的精确标注。 */
  var JP_STD = [0.125, 0.25, 0.375, 0.5, 0.75, 1, 1.5, 2, 3, 4];
  function rhythmForDur(dur) {
    var d = round6(toNum(dur, 1));
    if (!isFinite(d) || d <= 0) d = 1;
    var out = null;
    var exact = false;
    if (Math.abs(d - 0.125) < 1e-9) { out = { underlines: 3, dots: 0, dashes: 0 }; exact = true; }
    else if (Math.abs(d - 0.25) < 1e-9) { out = { underlines: 2, dots: 0, dashes: 0 }; exact = true; }
    else if (Math.abs(d - 0.375) < 1e-9) { out = { underlines: 2, dots: 1, dashes: 0 }; exact = true; }
    else if (Math.abs(d - 0.5) < 1e-9) { out = { underlines: 1, dots: 0, dashes: 0 }; exact = true; }
    else if (Math.abs(d - 0.75) < 1e-9) { out = { underlines: 1, dots: 1, dashes: 0 }; exact = true; }
    else if (Math.abs(d - 1) < 1e-9) { out = { underlines: 0, dots: 0, dashes: 0 }; exact = true; }
    else if (Math.abs(d - 1.5) < 1e-9) { out = { underlines: 0, dots: 1, dashes: 0 }; exact = true; }
    else if (d >= 2 && Math.abs(d - Math.round(d)) < 1e-9) {
      out = { underlines: 0, dots: 0, dashes: Math.round(d) - 1 };
      exact = true;
    }
    if (!out) {
      /* 非标准时值：取最接近的标准时值形状 + 精确拍数标注（如 0.45 拍） */
      var best = null;
      for (var i = 0; i < JP_STD.length; i++) {
        var diff = Math.abs(JP_STD[i] - d);
        if (!best || diff < best.diff - 1e-9 || (Math.abs(diff - best.diff) < 1e-9 && JP_STD[i] < best.v)) {
          best = { v: JP_STD[i], diff: diff };
        }
      }
      var stdDur = best.v;
      if (stdDur === 0.125) out = { underlines: 3, dots: 0, dashes: 0 };
      else if (stdDur === 0.25) out = { underlines: 2, dots: 0, dashes: 0 };
      else if (stdDur === 0.375) out = { underlines: 2, dots: 1, dashes: 0 };
      else if (stdDur === 0.5) out = { underlines: 1, dots: 0, dashes: 0 };
      else if (stdDur === 0.75) out = { underlines: 1, dots: 1, dashes: 0 };
      else if (stdDur === 1.5) out = { underlines: 0, dots: 1, dashes: 0 };
      else if (stdDur >= 2) out = { underlines: 0, dots: 0, dashes: Math.round(stdDur) - 1 };
      else out = { underlines: 0, dots: 0, dashes: 0 };
      out.approx = true;
      out.ann = formatBeats(d);
      out.glyphDur = stdDur;
    } else {
      out.approx = false;
      out.ann = '';
      out.glyphDur = d;
    }
    return out;
  }

  /**
   * 首调简谱：返回 { digit(1-7), accidental(''|'#'|'b'), octave(相对主音八度，0 为 1 所在八度),
   *              inScale, text(如 '#4'), label(如 '3′'), rel }。
   * 调内音：按 scale_notes 的级数（1 = 主音）。调外音：就近音级 + #/b。
   */
  function midiToJianpu(midi, projectOrInfo) {
    var info = (projectOrInfo && projectOrInfo.scalePcs) ? projectOrInfo : keyInfo(projectOrInfo || {});
    var m = Math.round(toNum(midi, 60));
    var pc = ((m % 12) + 12) % 12;
    var scalePcs = info.scalePcs && info.scalePcs.length ? info.scalePcs : MODE_INTERVALS.major.map(function (x) { return x; });
    var tonicPc = info.tonicPc || 0;
    var rel = ((pc - tonicPc) % 12 + 12) % 12;
    var intervals = scalePcs.map(function (p) { return ((p - tonicPc) % 12 + 12) % 12; });
    var degreeIdx = -1;
    for (var i = 0; i < scalePcs.length; i++) {
      if (scalePcs[i] === pc) { degreeIdx = i; break; }
    }
    var accidental = '';
    var inScale = degreeIdx >= 0;
    if (!inScale) {
      /* 优先按音名拼写字母映射到同字母的音级：D 大调 F→b3、G#→#4、C→b7；
         多利亚 F#→#3、和声小调 C#→#3、D#→#4、弗里吉亚属 E→#2 等，调外音记法更自然。 */
      var resolved = false;
      var letter = SHARP_NAMES[pc].charAt(0);
      var byLetter = {};
      if (Array.isArray(info.scaleNames) && info.scaleNames.length) {
        for (var si = 0; si < info.scaleNames.length; si++) {
          var sn = parseNoteName(info.scaleNames[si]);
          if (sn) byLetter[sn.letter] = { index: si, pc: sn.pc };
        }
      }
      var letterHit = byLetter[letter];
      if (letterHit && letterHit.index < intervals.length) {
        var ldiff = rel - intervals[letterHit.index];
        while (ldiff > 6) ldiff -= 12;
        while (ldiff < -6) ldiff += 12;
        if (Math.abs(ldiff) === 1) {
          degreeIdx = letterHit.index;
          accidental = ldiff > 0 ? '#' : 'b';
          resolved = true;
        }
      }
      if (!resolved) {
        /* 兜底：按半音就近找音级（# 为升高下级，b 为降低上级） */
        var cands = [];
        for (var d = 0; d < intervals.length; d++) {
          var diff = rel - intervals[d];
          if (Math.abs(diff) > 6) continue;
          if (diff === 1) cands.push({ degree: d, accidental: '#' });
          else if (diff === -1) cands.push({ degree: d, accidental: 'b' });
        }
        if (!cands.length) {
          var best = null;
          for (var d2 = 0; d2 < intervals.length; d2++) {
            var dd = rel - intervals[d2];
            if (dd > 6) dd -= 12;
            if (dd < -6) dd += 12;
            if (!best || Math.abs(dd) < Math.abs(best.dd)) best = { degree: d2, dd: dd };
          }
          degreeIdx = best.degree;
          accidental = best.dd >= 0 ? '#' : 'b';
        } else if (cands.length === 1) {
          degreeIdx = cands[0].degree;
          accidental = cands[0].accidental;
        } else {
          /* 常用记法：1、4、5 级上方偏用升号（#1 #4 #5），2、3、6、7 级上方偏用降号（b3 b7 等） */
          var sharpCand = null;
          var flatCand = null;
          for (var c = 0; c < cands.length; c++) {
            if (cands[c].accidental === '#') sharpCand = cands[c];
            else flatCand = cands[c];
          }
          if (sharpCand && flatCand) {
            var lowerDeg = sharpCand.degree + 1;
            var bestCand = (lowerDeg === 1 || lowerDeg === 4 || lowerDeg === 5) ? sharpCand : flatCand;
            degreeIdx = bestCand.degree;
            accidental = bestCand.accidental;
          } else {
            degreeIdx = cands[0].degree;
            accidental = cands[0].accidental;
          }
        }
      }
    }
    var tonicMidi = info.tonicMidi === undefined ? (60 + tonicPc) : info.tonicMidi;
    var octave = Math.floor((m - tonicMidi) / 12);
    var digit = degreeIdx + 1;
    var marks = octave > 0 ? repeatStr("'", octave) : (octave < 0 ? repeatStr(',', -octave) : '');
    return {
      digit: digit,
      accidental: accidental,
      octave: octave,
      inScale: inScale,
      text: accidental + digit,
      label: accidental + digit + marks,
      rel: rel
    };
  }

  /* ======================================================================
   * 5. 音符归一化与写谱核心操作（纯函数）
   * ==================================================================== */

  function normalizeVel(v) {
    if (!isNum(v)) return 90;
    return clampInt(Number(v), 1, 127);
  }

  /**
   * 归一化音符：只保留 {start,dur,pitch,name,vel,section}，补全 name/vel/section，
   * 按 start 再 pitch 升序；不修改入参；非法项（非数字/时值<=0）会被丢弃。
   * form/project 传入时 section 按 start 所在段落重算。
   */
  function normalizeNotes(notes, formOrProject) {
    if (!Array.isArray(notes)) return [];
    var form = resolveForm(formOrProject);
    var out = [];
    for (var i = 0; i < notes.length; i++) {
      var n = notes[i];
      if (!n || typeof n !== 'object') continue;
      var start = toNum(n.start, NaN);
      var dur = toNum(n.dur, NaN);
      var pitch = toNum(n.pitch, NaN);
      if (!isFinite(start) || !isFinite(dur) || !isFinite(pitch)) continue;
      if (dur <= 0) continue;
      var p = clampInt(pitch, 0, 127);
      var sec = form.length ? findSection(form, start) : null;
      out.push({
        start: round6(start),
        dur: round6(dur),
        pitch: p,
        name: midiToName(p),
        vel: normalizeVel(n.vel),
        section: sec ? sec.id : (typeof n.section === 'string' ? n.section : '')
      });
    }
    out.sort(compareNotes);
    return out;
  }

  function compareNotes(a, b) {
    var ds = a.start - b.start;
    if (Math.abs(ds) > 1e-9) return ds;
    return a.pitch - b.pitch;
  }

  /** 返回与 start+pitch 相同的音符下标（找不到返回 -1）。 */
  function findNoteAt(notes, start, pitch, eps) {
    if (!Array.isArray(notes)) return -1;
    var e = isNum(eps) ? Number(eps) : EPS;
    var s = toNum(start, NaN);
    var p = Math.round(toNum(pitch, NaN));
    for (var i = 0; i < notes.length; i++) {
      var n = notes[i];
      if (!n) continue;
      if (Math.abs(toNum(n.start, NaN) - s) <= e && Math.round(toNum(n.pitch, NaN)) === p) return i;
    }
    return -1;
  }

  /**
   * 查找与 [start, start+dur) 时间重叠的第一个音符下标（找不到返回 -1）。
   * opts.excludeIndex 可排除自身（移动/改时值时用）。
   */
  function findOverlap(notes, start, dur, opts) {
    opts = opts || {};
    if (!Array.isArray(notes)) return -1;
    var s = toNum(start, NaN);
    var d = toNum(dur, NaN);
    if (!isFinite(s) || !isFinite(d) || d <= 0) return -1;
    var exclude = isNum(opts.excludeIndex) ? Number(opts.excludeIndex) : -1;
    var e = s + d;
    for (var i = 0; i < notes.length; i++) {
      if (i === exclude) continue;
      var n = notes[i];
      if (!n) continue;
      var ns = toNum(n.start, NaN);
      var nd = toNum(n.dur, NaN);
      if (!isFinite(ns) || !isFinite(nd)) continue;
      if (ns < e - EPS && ns + nd > s + EPS) return i;
    }
    return -1;
  }

  /**
   * 单旋律轨（role=="lead"）的空隙计算：给定起点与期望时值，返回该处可用的最大时值。
   * 若起点落在已有音符内（含同起点）→ blocked；否则按“下一个音符的起点”截断，并向下取整到 grid。
   * 返回 {blocked, nextStart, dur, shortened, fits}。
   */
  function monophonicGap(notes, start, maxDur, opts) {
    opts = opts || {};
    var s = toNum(start, NaN);
    var md = toNum(maxDur, NaN);
    var g = toNum(opts.grid, 0.25);
    if (!(g > 0)) g = 0.25;
    var exclude = isNum(opts.excludeIndex) ? Number(opts.excludeIndex) : -1;
    var out = { blocked: null, nextStart: null, dur: 0, shortened: false, fits: false };
    if (!Array.isArray(notes) || !isFinite(s) || !isFinite(md) || md <= 0) return out;
    var next = null;
    for (var i = 0; i < notes.length; i++) {
      if (i === exclude) continue;
      var n = notes[i];
      if (!n) continue;
      var ns = toNum(n.start, NaN);
      var nd = toNum(n.dur, NaN);
      if (!isFinite(ns) || !isFinite(nd)) continue;
      var ne = ns + nd;
      if (ns < s - EPS && ne > s + EPS) { out.blocked = n; return out; }
      if (Math.abs(ns - s) <= EPS) { out.blocked = n; return out; }
      if (ns > s + EPS && (next === null || ns < next)) next = ns;
    }
    out.nextStart = next;
    var allowed = next === null ? md : Math.min(md, next - s);
    if (allowed < md - EPS) {
      allowed = Math.floor((allowed + EPS) / g) * g;
      out.shortened = true;
    }
    allowed = round6(allowed);
    if (allowed < g - EPS) { out.dur = 0; out.fits = false; return out; }
    out.dur = allowed;
    out.fits = true;
    return out;
  }

  /**
   * 主旋律轨写谱时的“找空隙”逻辑：从点击的 start 出发，在所在段落内按 0.25 拍网格
   * 向外寻找最近的可放置位置（优先向后），必要时按到下一个音符的空隙缩短时值。
   * 返回 {ok, start, dur, moved, shortened, section, error}；整段排满则 ok=false。
   */
  function findFreeSlotForMonophonic(notes, start, maxDur, formOrProject, opts) {
    opts = opts || {};
    var g = toNum(opts.grid, 0.25);
    if (!(g > 0)) g = 0.25;
    var form = resolveForm(formOrProject);
    var s = round6(toNum(start, NaN));
    var md = round6(toNum(maxDur, NaN));
    if (!isFinite(s) || !isFinite(md) || md <= 0) return { ok: false, error: '音符参数无效。' };
    var sec = form.length ? findSection(form, s) : null;
    if (form.length && !sec) return { ok: false, error: '超出段落范围：起点第 ' + fmtBeat(s) + ' 拍不在任何段落内。' };
    var lo = sec ? toNum(sec.start_beat, 0) : 0;
    var hi = sec ? lo + toNum(sec.duration_beats, 0) : s + 16;
    if (s < lo - EPS) return { ok: false, error: '超出段落范围：起点不在段落内。' };
    var maxSteps = Math.ceil((hi - lo) / g) + 1;
    for (var step = 0; step < maxSteps; step++) {
      var offs = step === 0 ? [0] : [step, -step];
      for (var k = 0; k < offs.length; k++) {
        var cand = round6(s + offs[k] * g);
        if (cand < lo - EPS || cand + g > hi + EPS) continue;
        // 段落剩余空间也限制可用时值（不能越过段末；UI 新增仍严格受段落约束）
        var room = round6(hi - cand);
        var mdEff = sec ? Math.min(md, room) : md;
        if (mdEff < g - EPS) continue;
        var gap = monophonicGap(notes, cand, mdEff, { grid: g });
        if (!gap.fits) continue;
        return {
          ok: true,
          start: cand,
          dur: gap.dur,
          moved: Math.abs(cand - s) > EPS,
          shortened: gap.dur < md - EPS,
          section: sec,
          error: null
        };
      }
    }
    return {
      ok: false,
      error: sec
        ? ('主旋律轨的「' + (sec.name || sec.id) + '」这一段已经排满，附近放不下新音符。请先删除或移动已有音符，或减小当前时值。')
        : '主旋律轨附近放不下新音符，请先删除或移动已有音符。'
    };
  }

  function normalizeRange(range) {
    if (!range || range.length < 2) return null;
    var lo = toNum(range[0], NaN);
    var hi = toNum(range[1], NaN);
    if (!isFinite(lo) || !isFinite(hi)) return null;
    if (hi < lo) { var t = lo; lo = hi; hi = t; }
    return [clampInt(lo, 0, 127), clampInt(hi, 0, 127)];
  }

  function pitchRangeText(range) {
    if (!range) return '';
    return midiToName(range[0]) + '–' + midiToName(range[1]);
  }

  /**
   * 校验一个音符（start/dur/pitch）能否放在当前工程：必须落在某个段落内且不越过段末；
   * 可选 range 校验乐器音域。返回 {ok, section, error}。
   */
  function validatePlacement(formOrProject, draft, opts) {
    opts = opts || {};
    var form = resolveForm(formOrProject);
    var start = toNum(draft && draft.start, NaN);
    var dur = toNum(draft && draft.dur, NaN);
    var pitch = toNum(draft && draft.pitch, NaN);
    if (!isFinite(start) || !isFinite(dur) || !isFinite(pitch)) {
      return { ok: false, section: null, error: '音符参数无效：需要数字形式的起点、时值与音高。' };
    }
    if (dur <= 0) return { ok: false, section: null, error: '时值必须大于 0。' };
    if (start < -EPS) return { ok: false, section: null, error: '超出段落范围：音符起点不能小于 0。' };
    var range = normalizeRange(opts.range);
    if (range && (pitch < range[0] - EPS || pitch > range[1] + EPS)) {
      return {
        ok: false,
        section: null,
        error: '超出乐器音域：' + midiToName(pitch) + '（' + Math.round(pitch) + '）不在 ' + pitchRangeText(range) +
          '（' + range[0] + '–' + range[1] + '）之间。'
      };
    }
    if (form.length) {
      var sec = findSection(form, start);
      if (!sec) {
        return { ok: false, section: null, error: '超出段落范围：起点第 ' + fmtBeat(start) + ' 拍不在任何段落内。' };
      }
      var end = toNum(sec.start_beat, 0) + toNum(sec.duration_beats, 0);
      if (start + dur > end + EPS) {
        return {
          ok: false,
          section: sec,
          error: '超出段落范围：「' + (sec.name || sec.id) + '」在第 ' + fmtBeat(end) + ' 拍结束，放不下从第 ' +
            fmtBeat(start) + ' 拍开始、时值 ' + fmtBeat(dur) + ' 拍的音符。请缩短时值或换个位置。'
        };
      }
      return { ok: true, section: sec, error: null };
    }
    return { ok: true, section: null, error: null };
  }

  /**
   * 在 notes 中新增一个音符。返回 {ok, notes, index, note, error, reason, duplicate}；
   * 失败时 notes 为归一化后的副本，绝不修改入参。重复（同 start 同 pitch）返回 duplicate。
   */
  function addNote(notes, draft, opts) {
    opts = opts || {};
    var form = resolveForm(opts.form || opts.project);
    var base = normalizeNotes(notes, form.length ? form : undefined);
    var start = round6(toNum(draft && draft.start, NaN));
    var dur = round6(toNum(draft && draft.dur, NaN));
    var pitch = Math.round(toNum(draft && draft.pitch, NaN));
    var check = validatePlacement(form, { start: start, dur: dur, pitch: pitch }, { range: opts.range });
    if (!check.ok) return { ok: false, notes: base, error: check.error, reason: 'invalid' };
    var dup = findNoteAt(base, start, pitch);
    if (dup >= 0) {
      return {
        ok: false,
        notes: base,
        index: dup,
        duplicate: true,
        reason: 'duplicate',
        error: '第 ' + fmtBeat(start) + ' 拍已有同音高的音符，已为你选中它。'
      };
    }
    var note = {
      start: start,
      dur: dur,
      pitch: pitch,
      name: midiToName(pitch),
      vel: normalizeVel(draft && draft.vel),
      section: check.section ? check.section.id : ''
    };
    var out = normalizeNotes(base.concat([note]), form.length ? form : undefined);
    var idx = findNoteAt(out, start, pitch);
    return { ok: true, notes: out, index: idx, note: out[idx], error: null };
  }

  function removeNoteAt(notes, index) {
    var base = normalizeNotes(notes);
    var i = Number(index);
    if (!(i >= 0 && i < base.length) || Math.floor(i) !== i) {
      return { ok: false, notes: base, removed: null, error: '没有可删除的音符。' };
    }
    var removed = base[i];
    var out = base.slice(0, i).concat(base.slice(i + 1));
    return { ok: true, notes: out, removed: removed, error: null };
  }

  /**
   * 移动/修改一个音符（patch 可含 start / pitch / dur / vel）。
   * 校验越界、段落、音域与重复；失败不改动。返回 {ok, notes, index, note, error}。
   */
  function moveNote(notes, index, patch, opts) {
    opts = opts || {};
    var form = resolveForm(opts.form || opts.project);
    var base = normalizeNotes(notes, form.length ? form : undefined);
    var i = Number(index);
    if (!(i >= 0 && i < base.length) || Math.floor(i) !== i) {
      return { ok: false, notes: base, error: '找不到要移动的音符。' };
    }
    var cur = base[i];
    var merged = { start: cur.start, dur: cur.dur, pitch: cur.pitch, vel: cur.vel };
    patch = patch || {};
    if (patch.start !== undefined) merged.start = round6(toNum(patch.start, NaN));
    if (patch.pitch !== undefined) merged.pitch = Math.round(toNum(patch.pitch, NaN));
    if (patch.dur !== undefined) merged.dur = round6(toNum(patch.dur, NaN));
    if (patch.vel !== undefined) merged.vel = normalizeVel(patch.vel);
    var check = validatePlacement(form, merged, { range: opts.range });
    if (!check.ok) return { ok: false, notes: base, error: check.error, reason: 'invalid' };
    var dup = findNoteAt(base, merged.start, merged.pitch);
    if (dup >= 0 && dup !== i) {
      return {
        ok: false,
        notes: base,
        error: '目标位置已有同音高的音符，无法移动。',
        reason: 'duplicate',
        duplicate: true,
        index: dup
      };
    }
    var note = {
      start: merged.start,
      dur: merged.dur,
      pitch: merged.pitch,
      name: midiToName(merged.pitch),
      vel: normalizeVel(merged.vel),
      section: check.section ? check.section.id : (cur.section || '')
    };
    var arr = base.slice();
    arr[i] = note;
    var out = normalizeNotes(arr, form.length ? form : undefined);
    var idx = findNoteAt(out, merged.start, merged.pitch);
    return { ok: true, notes: out, index: idx, note: out[idx], error: null };
  }

  /** 修改时值（保留起点/音高）；等价于 moveNote 的 dur patch。 */
  function resizeNote(notes, index, newDur, opts) {
    return moveNote(notes, index, { dur: newDur }, opts);
  }

  /**
   * 把起点调整到最近的可放置位置（用于拖动/改时值后的自动贴合，不用于“点击新增”——新增越界必须报错）。
   * 返回 {ok, start, section, clamped} 或 {ok:false, error}。
   */
  function fitStartToSection(formOrProject, start, dur) {
    var form = resolveForm(formOrProject);
    var s = round6(toNum(start, NaN));
    var d = round6(toNum(dur, NaN));
    if (!isFinite(s) || !isFinite(d) || d <= 0) return { ok: false, error: '音符参数无效。' };
    if (!form.length) return { ok: true, start: Math.max(0, s), section: null, clamped: false };
    var cur = findSection(form, s);
    if (cur) {
      var cEnd = toNum(cur.start_beat, 0) + toNum(cur.duration_beats, 0);
      if (s + d <= cEnd + EPS) return { ok: true, start: s, section: cur, clamped: false };
      if (d <= toNum(cur.duration_beats, 0) + EPS) {
        var fit = round6(clamp(s, toNum(cur.start_beat, 0), cEnd - d));
        return { ok: true, start: fit, section: cur, clamped: Math.abs(fit - s) > EPS };
      }
    }
    var best = null;
    for (var i = 0; i < form.length; i++) {
      var sec = form[i];
      var st = toNum(sec.start_beat, 0);
      var en = st + toNum(sec.duration_beats, 0);
      if (d > en - st + EPS) continue;
      var cand = round6(clamp(s, st, en - d));
      var dist = Math.abs(cand - s);
      if (!best || dist < best.dist - 1e-9 || (Math.abs(dist - best.dist) < 1e-9 && cand < best.start)) {
        best = { start: cand, section: sec, dist: dist };
      }
    }
    if (!best) {
      return { ok: false, error: '超出段落范围：时值 ' + fmtBeat(d) + ' 拍比任何段落都长，无法放置。' };
    }
    return { ok: true, start: best.start, section: best.section, clamped: Math.abs(best.start - s) > EPS };
  }

  /** 改时值时把时值收进当前段落的剩余空间；返回 {ok, dur, clamped}。 */
  function fitDurToSection(formOrProject, start, dur, opts) {
    opts = opts || {};
    var minDur = toNum(opts.minDur, 0.25);
    if (!(minDur > 0)) minDur = 0.25;
    var form = resolveForm(formOrProject);
    var s = round6(toNum(start, NaN));
    var d = round6(toNum(dur, NaN));
    if (!isFinite(s) || !isFinite(d)) return { ok: false, error: '音符参数无效。' };
    if (!form.length) return { ok: true, dur: Math.max(d, minDur), clamped: d < minDur };
    var sec = findSection(form, s);
    if (!sec) return { ok: false, error: '超出段落范围：起点不在任何段落内。' };
    var maxDur = round6(toNum(sec.start_beat, 0) + toNum(sec.duration_beats, 0) - s);
    if (maxDur < minDur - EPS) {
      return { ok: false, error: '超出段落范围：该位置距离段落结束不足 ' + fmtBeat(minDur) + ' 拍，无法放置音符。' };
    }
    var outDur = round6(Math.min(d, maxDur));
    if (outDur < minDur) outDur = round6(Math.min(minDur, maxDur));
    return { ok: true, dur: outDur, clamped: outDur < d - EPS };
  }

  /* ======================================================================
   * 6. 各视图模型（纯函数）
   * ==================================================================== */

  function chooseClef(track, instrument) {
    var id = (instrument && instrument.id) || (track && track.instrument_id) || '';
    var role = track && track.role;
    if (id === 'bass' || id === 'cello' || id === 'timpani') return 'bass';
    if (role === 'bass') return 'bass';
    var range = instrument ? normalizeRange(instrument.range) : null;
    if (range && range[1] <= 64) return 'bass';
    return 'treble';
  }

  /**
   * 五线谱模型：把每个音符映射为音名拼写 / 五线谱位置 pos（0=底线，8=顶线；可为负或 >8）、
   * 加线位置 ledger[]、和弦叠放偏移 xOffset、时值符号 glyph；并按乐器选择谱号。
   */
  function notesToStaffModel(project, notes, opts) {
    opts = opts || {};
    project = project || {};
    var info = keyInfo(project);
    var form = resolveForm(project);
    var meter = parseMeter(project.meter);
    var bpb = meter.beatsPerBar;
    var totalBeats = resolveTotalBeats(project, form, notes);
    var clef = opts.clef || chooseClef(opts.track, opts.instrument);
    var baseDiatonic = clef === 'bass' ? 18 : 30;
    var spell = scaleSpellings(info);
    var normalized = normalizeNotes(notes, project);
    var out = [];
    var lastStart = null;
    var lastDiatonic = null;
    var lastOffset = 0;
    normalized.forEach(function (n) {
      var pc = ((n.pitch % 12) + 12) % 12;
      var sp = spell.byPc[pc];
      var letter, accidental;
      if (sp) {
        letter = sp.letter;
        accidental = sp.accidental;
      } else {
        var nm = parseNoteName(n.name);
        if (!nm || nm.octave === null) nm = parseNoteName(midiToName(n.pitch));
        letter = nm.letter;
        accidental = nm.accidental;
      }
      var accVal = accidental === '#' ? 1 : (accidental === 'b' ? -1 : 0);
      var octave = Math.floor(n.pitch / 12) - 1;
      var nat = (octave + 1) * 12 + LETTER_PC[letter] + accVal;
      while (nat < n.pitch) { octave += 1; nat += 12; }
      while (nat > n.pitch) { octave -= 1; nat -= 12; }
      var diatonic = octave * 7 + LETTER_INDEX[letter];
      var pos = diatonic - baseDiatonic;
      var ledger = [];
      if (pos < 0) {
        for (var p = -2; p >= pos; p -= 2) ledger.push(p);
      } else if (pos > 8) {
        for (var p2 = 10; p2 <= pos; p2 += 2) ledger.push(p2);
      }
      var offset = 0;
      if (lastStart !== null && Math.abs(n.start - lastStart) <= EPS) {
        offset = (diatonic - lastDiatonic <= 1) ? (lastOffset + 1) : 0;
      }
      lastStart = n.start;
      lastDiatonic = diatonic;
      lastOffset = offset;
      out.push({
        start: n.start,
        dur: n.dur,
        pitch: n.pitch,
        name: n.name,
        vel: n.vel,
        section: n.section,
        letter: letter,
        accidental: accidental,
        octave: octave,
        diatonic: diatonic,
        pos: pos,
        ledger: ledger,
        xOffset: offset,
        glyph: staffDurationGlyph(n.dur),
        displayName: letter + accidental + octave
      });
    });
    var chords = (Array.isArray(project.chords) ? project.chords : []).map(function (c) {
      var bar = toNum(c.bar, 0);
      return {
        bar: bar,
        beat: c.beat !== undefined ? toNum(c.beat, bar * bpb) : bar * bpb,
        duration_beats: toNum(c.duration_beats, bpb),
        symbol: String(c.symbol || ''),
        name: String(c.name || '')
      };
    });
    return {
      clef: clef,
      baseDiatonic: baseDiatonic,
      notes: out,
      bars: buildBars(totalBeats, bpb, form),
      sections: form,
      chords: chords,
      meter: meter,
      bpb: bpb,
      totalBeats: totalBeats,
      keyInfo: info,
      scaleSpellings: spell
    };
  }

  /**
   * 六线谱/四线谱模型：按吉他（E2 A2 D3 G3 B3 E4）或贝斯（E1 A1 D2 G2）标准调弦映射；
   * 超音域音符进 omitted[]，不绘制但由视图提示。displayRow=0 表示最上面一条线（最高音弦）。
   */
  function notesToTabModel(project, notes, opts) {
    opts = opts || {};
    project = project || {};
    var track = opts.track || null;
    var instrument = opts.instrument || null;
    var instrumentId = opts.instrumentId || (track && track.instrument_id) || (instrument && instrument.id) || '';
    var conf = tabTuning(instrumentId);
    var maxFret = opts.maxFret === undefined ? DEFAULT_MAX_FRET : toNum(opts.maxFret, DEFAULT_MAX_FRET);
    if (!(maxFret >= 0)) maxFret = DEFAULT_MAX_FRET;
    var normalized = normalizeNotes(notes, project);
    var usePrev = opts.usePrevious !== false;
    var prevFret = null;
    var mapped = [];
    var omitted = [];
    normalized.forEach(function (n) {
      var r = mapToTuning(n.pitch, conf.tuning, { maxFret: maxFret, prevFret: usePrev ? prevFret : undefined });
      if (r.playable) {
        prevFret = r.fret;
        mapped.push({
          start: n.start, dur: n.dur, pitch: n.pitch, name: n.name, vel: n.vel, section: n.section,
          string: r.string, fret: r.fret, stringName: conf.names[r.string],
          displayRow: conf.nStrings - 1 - r.string, playable: true
        });
      } else {
        omitted.push({ start: n.start, dur: n.dur, pitch: n.pitch, name: n.name, reason: r.reason, playable: false });
      }
    });
    var info = keyInfo(project);
    var form = resolveForm(project);
    var meter = parseMeter(project.meter);
    return {
      kind: conf.kind,
      instrumentId: instrumentId,
      nStrings: conf.nStrings,
      tuning: conf.tuning,
      stringNames: conf.names,
      label: conf.label,
      tuningLabel: conf.tuningLabel,
      rangeText: conf.rangeText,
      notes: mapped,
      omitted: omitted,
      maxFret: maxFret,
      bars: buildBars(resolveTotalBeats(project, form, notes), meter.beatsPerBar, form),
      sections: form,
      meter: meter,
      bpb: meter.beatsPerBar,
      totalBeats: resolveTotalBeats(project, form, notes),
      keyInfo: info
    };
  }

  function jianpuNoteEntry(info, n) {
    var jp = midiToJianpu(n.pitch, info);
    var rh = rhythmForDur(n.dur);
    return { kind: 'note', pitch: n.pitch, name: n.name, vel: n.vel, dur: n.dur, rhythm: rh, ann: rh.ann, jp: jp };
  }

  function jianpuRestEvent(start, dur) {
    var rh = rhythmForDur(dur);
    return {
      kind: 'rest',
      start: round6(start),
      dur: round6(dur),
      end: round6(start + dur),
      entries: [{ kind: 'rest', dur: round6(dur), rhythm: rh, ann: rh.ann, jp: { digit: 0, accidental: '', octave: 0, inScale: true, text: '0', label: '0' } }]
    };
  }

  /**
   * 简谱模型：按小节拆分事件；同一 start 的多个音纵向叠放；空拍补休止 0；
   * 每个音符给出首调音级/八度/临时升降与节奏记号（下划线、附点、增时线、非标准时值标注）。
   */
  function notesToJianpuModel(project, notes, opts) {
    opts = opts || {};
    project = project || {};
    var info = keyInfo(project);
    var form = resolveForm(project);
    var meter = parseMeter(project.meter);
    var bpb = meter.beatsPerBar;
    var totalBeats = resolveTotalBeats(project, form, notes);
    var normalized = normalizeNotes(notes, project);
    var bars = buildBars(totalBeats, bpb, form);
    var outBars = [];
    var maxStack = 0;
    var maxOctHigh = 0;
    var maxOctLow = 0;
    bars.forEach(function (bar) {
      var barStart = bar.startBeat;
      var barEnd = bar.endBeat;
      var inBar = normalized.filter(function (n) { return n.start >= barStart - EPS && n.start < barEnd - EPS; });
      inBar.sort(compareNotes);
      var groups = [];
      inBar.forEach(function (n) {
        var g = groups[groups.length - 1];
        if (g && Math.abs(g.start - n.start) <= EPS) {
          g.notes.push(n);
          if (n.start + n.dur > g.end) g.end = n.start + n.dur;
        } else {
          groups.push({ start: n.start, end: n.start + n.dur, notes: [n] });
        }
      });
      var events = [];
      var cursor = barStart;
      groups.forEach(function (g) {
        var gap = round6(g.start - cursor);
        if (gap >= 0.25 - EPS) events.push(jianpuRestEvent(cursor, gap));
        var entries = g.notes.slice().sort(function (a, b) { return b.pitch - a.pitch; }).map(function (n) {
          return jianpuNoteEntry(info, n);
        });
        events.push({
          kind: 'notes',
          start: round6(g.start),
          dur: round6(g.end - g.start),
          end: round6(g.end),
          entries: entries
        });
        if (g.end > cursor) cursor = g.end;
      });
      var tail = round6(barEnd - cursor);
      if (tail >= 0.25 - EPS) events.push(jianpuRestEvent(cursor, tail));
      if (!events.length) events.push(jianpuRestEvent(barStart, bpb));
      events.forEach(function (ev) {
        if (ev.entries.length > maxStack) maxStack = ev.entries.length;
        ev.entries.forEach(function (en) {
          if (en.kind === 'note') {
            if (en.jp.octave > maxOctHigh) maxOctHigh = en.jp.octave;
            if (-en.jp.octave > maxOctLow) maxOctLow = -en.jp.octave;
          }
        });
      });
      outBars.push({ index: bar.index, number: bar.number, startBeat: barStart, endBeat: barEnd, section: bar.section, events: events });
    });
    return {
      bars: outBars,
      maxStack: Math.max(1, maxStack),
      maxOctaveHigh: Math.min(4, maxOctHigh),
      maxOctaveLow: Math.min(4, maxOctLow),
      meter: meter,
      bpb: bpb,
      totalBeats: totalBeats,
      keyInfo: info,
      form: form
    };
  }

  function notesToRollModel(project, notes, opts) {
    opts = opts || {};
    project = project || {};
    var info = keyInfo(project);
    var form = resolveForm(project);
    var meter = parseMeter(project.meter);
    var bpb = meter.beatsPerBar;
    var totalBeats = resolveTotalBeats(project, form, notes);
    var normalized = normalizeNotes(notes, project);
    var range = normalizeRange(opts.range);
    var minRows = opts.minRows ? Math.max(6, Math.round(toNum(opts.minRows, 12))) : 12;
    var pitches = normalized.map(function (n) { return n.pitch; });
    var minPitch = pitches.length ? Math.min.apply(null, pitches) : null;
    var maxPitch = pitches.length ? Math.max.apply(null, pitches) : null;
    var lo, hi;
    if (minPitch !== null) {
      lo = minPitch - 2;
      hi = maxPitch + 2;
    } else if (range) {
      var mid = Math.round((range[0] + range[1]) / 2);
      lo = mid - 7;
      hi = mid + 7;
    } else {
      lo = 48;
      hi = 71;
    }
    if (range) {
      lo = Math.max(lo, range[0]);
      hi = Math.min(hi, range[1]);
    }
    var span = hi - lo + 1;
    if (span < minRows) {
      var add = minRows - span;
      lo -= Math.floor(add / 2);
      hi += Math.ceil(add / 2);
    }
    if (range) {
      if (lo < range[0]) { hi += range[0] - lo; lo = range[0]; }
      if (hi > range[1]) { lo -= hi - range[1]; hi = range[1]; }
    }
    if (minPitch !== null) {
      lo = Math.min(lo, minPitch);
      hi = Math.max(hi, maxPitch);
    }
    lo = clamp(Math.round(lo), 0, 127);
    hi = clamp(Math.round(hi), 0, 127);
    if (hi < lo) hi = lo;
    var rows = [];
    for (var p = hi; p >= lo; p--) {
      var pc = ((p % 12) + 12) % 12;
      rows.push({ pitch: p, name: midiToName(p), inScale: info.scalePcs.indexOf(pc) >= 0, isC: pc === 0 });
    }
    var notesOut = normalized.map(function (n, i) {
      return { start: n.start, dur: n.dur, pitch: n.pitch, name: n.name, vel: n.vel, section: n.section, index: i, row: hi - n.pitch };
    });
    return {
      rows: rows,
      low: lo,
      high: hi,
      pitchMin: lo,
      pitchMax: hi,
      notes: notesOut,
      bars: buildBars(totalBeats, bpb, form),
      sections: form,
      meter: meter,
      bpb: bpb,
      totalBeats: totalBeats,
      keyInfo: info
    };
  }

  function drumInfo(pitch) {
    var p = Math.round(toNum(pitch, 0));
    var d = DRUM_DEFS[p];
    if (d) return { pitch: p, name: d.name, en: d.en, group: d.group, known: true, color: DRUM_GROUP_COLOR[d.group] || COL.mute };
    return { pitch: p, name: '鼓件' + p, en: 'Drum ' + p, group: 'unknown', known: false, color: DRUM_GROUP_COLOR.unknown };
  }

  function drumGroupRank(group) {
    return DRUM_GROUP_ORDER[group] === undefined ? 9 : DRUM_GROUP_ORDER[group];
  }

  /**
   * 鼓谱模型：行 = 本轨出现的鼓件（按 GM 键位映射，未知键位标「鼓件N」；自高到低按
   * 镲/踩镲/打击/军鼓/通鼓/底鼓分组排序）；命中格 col = floor(start / 0.25)。
   */
  function notesToDrumModel(project, notes, opts) {
    opts = opts || {};
    project = project || {};
    var info = keyInfo(project);
    var form = resolveForm(project);
    var meter = parseMeter(project.meter);
    var bpb = meter.beatsPerBar;
    var totalBeats = resolveTotalBeats(project, form, notes);
    var normalized = normalizeNotes(notes, project);
    var pitchSet = {};
    normalized.forEach(function (n) { pitchSet[n.pitch] = true; });
    var rows = Object.keys(pitchSet).map(function (k) { return drumInfo(Number(k)); });
    rows.sort(function (a, b) {
      return drumGroupRank(a.group) - drumGroupRank(b.group) || b.pitch - a.pitch;
    });
    var rowIndex = {};
    rows.forEach(function (r, i) { rowIndex[r.pitch] = i; });
    var hits = normalized.map(function (n) {
      var d = drumInfo(n.pitch);
      return {
        start: n.start, dur: n.dur, pitch: n.pitch, vel: n.vel, section: n.section,
        row: rowIndex[n.pitch], col: Math.floor((n.start + 1e-5) / DRUM_GRID_STEP), drum: d
      };
    });
    var gridCols = Math.max(1, Math.ceil((totalBeats - EPS) / DRUM_GRID_STEP));
    return {
      rows: rows,
      rowIndex: rowIndex,
      hits: hits,
      gridStep: DRUM_GRID_STEP,
      gridCols: gridCols,
      bpb: bpb,
      bars: buildBars(totalBeats, bpb, form),
      sections: form,
      meter: meter,
      totalBeats: totalBeats,
      keyInfo: info
    };
  }

  /* ======================================================================
   * 7. SVG 渲染（各视图）
   * ==================================================================== */

  function svgOpen(view, w, h, title, desc) {
    return '<svg xmlns="http://www.w3.org/2000/svg" class="notation-svg" data-notation-svg="' + view + '" width="' + fnum(w) + '" height="' + fnum(h) +
      '" viewBox="0 0 ' + fnum(w) + ' ' + fnum(h) + '" role="img" aria-label="' + esc(title) + '" font-family="' + esc(SERIF) + '">' +
      '<title>' + esc(title) + '</title><desc>' + esc(desc || title) + '</desc>' +
      '<rect x="0" y="0" width="' + fnum(w) + '" height="' + fnum(h) + '" fill="' + COL.paper + '"/>';
  }

  /** 段落标记：顶部细色带 + 段落名 + 虚线分界；xOf 为拍→x 的映射（简谱传入按小节累计的映射）。 */
  function renderSectionGuides(sections, xOf, opts) {
    opts = opts || {};
    var s = '';
    var list = sections || [];
    for (var i = 0; i < list.length; i++) {
      var sec = list[i];
      var st = toNum(sec.start_beat, 0);
      var du = toNum(sec.duration_beats, 0);
      var x1 = xOf(st);
      var x2 = xOf(st + du);
      if (opts.lineTop !== undefined && opts.lineBottom !== undefined && i > 0) {
        s += '<line x1="' + fnum(x1) + '" y1="' + fnum(opts.lineTop) + '" x2="' + fnum(x1) + '" y2="' + fnum(opts.lineBottom) +
          '" stroke="' + COL.line2 + '" stroke-width="1" stroke-dasharray="3 5"/>';
      }
      if (opts.strip) {
        s += '<rect x="' + fnum(x1) + '" y="' + fnum(opts.strip.y) + '" width="' + fnum(Math.max(0, x2 - x1)) + '" height="' + fnum(opts.strip.h) +
          '" fill="' + COL.accent + '" opacity="' + (i % 2 ? 0.2 : 0.45) + '"/>';
      }
      if (opts.labelY !== undefined) {
        s += '<rect x="' + fnum(x1 + 1) + '" y="' + fnum(opts.labelY - 8) + '" width="6" height="6" rx="1.5" fill="' + (i % 2 ? COL.ochre : COL.accent) + '"/>';
        s += '<text x="' + fnum(x1 + 11) + '" y="' + fnum(opts.labelY) + '" font-family="' + esc(SANS) + '" font-size="11" font-weight="700" letter-spacing="1.2" fill="' +
          COL.accent2 + '">' + esc(sec.name || sec.id || '') + '</text>';
      }
    }
    return s;
  }

  function renderStaffSvg(st) {
    var project = st.project || {};
    var track = st.track || {};
    var model = notesToStaffModel(project, st.notes, { track: track, instrument: st.instrument || null });
    var ids = st.ids || [];
    var meter = model.meter;
    var totalBeats = model.totalBeats;
    var pxPerBeat = 42;
    var left = 100;
    var rightPad = 34;
    var contentW = left + totalBeats * pxPerBeat + rightPad;
    var W = Math.max(st.containerWidth || 760, contentW);
    var lineGap = 10;
    var half = lineGap / 2;
    var staffH = 4 * lineGap;
    var minPos = 0;
    var maxPos = 8;
    model.notes.forEach(function (n) {
      if (n.pos < minPos) minPos = n.pos;
      if (n.pos > maxPos) maxPos = n.pos;
    });
    var extraTop = Math.max(0, (maxPos - 8) * half);
    var extraBottom = Math.max(0, -minPos * half);
    var staffTop = 64 + extraTop;
    var staffBottom = staffTop + staffH;
    var H = staffBottom + extraBottom + 16;
    var ySection = staffTop - 46;
    var yChord = staffTop - 27;
    var yBarNum = staffTop - 9;
    var endX = left + totalBeats * pxPerBeat;
    function xOf(b) { return left + b * pxPerBeat; }
    var s = svgOpen('staff', W, H, '五线谱 · ' + (track.name || ''), model.clef === 'bass' ? '低音谱号五线谱' : '高音谱号五线谱');
    s += renderSectionGuides(model.sections, xOf, { labelY: ySection, lineTop: 8, lineBottom: H - 8, strip: { y: 6, h: 2 } });
    model.chords.forEach(function (c) {
      if (c.beat < -EPS || c.beat > totalBeats + EPS) return;
      s += '<text x="' + fnum(xOf(c.beat) + 5) + '" y="' + fnum(yChord) + '" font-family="' + esc(SERIF) + '" font-size="12.5" font-weight="700" fill="' +
        COL.ink2 + '">' + esc(c.symbol) + '</text>';
    });
    /* 五条谱线 + 左端线 + 终止线 */
    for (var i = 0; i < 5; i++) {
      var ly = staffTop + i * lineGap;
      s += '<line x1="28" y1="' + fnum(ly) + '" x2="' + fnum(endX + 16) + '" y2="' + fnum(ly) + '" stroke="' + COL.ink + '" stroke-width="1" opacity="0.52"/>';
    }
    s += '<line x1="28" y1="' + fnum(staffTop) + '" x2="28" y2="' + fnum(staffBottom) + '" stroke="' + COL.ink + '" stroke-width="1.2" opacity="0.62"/>';
    s += '<line x1="' + fnum(endX) + '" y1="' + fnum(staffTop) + '" x2="' + fnum(endX) + '" y2="' + fnum(staffBottom) + '" stroke="' + COL.ink + '" stroke-width="2" opacity="0.62"/>';
    model.bars.forEach(function (bar) {
      var bx = xOf(bar.startBeat);
      s += '<line x1="' + fnum(bx) + '" y1="' + fnum(staffTop) + '" x2="' + fnum(bx) + '" y2="' + fnum(staffBottom) + '" stroke="' + COL.ink + '" stroke-width="1" opacity="0.38"/>';
      s += '<text x="' + fnum(bx + 3) + '" y="' + fnum(yBarNum) + '" font-family="' + esc(SANS) + '" font-size="9.5" fill="' + COL.mute + '">' + bar.number + '</text>';
    });
    /* 谱号（Segoe UI Symbol / 回退音乐字体） */
    if (model.clef === 'bass') {
      s += '<text x="47" y="' + fnum(staffTop + 33) + '" font-family="' + esc(MUSIC_FONT) + '" font-size="50" fill="' + COL.ink + '" text-anchor="middle">\uD834\uDD22</text>';
    } else {
      s += '<text x="47" y="' + fnum(staffTop + 45) + '" font-family="' + esc(MUSIC_FONT) + '" font-size="64" fill="' + COL.ink + '" text-anchor="middle">\uD834\uDD1E</text>';
    }
    /* 拍号 */
    s += '<text x="84" y="' + fnum(staffTop + 18) + '" font-family="' + esc(SERIF) + '" font-size="20" font-weight="700" fill="' + COL.ink + '" text-anchor="middle">' + esc(String(meter.num)) + '</text>';
    s += '<text x="84" y="' + fnum(staffTop + 37) + '" font-family="' + esc(SERIF) + '" font-size="20" font-weight="700" fill="' + COL.ink + '" text-anchor="middle">' + esc(String(meter.den)) + '</text>';
    /* 音符 */
    var hitPoints = [];
    model.notes.forEach(function (n, idx) {
      var id = ids[idx];
      var x = xOf(n.start) + n.xOffset * 7;
      var y = staffBottom - n.pos * half;
      var g = n.glyph;
      var sel = st.selectedId !== null && st.selectedId !== undefined && id === st.selectedId;
      var aria = n.displayName + '，第 ' + fmtBeat(n.start) + ' 拍，时值 ' + fmtBeat(n.dur) + ' 拍';
      var grp = '<g class="notation-note' + (sel ? ' is-selected' : '') + (g.filled ? '' : ' is-open') + '" data-note-id="' + esc(String(id)) +
        '" data-notation-note="staff" data-note-pitch="' + n.pitch + '" data-note-start="' + fnum(n.start) + '" data-note-dur="' + fnum(n.dur) +
        '" role="button" aria-label="' + esc(aria) + '"><title>' + esc(aria + ' · ' + n.name) + '</title>';
      n.ledger.forEach(function (p) {
        var lyy = staffBottom - p * half;
        grp += '<line x1="' + fnum(x - 10) + '" y1="' + fnum(lyy) + '" x2="' + fnum(x + 10) + '" y2="' + fnum(lyy) + '" stroke="' + COL.ink + '" stroke-width="1" opacity="0.72"/>';
      });
      grp += '<ellipse class="notation-sel-halo" cx="' + fnum(x) + '" cy="' + fnum(y) + '" rx="12" ry="11" fill="' + COL.accent + '" opacity="0" pointer-events="none"/>';
      if (n.accidental === '#') {
        grp += '<text x="' + fnum(x - 14) + '" y="' + fnum(y + 4.5) + '" font-family="' + esc(MUSIC_FONT) + '" font-size="15" fill="' + COL.ink + '" text-anchor="middle">\u266F</text>';
      } else if (n.accidental === 'b') {
        grp += '<text x="' + fnum(x - 14) + '" y="' + fnum(y + 4.5) + '" font-family="' + esc(MUSIC_FONT) + '" font-size="15" fill="' + COL.ink + '" text-anchor="middle">\u266D</text>';
      }
      var stemUp = n.pos < 4;
      if (g.stem) {
        var sx = stemUp ? (x + 5.2) : (x - 5.2);
        var sy2 = stemUp ? (y - 30) : (y + 30);
        grp += '<line class="notation-stem" x1="' + fnum(sx) + '" y1="' + fnum(y) + '" x2="' + fnum(sx) + '" y2="' + fnum(sy2) + '" stroke="' + COL.ink + '" stroke-width="1.5" stroke-linecap="round"/>';
        for (var f = 0; f < g.flags; f++) {
          var fy = stemUp ? (sy2 + f * 6) : (sy2 - f * 6);
          var dir = stemUp ? 1 : -1;
          grp += '<path d="M ' + fnum(sx) + ' ' + fnum(fy) + ' C ' + fnum(sx + 7 * dir) + ' ' + fnum(fy + 3 * dir) + ', ' + fnum(sx + 8 * dir) + ' ' + fnum(fy + 9 * dir) + ', ' +
            fnum(sx + 4 * dir) + ' ' + fnum(fy + 13 * dir) + '" fill="none" stroke="' + COL.ink + '" stroke-width="2" stroke-linecap="round"/>';
        }
      }
      grp += '<ellipse class="notation-notehead" cx="' + fnum(x) + '" cy="' + fnum(y) + '" rx="5.4" ry="3.9" transform="rotate(-20 ' + fnum(x) + ' ' + fnum(y) +
        ')" fill="' + (g.filled ? COL.ink : COL.paper) + '" stroke="' + COL.ink + '" stroke-width="' + (g.filled ? 1.4 : 1.8) + '"/>';
      if (g.dots > 0) {
        var dy = y - ((n.pos % 2 === 0) ? 3.2 : 0);
        for (var dd = 0; dd < g.dots; dd++) {
          grp += '<circle cx="' + fnum(x + 9.5 + dd * 4.5) + '" cy="' + fnum(dy) + '" r="1.7" fill="' + COL.ink + '"/>';
        }
      }
      grp += '<circle cx="' + fnum(x) + '" cy="' + fnum(y) + '" r="11" fill="transparent" pointer-events="all"/>';
      grp += '</g>';
      s += grp;
      hitPoints.push({ id: id, x: x, y: y });
    });
    s += '</svg>';
    return {
      svg: s,
      hitPoints: hitPoints,
      ctx: {
        view: 'staff', width: W, height: H, pxPerBeat: pxPerBeat, left: left, staffTop: staffTop, staffBottom: staffBottom,
        lineGap: lineGap, half: half, baseDiatonic: model.baseDiatonic, totalBeats: totalBeats, extraBottom: extraBottom, endX: endX
      }
    };
  }

  function renderTabSvg(st) {
    var track = st.track || {};
    var model = notesToTabModel(st.project || {}, st.notes, { track: track, instrument: st.instrument || null });
    var ids = st.ids || [];
    var bpb = model.bpb;
    var totalBeats = model.totalBeats;
    var pxPerBeat = 44;
    var left = 92;
    var rightPad = 30;
    var contentW = left + totalBeats * pxPerBeat + rightPad;
    var W = Math.max(st.containerWidth || 760, contentW);
    var n = model.nStrings;
    var rowGap = 17;
    var topLine = 64;
    var bottomLine = topLine + (n - 1) * rowGap;
    var H = bottomLine + 28;
    var endX = left + totalBeats * pxPerBeat;
    function xOf(b) { return left + b * pxPerBeat; }
    var s = svgOpen('tab', W, H, model.label + ' · ' + (track.name || ''), '标准调弦 ' + model.tuningLabel + '（低→高）');
    s += renderSectionGuides(model.sections, xOf, { labelY: 18, lineTop: 8, lineBottom: H - 8 });
    var lineStart = 62;
    for (var i = 0; i < n; i++) {
      var y = topLine + i * rowGap;
      s += '<line x1="' + lineStart + '" y1="' + fnum(y) + '" x2="' + fnum(endX + 16) + '" y2="' + fnum(y) + '" stroke="' + COL.ink + '" stroke-width="0.9" opacity="0.5"/>';
      s += '<text x="' + (lineStart - 8) + '" y="' + fnum(y + 4) + '" font-family="' + esc(MONO) + '" font-size="10" fill="' + COL.mute + '" text-anchor="end">' +
        esc(model.stringNames[n - 1 - i]) + '</text>';
    }
    model.bars.forEach(function (bar) {
      var bx = xOf(bar.startBeat);
      s += '<line x1="' + fnum(bx) + '" y1="' + fnum(topLine - 4) + '" x2="' + fnum(bx) + '" y2="' + fnum(bottomLine + 4) + '" stroke="' + COL.ink + '" stroke-width="1" opacity="0.42"/>';
      s += '<text x="' + fnum(bx + 3) + '" y="' + fnum(topLine - 12) + '" font-family="' + esc(SANS) + '" font-size="9.5" fill="' + COL.mute + '">' + bar.number + '</text>';
    });
    s += '<line x1="' + fnum(endX) + '" y1="' + fnum(topLine - 4) + '" x2="' + fnum(endX) + '" y2="' + fnum(bottomLine + 4) + '" stroke="' + COL.ink + '" stroke-width="2" opacity="0.62"/>';
    var hitPoints = [];
    model.notes.forEach(function (n2, idx) {
      var id = ids[idx];
      var x = xOf(n2.start);
      var y = topLine + n2.displayRow * rowGap;
      var text = String(n2.fret);
      var pillW = Math.max(15, text.length * 7.2 + 8);
      var sel = st.selectedId !== null && st.selectedId !== undefined && id === st.selectedId;
      var aria = n2.name + '，第 ' + fmtBeat(n2.start) + ' 拍，' + n2.stringName + ' 弦' + (n2.fret === 0 ? '空弦' : '第 ' + n2.fret + ' 品');
      var grp = '<g class="notation-tab-note' + (sel ? ' is-selected' : '') + '" data-note-id="' + esc(String(id)) + '" data-notation-note="tab" data-note-pitch="' + n2.pitch +
        '" data-note-start="' + fnum(n2.start) + '" data-note-dur="' + fnum(n2.dur) + '" data-note-fret="' + n2.fret + '" data-note-string="' + n2.string + '" role="button" aria-label="' +
        esc(aria) + '"><title>' + esc(aria) + '</title>';
      grp += '<rect class="notation-tab-halo" x="' + fnum(x - pillW / 2 - 3) + '" y="' + fnum(y - 11) + '" width="' + fnum(pillW + 6) + '" height="22" rx="7" fill="' + COL.accent + '" opacity="0"/>';
      grp += '<rect class="notation-tab-pill" x="' + fnum(x - pillW / 2) + '" y="' + fnum(y - 8) + '" width="' + fnum(pillW) + '" height="16" rx="4" fill="' + COL.paper + '" stroke="' + COL.line2 + '" stroke-width="0.8"/>';
      grp += '<text x="' + fnum(x) + '" y="' + fnum(y + 4) + '" font-family="' + esc(MONO) + '" font-size="12" font-weight="700" fill="' + COL.ink + '" text-anchor="middle">' + esc(text) + '</text>';
      grp += '<rect x="' + fnum(x - 13) + '" y="' + fnum(y - rowGap / 2) + '" width="26" height="' + fnum(rowGap) + '" fill="transparent" pointer-events="all"/>';
      grp += '</g>';
      s += grp;
      hitPoints.push({ id: id, x: x, y: y });
    });
    s += '</svg>';
    return {
      svg: s,
      hitPoints: hitPoints,
      model: model,
      ctx: {
        view: 'tab', width: W, height: H, pxPerBeat: pxPerBeat, left: left, topLine: topLine, rowGap: rowGap, nStrings: n,
        tuning: model.tuning, stringNames: model.stringNames, totalBeats: totalBeats, model: model
      }
    };
  }

  /* ---------- 简谱 ---------- */

  function measureJpEntry(en) {
    var rh = en.rhythm;
    var w = 0;
    if (en.kind === 'note' && en.jp.accidental) w += 8;
    w += 11.5;
    if (rh.dots > 0) w += 5;
    w += rh.dashes * 10;
    if (rh.ann) w += 4 + ('(' + rh.ann + ')').length * 5;
    return w;
  }

  function renderJianpuSvg(st) {
    var project = st.project || {};
    var track = st.track || {};
    var model = notesToJianpuModel(project, st.notes, {});
    var info = model.keyInfo;
    var bpb = model.bpb;
    var left = 38;
    var rightPad = 30;
    var rowH = 34;
    var gap = 10;
    var pad = 14;
    var topHigh = model.maxOctaveHigh * 5;
    var contentTop = 58 + topHigh;
    var firstBaseline = contentTop + 16;
    var H = firstBaseline + (model.maxStack - 1) * rowH + model.maxOctaveLow * 5 + 28;
    /* 先按小节排版，得到每个小节的 x/宽度（小节宽度随手写密度自适应） */
    var bars = [];
    var x = left;
    model.bars.forEach(function (bar) {
      var events = [];
      var content = 0;
      bar.events.forEach(function (ev, i) {
        var w = 0;
        ev.entries.forEach(function (en) {
          var ew = measureJpEntry(en);
          if (ew > w) w = ew;
        });
        if (w < 14) w = 14;
        events.push({ ev: ev, x: 0, w: w });
        content += w + (i > 0 ? gap : 0);
      });
      var barW = Math.max(bpb * 26 + 2 * pad, content + 2 * pad);
      bars.push({ bar: bar, x: x, w: barW, events: events });
      x += barW;
    });
    var endX = x;
    var W = Math.max(st.containerWidth || 760, endX + rightPad);
    function barXForBeat(beat) {
      var idx = Math.round((beat - 0) / bpb - 1e-9);
      if (idx <= 0) return bars.length ? bars[0].x : left;
      if (idx >= bars.length) return endX;
      return bars[idx].x;
    }
    var s = svgOpen('jianpu', W, H, '简谱 · 1=' + info.tonicName + ' · ' + model.meter.label + ' 拍', '首调简谱；1=' + info.tonicName + '（' + info.keyLabel + '）');
    s += renderSectionGuides(model.sections, barXForBeat, { labelY: 18, lineTop: 8, lineBottom: H - 8, strip: { y: 6, h: 2 } });
    /* 每个小节 */
    bars.forEach(function (lay, barIdx) {
      var bar = lay.bar;
      s += '<line x1="' + fnum(lay.x) + '" y1="' + fnum(contentTop - 4) + '" x2="' + fnum(lay.x) + '" y2="' + fnum(H - 12) + '" stroke="' + COL.line2 + '" stroke-width="1"/>';
      s += '<text x="' + fnum(lay.x + 3) + '" y="38" font-family="' + esc(SANS) + '" font-size="9.5" fill="' + COL.mute + '">' + bar.number + '</text>';
      var cursor = lay.x + pad;
      lay.events.forEach(function (item) {
        var ev = item.ev;
        ev.entries.forEach(function (en, row) {
          var baseY = firstBaseline + row * rowH;
          var ex = cursor;
          var acc = en.kind === 'note' ? en.jp.accidental : '';
          var digitX = ex + (acc ? 8 : 0);
          var digitCx = digitX + 5.75;
          var tp = '';
          if (en.kind === 'note') {
            var aria = en.name + '（' + en.jp.label + '，第 ' + fmtBeat(en.start || ev.start) + ' 拍，时值 ' + fmtBeat(en.dur) + ' 拍）';
            tp += '<g class="notation-jp-note" data-notation-note="jianpu" data-note-pitch="' + en.pitch + '" data-note-start="' + fnum(ev.start) + '" data-note-dur="' + fnum(en.dur) +
              '" data-jp-degree="' + en.jp.digit + '" data-jp-octave="' + en.jp.octave + '" data-jp-acc="' + esc(en.jp.accidental) + '" aria-label="' + esc(aria) + '"><title>' + esc(aria) + '</title>';
          } else {
            tp += '<g class="notation-jp-rest" data-notation-note="jianpu-rest" data-jp-degree="0"><title>' + esc('休止 ' + fmtBeat(ev.dur) + ' 拍') + '</title>';
          }
          if (acc) {
            tp += '<text x="' + fnum(ex) + '" y="' + fnum(baseY - 1) + '" font-family="' + esc(SANS) + '" font-size="10.5" font-weight="700" fill="' + COL.accent2 + '">' + esc(acc) + '</text>';
          }
          var digit = en.kind === 'note' ? String(en.jp.digit) : '0';
          tp += '<text class="notation-jp-digit" x="' + fnum(digitCx) + '" y="' + fnum(baseY) + '" font-family="Georgia, \'Times New Roman\', ' + esc(SERIF) + '" font-size="17.5" font-weight="700" fill="' + (en.kind === 'note' ? COL.ink : COL.mute) + '" text-anchor="middle">' + esc(digit) + '</text>';
          /* 八度点 */
          if (en.kind === 'note') {
            if (en.jp.octave > 0) {
              var nHigh = Math.min(4, en.jp.octave);
              for (var h = 0; h < nHigh; h++) {
                tp += '<circle cx="' + fnum(digitCx) + '" cy="' + fnum(baseY - 12 - h * 4.6) + '" r="1.65" fill="' + COL.ink + '"/>';
              }
            } else if (en.jp.octave < 0) {
              var nLow = Math.min(4, -en.jp.octave);
              for (var l = 0; l < nLow; l++) {
                tp += '<circle cx="' + fnum(digitCx) + '" cy="' + fnum(baseY + 10 + l * 4.6) + '" r="1.65" fill="' + COL.ink + '"/>';
              }
            }
          }
          var rh = en.rhythm;
          for (var u = 0; u < rh.underlines; u++) {
            tp += '<line x1="' + fnum(digitX + 0.5) + '" y1="' + fnum(baseY + 6 + u * 3.4) + '" x2="' + fnum(digitX + 11) + '" y2="' + fnum(baseY + 6 + u * 3.4) + '" stroke="' + COL.ink + '" stroke-width="1.15" stroke-linecap="round"/>';
          }
          for (var dsh = 0; dsh < rh.dashes; dsh++) {
            var dx1 = digitX + 12 + dsh * 10;
            tp += '<line x1="' + fnum(dx1 + 2) + '" y1="' + fnum(baseY - 5.5) + '" x2="' + fnum(dx1 + 8.5) + '" y2="' + fnum(baseY - 5.5) + '" stroke="' + COL.ink + '" stroke-width="1.5" stroke-linecap="round"/>';
          }
          if (rh.dots > 0) {
            tp += '<circle cx="' + fnum(digitX + 14.5) + '" cy="' + fnum(baseY - 5.5) + '" r="1.7" fill="' + COL.ink + '"/>';
          }
          if (rh.ann) {
            var annX = digitX + 11 + (rh.dots > 0 ? 5 : 0) + rh.dashes * 10 + 3;
            tp += '<text x="' + fnum(annX) + '" y="' + fnum(baseY - 2) + '" font-family="' + esc(SANS) + '" font-size="8.5" fill="' + COL.mute + '">(' + esc(rh.ann) + ')</text>';
          }
          tp += '</g>';
          s += tp;
        });
        cursor += item.w + gap;
      });
    });
    /* 终止小节线 */
    s += '<line x1="' + fnum(endX) + '" y1="' + fnum(contentTop - 4) + '" x2="' + fnum(endX) + '" y2="' + fnum(H - 12) + '" stroke="' + COL.ink + '" stroke-width="2" opacity="0.62"/>';
    s += '</svg>';
    return { svg: s, hitPoints: [], ctx: { view: 'jianpu', width: W, height: H, left: left, rowH: rowH, totalBeats: model.totalBeats, bpb: bpb, endX: endX } };
  }

  /* ---------- 钢琴卷帘 ---------- */

  function renderRollSvg(st) {
    var track = st.track || {};
    var model = notesToRollModel(st.project || {}, st.notes, { range: st.range || null });
    var ids = st.ids || [];
    var bpb = model.bpb;
    var totalBeats = model.totalBeats;
    var pxPerBeat = 44;
    var left = 58;
    var rightPad = 30;
    var contentW = left + totalBeats * pxPerBeat + rightPad;
    var W = Math.max(st.containerWidth || 760, contentW);
    var nRows = model.rows.length;
    var rowH = nRows <= 18 ? 18 : (nRows <= 28 ? 16 : (nRows <= 40 ? 13 : (nRows <= 56 ? 11 : 9)));
    var ySection = 17;
    var yRuler = 40;
    var gridTop = 50;
    var gridH = nRows * rowH;
    var gridBottom = gridTop + gridH;
    var H = gridBottom + 20;
    var endX = left + totalBeats * pxPerBeat;
    function xOf(b) { return left + b * pxPerBeat; }
    var color = st.trackColor || COL.accent;
    var s = svgOpen('roll', W, H, '钢琴卷帘 · ' + (track.name || ''), '音高 × 时间网格');
    s += renderSectionGuides(model.sections, xOf, { labelY: ySection, lineTop: 8, lineBottom: H - 8, strip: { y: 6, h: 2 } });
    /* 段落交替底色 */
    model.sections.forEach(function (sec, i) {
      if (i % 2 === 0) return;
      var x1 = xOf(toNum(sec.start_beat, 0));
      var x2 = xOf(toNum(sec.start_beat, 0) + toNum(sec.duration_beats, 0));
      s += '<rect x="' + fnum(x1) + '" y="' + fnum(gridTop) + '" width="' + fnum(Math.max(0, x2 - x1)) + '" height="' + fnum(gridH) + '" fill="' + COL.ink + '" opacity="0.035"/>';
    });
    /* 调外音行底色 */
    model.rows.forEach(function (row, i) {
      if (row.inScale) return;
      s += '<rect x="' + fnum(left) + '" y="' + fnum(gridTop + i * rowH) + '" width="' + fnum(Math.max(0, endX - left + 10)) + '" height="' + fnum(rowH) + '" fill="' + COL.ink + '" opacity="0.04"/>';
    });
    /* 音高行标签与横线 */
    model.rows.forEach(function (row, i) {
      var y = gridTop + i * rowH;
      var showName = rowH >= 12 || row.isC || i % 4 === 0;
      if (showName) {
        s += '<text x="' + fnum(left - 8) + '" y="' + fnum(y + rowH / 2 + 3.2) + '" font-family="' + esc(MONO) + '" font-size="' + (rowH >= 12 ? 9.5 : 8) + '" fill="' +
          (row.inScale ? COL.ink2 : COL.mute) + '" text-anchor="end">' + esc(row.name) + '</text>';
      }
      if (row.isC) {
        s += '<line x1="' + fnum(left) + '" y1="' + fnum(y + rowH) + '" x2="' + fnum(endX + 10) + '" y2="' + fnum(y + rowH) + '" stroke="' + COL.ink + '" stroke-width="0.7" opacity="0.22"/>';
      }
    });
    for (var r = 0; r <= nRows; r++) {
      s += '<line x1="' + fnum(left) + '" y1="' + fnum(gridTop + r * rowH) + '" x2="' + fnum(endX + 10) + '" y2="' + fnum(gridTop + r * rowH) + '" stroke="' + COL.line + '" stroke-width="0.7"/>';
    }
    /* 拍线 / 小节线 / 小节号 */
    var beatLoops = Math.ceil(totalBeats - EPS);
    for (var b = 0; b <= beatLoops; b++) {
      var isBar = b % Math.round(bpb) === 0;
      var bx = xOf(b);
      s += '<line x1="' + fnum(bx) + '" y1="' + fnum(gridTop) + '" x2="' + fnum(bx) + '" y2="' + fnum(gridBottom) + '" stroke="' + (isBar ? COL.ink : COL.line2) +
        '" stroke-width="' + (isBar ? 1 : 0.7) + '" opacity="' + (isBar ? 0.38 : 0.55) + '"/>';
      if (isBar && b <= totalBeats + EPS) {
        s += '<text x="' + fnum(bx + 3) + '" y="' + fnum(yRuler) + '" font-family="' + esc(SANS) + '" font-size="9.5" fill="' + COL.mute + '">' + (Math.round(b / bpb) + 1) + '</text>';
      }
    }
    s += '<rect x="' + fnum(left) + '" y="' + fnum(gridTop) + '" width="' + fnum(Math.max(1, endX - left)) + '" height="' + fnum(gridH) + '" fill="none" stroke="' + COL.line2 + '" stroke-width="1"/>';
    /* 音符块 */
    var hitPoints = [];
    model.notes.forEach(function (n, idx) {
      var id = ids[idx];
      var x = xOf(n.start) + 1;
      var y = gridTop + n.row * rowH + 2;
      var w = Math.max(9, n.dur * pxPerBeat - 2);
      var h = Math.max(5, rowH - 4);
      var sel = st.selectedId !== null && st.selectedId !== undefined && id === st.selectedId;
      var aria = n.name + '，开始 ' + fmtBeat(n.start) + ' 拍，时值 ' + fmtBeat(n.dur) + ' 拍，力度 ' + n.vel;
      var grp = '<g class="notation-roll-note' + (sel ? ' is-selected' : '') + '" data-note-id="' + esc(String(id)) + '" data-notation-note="roll" data-note-pitch="' + n.pitch +
        '" data-note-start="' + fnum(n.start) + '" data-note-dur="' + fnum(n.dur) + '" data-roll-x="' + fnum(x) + '" data-roll-y="' + fnum(y) + '" data-roll-w="' + fnum(w) +
        '" data-roll-h="' + fnum(h) + '" role="button" aria-label="' + esc(aria) + '"><title>' + esc(aria) + '</title>';
      grp += '<rect class="notation-roll-halo" x="' + fnum(x - 2.5) + '" y="' + fnum(y - 2.5) + '" width="' + fnum(w + 5) + '" height="' + fnum(h + 5) + '" rx="7" fill="' + COL.accent + '" opacity="0"/>';
      grp += '<rect class="notation-roll-block" x="' + fnum(x) + '" y="' + fnum(y) + '" width="' + fnum(w) + '" height="' + fnum(h) + '" rx="4" fill="' + color + '" stroke="' + COL.ink + '" stroke-width="0" opacity="0.93"/>';
      if (w >= 27) {
        grp += '<text x="' + fnum(x + 5.5) + '" y="' + fnum(y + h / 2 + 3.2) + '" font-family="' + esc(SANS) + '" font-size="9" font-weight="600" fill="' + COL.paper + '" pointer-events="none">' + esc(n.name) + '</text>';
      }
      var hw = Math.min(7, Math.max(4, w * 0.35));
      grp += '<rect class="notation-roll-handle" data-roll-resize="1" x="' + fnum(x + w - hw) + '" y="' + fnum(y) + '" width="' + fnum(hw) + '" height="' + fnum(h) + '" rx="2" fill="transparent"/>';
      grp += '</g>';
      s += grp;
      hitPoints.push({ id: id, x: x + w / 2, y: y + h / 2 });
    });
    s += '</svg>';
    return {
      svg: s,
      hitPoints: hitPoints,
      ctx: {
        view: 'roll', width: W, height: H, pxPerBeat: pxPerBeat, left: left, gridTop: gridTop, gridBottom: gridBottom, rowH: rowH, nRows: nRows,
        pitchMin: model.low, pitchMax: model.high, totalBeats: totalBeats, model: model, xOf: xOf
      }
    };
  }

  /* ---------- 鼓谱 ---------- */

  function renderDrumSvg(st) {
    var track = st.track || {};
    var model = notesToDrumModel(st.project || {}, st.notes, {});
    var bpb = model.bpb;
    var totalBeats = model.totalBeats;
    var pxPerBeat = 42;
    var left = 108;
    var rightPad = 30;
    var colW = pxPerBeat * model.gridStep;
    var cols = Math.max(1, Math.ceil((totalBeats - EPS) / model.gridStep));
    var contentW = left + cols * colW + rightPad;
    var W = Math.max(st.containerWidth || 760, contentW);
    var ySection = 17;
    var yRuler = 38;
    var gridTop = 48;
    var rowH = 28;
    var rows = model.rows;
    var isEmpty = rows.length === 0;
    var nRows = isEmpty ? 3 : rows.length;
    var gridH = nRows * rowH;
    var H = gridTop + gridH + 22;
    var endX = left + cols * colW;
    function xOf(b) { return left + b * pxPerBeat; }
    var s = svgOpen('drum', W, H, '鼓谱 · ' + (track.name || ''), '打击乐节奏网格（只读）');
    s += renderSectionGuides(model.sections, xOf, { labelY: ySection, lineTop: 8, lineBottom: H - 8, strip: { y: 6, h: 2 } });
    for (var r = 0; r < nRows; r++) {
      var y = gridTop + r * rowH;
      if (r % 2 === 1) {
        s += '<rect x="' + fnum(left) + '" y="' + fnum(y) + '" width="' + fnum(Math.max(0, endX - left)) + '" height="' + fnum(rowH) + '" fill="' + COL.ink + '" opacity="0.028"/>';
      }
      var label = isEmpty ? ['底鼓', '军鼓', '闭镲'][r] : rows[r].name;
      var dotColor = isEmpty ? COL.line3 : rows[r].color;
      s += '<circle cx="' + fnum(left - 86) + '" cy="' + fnum(y + rowH / 2) + '" r="3.2" fill="' + dotColor + '"/>';
      s += '<text x="' + fnum(left - 78) + '" y="' + fnum(y + rowH / 2 + 4) + '" font-family="' + esc(SANS) + '" font-size="11" fill="' + (isEmpty ? COL.mute : COL.ink2) + '">' + esc(label) + '</text>';
      s += '<line x1="' + fnum(left) + '" y1="' + fnum(y + rowH) + '" x2="' + fnum(endX) + '" y2="' + fnum(y + rowH) + '" stroke="' + COL.line + '" stroke-width="0.8"/>';
    }
    for (var c = 0; c <= cols; c++) {
      var beat = c * model.gridStep;
      var isBar = Math.abs(beat / bpb - Math.round(beat / bpb)) < 1e-6;
      var isBeat = Math.abs(beat - Math.round(beat)) < 1e-6;
      var isHalf = Math.abs(beat * 2 - Math.round(beat * 2)) < 1e-6;
      if (!isHalf) continue;
      var x = left + c * colW;
      s += '<line x1="' + fnum(x) + '" y1="' + fnum(gridTop) + '" x2="' + fnum(x) + '" y2="' + fnum(gridTop + gridH) + '" stroke="' + (isBar ? COL.ink : COL.line2) +
        '" stroke-width="' + (isBar ? 1 : 0.7) + '" opacity="' + (isBar ? 0.42 : (isBeat ? 0.55 : 0.26)) + '"/>';
      if (isBar && beat < totalBeats + EPS) {
        s += '<text x="' + fnum(x + 3) + '" y="' + fnum(yRuler) + '" font-family="' + esc(SANS) + '" font-size="9.5" fill="' + COL.mute + '">' + (Math.round(beat / bpb) + 1) + '</text>';
      }
    }
    s += '<rect x="' + fnum(left) + '" y="' + fnum(gridTop) + '" width="' + fnum(Math.max(1, endX - left)) + '" height="' + fnum(gridH) + '" fill="none" stroke="' + COL.line2 + '" stroke-width="1"/>';
    model.hits.forEach(function (h2) {
      var rx = left + h2.col * colW + 1.5;
      var ry = gridTop + h2.row * rowH + 5;
      var rw = Math.max(4, colW - 3);
      var rh = rowH - 10;
      s += '<g class="notation-drum-hit" data-notation-note="drum" data-note-pitch="' + h2.pitch + '" data-note-start="' + fnum(h2.start) + '" data-drum-name="' + esc(h2.drum.name) +
        '"><title>' + esc(h2.drum.name + ' · 第 ' + fmtBeat(h2.start) + ' 拍') + '</title>';
      s += '<rect x="' + fnum(rx) + '" y="' + fnum(ry) + '" width="' + fnum(rw) + '" height="' + fnum(rh) + '" rx="3.5" fill="' + h2.drum.color + '"/>';
      s += '</g>';
    });
    if (isEmpty) {
      s += '<text x="' + fnum(left + 14) + '" y="' + fnum(gridTop + gridH / 2 + 4) + '" font-family="' + esc(SANS) + '" font-size="12" fill="' + COL.mute + '">这一轨还没有鼓点</text>';
    }
    s += '</svg>';
    return {
      svg: s,
      hitPoints: [],
      model: model,
      ctx: {
        view: 'drum', width: W, height: H, pxPerBeat: pxPerBeat, left: left, gridTop: gridTop, gridBottom: gridTop + gridH, rowH: rowH,
        totalBeats: totalBeats, cols: cols, colW: colW
      }
    };
  }

  /* ======================================================================
   * 8. 控制器 / 交互（mount）
   * ==================================================================== */

  var ROLE_CN = { lead: '主旋律轨', harmony: '和声轨', bass: '低音轨', rhythm: '节奏轨', percussion: '打击乐轨' };
  var VIEW_LABEL = { staff: '五线谱', tab: '六线谱', jianpu: '简谱', roll: '钢琴卷帘', drum: '鼓谱' };

  function trackColor(track) {
    var role = track && track.role;
    if (role === 'lead') return COL.accent;
    if (role === 'bass') return '#8a6a2f';
    if (role === 'harmony') return COL.green;
    if (role === 'rhythm') return COL.sage;
    return COL.ink2;
  }

  function safeFileName(name) {
    var s = String(name == null ? '' : name).replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^_+|_+$/g, '');
    if (!s) s = 'track';
    return s.length > 48 ? s.slice(0, 48) : s;
  }

  function nearestScalePitchInRange(project, target, range) {
    var info = keyInfo(project);
    var best = null;
    for (var m = range[0]; m <= range[1]; m++) {
      var pc = ((m % 12) + 12) % 12;
      if (info.scalePcs.indexOf(pc) < 0) continue;
      var d = Math.abs(m - target);
      if (!best || d < best.d || (d === best.d && m < best.m)) best = { m: m, d: d };
    }
    if (!best) return clamp(Math.round(target), range[0], range[1]);
    return best.m;
  }

  function mount(container, options) {
    if (!container || typeof container.appendChild !== 'function') {
      throw new Error('MuseNotation.mount：第一个参数必须是容器元素。');
    }
    options = options || {};
    var doc = container.ownerDocument || (global && global.document);
    if (!doc) throw new Error('MuseNotation.mount：需要在浏览器环境中使用。');

    var project = options.project || {};
    var track = options.track || {};
    var instrument = options.instrument || null;
    if (!instrument && Array.isArray(project.instruments) && track.instrument_id) {
      for (var pi = 0; pi < project.instruments.length; pi++) {
        if (project.instruments[pi] && project.instruments[pi].id === track.instrument_id) {
          instrument = project.instruments[pi];
          break;
        }
      }
    }
    var form = resolveForm(project);
    var range = normalizeRange(instrument && instrument.range);
    var percussion = track.kind === 'percussion';
    var monophonic = !percussion && track.role === 'lead';
    var instrumentName = (instrument && instrument.name) || track.instrument || track.instrument_id || '乐器';
    var trackName = track.name || (instrumentName + ' 轨');
    var isBass = isBassInstrument(track.instrument_id || (instrument && instrument.id));
    var instrumentId = track.instrument_id || (instrument && instrument.id) || '';
    var info = keyInfo(project);
    var meter = parseMeter(project.meter);
    var totalBeats = resolveTotalBeats(project, form, track.notes);
    var allowedViews = percussion ? ['drum'] : ['staff', 'tab', 'jianpu', 'roll'];
    var initialView = options.view && allowedViews.indexOf(options.view) >= 0 ? options.view : allowedViews[0];

    var state = {
      container: container,
      doc: doc,
      project: project,
      track: track,
      instrument: instrument,
      range: range,
      form: form,
      percussion: percussion,
      instrumentName: instrumentName,
      trackName: trackName,
      instrumentId: instrumentId,
      isBass: isBass,
      info: info,
      meter: meter,
      totalBeats: totalBeats,
      grid: 0.25,
      duration: 1,
      fret: 0,
      editable: options.editable === true,
      view: initialView,
      notes: [],
      nextId: 1,
      selectedId: null,
      undoStack: [],
      redoStack: [],
      drag: null,
      suppressClickUntil: 0,
      message: null,
      messageTimer: null,
      destroyed: false,
      opts: options,
      svg: null,
      viewInfo: null,
      ctx: null,
      hitPoints: [],
      containerWidth: 760,
      lastWidth: 0,
      resizeObserver: null,
      refs: null
    };

    /* ---------- 内部数据工具 ---------- */
    function publicNotes() {
      return state.notes.map(function (n) {
        return { start: n.start, dur: n.dur, pitch: n.pitch, name: n.name, vel: n.vel, section: n.section };
      });
    }
    function ids() {
      return state.notes.map(function (n) { return n._id; });
    }
    function internalize(list) {
      return (list || []).map(function (n) {
        return { start: n.start, dur: n.dur, pitch: n.pitch, name: n.name, vel: n.vel, section: n.section, _id: state.nextId++ };
      });
    }
    function snapshot() {
      return state.notes.map(function (n) { return { start: n.start, dur: n.dur, pitch: n.pitch, name: n.name, vel: n.vel, section: n.section, _id: n._id }; });
    }
    function indexOfId(id) {
      if (id === null || id === undefined) return -1;
      for (var i = 0; i < state.notes.length; i++) {
        if (state.notes[i]._id === id) return i;
      }
      return -1;
    }
    function canEditView() {
      return !state.destroyed && state.editable && (state.view === 'staff' || state.view === 'tab' || state.view === 'roll');
    }
    function emitChange() {
      var cb = state.opts && state.opts.onChange;
      if (typeof cb === 'function') {
        try {
          cb(publicNotes());
        } catch (e) {
          if (global.console && global.console.error) global.console.error('[MuseNotation] onChange 回调出错：', e);
        }
      }
    }
    function pushUndo() {
      state.undoStack.push(snapshot());
      if (state.undoStack.length > 50) state.undoStack.shift();
      state.redoStack = [];
    }
    function commitNotes(list, selectIndex) {
      pushUndo();
      state.notes = internalize(list);
      state.selectedId = (selectIndex !== null && selectIndex !== undefined && state.notes[selectIndex]) ? state.notes[selectIndex]._id : null;
      afterMutation();
    }
    function afterMutation() {
      emitChange();
      renderView(false);
    }

    /* ---------- DOM 骨架 ---------- */
    var root = doc.createElement('div');
    root.className = 'notation-root';
    root.setAttribute('tabindex', '-1');
    root.setAttribute('role', 'region');
    root.setAttribute('aria-label', '乐谱编辑器：' + trackName);
    root.innerHTML =
      '<div class="notation-head">' +
        '<div class="notation-head-main">' +
          '<div class="notation-kicker"><span class="notation-kicker-line"></span><span>乐谱 · SCORE</span><span class="notation-role"></span></div>' +
          '<h3 class="notation-title"></h3>' +
          '<div class="notation-sub"></div>' +
        '</div>' +
        '<span class="notation-badge" data-notation-badge></span>' +
      '</div>' +
      '<div class="notation-tabs" role="tablist" aria-label="乐谱视图"></div>' +
      '<div class="notation-tools"></div>' +
      '<div class="notation-notices"></div>' +
      '<div class="notation-scroll"></div>' +
      '<div class="notation-status"><span class="notation-status-text" aria-live="polite"></span><span class="notation-status-meta"></span></div>';
    var refs = {
      root: root,
      tabs: root.querySelector('.notation-tabs'),
      tools: root.querySelector('.notation-tools'),
      notices: root.querySelector('.notation-notices'),
      scroll: root.querySelector('.notation-scroll'),
      statusText: root.querySelector('.notation-status-text'),
      statusMeta: root.querySelector('.notation-status-meta'),
      title: root.querySelector('.notation-title'),
      sub: root.querySelector('.notation-sub'),
      role: root.querySelector('.notation-role'),
      badge: root.querySelector('.notation-badge')
    };
    state.refs = refs;

    /* 工具条骨架（按钮只建一次，状态通过 renderTools 更新） */
    (function buildToolbar() {
      var html = '';
      html += '<div class="notation-tool-group notation-tool-durations" data-group="duration"><span class="notation-tool-label">时值</span>';
      DURATION_OPTIONS.forEach(function (opt) {
        html += '<button type="button" class="notation-chip notation-dur-btn" data-notation-duration="' + opt.value + '" aria-pressed="false" title="' + esc(opt.title) + '">' + esc(opt.label) + '</button>';
      });
      html += '</div>';
      html += '<div class="notation-tool-group notation-tool-fret" data-group="fret"><span class="notation-tool-label">品位</span>' +
        '<input type="number" class="notation-fret-input" data-notation-fret min="0" max="19" step="1" value="0" inputmode="numeric" aria-label="六线谱品位（0–19，0 为空弦）">' +
        '<span class="notation-fret-hint">0 = 空弦</span></div>';
      html += '<div class="notation-tool-group notation-tool-actions">' +
        '<button type="button" class="notation-btn" data-notation-undo title="撤销（Ctrl+Z）" aria-label="撤销">↶ 撤销</button>' +
        '<button type="button" class="notation-btn" data-notation-redo title="重做（Ctrl+Shift+Z / Ctrl+Y）" aria-label="重做">↷ 重做</button>' +
        '<button type="button" class="notation-btn notation-btn-danger" data-notation-delete title="删除所选音符（Delete / Backspace）" aria-label="删除所选音符">删除所选</button>' +
        '<button type="button" class="notation-btn notation-btn-ghost" data-notation-download title="下载当前视图的 SVG 矢量图" aria-label="下载当前视图 SVG">下载 SVG</button>' +
        '</div>';
      refs.tools.innerHTML = html;
    })();

    /* 视图 tabs 定义 */
    var tabDefs = percussion ? [{ view: 'drum', label: '鼓谱', title: '打击乐鼓谱（只读）' }] : [
      { view: 'staff', label: '五线谱', title: '五线谱（可写谱）' },
      { view: 'tab', label: isBass ? '四线谱' : '六线谱', title: isBass ? '贝斯四线谱 · 标准调弦 E A D G（可写谱）' : ((instrumentId === 'acoustic_guitar' || instrumentId === 'electric_guitar') ? '吉他六线谱 · 标准调弦 E A D G B E（可写谱）' : '吉他改编六线谱 · 标准调弦 E A D G B E（可写谱）') },
      { view: 'jianpu', label: '简谱', title: '首调简谱（只读）' },
      { view: 'roll', label: '钢琴卷帘', title: '钢琴卷帘（可写谱）' }
    ];
    function renderTabs() {
      var html = '';
      tabDefs.forEach(function (t) {
        var active = state.view === t.view;
        html += '<button type="button" role="tab" class="notation-tab' + (active ? ' is-active' : '') + '" data-notation-view="' + t.view +
          '" aria-selected="' + (active ? 'true' : 'false') + '" title="' + esc(t.title || '') + '">' + esc(t.label) + '</button>';
      });
      refs.tabs.innerHTML = html;
    }

    /* ---------- 渲染：头部 / 工具条 / 提示 / 状态 ---------- */
    function updateHeader() {
      refs.title.textContent = trackName;
      var parts = [instrumentName];
      if (info.keyLabel) parts.push(info.keyLabel + '（' + info.oneLabel + '）');
      parts.push(meter.label + ' 拍');
      if (isNum(project.bpm)) parts.push(Math.round(Number(project.bpm)) + ' BPM');
      var tb = resolveTotalBeats(project, form, state.notes);
      parts.push(barCount(tb, meter.beatsPerBar) + ' 小节');
      refs.sub.textContent = parts.join(' · ');
      var roleText = ROLE_CN[track.role] || '';
      refs.role.textContent = roleText ? ('· ' + roleText) : '';
      var badgeText;
      var badgeClass;
      if (percussion) { badgeText = '鼓谱 · 只读'; badgeClass = 'is-readonly'; }
      else if (!state.editable) { badgeText = '只读'; badgeClass = 'is-readonly'; }
      else if (state.view === 'jianpu') { badgeText = '简谱 · 只读'; badgeClass = 'is-readonly'; }
      else { badgeText = '可写谱'; badgeClass = 'is-writable'; }
      refs.badge.textContent = badgeText;
      refs.badge.className = 'notation-badge ' + badgeClass;
    }

    function renderTools() {
      var isMelodic = !percussion;
      var editableView = canEditView();
      var durGroup = refs.tools.querySelector('[data-group="duration"]');
      var fretGroup = refs.tools.querySelector('[data-group="fret"]');
      if (durGroup) durGroup.hidden = !isMelodic;
      if (fretGroup) fretGroup.hidden = !(isMelodic && state.view === 'tab');
      var durBtns = refs.tools.querySelectorAll('[data-notation-duration]');
      Array.prototype.forEach.call(durBtns, function (btn) {
        var val = Number(btn.getAttribute('data-notation-duration'));
        var active = Math.abs(val - state.duration) < 1e-9;
        btn.classList.toggle('is-active', active);
        btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        btn.disabled = !editableView;
      });
      var fretInput = refs.tools.querySelector('[data-notation-fret]');
      if (fretInput) {
        fretInput.disabled = !(editableView && state.view === 'tab');
        if (doc.activeElement !== fretInput) fretInput.value = String(state.fret);
      }
      var undoBtn = refs.tools.querySelector('[data-notation-undo]');
      var redoBtn = refs.tools.querySelector('[data-notation-redo]');
      var delBtn = refs.tools.querySelector('[data-notation-delete]');
      if (undoBtn) { undoBtn.hidden = !isMelodic; undoBtn.disabled = !(editableView && state.undoStack.length > 0); }
      if (redoBtn) { redoBtn.hidden = !isMelodic; redoBtn.disabled = !(editableView && state.redoStack.length > 0); }
      if (delBtn) { delBtn.hidden = !isMelodic; delBtn.disabled = !(editableView && state.selectedId !== null); }
    }

    function defaultHint() {
      if (percussion) return '鼓谱为只读视图；按 GM 鼓键位显示本轨鼓点。';
      if (!state.editable) return '当前为只读模式；可切换视图或下载 SVG。';
      if (state.view === 'staff') return '点击五线谱空白处按当前时值写音（吸附到调内音与 0.25 拍网格）；点击音符选中，Delete 删除。';
      if (state.view === 'tab') return '点击弦线空白处按当前品位写音（音高 = 弦空弦 + 品位）；点击品位数字选中，Delete 删除。';
      if (state.view === 'roll') return '点击网格写音；拖动音符移动，拖右缘改时值；点击选中，Delete 删除。';
      if (state.view === 'jianpu') return '简谱为只读视图；切换到五线谱、六线谱或钢琴卷帘即可写谱。';
      return '';
    }

    function selectionText() {
      var idx = indexOfId(state.selectedId);
      if (idx < 0) return '';
      var n = state.notes[idx];
      var sec = findSection(form, n.start);
      var secName = sec ? (sec.name || sec.id || '') : '';
      return '已选中：' + n.name + '（' + n.pitch + '）· 第 ' + fmtBeat(n.start) + ' 拍 · 时值 ' + fmtBeat(n.dur) + ' 拍' +
        (secName ? ' · ' + secName : '') + (canEditView() ? ' · 按 Delete 删除' : '');
    }

    function durationLabelOf(v) {
      for (var i = 0; i < DURATION_OPTIONS.length; i++) {
        if (Math.abs(DURATION_OPTIONS[i].value - v) < 1e-9) return DURATION_OPTIONS[i].label;
      }
      return String(v);
    }

    function updateStatus() {
      if (!refs || state.destroyed) return;
      var text = selectionText() || defaultHint();
      refs.statusText.textContent = text;
      var meta = state.notes.length + ' 个音符';
      if (percussion) {
        meta += ' · 只读';
      } else {
        if (state.view === 'tab') meta += ' · 品位 ' + state.fret + ' · 时值 ' + durationLabelOf(state.duration) + '（' + fmtBeat(state.duration) + ' 拍）';
        else if (state.view !== 'jianpu') meta += ' · 时值 ' + durationLabelOf(state.duration) + '（' + fmtBeat(state.duration) + ' 拍）';
        if (!state.editable) meta += ' · 只读';
        else if (state.view === 'jianpu') meta += ' · 只读';
      }
      refs.statusMeta.textContent = meta;
    }

    function renderNotices() {
      if (!refs || state.destroyed) return;
      var html = '';
      var view = state.view;
      if (view === 'tab') {
        var conf = tabTuning(state.instrumentId);
        var isGuitarInstrument = state.instrumentId === 'acoustic_guitar' || state.instrumentId === 'electric_guitar';
        var adaptation = (conf.kind === 'guitar' && !isGuitarInstrument) ? '（本轨按吉他标准调弦改编）' : '';
        html += '<div class="notation-viewnote">' + esc(conf.label + adaptation) + ' · 标准调弦 ' + esc(conf.tuningLabel) + '（低→高）' +
          (state.editable ? ' · 点击弦线按当前品位写音' : ' · 只读') + '</div>';
        var omitted = state.viewInfo && state.viewInfo.model && state.viewInfo.model.omitted ? state.viewInfo.model.omitted : [];
        if (omitted.length) {
          var names = [];
          var seen = {};
          omitted.forEach(function (o) {
            if (!seen[o.pitch]) { seen[o.pitch] = 1; names.push(o.name); }
          });
          var shown = names.slice(0, 6).join('、') + (names.length > 6 ? ' 等' : '');
          html += '<div class="notation-warn" role="status">有 ' + omitted.length + ' 个音符超出' + (conf.kind === 'bass' ? '贝斯' : '吉他') + '音域（' + esc(conf.rangeText) +
            '），未在' + esc(conf.label) + '中显示：' + esc(shown) + '。可切换到五线谱或钢琴卷帘查看。</div>';
        }
      } else if (view === 'jianpu') {
        html += '<div class="notation-viewnote"><strong>1 = ' + esc(info.tonicName) + '</strong> · ' + esc(meter.label) + ' 拍 · 首调简谱（只读）。数字 1–7 为音阶的 1–7 级；上下圆点为高/低八度；# / b 为调外音；下划线为八分/十六分，短横线为延长拍数。</div>';
      } else if (view === 'roll') {
        html += '<div class="notation-viewnote">' + (state.editable ? '点击网格空白处写音；拖动音符移动，拖右缘改时值；Delete 删除。' : '钢琴卷帘为只读视图。') + '浅底行为调外音。</div>';
      } else if (view === 'drum') {
        html += '<div class="notation-viewnote">打击乐鼓谱（只读）· 每格 1/4 拍，彩色格为击打；行 = 本轨鼓件。</div>';
        var rows = state.viewInfo && state.viewInfo.model && state.viewInfo.model.rows ? state.viewInfo.model.rows : [];
        if (rows.length) {
          html += '<div class="notation-legend" aria-label="鼓件图例">';
          rows.forEach(function (r) {
            html += '<span class="notation-legend-item"><i class="notation-legend-dot" style="background:' + r.color + '"></i>' + esc(r.name) + '</span>';
          });
          html += '</div>';
        }
      }
      if (monophonic && state.editable && (view === 'staff' || view === 'tab' || view === 'roll')) {
        html += '<div class="notation-viewnote">主旋律轨写谱会优先避让已有音符：时值按到下一个音符的空隙自动缩短，所选位置已有音符时自动挪到同段最近空隙；若整段已排满，仍会写入并提示可能重叠（保存后校验会列出）。</div>';
      }
      if (state.notes.length === 0) {
        var hint;
        if (percussion) hint = '这一轨还没有鼓点。';
        else if (view === 'jianpu') hint = '这一轨还没有音符。';
        else if (state.editable) hint = '这一轨还没有音符 — 点击谱面空白处，写下第一个音。';
        else hint = '这一轨还没有音符。';
        html += '<div class="notation-empty"><span class="notation-empty-mark">∅</span><span>' + esc(hint) + '</span></div>';
      }
      if (state.message) {
        html += '<div class="notation-msg is-' + esc(state.message.kind) + '" role="status">' + esc(state.message.text) + '</div>';
      }
      refs.notices.innerHTML = html;
    }

    /* ---------- 提示 / 错误 ---------- */
    function showMessage(text, kind) {
      if (state.destroyed) return;
      state.message = { text: text, kind: kind || 'info' };
      if (state.messageTimer) { global.clearTimeout(state.messageTimer); state.messageTimer = null; }
      state.messageTimer = global.setTimeout(function () {
        state.messageTimer = null;
        if (state.destroyed) return;
        state.message = null;
        renderNotices();
      }, kind === 'error' ? 4800 : 3200);
      renderNotices();
    }
    function fail(msg) {
      msg = msg || '操作失败。';
      var cb = state.opts && state.opts.onError;
      if (typeof cb === 'function') {
        try {
          cb(msg);
        } catch (e) {
          if (global.console && global.console.error) global.console.error('[MuseNotation] onError 回调出错：', e);
        }
      }
      showMessage(msg, 'error');
    }

    /* ---------- 视图渲染 ---------- */
    function renderView(resetScroll) {
      if (state.destroyed || !refs) return;
      var scroll = refs.scroll;
      var sl = scroll.scrollLeft;
      var stp = scroll.scrollTop;
      var w = scroll.clientWidth || state.container.clientWidth || 760;
      state.containerWidth = Math.max(320, w);
      state.lastWidth = w;
      var st = {
        project: project,
        track: track,
        instrument: instrument,
        notes: publicNotes(),
        ids: ids(),
        selectedId: state.selectedId,
        containerWidth: state.containerWidth,
        range: range,
        trackColor: trackColor(track),
        editable: state.editable,
        duration: state.duration
      };
      var out;
      if (state.view === 'staff') out = renderStaffSvg(st);
      else if (state.view === 'tab') out = renderTabSvg(st);
      else if (state.view === 'jianpu') out = renderJianpuSvg(st);
      else if (state.view === 'roll') out = renderRollSvg(st);
      else out = renderDrumSvg(st);
      scroll.innerHTML = out.svg;
      state.viewInfo = out;
      state.svg = scroll.querySelector('svg');
      state.ctx = out.ctx || null;
      state.hitPoints = out.hitPoints || [];
      bindSvgEvents();
      scroll.scrollLeft = resetScroll ? 0 : sl;
      scroll.scrollTop = resetScroll ? 0 : stp;
      renderTabs();
      renderTools();
      updateHeader();
      renderNotices();
      updateStatus();
    }

    function selectId(id) {
      if (id === null || id === undefined) { deselect(); return; }
      if (indexOfId(id) < 0) return;
      if (state.selectedId === id) { updateStatus(); return; }
      state.selectedId = id;
      updateSelectionUI();
      updateStatus();
      renderTools();
    }
    function deselect() {
      if (state.selectedId === null) return;
      state.selectedId = null;
      updateSelectionUI();
      updateStatus();
      renderTools();
    }
    function updateSelectionUI() {
      if (!state.svg) return;
      var sel = state.selectedId;
      var els = state.svg.querySelectorAll('[data-note-id]');
      Array.prototype.forEach.call(els, function (el) {
        var id = Number(el.getAttribute('data-note-id'));
        var on = sel !== null && id === sel;
        el.classList.toggle('is-selected', on);
        el.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }

    /* ---------- 坐标换算 ---------- */
    function clientToSvg(e) {
      var svg = state.svg;
      var c = state.ctx || state.viewInfo && state.viewInfo.ctx;
      if (!svg || !c) return { x: 0, y: 0 };
      var r = svg.getBoundingClientRect();
      var sx = r.width ? c.width / r.width : 1;
      var sy = r.height ? c.height / r.height : 1;
      return { x: (e.clientX - r.left) * sx, y: (e.clientY - r.top) * sy };
    }
    function nearestHit(x, y, maxDist) {
      var best = null;
      var md = maxDist * maxDist;
      for (var i = 0; i < state.hitPoints.length; i++) {
        var hp = state.hitPoints[i];
        var dx = hp.x - x;
        var dy = hp.y - y;
        var d = dx * dx + dy * dy;
        if (d <= md && (!best || d < best.d)) best = { id: hp.id, d: d, x: hp.x, y: hp.y };
      }
      return best;
    }

    /* ---------- 写谱：新增 ---------- */
    function staffPosToPitch(pos) {
      var c = state.ctx;
      var diatonic = c.baseDiatonic + pos;
      var octave = Math.floor(diatonic / 7);
      var letter = LETTERS[((diatonic % 7) + 7) % 7];
      var sp = scaleSpellings(info).byLetter[letter];
      var midi;
      if (sp) {
        var accVal = sp.accidental === '#' ? 1 : (sp.accidental === 'b' ? -1 : 0);
        midi = (octave + 1) * 12 + LETTER_PC[letter] + accVal;
      } else {
        midi = (octave + 1) * 12 + LETTER_PC[letter];
      }
      if (range && (midi < range[0] || midi > range[1])) midi = nearestScalePitchInRange(project, midi, range);
      return clamp(Math.round(midi), 0, 127);
    }

    function handleBackgroundAdd(e, prePoint) {
      if (!state.editable || !state.ctx) return;
      var c = state.ctx;
      var view = state.view;
      var p = prePoint || clientToSvg(e);
      var start;
      var pitch;
      if (view === 'staff') {
        if (p.x < c.left - 14 || p.y < c.staffTop - 22 || p.y > c.staffBottom + c.extraBottom + 18) { deselect(); return; }
        start = snap((p.x - c.left) / c.pxPerBeat, state.grid);
        if (start < 0) start = 0;
        var pos = clamp(Math.round((c.staffBottom - p.y) / c.half), -12, 24);
        pitch = staffPosToPitch(pos);
      } else if (view === 'tab') {
        var top = c.topLine - c.rowGap / 2;
        var bottom = c.topLine + (c.nStrings - 1) * c.rowGap + c.rowGap / 2;
        if (p.x < c.left - 12 || p.y < top || p.y > bottom) { deselect(); return; }
        var row = clamp(Math.round((p.y - c.topLine) / c.rowGap), 0, c.nStrings - 1);
        var stringIndex = c.nStrings - 1 - row;
        pitch = c.tuning[stringIndex] + state.fret;
        start = snap((p.x - c.left) / c.pxPerBeat, state.grid);
        if (start < 0) start = 0;
      } else if (view === 'roll') {
        if (p.x < c.left || p.y < c.gridTop || p.y > c.gridBottom) { deselect(); return; }
        var rowRoll = Math.floor((p.y - c.gridTop) / c.rowH);
        if (rowRoll < 0 || rowRoll >= c.nRows) { deselect(); return; }
        pitch = c.pitchMax - rowRoll;
        start = snap((p.x - c.left) / c.pxPerBeat, state.grid);
        if (start < 0) start = 0;
      } else {
        return;
      }
      start = round6(start);
      var addDur = state.duration;
      var slotMoved = false;
      var slotShortened = false;
      var slotOverlap = false;
      if (monophonic) {
        /* 主旋律轨优先自动避让：在所在段落内找最近空隙（必要时缩短时值；点进已有音符则自动挪到最近空隙）。
           若整段已经排满（连续音符没有任何 ≥0.25 拍的空隙），不强行阻止写谱：按原位置写入并提示可能重叠，
           保存后由后端校验提示，用户可撤销或先调整已有音符。 */
        var slot = findFreeSlotForMonophonic(publicNotes(), start, state.duration, form, { grid: state.grid });
        if (slot.ok) {
          start = slot.start;
          addDur = slot.dur;
          slotMoved = slot.moved;
          slotShortened = slot.shortened;
        } else {
          slotOverlap = true;
        }
      }
      var res = addNote(publicNotes(), { start: start, dur: addDur, pitch: pitch, vel: 90 }, { form: form, range: range });
      if (res.ok) {
        commitNotes(res.notes, res.index);
        var extra = '';
        if (slotOverlap) {
          extra = '（主旋律轨这一段已排满，新音符会与已有音符重叠；保存后校验会提示，可撤销或先调整已有音符）';
        } else if (slotMoved) {
          extra = '（所选位置已有音符，已自动移到最近空隙）';
        } else if (slotShortened) {
          extra = '（时值已按空隙自动缩短，原时值 ' + fmtBeat(state.duration) + ' 拍）';
        }
        showMessage('已写入 ' + res.note.name + ' · 第 ' + fmtBeat(res.note.start) + ' 拍 · 时值 ' + fmtBeat(res.note.dur) + ' 拍' + extra, slotOverlap ? 'info' : 'ok');
      } else if (res.duplicate) {
        if (res.index >= 0 && state.notes[res.index]) selectId(state.notes[res.index]._id);
        showMessage('该位置已有同音高的音符，已为你选中它。', 'info');
      } else {
        fail(res.error);
      }
    }

    /* ---------- 写谱：删除 / 撤销 / 重做 ---------- */
    function deleteSelected() {
      if (!canEditView() || state.selectedId === null) return false;
      var idx = indexOfId(state.selectedId);
      if (idx < 0) return false;
      var res = removeNoteAt(publicNotes(), idx);
      if (!res.ok) return false;
      commitNotes(res.notes, null);
      showMessage('已删除 ' + res.removed.name + '（第 ' + fmtBeat(res.removed.start) + ' 拍）', 'ok');
      return true;
    }
    function undo() {
      if (!canEditView() || !state.undoStack.length) return false;
      state.redoStack.push(snapshot());
      if (state.redoStack.length > 50) state.redoStack.shift();
      state.notes = state.undoStack.pop();
      state.selectedId = null;
      afterMutation();
      showMessage('已撤销', 'info');
      return true;
    }
    function redo() {
      if (!canEditView() || !state.redoStack.length) return false;
      state.undoStack.push(snapshot());
      if (state.undoStack.length > 50) state.undoStack.shift();
      state.notes = state.redoStack.pop();
      state.selectedId = null;
      afterMutation();
      showMessage('已重做', 'info');
      return true;
    }

    /* ---------- 写谱：钢琴卷帘拖动 ---------- */
    function startDrag(e, noteEl, id) {
      if (!canEditView() || state.view !== 'roll') return;
      var idx = indexOfId(id);
      if (idx < 0) return;
      var note = state.notes[idx];
      var c = state.ctx;
      if (!c) return;
      var p = clientToSvg(e);
      var x0 = toNum(noteEl.getAttribute('data-roll-x'), 0);
      var y0 = toNum(noteEl.getAttribute('data-roll-y'), 0);
      var w0 = toNum(noteEl.getAttribute('data-roll-w'), 0);
      var h0 = toNum(noteEl.getAttribute('data-roll-h'), 0);
      var target = e.target;
      var resizeEl = target && target.closest ? target.closest('[data-roll-resize]') : null;
      var mode = (resizeEl || (p.x >= x0 + w0 - 7 && p.x <= x0 + w0 + 4)) ? 'resize' : 'move';
      state.drag = {
        id: id, index: idx, mode: mode, note: { start: note.start, dur: note.dur, pitch: note.pitch },
        group: noteEl, startPt: p, moved: false, origX: x0, origY: y0, origW: w0, origH: h0,
        target: null, pointerId: e.pointerId
      };
      try {
        if (state.svg && state.svg.setPointerCapture && e.pointerId !== undefined) state.svg.setPointerCapture(e.pointerId);
      } catch (err) { /* 某些环境不支持 pointer capture，忽略 */ }
    }

    function resizeGroupDom(group, x, y, w, h, newW) {
      var block = group.querySelector('.notation-roll-block');
      var halo = group.querySelector('.notation-roll-halo');
      var handle = group.querySelector('.notation-roll-handle');
      var text = group.querySelector('text');
      if (block) block.setAttribute('width', fnum(newW));
      if (halo) halo.setAttribute('width', fnum(newW + 5));
      if (handle) handle.setAttribute('x', fnum(x + newW - Math.min(7, Math.max(4, newW * 0.35))));
      if (text) text.style.display = newW < 27 ? 'none' : '';
    }

    function updateDragStatus(drag) {
      if (!refs || state.destroyed) return;
      var t = drag.target;
      if (!t) return;
      var sec = findSection(form, t.start);
      var secName = sec ? (sec.name || sec.id || '') : '';
      if (drag.mode === 'move') {
        refs.statusText.textContent = '拖动中：' + midiToName(t.pitch) + '（' + t.pitch + '）· 第 ' + fmtBeat(t.start) + ' 拍' + (secName ? ' · ' + secName : '') + ' · 松开提交，Esc 取消';
      } else {
        refs.statusText.textContent = '调整时值中：第 ' + fmtBeat(t.start) + ' 拍起 · 时值 ' + fmtBeat(t.dur) + ' 拍 · 松开提交，Esc 取消';
      }
      refs.statusMeta.textContent = '拖动中';
    }

    function onSvgPointerMove(e) {
      var drag = state.drag;
      if (!drag || state.destroyed) return;
      var p = clientToSvg(e);
      var dx = p.x - drag.startPt.x;
      var dy = p.y - drag.startPt.y;
      if (!drag.moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
      drag.moved = true;
      var c = state.ctx;
      if (!c) return;
      var grid = state.grid;
      if (drag.mode === 'move') {
        var ns = snap(drag.note.start + dx / c.pxPerBeat, grid);
        var maxStart = Math.max(0, (c.totalBeats || 0) - drag.note.dur);
        ns = clamp(ns, 0, maxStart);
        var dp = -Math.round(dy / c.rowH);
        var np = clamp(drag.note.pitch + dp, c.pitchMin, c.pitchMax);
        if (range) np = clamp(np, range[0], range[1]);
        drag.target = { start: round6(ns), pitch: np, dur: drag.note.dur };
        var tx = (drag.target.start - drag.note.start) * c.pxPerBeat;
        var ty = -(drag.target.pitch - drag.note.pitch) * c.rowH;
        drag.group.setAttribute('transform', 'translate(' + fnum(tx) + ' ' + fnum(ty) + ')');
      } else {
        var nd = snap(drag.note.dur + dx / c.pxPerBeat, grid);
        if (nd < grid) nd = grid;
        var maxEnd = c.totalBeats || 0;
        if (drag.note.start + nd > maxEnd) nd = Math.max(grid, round6(maxEnd - drag.note.start));
        drag.target = { start: drag.note.start, dur: round6(nd), pitch: drag.note.pitch };
        var nw = Math.max(9, nd * c.pxPerBeat - 2);
        resizeGroupDom(drag.group, drag.origX, drag.origY, drag.origW, drag.origH, nw);
      }
      updateDragStatus(drag);
    }

    function finishDrag(commit) {
      var drag = state.drag;
      state.drag = null;
      if (!drag) return;
      try {
        if (state.svg && state.svg.releasePointerCapture && drag.pointerId !== undefined) state.svg.releasePointerCapture(drag.pointerId);
      } catch (err) { /* ignore */ }
      if (!commit || !drag.moved || !drag.target) {
        renderView(false);
        return;
      }
      state.suppressClickUntil = Date.now() + 350;
      var t = drag.target;
      if (drag.mode === 'move') {
        if (Math.abs(t.start - drag.note.start) < 1e-9 && t.pitch === drag.note.pitch) { renderView(false); return; }
        var fit = fitStartToSection(form, t.start, drag.note.dur);
        if (!fit.ok) { fail(fit.error); renderView(false); return; }
        var res = moveNote(publicNotes(), drag.index, { start: fit.start, pitch: t.pitch }, { form: form, range: range });
        if (res.ok) {
          commitNotes(res.notes, res.index);
          var moveExtra = Math.abs(fit.start - t.start) > 1e-9 ? '（已自动贴合段落）' : '';
          if (monophonic && findOverlap(res.notes, res.note.start, res.note.dur, { excludeIndex: res.index }) >= 0) {
            moveExtra += '（此位置与已有音符重叠，保存后校验会提示）';
          }
          showMessage('已移动音符到第 ' + fmtBeat(res.note.start) + ' 拍 · ' + res.note.name + moveExtra, 'ok');
        } else {
          fail(res.error || '无法移动音符。');
          renderView(false);
        }
      } else {
        if (Math.abs(t.dur - drag.note.dur) < 1e-9) { renderView(false); return; }
        var fit2 = fitDurToSection(form, drag.note.start, t.dur, { minDur: state.grid });
        if (!fit2.ok) { fail(fit2.error); renderView(false); return; }
        if (Math.abs(fit2.dur - drag.note.dur) < 1e-9) { renderView(false); return; }
        var res2 = resizeNote(publicNotes(), drag.index, fit2.dur, { form: form, range: range });
        if (res2.ok) {
          commitNotes(res2.notes, res2.index);
          var resizeExtra = fit2.clamped ? '（已限制在段落结束前）' : '';
          if (monophonic && findOverlap(res2.notes, res2.note.start, res2.note.dur, { excludeIndex: res2.index }) >= 0) {
            resizeExtra += '（加长后与已有音符重叠，保存后校验会提示）';
          }
          showMessage('已把时值改为 ' + fmtBeat(res2.note.dur) + ' 拍' + resizeExtra, 'ok');
        } else {
          fail(res2.error || '无法修改时值。');
          renderView(false);
        }
      }
    }

    function onRootPointerMove(e) { onSvgPointerMove(e); }
    function onRootPointerUp(e) {
      if (state.drag) finishDrag(true);
    }
    function onRootPointerCancel(e) {
      if (state.drag) finishDrag(false);
    }

    /* ---------- 写谱：点击选择 / 空白新增 ---------- */
    function onSvgPointerDown(e) {
      if (state.destroyed) return;
      if (e.button !== undefined && e.button !== 0) return;
      focusRoot();
      if (state.view === 'roll') {
        var target = e.target;
        var noteEl = target && target.closest ? target.closest('[data-note-id]') : null;
        if (noteEl) {
          var id = Number(noteEl.getAttribute('data-note-id'));
          if (!isNaN(id)) selectId(id);
          if (state.editable && !isNaN(id)) startDrag(e, noteEl, id);
        }
      }
    }

    function onSvgClick(e) {
      if (state.destroyed) return;
      if (Date.now() < state.suppressClickUntil) return;
      var view = state.view;
      if (view === 'jianpu' || view === 'drum') return;
      var target = e.target;
      var noteEl = target && target.closest ? target.closest('[data-note-id]') : null;
      var p = clientToSvg(e);
      if (view === 'roll') {
        if (noteEl) {
          var id = Number(noteEl.getAttribute('data-note-id'));
          if (!isNaN(id)) selectId(id);
          return;
        }
        var nearR = nearestHit(p.x, p.y, 8);
        if (nearR) { selectId(nearR.id); return; }
        if (!state.editable) { deselect(); return; }
        handleBackgroundAdd(e, p);
        return;
      }
      /* staff / tab：优先选中附近已有音符（避免叠加），否则空白处新增 */
      var near = nearestHit(p.x, p.y, view === 'staff' ? 13 : 12);
      if (near) { selectId(near.id); return; }
      if (!state.editable) { deselect(); return; }
      handleBackgroundAdd(e, p);
    }

    function bindSvgEvents() {
      if (!state.svg) return;
      state.svg.addEventListener('click', onSvgClick);
      state.svg.addEventListener('pointerdown', onSvgPointerDown);
    }

    function focusRoot() {
      try {
        if (doc.activeElement !== root) root.focus({ preventScroll: true });
      } catch (e) {
        try { root.focus(); } catch (e2) { /* ignore */ }
      }
    }

    /* ---------- 键盘（只绑定在容器根上；不写 document / window 事件） ---------- */
    function onRootKeyDown(e) {
      if (state.destroyed) return;
      var t = e.target;
      var tag = t && t.tagName ? String(t.tagName).toUpperCase() : '';
      var isInput = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable);
      var key = e.key || '';
      if (key === 'Escape') {
        if (state.drag) { finishDrag(false); e.preventDefault(); return; }
        if (!isInput && state.selectedId !== null) { deselect(); e.preventDefault(); }
        return;
      }
      if (isInput) return;
      var mod = e.ctrlKey || e.metaKey;
      if (mod && (key === 'z' || key === 'Z')) {
        if (!canEditView()) return;
        e.preventDefault();
        if (e.shiftKey) redo(); else undo();
        return;
      }
      if (mod && (key === 'y' || key === 'Y')) {
        if (!canEditView()) return;
        e.preventDefault();
        redo();
        return;
      }
      if (key === 'Delete' || key === 'Backspace') {
        if (state.view !== 'staff' && state.view !== 'tab' && state.view !== 'roll') return;
        if (!state.editable) return;
        e.preventDefault();
        if (state.selectedId !== null) deleteSelected();
      }
    }

    /* ---------- 事件绑定（一次性） ---------- */
    Array.prototype.forEach.call(refs.tools.querySelectorAll('[data-notation-duration]'), function (btn) {
      btn.addEventListener('click', function () {
        var v = Number(btn.getAttribute('data-notation-duration'));
        if (!isFinite(v) || v <= 0) return;
        state.duration = v;
        renderTools();
        updateStatus();
      });
    });
    var fretInput = refs.tools.querySelector('[data-notation-fret]');
    if (fretInput) {
      fretInput.addEventListener('input', function () {
        if (fretInput.value === '') return;
        var v = parseInt(fretInput.value, 10);
        if (isFinite(v)) state.fret = clamp(v, 0, 19);
        updateStatus();
      });
      fretInput.addEventListener('change', function () {
        var v = parseInt(fretInput.value, 10);
        if (!isFinite(v)) v = 0;
        state.fret = clamp(v, 0, 19);
        fretInput.value = String(state.fret);
        updateStatus();
      });
      fretInput.addEventListener('blur', function () {
        fretInput.value = String(state.fret);
      });
    }
    var undoBtn = refs.tools.querySelector('[data-notation-undo]');
    var redoBtn = refs.tools.querySelector('[data-notation-redo]');
    var delBtn = refs.tools.querySelector('[data-notation-delete]');
    var dlBtn = refs.tools.querySelector('[data-notation-download]');
    if (undoBtn) undoBtn.addEventListener('click', function () { undo(); });
    if (redoBtn) redoBtn.addEventListener('click', function () { redo(); });
    if (delBtn) delBtn.addEventListener('click', function () { deleteSelected(); });
    if (dlBtn) dlBtn.addEventListener('click', function () { downloadSVG(); });
    refs.tabs.addEventListener('click', function (e) {
      var t = e.target;
      var btn = t && t.closest ? t.closest('[data-notation-view]') : null;
      if (!btn) return;
      setView(btn.getAttribute('data-notation-view'));
    });
    root.addEventListener('keydown', onRootKeyDown);
    root.addEventListener('pointermove', onRootPointerMove);
    root.addEventListener('pointerup', onRootPointerUp);
    root.addEventListener('pointercancel', onRootPointerCancel);

    /* ---------- 下载 SVG ---------- */
    function viewLabelNow() {
      if (state.view === 'tab') return isBass ? '四线谱' : '六线谱';
      return VIEW_LABEL[state.view] || state.view;
    }
    function downloadSVG(filename) {
      if (state.destroyed || !state.svg) return null;
      var name = filename || ('乐谱-' + safeFileName(trackName) + '-' + viewLabelNow() + '.svg');
      if (!/\.svg$/i.test(name)) name += '.svg';
      var clone = state.svg.cloneNode(true);
      clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
      try {
        var styleEl = doc.createElementNS('http://www.w3.org/2000/svg', 'style');
        styleEl.textContent = '.notation-roll-note, .notation-note, .notation-tab-note { cursor: default; }';
        clone.insertBefore(styleEl, clone.firstChild);
        var xml = '';
        if (global.XMLSerializer) xml = new global.XMLSerializer().serializeToString(clone);
        else xml = clone.outerHTML || '';
        xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml;
        var a = doc.createElement('a');
        a.style.display = 'none';
        a.download = name;
        if (global.Blob && global.URL && global.URL.createObjectURL) {
          var blob = new global.Blob([xml], { type: 'image/svg+xml;charset=utf-8' });
          var url = global.URL.createObjectURL(blob);
          a.href = url;
          (root || doc.body).appendChild(a);
          a.click();
          global.setTimeout(function () {
            if (a.parentNode) a.parentNode.removeChild(a);
            try { global.URL.revokeObjectURL(url); } catch (e2) { /* ignore */ }
          }, 600);
        } else {
          a.href = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(xml);
          (root || doc.body).appendChild(a);
          a.click();
          global.setTimeout(function () { if (a.parentNode) a.parentNode.removeChild(a); }, 600);
        }
        showMessage('已开始下载：' + name, 'ok');
      } catch (err) {
        fail('下载 SVG 失败：' + (err && err.message ? err.message : '浏览器不支持'));
      }
      return name;
    }

    /* ---------- 对外控制方法 ---------- */
    function setView(view) {
      if (state.destroyed) return state.view;
      if (allowedViews.indexOf(view) < 0) return state.view;
      if (state.view === view) return state.view;
      if (state.drag) { state.drag = null; }
      state.view = view;
      state.message = null;
      state.suppressClickUntil = 0;
      renderView(true);
      return state.view;
    }
    function getView() { return state.view; }
    function setEditable(flag) {
      if (state.destroyed) return;
      var next = !!flag;
      if (!next && state.drag) { state.drag = null; renderView(false); }
      state.editable = next;
      renderTools();
      updateHeader();
      renderNotices();
      updateStatus();
    }
    function setNotes(notes) {
      if (state.destroyed) return;
      if (state.drag) state.drag = null;
      var normalized = normalizeNotes(notes, form.length ? form : undefined);
      state.notes = internalize(normalized);
      state.undoStack = [];
      state.redoStack = [];
      state.selectedId = null;
      state.message = null;
      state.suppressClickUntil = 0;
      renderView(false);
    }
    function getNotes() {
      return publicNotes();
    }
    function destroy() {
      if (state.destroyed) return;
      state.destroyed = true;
      state.drag = null;
      if (state.messageTimer) { global.clearTimeout(state.messageTimer); state.messageTimer = null; }
      if (state.resizeObserver) { try { state.resizeObserver.disconnect(); } catch (e) { /* ignore */ } state.resizeObserver = null; }
      try { root.removeEventListener('keydown', onRootKeyDown); } catch (e2) { /* ignore */ }
      try { root.removeEventListener('pointermove', onRootPointerMove); } catch (e3) { /* ignore */ }
      try { root.removeEventListener('pointerup', onRootPointerUp); } catch (e4) { /* ignore */ }
      try { root.removeEventListener('pointercancel', onRootPointerCancel); } catch (e5) { /* ignore */ }
      if (root.parentNode) root.parentNode.removeChild(root);
      state.svg = null;
      state.viewInfo = null;
      state.ctx = null;
      state.hitPoints = [];
      state.refs = null;
    }

    /* ---------- 挂载 ---------- */
    var initialNotes = normalizeNotes(track.notes, form.length ? form : undefined);
    state.notes = internalize(initialNotes);
    container.appendChild(root);

    /* 宽度变化时重排（ResizeObserver 只观察自己的滚动容器；不写 window.resize） */
    if (typeof global.ResizeObserver === 'function') {
      try {
        state.resizeObserver = new global.ResizeObserver(function () {
          if (state.destroyed || !refs) return;
          var w = refs.scroll ? refs.scroll.clientWidth : 0;
          if (!w || Math.abs(w - state.lastWidth) < 8) return;
          renderView(false);
        });
        state.resizeObserver.observe(refs.scroll);
      } catch (e) { state.resizeObserver = null; }
    }

    renderView(true);

    return {
      setView: setView,
      getView: getView,
      setEditable: setEditable,
      setNotes: setNotes,
      getNotes: getNotes,
      deleteSelected: deleteSelected,
      undo: undo,
      redo: redo,
      downloadSVG: downloadSVG,
      destroy: destroy
    };
  }

  /* ======================================================================
   * 9. 导出（浏览器 window.MuseNotation / CommonJS module.exports）
   * ==================================================================== */

  var internals = {
    /* 基础 */
    midiToName: midiToName,
    nameToMidi: nameToMidi,
    parseNoteName: parseNoteName,
    parseKey: parseKey,
    keyInfo: keyInfo,
    scaleSpellings: scaleSpellings,
    parseMeter: parseMeter,
    beatsPerBar: beatsPerBar,
    findSection: findSection,
    snap: snap,
    buildBars: buildBars,
    chooseClef: chooseClef,
    /* 指板 */
    mapToGuitar: mapToGuitar,
    mapToBass: mapToBass,
    mapToTab: mapToTab,
    mapToTuning: mapToTuning,
    tabTuning: tabTuning,
    isBassInstrument: isBassInstrument,
    /* 时值 / 简谱 */
    staffDurationGlyph: staffDurationGlyph,
    formatBeats: formatBeats,
    rhythmForDur: rhythmForDur,
    midiToJianpu: midiToJianpu,
    /* 模型 */
    notesToStaffModel: notesToStaffModel,
    notesToTabModel: notesToTabModel,
    notesToJianpuModel: notesToJianpuModel,
    notesToRollModel: notesToRollModel,
    notesToDrumModel: notesToDrumModel,
    drumInfo: drumInfo,
    /* 归一化与写谱核心 */
    normalizeNotes: normalizeNotes,
    compareNotes: compareNotes,
    findNoteAt: findNoteAt,
    findOverlap: findOverlap,
    monophonicGap: monophonicGap,
    findFreeSlotForMonophonic: findFreeSlotForMonophonic,
    normalizeRange: normalizeRange,
    validatePlacement: validatePlacement,
    addNote: addNote,
    removeNoteAt: removeNoteAt,
    moveNote: moveNote,
    resizeNote: resizeNote,
    fitStartToSection: fitStartToSection,
    fitDurToSection: fitDurToSection,
    nearestScalePitchInRange: nearestScalePitchInRange,
    /* SVG 渲染（无 DOM 依赖，便于 Node 侧冒烟测试） */
    renderStaffSvg: renderStaffSvg,
    renderTabSvg: renderTabSvg,
    renderJianpuSvg: renderJianpuSvg,
    renderRollSvg: renderRollSvg,
    renderDrumSvg: renderDrumSvg,
    svgOpen: svgOpen,
    /* 常量（测试用） */
    GUITAR_TUNING: GUITAR_TUNING.slice(),
    BASS_TUNING: BASS_TUNING.slice(),
    GUITAR_STRING_NAMES: GUITAR_STRING_NAMES.slice(),
    BASS_STRING_NAMES: BASS_STRING_NAMES.slice(),
    DURATION_OPTIONS: DURATION_OPTIONS.map(function (o) { return { value: o.value, label: o.label }; }),
    DRUM_GRID_STEP: DRUM_GRID_STEP,
    MODE_INTERVALS: MODE_INTERVALS,
    MODE_CN: MODE_CN,
    EPS: EPS
  };

  return { mount: mount, _internals: internals, version: '1.0.0' };
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));

if (typeof module !== 'undefined' && module.exports) module.exports = MuseNotation;
if (typeof window !== 'undefined') window.MuseNotation = MuseNotation;
