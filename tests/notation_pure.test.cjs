'use strict';

/**
 * notation 纯函数测试（node --test tests/notation_pure.test.cjs）
 * 覆盖：音名/MIDI、调性/调式、段落判定、吸附、吉他/贝斯映射边界、简谱音级/八度/调外音、
 * 时值记号、五线谱/六线谱/简谱/钢琴卷帘/鼓谱模型、音符归一化/排序、增删/移动/改时值核心、
 * 边界校验、单旋律轨避让、以及 SVG 渲染器在 Node 侧的无 DOM 冒烟测试。
 */

const { test } = require('node:test');
const assert = require('node:assert/strict');

const MuseNotation = require('../web/notation.js');
const I = MuseNotation._internals;

/* ---------------- 测试数据 ---------------- */

function form4() {
  return [
    { id: 'intro', name: '前奏', start_beat: 0, duration_beats: 4, bars: 1 },
    { id: 'A', name: 'A 段', start_beat: 4, duration_beats: 4, bars: 1 },
    { id: 'A2', name: 'A′ 段', start_beat: 8, duration_beats: 4, bars: 1 },
    { id: 'B', name: 'B 段', start_beat: 12, duration_beats: 4, bars: 1 }
  ];
}
function form34() {
  return [
    { id: 'intro', name: '前奏', start_beat: 0, duration_beats: 3, bars: 1 },
    { id: 'A', name: 'A 段', start_beat: 3, duration_beats: 3, bars: 1 },
    { id: 'A2', name: 'A′ 段', start_beat: 6, duration_beats: 3, bars: 1 },
    { id: 'B', name: 'B 段', start_beat: 9, duration_beats: 3, bars: 1 }
  ];
}
function form68() {
  return [
    { id: 'intro', name: '前奏', start_beat: 0, duration_beats: 3, bars: 1 },
    { id: 'A', name: 'A 段', start_beat: 3, duration_beats: 6, bars: 2 },
    { id: 'B', name: 'B 段', start_beat: 9, duration_beats: 3, bars: 1 }
  ];
}
function chords4() {
  return [
    { bar: 0, beat: 0, duration_beats: 4, symbol: 'D' },
    { bar: 1, beat: 4, duration_beats: 4, symbol: 'G' },
    { bar: 2, beat: 8, duration_beats: 4, symbol: 'Bm' },
    { bar: 3, beat: 12, duration_beats: 4, symbol: 'A' }
  ];
}
function projD(over) {
  return Object.assign({
    key: 'D major',
    key_display: 'D 大调',
    tonic: 'D',
    mode: 'major',
    meter: '4/4',
    bpm: 100,
    total_beats: 16,
    scale_notes: ['D', 'E', 'F#', 'G', 'A', 'B', 'C#'],
    form: form4(),
    chords: chords4()
  }, over || {});
}
function projC(over) {
  return projD(Object.assign({
    key: 'C major',
    key_display: 'C 大调',
    tonic: 'C',
    mode: 'major',
    scale_notes: ['C', 'D', 'E', 'F', 'G', 'A', 'B']
  }, over || {}));
}
function proj34(over) {
  return projD(Object.assign({ meter: '3/4', total_beats: 12, form: form34(), chords: [] }, over || {}));
}
function proj68(over) {
  return projD(Object.assign({ meter: '6/8', total_beats: 12, form: form68(), chords: [] }, over || {}));
}
function notesOf(list) {
  return list.map(([start, dur, pitch, vel]) => ({ start, dur, pitch, vel }));
}

/* ---------------- 1. 导出与 API 形状 ---------------- */

test('导出：mount 为函数，_internals 含合同要求的纯函数', () => {
  assert.equal(typeof MuseNotation.mount, 'function');
  assert.equal(typeof MuseNotation._internals, 'object');
  [
    'midiToName', 'nameToMidi', 'findSection', 'snap', 'notesToStaffModel', 'notesToTabModel',
    'notesToJianpuModel', 'notesToDrumModel', 'notesToRollModel', 'normalizeNotes', 'mapToGuitar',
    'mapToBass', 'addNote', 'removeNoteAt', 'moveNote', 'resizeNote', 'validatePlacement',
    'fitStartToSection', 'fitDurToSection', 'midiToJianpu', 'findNoteAt', 'findOverlap', 'monophonicGap'
  ].forEach((k) => assert.equal(typeof I[k], 'function', '缺少 _internals.' + k));
});

/* ---------------- 2. 音名 / MIDI ---------------- */

test('midiToName：C4=60、升号拼写、八度边界', () => {
  assert.equal(I.midiToName(60), 'C4');
  assert.equal(I.midiToName(61), 'C#4');
  assert.equal(I.midiToName(62), 'D4');
  assert.equal(I.midiToName(69), 'A4');
  assert.equal(I.midiToName(70), 'A#4');
  assert.equal(I.midiToName(71), 'B4');
  assert.equal(I.midiToName(72), 'C5');
  assert.equal(I.midiToName(21), 'A0');
  assert.equal(I.midiToName(0), 'C-1');
  assert.equal(I.midiToName(108), 'C8');
  assert.equal(I.midiToName(127), 'G9');
});

test('nameToMidi：升/降号、低八度、非法输入返回 null', () => {
  assert.equal(I.nameToMidi('C4'), 60);
  assert.equal(I.nameToMidi('F#4'), 66);
  assert.equal(I.nameToMidi('Bb4'), 70);
  assert.equal(I.nameToMidi('Db3'), 49);
  assert.equal(I.nameToMidi('A0'), 21);
  assert.equal(I.nameToMidi('C-1'), 0);
  assert.equal(I.nameToMidi('c4'), 60);
  assert.equal(I.nameToMidi('H4'), null);
  assert.equal(I.nameToMidi('kick'), null);
  assert.equal(I.nameToMidi('C'), null);
  assert.equal(I.nameToMidi(''), null);
  assert.equal(I.nameToMidi(null), null);
  for (let m = 0; m <= 127; m++) {
    assert.equal(I.nameToMidi(I.midiToName(m)), m, 'MIDI ' + m + ' 往返失败');
  }
});

/* ---------------- 3. 调性 / 调式 ---------------- */

test('parseKey / keyInfo：9 种调式与调内音阶', () => {
  assert.equal(I.parseKey('D major').tonicPc, 2);
  assert.equal(I.parseKey('D major').mode, 'major');
  assert.equal(I.parseKey('A minor').mode, 'minor');
  assert.equal(I.parseKey('A harmonic_minor').mode, 'harmonic_minor');
  assert.equal(I.parseKey('D phrygian_dominant').mode, 'phrygian_dominant');
  assert.equal(I.parseKey('D phrygian dominant').mode, 'phrygian_dominant');
  assert.equal(I.parseKey('C lydian').mode, 'lydian');
  assert.equal(I.parseKey('G mixolydian').mode, 'mixolydian');
  assert.equal(I.parseKey('B locrian').mode, 'locrian');
  assert.equal(I.parseKey('D dorian').mode, 'dorian');
  assert.equal(I.parseKey('A phrygian').mode, 'phrygian');

  const expectScale = {
    'D major': ['D', 'E', 'F#', 'G', 'A', 'B', 'C#'],
    'A minor': ['A', 'B', 'C', 'D', 'E', 'F', 'G'],
    'D dorian': ['D', 'E', 'F', 'G', 'A', 'B', 'C'],
    'A phrygian': ['A', 'Bb', 'C', 'D', 'E', 'F', 'G'],
    'C lydian': ['C', 'D', 'E', 'F#', 'G', 'A', 'B'],
    'G mixolydian': ['G', 'A', 'B', 'C', 'D', 'E', 'F'],
    'B locrian': ['B', 'C', 'D', 'E', 'F', 'G', 'A'],
    'A harmonic_minor': ['A', 'B', 'C', 'D', 'E', 'F', 'G#'],
    'D phrygian_dominant': ['D', 'Eb', 'F#', 'G', 'A', 'Bb', 'C']
  };
  Object.keys(expectScale).forEach((key) => {
    const info = I.keyInfo({ key });
    assert.deepEqual(info.scaleNames, expectScale[key], key + ' 音阶');
    assert.equal(info.scalePcs.length, 7);
    assert.equal(info.oneLabel, '1=' + info.tonicName);
  });
  assert.equal(I.keyInfo({ key: 'D dorian' }).keyLabel, 'D 多利亚调式');
  assert.equal(I.keyInfo({ key: 'A harmonic_minor' }).keyLabel, 'A 和声小调');
  assert.equal(I.keyInfo({ key: 'D phrygian_dominant' }).keyLabel, 'D 弗里吉亚属');
  assert.equal(I.keyInfo({ key: 'D major' }).keyLabel, 'D 大调');
  assert.equal(I.keyInfo({ key: 'D major' }).oneLabel, '1=D');
});

test('keyInfo：key 完整调性优先；key 缺主音/调式时由 tonic/mode 补齐；key_display 与 scale_notes', () => {
  // 完整 key（最终调性）+ 额外字段 + key_display + scale_notes
  const full = I.keyInfo({
    key: 'D dorian', tonic: 'D', mode: 'dorian', key_display: 'D 多利亚调式',
    scale_notes: ['D', 'E', 'F', 'G', 'A', 'B', 'C']
  });
  assert.equal(full.tonicName, 'D');
  assert.equal(full.mode, 'dorian');
  assert.equal(full.keyLabel, 'D 多利亚调式');
  assert.equal(full.oneLabel, '1=D');
  assert.deepEqual(full.scalePcs, [2, 4, 5, 7, 9, 11, 0]);

  // key 只有主音 → 调式由 project.mode 补齐
  const partial = I.keyInfo({ key: 'D', mode: 'dorian' });
  assert.equal(partial.tonicName, 'D');
  assert.equal(partial.mode, 'dorian');
  assert.equal(partial.keyLabel, 'D 多利亚调式');
  assert.deepEqual(partial.scaleNames, ['D', 'E', 'F', 'G', 'A', 'B', 'C']);
  assert.deepEqual(partial.scalePcs, [2, 4, 5, 7, 9, 11, 0]);

  // 没有 key → tonic + mode 补齐
  const noKey = I.keyInfo({ tonic: 'D', mode: 'dorian' });
  assert.equal(noKey.tonicName, 'D');
  assert.equal(noKey.mode, 'dorian');
  assert.deepEqual(noKey.scaleNames, ['D', 'E', 'F', 'G', 'A', 'B', 'C']);
  // 没有 key 也没有 mode → 大调
  const bare = I.keyInfo({ tonic: 'E' });
  assert.equal(bare.mode, 'major');
  assert.deepEqual(bare.scaleNames, ['E', 'F#', 'G#', 'A', 'B', 'C#', 'D#']);
  assert.equal(bare.oneLabel, '1=E');

  // scale_notes 若不以主音开头，按主音旋转：1 永远是主音
  const rotated = I.keyInfo({
    key: 'D major', tonic: 'D', mode: 'major',
    scale_notes: ['E', 'F#', 'G', 'A', 'B', 'C#', 'D']
  });
  assert.deepEqual(rotated.scaleNames, ['D', 'E', 'F#', 'G', 'A', 'B', 'C#']);
  assert.equal(rotated.scalePcs[0], 2);
  // 缺少 scale_notes 时由调式推导（含降号调式的正确拼写）
  const fallback = I.keyInfo({ key: 'D dorian' });
  assert.deepEqual(fallback.scaleNames, ['D', 'E', 'F', 'G', 'A', 'B', 'C']);
  const empty = I.keyInfo({});
  assert.equal(empty.tonicName, 'C');
  assert.equal(empty.oneLabel, '1=C');
  assert.equal(empty.mode, 'major');
});

/* ---------------- 4. 拍号 / 段落 / 吸附 ---------------- */

test('parseMeter / beatsPerBar：4/4→4、6/8→3、3/4→3，非法回退 4/4', () => {
  assert.equal(I.beatsPerBar('4/4'), 4);
  assert.equal(I.beatsPerBar('6/8'), 3);
  assert.equal(I.beatsPerBar('3/4'), 3);
  assert.equal(I.beatsPerBar('2/2'), 4);
  assert.equal(I.beatsPerBar('abc'), 4);
  assert.equal(I.parseMeter('3/4').label, '3/4');
  assert.equal(I.parseMeter(undefined).label, '4/4');
});

test('findSection：段落边界归下一段，全曲末尾与负数返回 null；支持 form 数组', () => {
  const p = projD();
  assert.equal(I.findSection(p, 0).id, 'intro');
  assert.equal(I.findSection(p, 3.999).id, 'intro');
  assert.equal(I.findSection(p, 4).id, 'A');
  assert.equal(I.findSection(p, 8).id, 'A2');
  assert.equal(I.findSection(p, 12).id, 'B');
  assert.equal(I.findSection(p, 15.999).id, 'B');
  assert.equal(I.findSection(p, 16), null);
  assert.equal(I.findSection(p, -1), null);
  assert.equal(I.findSection(p, NaN), null);
  assert.equal(I.findSection(p.form, 5).id, 'A');
  // 3/4：小节 1 拍边界
  const p34 = proj34();
  assert.equal(I.findSection(p34, 2.999).id, 'intro');
  assert.equal(I.findSection(p34, 3).id, 'A');
  assert.equal(I.findSection(p34, 9).id, 'B');
  assert.equal(I.findSection(p34, 12), null);
  assert.equal(I.findSection(p34, 12.5), null);
});

test('snap：0.25 / 0.5 / 0.125 网格与浮点毛刺', () => {
  assert.equal(I.snap(0.12, 0.25), 0);
  assert.equal(I.snap(0.13, 0.25), 0.25);
  assert.equal(I.snap(0.62, 0.25), 0.5);
  assert.equal(I.snap(0.63, 0.25), 0.75);
  assert.equal(I.snap(1.1, 0.25), 1);
  assert.equal(I.snap(2.6, 0.5), 2.5);
  assert.equal(I.snap(1.0000000001, 0.25), 1);
  assert.equal(I.snap(0.44, 0.125), 0.5);
  assert.equal(I.snap(-0.12, 0.25), 0);
  assert.equal(Object.is(I.snap(-0.12, 0.25), -0), false, '不应返回 -0');
  assert.equal(I.snap(5, 0.25), 5);
  assert.equal(I.snap(5, 0), 5);
});

/* ---------------- 5. 吉他 / 贝斯映射 ---------------- */

test('mapToGuitar：空弦、低把位选择、音域边界与 maxFret', () => {
  const open = { 40: 0, 45: 1, 50: 2, 55: 3, 59: 4, 64: 5 };
  Object.keys(open).forEach((m) => {
    const r = I.mapToGuitar(Number(m));
    assert.equal(r.playable, true);
    assert.equal(r.string, open[m]);
    assert.equal(r.fret, 0);
    assert.equal(r.stringName, I.GUITAR_STRING_NAMES[open[m]]);
  });
  assert.deepEqual([I.mapToGuitar(60).string, I.mapToGuitar(60).fret], [4, 1]); // C4 → B 弦 1 品
  assert.deepEqual([I.mapToGuitar(67).string, I.mapToGuitar(67).fret], [5, 3]); // G4 → 高音 E 弦 3 品
  assert.deepEqual([I.mapToGuitar(74).string, I.mapToGuitar(74).fret], [5, 10]); // D5 → 高音 E 弦 10 品
  assert.deepEqual([I.mapToGuitar(76).string, I.mapToGuitar(76).fret], [5, 12]);
  assert.equal(I.mapToGuitar(83).playable, true);
  assert.equal(I.mapToGuitar(83).fret, 19);

  // 音域边界（默认 maxFret=24 → 可奏 40..88）
  const lowOut = I.mapToGuitar(39);
  assert.equal(lowOut.playable, false);
  assert.equal(lowOut.string, -1);
  assert.equal(lowOut.fret, null);
  assert.equal(I.mapToGuitar(88).playable, true);
  assert.equal(I.mapToGuitar(88).fret, 24);
  assert.equal(I.mapToGuitar(89).playable, false);
  assert.equal(I.mapToGuitar(0).playable, false);
  assert.equal(I.mapToGuitar(127).playable, false);

  // 可配置 maxFret
  assert.equal(I.mapToGuitar(88, { maxFret: 19 }).playable, false);
  assert.equal(I.mapToGuitar(83, { maxFret: 19 }).playable, true);
  assert.equal(I.mapToGuitar(64, { maxFret: 0 }).playable, true);
  assert.equal(I.mapToGuitar(65, { maxFret: 0 }).playable, false);
});

test('mapToGuitar：带 prevFret 时优先少跳动的低把位', () => {
  // 连续空弦音全部落在空弦上（不会被挤到低把位）
  const seq = [40, 45, 50, 55, 59, 64];
  let prev = null;
  seq.forEach((m) => {
    const r = I.mapToGuitar(m, { prevFret: prev });
    assert.equal(r.fret, 0, 'MIDI ' + m);
    prev = r.fret;
  });
  // 高把位后仍优先低把位：C4 仍选 B 弦 1 品
  const c = I.mapToGuitar(60, { prevFret: 17 });
  assert.deepEqual([c.string, c.fret], [4, 1]);
});

test('mapToBass：E1 A1 D2 G2 四线、音域边界 28..67', () => {
  const open = { 28: 0, 33: 1, 38: 2, 43: 3 };
  Object.keys(open).forEach((m) => {
    const r = I.mapToBass(Number(m));
    assert.equal(r.playable, true);
    assert.equal(r.string, open[m]);
    assert.equal(r.fret, 0);
  });
  assert.deepEqual([I.mapToBass(40).string, I.mapToBass(40).fret], [2, 2]); // E2 → D 弦 2 品
  assert.deepEqual([I.mapToBass(45).string, I.mapToBass(45).fret], [3, 2]); // A2 → G 弦 2 品
  assert.deepEqual([I.mapToBass(60).string, I.mapToBass(60).fret], [3, 17]); // C4 → G 弦 17 品
  const top = I.mapToBass(67);
  assert.equal(top.playable, true);
  assert.deepEqual([top.string, top.fret], [3, 24]);
  assert.equal(I.mapToBass(68).playable, false);
  assert.equal(I.mapToBass(27).playable, false);
  assert.equal(I.mapToBass(43, { maxFret: 0 }).playable, true);
  assert.equal(I.mapToBass(44, { maxFret: 0 }).playable, false);
});

test('tabTuning / mapToTab / isBassInstrument', () => {
  const guitar = I.tabTuning('acoustic_guitar');
  assert.equal(guitar.kind, 'guitar');
  assert.equal(guitar.nStrings, 6);
  assert.deepEqual(guitar.tuning, [40, 45, 50, 55, 59, 64]);
  assert.deepEqual(guitar.names, ['E2', 'A2', 'D3', 'G3', 'B3', 'E4']);
  const bass = I.tabTuning('bass');
  assert.equal(bass.kind, 'bass');
  assert.equal(bass.nStrings, 4);
  assert.deepEqual(bass.tuning, [28, 33, 38, 43]);
  assert.equal(I.tabTuning('piano').kind, 'guitar');
  assert.equal(I.isBassInstrument('bass'), true);
  assert.equal(I.isBassInstrument('cello'), false);
  assert.equal(I.mapToTab(45, 'bass').kind, 'bass');
  assert.equal(I.mapToTab(45, 'acoustic_guitar').kind, 'guitar');
});

/* ---------------- 6. 时值记号 ---------------- */

test('staffDurationGlyph：全/二分/四分/八分/十六分、附点与非标准时值', () => {
  const whole = I.staffDurationGlyph(4);
  assert.deepEqual([whole.stem, whole.filled, whole.flags, whole.exact], [false, false, 0, true]);
  const half = I.staffDurationGlyph(2);
  assert.deepEqual([half.stem, half.filled, half.flags, half.exact], [true, false, 0, true]);
  const quarter = I.staffDurationGlyph(1);
  assert.deepEqual([quarter.stem, quarter.filled, quarter.flags], [true, true, 0]);
  const eighth = I.staffDurationGlyph(0.5);
  assert.deepEqual([eighth.flags, eighth.dots], [1, 0]);
  const sixteenth = I.staffDurationGlyph(0.25);
  assert.deepEqual([sixteenth.flags, sixteenth.dots], [2, 0]);
  const dottedEighth = I.staffDurationGlyph(0.75);
  assert.deepEqual([dottedEighth.flags, dottedEighth.dots, dottedEighth.exact], [1, 1, true]);
  const dottedQuarter = I.staffDurationGlyph(1.5);
  assert.deepEqual([dottedQuarter.flags, dottedQuarter.dots, dottedQuarter.filled], [0, 1, true]);
  const dottedSixteenth = I.staffDurationGlyph(0.375);
  assert.deepEqual([dottedSixteenth.flags, dottedSixteenth.dots], [2, 1]);
  // 引擎里出现的 0.45 拍：近似为八分音符，并标记 approx
  const odd = I.staffDurationGlyph(0.45);
  assert.equal(odd.approx, true);
  assert.equal(odd.value, 0.5);
  assert.equal(odd.flags, 1);
  // 7 拍 → 近似为 8 拍（全音符+2 附点不允许），不崩
  const long = I.staffDurationGlyph(7);
  assert.equal(long.approx, true);
  assert.equal(long.stem, false);
});

test('formatBeats：拍数分数显示', () => {
  assert.equal(I.formatBeats(0.25), '¼');
  assert.equal(I.formatBeats(0.5), '½');
  assert.equal(I.formatBeats(0.75), '¾');
  assert.equal(I.formatBeats(1), '1');
  assert.equal(I.formatBeats(1.5), '1½');
  assert.equal(I.formatBeats(0.45), '0.45');
  assert.equal(I.formatBeats(2), '2');
  assert.equal(I.formatBeats(4), '4');
});

test('rhythmForDur：简谱下划线/附点/增时线与非标准时值标注', () => {
  let r = I.rhythmForDur(0.5);
  assert.deepEqual([r.underlines, r.dots, r.dashes, r.approx, r.ann], [1, 0, 0, false, '']);
  r = I.rhythmForDur(0.25);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [2, 0, 0]);
  r = I.rhythmForDur(0.75);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [1, 1, 0]);
  r = I.rhythmForDur(0.375);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [2, 1, 0]);
  r = I.rhythmForDur(1);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [0, 0, 0]);
  r = I.rhythmForDur(1.5);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [0, 1, 0]);
  r = I.rhythmForDur(2);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [0, 0, 1]);
  r = I.rhythmForDur(3);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [0, 0, 2]);
  r = I.rhythmForDur(4);
  assert.deepEqual([r.underlines, r.dots, r.dashes], [0, 0, 3]);
  r = I.rhythmForDur(0.45);
  assert.equal(r.approx, true);
  assert.equal(r.ann, '0.45');
  assert.equal(r.underlines, 1);
  r = I.rhythmForDur(1.25);
  assert.equal(r.approx, true);
  assert.equal(r.ann, '1¼');
  assert.equal(r.dashes, 0);
});

/* ---------------- 7. 简谱音级 / 八度 / 调外音 ---------------- */

test('midiToJianpu：D 大调 1–7、高低八度、调外音 #/b', () => {
  const p = projD();
  const cases = [
    [62, 1, '', 0, '1'],
    [64, 2, '', 0, '2'],
    [66, 3, '', 0, '3'],
    [67, 4, '', 0, '4'],
    [69, 5, '', 0, '5'],
    [71, 6, '', 0, '6'],
    [73, 7, '', 0, '7'],
    [74, 1, '', 1, "1'"],
    [86, 1, '', 2, "1''"],
    [61, 7, '', -1, '7,'],
    [50, 1, '', -1, '1,'],
    // 调外音：F→b3、C→b7、G#→#4、D#→#1、A#→#5
    [65, 3, 'b', 0, 'b3'],
    [60, 7, 'b', -1, 'b7,'],
    [68, 4, '#', 0, '#4'],
    [63, 1, '#', 0, '#1'],
    [70, 5, '#', 0, '#5']
  ];
  cases.forEach(([midi, digit, acc, octave, label]) => {
    const jp = I.midiToJianpu(midi, p);
    assert.equal(jp.digit, digit, 'MIDI ' + midi + ' digit');
    assert.equal(jp.accidental, acc, 'MIDI ' + midi + ' accidental');
    assert.equal(jp.octave, octave, 'MIDI ' + midi + ' octave');
    assert.equal(jp.label, label, 'MIDI ' + midi + ' label');
  });
  assert.equal(I.midiToJianpu(62, p).inScale, true);
  assert.equal(I.midiToJianpu(63, p).inScale, false);
});

test('midiToJianpu：多利亚 / 和声小调 / 弗里吉亚属的调内与调外音', () => {
  // D 多利亚：D E F G A B C；F# 是 #3
  let p = projD({ key: 'D dorian', mode: 'dorian', key_display: 'D 多利亚调式', scale_notes: ['D', 'E', 'F', 'G', 'A', 'B', 'C'] });
  assert.equal(I.midiToJianpu(66, p).label, '#3');
  assert.equal(I.midiToJianpu(65, p).label, '3');
  // D 多利亚的音阶含 C 自然音：C4 是低八度的 7（不是 b7）
  assert.equal(I.midiToJianpu(60, p).label, '7,');
  assert.equal(I.midiToJianpu(61, p).label, '#7,');
  assert.equal(I.midiToJianpu(68, p).label, '#4');

  // A 和声小调：A B C D E F G#；G# 是调内 7，C# 是 #3，D# 是 #4，F# 是 #6
  p = projD({ key: 'A harmonic_minor', mode: 'harmonic_minor', key_display: 'A 和声小调', scale_notes: ['A', 'B', 'C', 'D', 'E', 'F', 'G#'] });
  assert.deepEqual([I.midiToJianpu(69, p).digit, I.midiToJianpu(69, p).octave], [1, 0]);
  assert.deepEqual([I.midiToJianpu(80, p).digit, I.midiToJianpu(80, p).accidental, I.midiToJianpu(80, p).octave], [7, '', 0]);
  assert.equal(I.midiToJianpu(68, p).label, '7,');
  // 低于主音 A4 的调外音带低八度记号；高于主音的 C#5/D#5/F#5 不带
  assert.equal(I.midiToJianpu(61, p).label, '#3,');
  assert.equal(I.midiToJianpu(63, p).label, '#4,');
  assert.equal(I.midiToJianpu(66, p).label, '#6,');
  assert.equal(I.midiToJianpu(73, p).label, '#3');
  assert.equal(I.midiToJianpu(75, p).label, '#4');
  assert.equal(I.midiToJianpu(78, p).label, '#6');

  // D 弗里吉亚属：D Eb F# G A Bb C；E 自然音是 #2，B 自然音是 #6，F 自然音是 b3
  p = projD({ key: 'D phrygian_dominant', mode: 'phrygian_dominant', key_display: 'D 弗里吉亚属', scale_notes: ['D', 'Eb', 'F#', 'G', 'A', 'Bb', 'C'] });
  assert.deepEqual([I.midiToJianpu(63, p).digit, I.midiToJianpu(63, p).accidental], [2, '']);
  assert.deepEqual([I.midiToJianpu(70, p).digit, I.midiToJianpu(70, p).accidental], [6, '']);
  assert.equal(I.midiToJianpu(64, p).label, '#2');
  assert.equal(I.midiToJianpu(71, p).label, '#6');
  assert.equal(I.midiToJianpu(65, p).label, 'b3');
  assert.equal(I.midiToJianpu(66, p).label, '3');
});

/* ---------------- 8. 音符归一化 / 查找 ---------------- */

test('normalizeNotes：补全 name/vel/section、排序、不修改入参、丢弃非法项', () => {
  const p = projD();
  const input = [
    { start: 2, dur: 1, pitch: 64 },
    { start: 0, dur: 0.5, pitch: 62, vel: 300 },
    { start: 0, dur: 0.5, pitch: 60, vel: 0, name: 'X' },
    { start: 'x', dur: 1, pitch: 60 },
    { start: 1, dur: 0, pitch: 60 },
    null,
    { start: 4, dur: 1, pitch: 70, vel: 77, section: '旧', extra: 'drop' }
  ];
  const before = JSON.stringify(input);
  const out = I.normalizeNotes(input, p);
  assert.equal(JSON.stringify(input), before, '不得修改入参');
  assert.equal(out.length, 4);
  assert.deepEqual(out.map((n) => n.start), [0, 0, 2, 4]);
  assert.deepEqual(out.map((n) => n.pitch), [60, 62, 64, 70]);
  assert.deepEqual(out.map((n) => n.name), ['C4', 'D4', 'E4', 'A#4']);
  assert.deepEqual(out.map((n) => n.vel), [1, 127, 90, 77]);
  assert.deepEqual(out.map((n) => n.section), ['intro', 'intro', 'intro', 'A']);
  out.forEach((n) => assert.deepEqual(Object.keys(n).sort(), ['dur', 'name', 'pitch', 'section', 'start', 'vel']));
  assert.deepEqual(I.normalizeNotes([], p), []);
  assert.deepEqual(I.normalizeNotes(null, p), []);
  // 字符串数字可接受
  const str = I.normalizeNotes([{ start: '1.5', dur: '0.5', pitch: '62' }], p);
  assert.equal(str.length, 1);
  assert.equal(str[0].start, 1.5);
});

test('findNoteAt：同 start+pitch 查找与容差', () => {
  const notes = notesOf([[0, 1, 62], [0, 1, 64], [2, 0.5, 62]]);
  assert.equal(I.findNoteAt(notes, 0, 64), 1);
  assert.equal(I.findNoteAt(notes, 1e-7, 62), 0);
  assert.equal(I.findNoteAt(notes, 2, 62), 2);
  assert.equal(I.findNoteAt(notes, 2, 64), -1);
  assert.equal(I.findNoteAt([], 0, 60), -1);
});

test('findOverlap：时间重叠检测（邻近不算重叠）', () => {
  const notes = notesOf([[0, 1, 60], [2, 1, 62]]);
  assert.equal(I.findOverlap(notes, 0.5, 1), 0); // 0.5..1.5 与 0..1 重叠
  assert.equal(I.findOverlap(notes, 1, 1), -1); // 1..2 紧邻，不重叠
  assert.equal(I.findOverlap(notes, 1, 1.5), 1); // 1..2.5 与 2..3 重叠
  assert.equal(I.findOverlap(notes, 2.5, 0.5), 1);
  assert.equal(I.findOverlap(notes, 3, 1), -1);
  assert.equal(I.findOverlap(notes, 0.5, 1, { excludeIndex: 0 }), -1);
  // 排除 2..3 后，1.5..2.5 与 0..1 也不重叠 → -1；不排除时与 2..3 重叠 → 1
  assert.equal(I.findOverlap(notes, 1.5, 1), 1);
  assert.equal(I.findOverlap(notes, 1.5, 1, { excludeIndex: 1 }), -1);
  // 同起点不同音高也算重叠（单旋律轨）
  assert.equal(I.findOverlap(notes, 0, 0.5), 0);
});

/* ---------------- 9. 写谱核心：新增 / 删除 / 移动 / 改时值 ---------------- */

test('validatePlacement：段落边界、起点、时值、音域', () => {
  const p = projD();
  let r = I.validatePlacement(p, { start: 3, dur: 1, pitch: 62 });
  assert.equal(r.ok, true);
  assert.equal(r.section.id, 'intro');
  r = I.validatePlacement(p, { start: 3, dur: 1.25, pitch: 62 });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  assert.match(r.error, /前奏/);
  r = I.validatePlacement(p, { start: 4, dur: 4, pitch: 62 });
  assert.equal(r.ok, true);
  assert.equal(r.section.id, 'A');
  r = I.validatePlacement(p, { start: 12, dur: 4, pitch: 62 });
  assert.equal(r.ok, true);
  assert.equal(r.section.id, 'B');
  r = I.validatePlacement(p, { start: 15, dur: 2, pitch: 62 });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  r = I.validatePlacement(p, { start: 16, dur: 1, pitch: 62 });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  r = I.validatePlacement(p, { start: -0.25, dur: 1, pitch: 62 });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  r = I.validatePlacement(p, { start: 0, dur: 0, pitch: 62 });
  assert.equal(r.ok, false);
  assert.match(r.error, /时值/);
  r = I.validatePlacement(p, { start: 0, dur: 1, pitch: 100 }, { range: [60, 72] });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出乐器音域/);
  r = I.validatePlacement(p, { start: 0, dur: 1, pitch: 72 }, { range: [60, 72] });
  assert.equal(r.ok, true);
  // 无 form 时只做参数/音域校验
  r = I.validatePlacement([], { start: 0, dur: 1, pitch: 60 });
  assert.equal(r.ok, true);
  assert.equal(r.section, null);
  // 3/4
  const p34 = proj34();
  assert.equal(I.validatePlacement(p34, { start: 2.5, dur: 0.5, pitch: 62 }).ok, true);
  assert.equal(I.validatePlacement(p34, { start: 2.5, dur: 1, pitch: 62 }).ok, false);
  assert.equal(I.validatePlacement(p34, { start: 3, dur: 1, pitch: 62 }).section.id, 'A');
});

test('addNote：成功新增（补 name/vel/section、排序、返回 index）且不修改入参', () => {
  const p = projD();
  const base = notesOf([[2, 1, 64]]);
  const before = JSON.stringify(base);
  let r = I.addNote(base, { start: 0.5, dur: 1, pitch: 62 }, { form: p.form, range: [60, 72] });
  assert.equal(r.ok, true);
  assert.equal(JSON.stringify(base), before, '不得修改输入 notes');
  assert.equal(r.notes.length, 2);
  assert.deepEqual(r.notes.map((n) => n.start), [0.5, 2]);
  assert.equal(r.index, 0);
  assert.deepEqual(r.note, { start: 0.5, dur: 1, pitch: 62, name: 'D4', vel: 90, section: 'intro' });
  assert.equal(r.error, null);
  // 可指定 vel；追加到末尾时 index 正确
  r = I.addNote(base, { start: 2.5, dur: 0.5, pitch: 70, vel: 55 }, { form: p.form });
  assert.equal(r.ok, true);
  assert.equal(r.index, 1);
  assert.equal(r.note.vel, 55);
  assert.equal(r.note.name, 'A#4');
  // 没有 form：section 为空字符串
  r = I.addNote([], { start: 0, dur: 1, pitch: 60 }, {});
  assert.equal(r.ok, true);
  assert.equal(r.note.section, '');
  // 空数组新增
  r = I.addNote([], { start: 4, dur: 1, pitch: 62 }, { form: p.form });
  assert.equal(r.ok, true);
  assert.equal(r.note.section, 'A');
});

test('addNote：越界（段落/全曲末尾）→ 返回中文错误且不新增', () => {
  const p = projD();
  const base = notesOf([[0, 1, 62]]);
  const cases = [
    [{ start: 3.5, dur: 1, pitch: 64 }, /超出段落范围/],
    [{ start: 3.5, dur: 0.5, pitch: 64 }, null], // 刚好在段末结束 → 允许
    [{ start: 12, dur: 4.5, pitch: 64 }, /超出段落范围/],
    [{ start: 16, dur: 0.5, pitch: 64 }, /超出段落范围/],
    [{ start: -0.25, dur: 0.25, pitch: 64 }, /超出段落范围/],
    [{ start: 0, dur: 0, pitch: 64 }, /时值/]
  ];
  cases.forEach(([draft, re]) => {
    const r = I.addNote(base, draft, { form: p.form });
    if (re) {
      assert.equal(r.ok, false, JSON.stringify(draft));
      assert.match(r.error, re, JSON.stringify(draft));
      assert.equal(r.notes.length, base.length, '失败时不得新增');
    } else {
      assert.equal(r.ok, true, JSON.stringify(draft));
    }
  });
  // 3/4 段落末尾
  const p34 = proj34();
  assert.equal(I.addNote([], { start: 2.5, dur: 0.5, pitch: 62 }, { form: p34.form }).ok, true);
  assert.equal(I.addNote([], { start: 2.5, dur: 1, pitch: 62 }, { form: p34.form }).ok, false);
});

test('addNote：同 start 同 pitch 判重返回 duplicate/index，不同音高可叠置；音域校验', () => {
  const p = projD();
  const base = notesOf([[0.5, 1, 62]]);
  let r = I.addNote(base, { start: 0.5, dur: 0.5, pitch: 62 }, { form: p.form });
  assert.equal(r.ok, false);
  assert.equal(r.duplicate, true);
  assert.equal(r.reason, 'duplicate');
  assert.equal(r.index, 0);
  assert.match(r.error, /已有同音高/);
  assert.equal(r.notes.length, 1);
  // 同 start 不同 pitch：纯函数允许（和弦；单旋律轨的避让在 UI 层处理）
  r = I.addNote(base, { start: 0.5, dur: 1, pitch: 66 }, { form: p.form });
  assert.equal(r.ok, true);
  assert.equal(r.notes.length, 2);
  assert.equal(r.index, 1);
  // 音域越界
  r = I.addNote([], { start: 0, dur: 1, pitch: 30 }, { form: p.form, range: [60, 72] });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出乐器音域/);
  assert.equal(r.notes.length, 0);
  r = I.addNote([], { start: 0, dur: 1, pitch: 60 }, { form: p.form, range: [60, 72] });
  assert.equal(r.ok, true);
});

test('removeNoteAt：删除中间/越界 index 不改入参', () => {
  const base = notesOf([[0, 1, 60], [1, 1, 62], [2, 1, 64]]);
  const before = JSON.stringify(base);
  let r = I.removeNoteAt(base, 1);
  assert.equal(r.ok, true);
  assert.deepEqual(r.notes.map((n) => n.pitch), [60, 64]);
  assert.equal(r.removed.pitch, 62);
  assert.equal(JSON.stringify(base), before);
  r = I.removeNoteAt(base, 3);
  assert.equal(r.ok, false);
  assert.equal(r.notes.length, 3);
  r = I.removeNoteAt(base, -1);
  assert.equal(r.ok, false);
  r = I.removeNoteAt(base, 1.5);
  assert.equal(r.ok, false);
  r = I.removeNoteAt([], 0);
  assert.equal(r.ok, false);
});

test('moveNote：移动时间/音高、跨段、重算 name/section、返回新 index，不改入参', () => {
  const p = projD();
  const base = notesOf([[0.5, 1, 62], [2, 1, 64]]);
  const before = JSON.stringify(base);
  // 段内移动
  let r = I.moveNote(base, 0, { start: 1.0 }, { form: p.form, range: [60, 72] });
  assert.equal(r.ok, true);
  assert.equal(r.index, 0);
  assert.equal(r.note.start, 1);
  assert.equal(r.note.section, 'intro');
  assert.equal(JSON.stringify(base), before);
  // 音高变化 → name 重算
  r = I.moveNote(base, 1, { pitch: 70 }, { form: p.form });
  assert.equal(r.ok, true);
  assert.equal(r.note.name, 'A#4');
  assert.equal(r.note.pitch, 70);
  // 跨段移动到 B（12..16），排序后 index 变化
  r = I.moveNote(base, 0, { start: 12, pitch: 66 }, { form: p.form });
  assert.equal(r.ok, true);
  assert.equal(r.note.section, 'B');
  assert.equal(r.note.name, 'F#4');
  assert.equal(r.notes[r.index].start, 12);
  assert.deepEqual(r.notes.map((n) => n.start), [2, 12]);
  // 移到段末之外 → 拒绝
  r = I.moveNote(base, 0, { start: 15.5 }, { form: p.form });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  // 移出音域 → 拒绝
  r = I.moveNote(base, 0, { start: 1, pitch: 100 }, { form: p.form, range: [60, 72] });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出乐器音域/);
  // 移动到另一音符的同 start 同 pitch → 重复拒绝
  r = I.moveNote(base, 0, { start: 2, pitch: 64 }, { form: p.form });
  assert.equal(r.ok, false);
  assert.equal(r.duplicate, true);
  assert.match(r.error, /无法移动/);
  // 同 start 不同 pitch → 允许（和弦）
  r = I.moveNote(base, 0, { start: 2, pitch: 67 }, { form: p.form });
  assert.equal(r.ok, true);
  // 非法 index
  r = I.moveNote(base, 5, { start: 1 }, { form: p.form });
  assert.equal(r.ok, false);
  // 跨段到 A（4..8）
  r = I.moveNote(base, 1, { start: 7, dur: 1 }, { form: p.form });
  assert.equal(r.ok, true);
  assert.equal(r.note.section, 'A');
  // 移出音域/段落时 notes 不丢
  r = I.moveNote(base, 0, { start: 20 }, { form: p.form });
  assert.equal(r.ok, false);
  assert.equal(r.notes.length, 2);
});

test('resizeNote：改时值保留起点/音高；越界、非正时值、重复位置拒绝', () => {
  const p = projD();
  const base = notesOf([[3, 1, 62], [6, 1, 64]]);
  const before = JSON.stringify(base);
  let r = I.resizeNote(base, 0, 0.5, { form: p.form });
  assert.equal(r.ok, true);
  assert.deepEqual([r.note.start, r.note.dur, r.note.pitch, r.note.name], [3, 0.5, 62, 'D4']);
  assert.equal(JSON.stringify(base), before);
  // 延长到段末（3+1=4）允许
  r = I.resizeNote(base, 0, 1, { form: p.form });
  assert.equal(r.ok, true);
  // 超过段末（3+1.25）拒绝
  r = I.resizeNote(base, 0, 1.25, { form: p.form });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  // 非正时值拒绝
  r = I.resizeNote(base, 0, 0, { form: p.form });
  assert.equal(r.ok, false);
  r = I.resizeNote(base, 0, -1, { form: p.form });
  assert.equal(r.ok, false);
  // 3/4 中改时值：2.5 起，最长 0.5
  const p34 = proj34();
  const b34 = notesOf([[2.5, 0.25, 62]]);
  assert.equal(I.resizeNote(b34, 0, 0.5, { form: p34.form }).ok, true);
  assert.equal(I.resizeNote(b34, 0, 0.75, { form: p34.form }).ok, false);
});

test('moveNote：跨段到另一段且原段装不下时按新段校验（不自动搬段）', () => {
  // 起点 3.5、时值 1 在 4/4 的 intro（0..4）内装不下 → 纯 moveNote 严格拒绝
  const p = projD();
  const base = notesOf([[3.5, 1, 62]]);
  const r = I.moveNote(base, 0, { start: 3.5 }, { form: p.form });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  // 但 fitStartToSection 可把它贴合到 3.0
  const fit = I.fitStartToSection(p, 3.5, 1);
  assert.deepEqual([fit.ok, fit.start, fit.section.id, fit.clamped], [true, 3, 'intro', true]);
  const moved = I.moveNote(base, 0, { start: fit.start }, { form: p.form });
  assert.equal(moved.ok, true);
  assert.equal(moved.note.start, 3);
});

/* ---------------- 10. 拖动贴合辅助 ---------------- */

test('fitStartToSection：段内贴合、就近段、过长拒绝', () => {
  const p = projD();
  let r = I.fitStartToSection(p, 8.5, 1);
  assert.deepEqual([r.ok, r.start, r.section.id, r.clamped], [true, 8.5, 'A2', false]);
  r = I.fitStartToSection(p, 15.5, 1);
  assert.deepEqual([r.ok, r.start, r.section.id, r.clamped], [true, 15, 'B', true]);
  r = I.fitStartToSection(p, 4.25, 4);
  assert.deepEqual([r.ok, r.start, r.section.id, r.clamped], [true, 4, 'A', true]);
  // 在段落间隙（理论上不存在）→ 找最近可容纳段
  const gapForm = [
    { id: 'X', name: 'X', start_beat: 0, duration_beats: 2 },
    { id: 'Y', name: 'Y', start_beat: 4, duration_beats: 4 }
  ];
  r = I.fitStartToSection(gapForm, 3, 1);
  assert.deepEqual([r.ok, r.start, r.section.id, r.clamped], [true, 4, 'Y', true]);
  // 时值比任何段落都长
  r = I.fitStartToSection(p, 0, 20);
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  // 无 form 原样返回
  r = I.fitStartToSection([], -1, 1);
  assert.deepEqual([r.ok, r.start], [true, 0]);
});

test('fitDurToSection：按段落剩余空间截断、minDur 限制', () => {
  const p = projD();
  let r = I.fitDurToSection(p, 3.25, 2);
  assert.deepEqual([r.ok, r.dur, r.clamped], [true, 0.75, true]);
  r = I.fitDurToSection(p, 1, 1);
  assert.deepEqual([r.ok, r.dur, r.clamped], [true, 1, false]);
  r = I.fitDurToSection(p, 3.9, 1, { minDur: 0.25 });
  assert.equal(r.ok, false);
  assert.match(r.error, /超出段落范围/);
  r = I.fitDurToSection(p, 20, 1);
  assert.equal(r.ok, false);
  // 3/4 段落 3 拍
  const p34 = proj34();
  r = I.fitDurToSection(p34, 0, 10);
  assert.deepEqual([r.ok, r.dur, r.clamped], [true, 3, true]);
  // 无 form
  r = I.fitDurToSection([], 0, 0.1, { minDur: 0.25 });
  assert.deepEqual([r.ok, r.dur, r.clamped], [true, 0.25, true]);
});

test('monophonicGap：主旋律轨自动避让的空隙计算', () => {
  const notes = notesOf([[0, 0.5, 62], [1, 0.5, 64]]);
  let g = I.monophonicGap(notes, 0.75, 1);
  assert.equal(g.blocked, null);
  assert.equal(g.nextStart, 1);
  assert.equal(g.dur, 0.25);
  assert.equal(g.shortened, true);
  assert.equal(g.fits, true);
  g = I.monophonicGap(notes, 0.25, 0.25);
  assert.equal(g.blocked.pitch, 62); // 起点落在已有音符内
  assert.equal(g.fits, false);
  g = I.monophonicGap(notes, 0.5, 1);
  assert.equal(g.blocked, null);
  assert.equal(g.dur, 0.5);
  assert.equal(g.shortened, true);
  g = I.monophonicGap(notes, 1.5, 1);
  assert.equal(g.dur, 1);
  assert.equal(g.shortened, false);
  assert.equal(g.nextStart, null);
  // 期望时值 0.3 小于空隙 0.4 → 无需缩短
  g = I.monophonicGap(notes, 0.6, 0.3, { grid: 0.25 });
  assert.equal(g.nextStart, 1);
  assert.equal(g.dur, 0.3);
  assert.equal(g.shortened, false);
  // 期望 0.5 大于空隙 0.4 → 向下取整到 0.25（0.5 的原时值放不下）
  g = I.monophonicGap(notes, 0.6, 0.5, { grid: 0.25 });
  assert.equal(g.nextStart, 1);
  assert.equal(g.dur, 0.25);
  assert.equal(g.shortened, true);
  assert.equal(g.fits, true);
  // 空隙不足一个网格
  g = I.monophonicGap(notes, 0.9, 0.5);
  assert.equal(g.fits, false);
  // 同起点（不同音高）→ blocked
  g = I.monophonicGap(notes, 1, 0.5);
  assert.equal(g.blocked.pitch, 64);
  // excludeIndex：把自身排除后，从 0 起扩展到下一个音符 1 → 最多 1 拍
  g = I.monophonicGap(notes, 0, 2, { excludeIndex: 0 });
  assert.equal(g.blocked, null);
  assert.equal(g.dur, 1);
  assert.equal(g.shortened, true);
});

test('findFreeSlotForMonophonic：点进已有音符时自动找最近空隙，段满则报错', () => {
  const p = projD(); // intro 0..4
  const concise = notesOf([[0, 0.5, 62], [1, 0.5, 64]]);
  // 点击 0.25（落在已有音符内），期望时值 1：向后最近空隙 0.5，可用 0.5 拍
  let s = I.findFreeSlotForMonophonic(concise, 0.25, 1, p);
  assert.equal(s.ok, true);
  assert.equal(s.start, 0.5);
  assert.equal(s.dur, 0.5);
  assert.equal(s.moved, true);
  assert.equal(s.shortened, true);
  assert.equal(s.section.id, 'intro');
  // 点击 0.75（空隙内，但 1 拍会撞到 1.0 的音符）：不移动、缩短为 0.25
  s = I.findFreeSlotForMonophonic(concise, 0.75, 1, p);
  assert.equal(s.ok, true);
  assert.equal(s.start, 0.75);
  assert.equal(s.dur, 0.25);
  assert.equal(s.moved, false);
  assert.equal(s.shortened, true);
  // 点击 2.25（后方空到段末）：0.25 起可放 1 拍 → 直接写入
  s = I.findFreeSlotForMonophonic(concise, 2.25, 1, p);
  assert.equal(s.ok, true);
  assert.equal(s.start, 2.25);
  assert.equal(s.dur, 1);
  assert.equal(s.moved, false);
  assert.equal(s.shortened, false);
  // 点击 3.5、期望 1 拍：原地可用到段末的 0.5 拍（不移动，只缩短，绝不越过段末）
  s = I.findFreeSlotForMonophonic(concise, 3.5, 1, p);
  assert.equal(s.ok, true);
  assert.equal(s.start, 3.5);
  assert.equal(s.dur, 0.5);
  assert.equal(s.moved, false);
  assert.equal(s.shortened, true);
  // 点击 3.75、期望 1 拍：原地只剩段末 0.25 拍，仍可写入（缩短为 0.25，不越界）
  s = I.findFreeSlotForMonophonic(concise, 3.75, 1, p);
  assert.equal(s.ok, true);
  assert.equal(s.start, 3.75);
  assert.equal(s.dur, 0.25);
  assert.equal(s.moved, false);
  assert.equal(s.shortened, true);
  // 点击 0.75（0.5..1 是空隙）但期望 1 拍：原地缩短为 0.25，不移动
  s = I.findFreeSlotForMonophonic(concise, 0.75, 1, p);
  assert.equal(s.dur, 0.25);
  assert.equal(s.moved, false);
  // 整段排满（0..4 全部被 0.25 拍的音符占满）→ 报错
  const full = [];
  for (let b = 0; b < 4; b += 0.25) full.push({ start: b, dur: 0.25, pitch: 62 });
  s = I.findFreeSlotForMonophonic(full, 1.5, 1, p);
  assert.equal(s.ok, false);
  assert.match(s.error, /排满|放不下/);
  // 起点不在段落内
  s = I.findFreeSlotForMonophonic(concise, 20, 1, p);
  assert.equal(s.ok, false);
  assert.match(s.error, /超出段落范围/);
  // 3/4：段末放不下时向前找
  const p34 = proj34();
  s = I.findFreeSlotForMonophonic([], 2.0, 1, p34);
  assert.equal(s.ok, true);
  assert.equal(s.start, 2);
  assert.equal(s.dur, 1);
});

/* ---------------- 11. 五线谱模型 ---------------- */

test('chooseClef：bass/cello/timpani/低音角色用低音谱号，其余高音', () => {
  assert.equal(I.chooseClef({ instrument_id: 'bass' }, null), 'bass');
  assert.equal(I.chooseClef({ instrument_id: 'cello' }, null), 'bass');
  assert.equal(I.chooseClef({ instrument_id: 'timpani' }, null), 'bass');
  assert.equal(I.chooseClef({ instrument_id: 'tin_whistle' }, null), 'treble');
  assert.equal(I.chooseClef({ instrument_id: 'piano' }, null), 'treble');
  assert.equal(I.chooseClef({ instrument_id: 'x', role: 'bass' }, null), 'bass');
  assert.equal(I.chooseClef({ instrument_id: 'x' }, { id: 'x', range: [30, 50] }), 'bass');
  assert.equal(I.chooseClef({}, null), 'treble');
});

test('notesToStaffModel：高音谱号位置、加线、临时升降号、和弦叠放偏移', () => {
  const p = projD();
  const notes = [
    { start: 0, dur: 1, pitch: 62 }, // D4 → pos -1
    { start: 1, dur: 0.5, pitch: 66 }, // F#4 → pos 1
    { start: 2, dur: 0.5, pitch: 74 }, // D5 → pos 6
    { start: 2, dur: 0.5, pitch: 76 }, // E5 → pos 7（与 D5 成二度，右移）
    { start: 3, dur: 0.5, pitch: 61 }, // C#4 → pos -2，加线
    { start: 3.5, dur: 0.5, pitch: 60 } // C4 → pos -2，加线，无升降
  ];
  const m = I.notesToStaffModel(p, notes, { track: { instrument_id: 'tin_whistle', role: 'lead' }, instrument: { id: 'tin_whistle', range: [60, 100] } });
  assert.equal(m.clef, 'treble');
  assert.equal(m.meter.label, '4/4');
  assert.equal(m.bpb, 4);
  assert.equal(m.notes.length, 6);
  const byPitch = {};
  m.notes.forEach((n) => { byPitch[n.pitch + '@' + n.start] = n; });
  const d4 = byPitch['62@0'];
  assert.equal(d4.pos, -1);
  assert.deepEqual(d4.ledger, []);
  assert.equal(d4.displayName, 'D4');
  assert.equal(d4.accidental, '');
  const fs4 = byPitch['66@1'];
  assert.equal(fs4.pos, 1);
  assert.equal(fs4.accidental, '#');
  assert.equal(fs4.displayName, 'F#4');
  assert.equal(fs4.letter, 'F');
  const d5 = byPitch['74@2'];
  assert.equal(d5.pos, 6);
  assert.equal(d5.xOffset, 0);
  const e5 = byPitch['76@2'];
  assert.equal(e5.pos, 7);
  assert.equal(e5.xOffset, 1, '与 D5 成二度应右移叠放');
  const cs4 = byPitch['61@3'];
  assert.equal(cs4.pos, -2);
  assert.deepEqual(cs4.ledger, [-2]);
  assert.equal(cs4.accidental, '#');
  assert.equal(cs4.displayName, 'C#4');
  const c4 = byPitch['60@3.5'];
  assert.equal(c4.pos, -2);
  assert.deepEqual(c4.ledger, [-2]);
  assert.equal(c4.accidental, '');
  // 和弦三度叠置不偏移（C4-E4-G4），C4 需要下加一线
  const chord = I.notesToStaffModel(p, [{ start: 0, dur: 1, pitch: 60 }, { start: 0, dur: 1, pitch: 64 }, { start: 0, dur: 1, pitch: 67 }], {});
  assert.deepEqual(chord.notes.map((n) => n.xOffset), [0, 0, 0]);
  assert.deepEqual(chord.notes[0].ledger, [-2]);
  assert.equal(chord.notes[0].pos, -2);
  assert.equal(chord.notes[1].pos, 0);
  assert.equal(chord.notes[2].pos, 2);
  // 小节与段落
  assert.equal(m.bars.length, 4);
  assert.deepEqual(m.bars.map((b) => b.number), [1, 2, 3, 4]);
  assert.deepEqual(m.bars.map((b) => b.section), ['intro', 'A', 'A2', 'B']);
  assert.equal(m.chords.length, 4);
  assert.deepEqual(m.chords.map((c) => c.symbol), ['D', 'G', 'Bm', 'A']);
  assert.equal(m.chords[1].beat, 4);
  assert.equal(m.keyInfo.oneLabel, '1=D');
});

test('notesToStaffModel：贝斯/大提琴低音谱号位置与加线', () => {
  const p = projD();
  const m = I.notesToStaffModel(p, [{ start: 0, dur: 1, pitch: 43 }, { start: 1, dur: 1, pitch: 40 }, { start: 2, dur: 1, pitch: 60 }], {
    track: { instrument_id: 'bass', role: 'bass' }, instrument: { id: 'bass', range: [28, 67] }
  });
  assert.equal(m.clef, 'bass');
  assert.equal(m.baseDiatonic, 18);
  const byPitch = {};
  m.notes.forEach((n) => { byPitch[n.pitch] = n; });
  assert.equal(byPitch[43].pos, 0); // G2 底线
  assert.deepEqual(byPitch[43].ledger, []);
  assert.equal(byPitch[40].pos, -2); // E2 下加一线
  assert.deepEqual(byPitch[40].ledger, [-2]);
  assert.equal(byPitch[60].pos, 10); // C4 上加一线
  assert.deepEqual(byPitch[60].ledger, [10]);
  // 高音谱号的高音加线：D7(98) 在五线谱上方第 20 个音级位置（6 条上加线）
  const hi = I.notesToStaffModel(p, [{ start: 0, dur: 1, pitch: 98 }], { track: { instrument_id: 'tin_whistle' } });
  assert.equal(hi.notes[0].pos, 20);
  assert.deepEqual(hi.notes[0].ledger, [10, 12, 14, 16, 18, 20]);
  // 高八度的 C6(84) 在顶线上方：pos 12
  const hi2 = I.notesToStaffModel(p, [{ start: 0, dur: 1, pitch: 84 }], { track: { instrument_id: 'tin_whistle' } });
  assert.equal(hi2.notes[0].pos, 12);
  assert.deepEqual(hi2.notes[0].ledger, [10, 12]);
});

test('notesToStaffModel：按调式拼写（弗里吉亚属的 Eb/Bb），3/4 与 6/8 小节', () => {
  const p = projD({
    key: 'D phrygian_dominant', mode: 'phrygian_dominant', key_display: 'D 弗里吉亚属',
    scale_notes: ['D', 'Eb', 'F#', 'G', 'A', 'Bb', 'C']
  });
  const m = I.notesToStaffModel(p, [{ start: 0, dur: 1, pitch: 63 }, { start: 1, dur: 1, pitch: 70 }, { start: 2, dur: 1, pitch: 66 }], {});
  assert.equal(m.notes[0].displayName, 'Eb4');
  assert.equal(m.notes[0].letter, 'E');
  assert.equal(m.notes[0].accidental, 'b');
  assert.equal(m.notes[0].pos, 0);
  assert.equal(m.notes[1].displayName, 'Bb4');
  assert.equal(m.notes[1].letter, 'B');
  assert.equal(m.notes[1].accidental, 'b');
  assert.equal(m.notes[2].displayName, 'F#4');
  assert.equal(m.notes[2].accidental, '#');
  // 3/4：每小节 3 拍
  const p34 = proj34();
  let m34 = I.notesToStaffModel(p34, [{ start: 2, dur: 1, pitch: 62 }], {});
  assert.equal(m34.bars.length, 4);
  assert.equal(m34.bars[0].endBeat, 3);
  assert.equal(m34.bars[1].section, 'A');
  m34 = I.notesToStaffModel(p34, [{ start: 3, dur: 0.5, pitch: 62 }], {});
  assert.equal(m34.notes[0].section, 'A');
  // 6/8：每小节 3 拍（6 个八分）
  const p68 = proj68();
  const m68 = I.notesToStaffModel(p68, [{ start: 3, dur: 1.5, pitch: 62 }], {});
  assert.equal(m68.bars.length, 4);
  assert.equal(m68.bars[0].endBeat, 3);
  assert.equal(m68.notes[0].section, 'A');
  // 0.45 拍 → 符形近似并标记
  const odd = I.notesToStaffModel(projD(), [{ start: 0, dur: 0.45, pitch: 62 }], {});
  assert.equal(odd.notes[0].glyph.approx, true);
  assert.equal(odd.notes[0].glyph.value, 0.5);
  // 空轨
  const empty = I.notesToStaffModel(projD(), [], {});
  assert.equal(empty.notes.length, 0);
  assert.equal(empty.bars.length, 4);
});

/* ---------------- 12. 六线谱 / 四线谱模型 ---------------- */

test('notesToTabModel：吉他空弦/低把位、displayRow、超音域 omitted', () => {
  const p = projD();
  const notes = notesOf([[0, 1, 40], [1, 1, 45], [2, 1, 50], [3, 1, 55], [4, 1, 59], [5, 1, 64], [6, 1, 60], [7, 1, 67], [8, 1, 83], [9, 1, 88], [10, 1, 89], [11, 1, 39]]);
  const m = I.notesToTabModel(p, notes, { track: { instrument_id: 'acoustic_guitar', role: 'harmony' } });
  assert.equal(m.kind, 'guitar');
  assert.equal(m.nStrings, 6);
  assert.deepEqual(m.tuning, [40, 45, 50, 55, 59, 64]);
  assert.deepEqual(m.stringNames, ['E2', 'A2', 'D3', 'G3', 'B3', 'E4']);
  assert.equal(m.notes.length, 10);
  assert.equal(m.omitted.length, 2);
  assert.deepEqual(m.omitted.map((o) => o.pitch), [89, 39]);
  const byPitch = {};
  m.notes.forEach((n) => { byPitch[n.pitch] = n; });
  assert.deepEqual([byPitch[40].string, byPitch[40].fret, byPitch[40].displayRow], [0, 0, 5]);
  assert.deepEqual([byPitch[45].string, byPitch[45].fret, byPitch[45].displayRow], [1, 0, 4]);
  assert.deepEqual([byPitch[50].string, byPitch[50].fret, byPitch[50].displayRow], [2, 0, 3]);
  assert.deepEqual([byPitch[55].string, byPitch[55].fret, byPitch[55].displayRow], [3, 0, 2]);
  assert.deepEqual([byPitch[59].string, byPitch[59].fret, byPitch[59].displayRow], [4, 0, 1]);
  assert.deepEqual([byPitch[64].string, byPitch[64].fret, byPitch[64].displayRow], [5, 0, 0]);
  assert.deepEqual([byPitch[60].string, byPitch[60].fret], [4, 1]);
  assert.deepEqual([byPitch[67].string, byPitch[67].fret], [5, 3]);
  assert.deepEqual([byPitch[83].string, byPitch[83].fret], [5, 19]);
  assert.deepEqual([byPitch[88].string, byPitch[88].fret], [5, 24]);
  assert.equal(m.notes.length + m.omitted.length, notes.length);
  // 空轨
  const empty = I.notesToTabModel(projD(), [], {});
  assert.equal(empty.notes.length, 0);
  assert.equal(empty.omitted.length, 0);
});

test('notesToTabModel：贝斯四线谱与超低/超高音 omitted；非吉他乐器按吉他改编', () => {
  const p = projD();
  const bass = I.notesToTabModel(p, notesOf([[0, 1, 28], [1, 1, 33], [2, 1, 38], [3, 1, 43], [4, 1, 60], [5, 1, 67], [6, 1, 68], [7, 1, 27]]), {
    track: { instrument_id: 'bass', role: 'bass' }
  });
  assert.equal(bass.kind, 'bass');
  assert.equal(bass.nStrings, 4);
  assert.deepEqual(bass.tuning, [28, 33, 38, 43]);
  assert.deepEqual(bass.stringNames, ['E1', 'A1', 'D2', 'G2']);
  assert.equal(bass.notes.length, 6);
  assert.deepEqual(bass.omitted.map((o) => o.pitch), [68, 27]);
  const bp = {};
  bass.notes.forEach((n) => { bp[n.pitch] = n; });
  assert.deepEqual([bp[28].string, bp[28].fret, bp[28].displayRow], [0, 0, 3]);
  assert.deepEqual([bp[43].string, bp[43].fret, bp[43].displayRow], [3, 0, 0]);
  assert.deepEqual([bp[60].string, bp[60].fret], [3, 17]);
  assert.deepEqual([bp[67].string, bp[67].fret], [3, 24]);

  // 锡笛轨的 tab 是吉他改编：74/88 可映射，89+ 省略
  const tin = I.notesToTabModel(p, notesOf([[0, 1, 74], [1, 1, 88], [2, 1, 98]]), {
    track: { instrument_id: 'tin_whistle', role: 'lead' }
  });
  assert.equal(tin.kind, 'guitar');
  assert.equal(tin.notes.length, 2);
  assert.deepEqual(tin.omitted.map((o) => o.pitch), [98]);
  assert.deepEqual([tin.notes[0].string, tin.notes[0].fret], [5, 10]);
  assert.equal(tin.notes[1].fret, 24);

  // maxFret 参数
  const limited = I.notesToTabModel(p, notesOf([[0, 1, 88]]), { maxFret: 19 });
  assert.equal(limited.notes.length, 0);
  assert.equal(limited.omitted.length, 1);
});

/* ---------------- 13. 简谱模型 ---------------- */

test('notesToJianpuModel：音级、时值与休止（小节内插入休止/整小节休止）', () => {
  const p = projD();
  const ns = notesOf([[0, 1, 62], [1, 0.5, 64], [1.5, 0.5, 66], [2, 2, 67]]);
  const m = I.notesToJianpuModel(p, ns);
  assert.equal(m.bars.length, 4);
  assert.equal(m.bpb, 4);
  assert.equal(m.keyInfo.oneLabel, '1=D');
  assert.equal(m.maxStack, 1);
  const bar0 = m.bars[0];
  assert.deepEqual(bar0.events.map((e) => e.kind), ['notes', 'notes', 'notes', 'notes']);
  assert.deepEqual(bar0.events.map((e) => e.start), [0, 1, 1.5, 2]);
  assert.deepEqual(bar0.events.map((e) => e.dur), [1, 0.5, 0.5, 2]);
  assert.deepEqual(bar0.events.map((e) => e.entries[0].jp.digit), [1, 2, 3, 4]);
  assert.deepEqual(bar0.events.map((e) => e.entries[0].rhythm.underlines), [0, 1, 1, 0]);
  assert.equal(bar0.events[3].entries[0].rhythm.dashes, 1);
  // 第 2 小节无音符 → 整小节休止 4 拍（3 条增时线）
  const bar1 = m.bars[1];
  assert.equal(bar1.events.length, 1);
  assert.equal(bar1.events[0].kind, 'rest');
  assert.equal(bar1.events[0].entries[0].jp.text, '0');
  assert.equal(bar1.events[0].entries[0].rhythm.dashes, 3);
  assert.equal(bar1.events[0].dur, 4);

  // 前导休止 / 中间休止 / 尾部休止
  const m2 = I.notesToJianpuModel(p, notesOf([[0.5, 0.5, 62], [2, 1, 64]]));
  const ev = m2.bars[0].events;
  assert.deepEqual(ev.map((e) => e.kind), ['rest', 'notes', 'rest', 'notes', 'rest']);
  assert.deepEqual(ev.map((e) => e.start), [0, 0.5, 1, 2, 3]);
  assert.deepEqual(ev.map((e) => e.dur), [0.5, 0.5, 1, 1, 1]);
  assert.equal(ev[0].entries[0].jp.text, '0');
  assert.equal(ev[0].entries[0].rhythm.underlines, 1);
  assert.equal(ev[2].entries[0].rhythm.underlines, 0);
  assert.equal(ev[2].entries[0].rhythm.dashes, 0);

  // 同时发声（和弦）纵向叠放：音高从高到低
  const chord = I.notesToJianpuModel(p, notesOf([[0, 1, 62], [0, 1, 66], [0, 1, 69]]));
  assert.equal(chord.maxStack, 3);
  assert.deepEqual(chord.bars[0].events[0].entries.map((e) => e.jp.digit), [5, 3, 1]);
  assert.equal(chord.bars[0].events[0].entries[0].jp.label, '5');
});

test('notesToJianpuModel：八度标记、调外音、6/8 与 3/4、0.45 拍标注、空轨', () => {
  const p = projD();
  const oct = I.notesToJianpuModel(p, notesOf([[0, 1, 74], [1, 1, 61], [2, 1, 86]]));
  const noteEvents = oct.bars[0].events.filter((e) => e.kind === 'notes');
  const labels = noteEvents.map((e) => e.entries[0].jp.label);
  assert.deepEqual(labels, ["1'", '7,', "1''"]);
  assert.equal(oct.bars[0].events[0].entries[0].jp.octave, 1);
  assert.equal(oct.bars[0].events[1].entries[0].jp.octave, -1);
  assert.equal(oct.bars[0].events[2].entries[0].jp.octave, 2);
  assert.equal(oct.maxOctaveHigh, 2);
  assert.equal(oct.maxOctaveLow, 1);

  // 调外音
  const out = I.notesToJianpuModel(p, notesOf([[0, 0.5, 65], [0.5, 0.5, 68], [1, 0.5, 63], [1.5, 0.5, 60]]));
  assert.deepEqual(out.bars[0].events.slice(0, 4).map((e) => e.entries[0].jp.label), ['b3', '#4', '#1', 'b7,']);
  assert.equal(out.bars[0].events[0].entries[0].jp.inScale, false);

  // 6/8：每小节 3 拍；整小节休止 3 拍（2 条增时线）
  const p68 = proj68();
  const m68 = I.notesToJianpuModel(p68, notesOf([[0, 0.5, 62], [0.5, 0.5, 64], [1, 0.5, 66], [1.5, 0.5, 67], [2, 0.5, 69], [2.5, 0.5, 71]]));
  assert.equal(m68.bars.length, 4);
  assert.equal(m68.bars[0].events.length, 6);
  assert.equal(m68.bars[0].events[0].entries[0].rhythm.underlines, 1);
  assert.equal(m68.bars[0].events[5].dur, 0.5);
  const emptyBar = I.notesToJianpuModel(p68, []);
  assert.equal(emptyBar.bars[0].endBeat, 3);
  assert.equal(emptyBar.bars[0].events[0].kind, 'rest');
  assert.equal(emptyBar.bars[0].events[0].dur, 3);
  assert.equal(emptyBar.bars[0].events[0].entries[0].rhythm.dashes, 2);

  // 3/4：每小节 3 拍；3 拍长音 = 2 条增时线；附点四分/附点八分
  const p34 = proj34();
  const m34 = I.notesToJianpuModel(p34, notesOf([[0, 3, 62], [3, 1.5, 64], [4.5, 0.75, 66], [5.25, 0.75, 67]]));
  assert.equal(m34.bars.length, 4);
  assert.equal(m34.bars[0].events.length, 1);
  assert.equal(m34.bars[0].events[0].entries[0].rhythm.dashes, 2);
  assert.equal(m34.bars[1].events.length, 3);
  assert.equal(m34.bars[1].events[0].entries[0].rhythm.dots, 1);
  assert.equal(m34.bars[1].events[0].entries[0].rhythm.underlines, 0);
  assert.equal(m34.bars[1].events[1].entries[0].rhythm.underlines, 1);
  assert.equal(m34.bars[1].events[1].entries[0].rhythm.dots, 1);
  assert.equal(m34.bars[1].events[2].dur, 0.75);

  // 0.45 拍：近似八分 + 精确拍数标注
  const odd = I.notesToJianpuModel(p, notesOf([[0, 0.45, 62], [0.45, 0.5, 64]]));
  const e0 = odd.bars[0].events[0].entries[0];
  assert.equal(e0.rhythm.approx, true);
  assert.equal(e0.rhythm.ann, '0.45');
  assert.equal(e0.rhythm.underlines, 1);
  assert.equal(odd.bars[0].events[1].entries[0].rhythm.ann, '');

  // 空轨：所有小节为休止，不崩
  const empty = I.notesToJianpuModel(p, []);
  assert.equal(empty.bars.length, 4);
  assert.equal(empty.maxStack, 1);
  empty.bars.forEach((b) => {
    assert.equal(b.events.length, 1);
    assert.equal(b.events[0].kind, 'rest');
    assert.equal(b.events[0].dur, 4);
  });
});

/* ---------------- 14. 钢琴卷帘 / 鼓谱模型 ---------------- */

test('notesToRollModel：音高范围（含 range 限制但必须容纳所有音符）、行顺序、最小行数', () => {
  const p = projD();
  const m = I.notesToRollModel(p, notesOf([[0, 1, 62], [1, 1, 74]]), { range: [60, 72] });
  assert.equal(m.pitchMin, 60);
  assert.equal(m.pitchMax, 74);
  assert.equal(m.rows[0].pitch, 74);
  assert.equal(m.rows[m.rows.length - 1].pitch, 60);
  assert.equal(m.rows.length, 15);
  assert.equal(m.notes[0].index, 0);
  assert.equal(m.notes[0].row, 74 - 62);
  assert.equal(m.notes[1].row, 0);
  assert.equal(m.rows.find((r) => r.pitch === 63).inScale, false);
  assert.equal(m.rows.find((r) => r.pitch === 62).inScale, true);
  assert.equal(m.bars.length, 4);
  assert.equal(m.bpb, 4);
  // 空轨 + range：围绕 range 中点，至少 12 行
  const empty = I.notesToRollModel(p, [], { range: [74, 98] });
  assert.equal(empty.rows.length, 15);
  assert.equal(empty.rows[0].pitch, 93);
  assert.equal(empty.rows[empty.rows.length - 1].pitch, 79);
  assert.equal(empty.notes.length, 0);
  assert.ok(empty.rows.every((r) => r.pitch >= 74 && r.pitch <= 98));
  // 空轨无 range：默认 48..71
  const emptyNoRange = I.notesToRollModel(p, [], {});
  assert.equal(emptyNoRange.pitchMin, 48);
  assert.equal(emptyNoRange.pitchMax, 71);
  assert.equal(emptyNoRange.rows.length, 24);
  // 单音扩展为 12 行
  const single = I.notesToRollModel(p, notesOf([[0, 1, 60]]), {});
  assert.equal(single.rows.length, 12);
  assert.equal(single.pitchMin, 55);
  assert.equal(single.pitchMax, 66);
  assert.equal(single.notes[0].row, 6);
  // 3/4
  const m34 = I.notesToRollModel(proj34(), notesOf([[0, 1, 62]]), {});
  assert.equal(m34.bpb, 3);
  assert.equal(m34.bars.length, 4);
});

test('notesToDrumModel：GM 鼓件映射、行排序、未知键位、命中格与空轨', () => {
  const p = projD();
  const ns = notesOf([[0, 0.25, 36], [0.5, 0.25, 42], [0, 0.25, 38], [1.5, 0.25, 46], [2, 0.25, 49], [3, 0.25, 45], [4, 0.25, 99]]);
  const m = I.notesToDrumModel(p, ns);
  assert.deepEqual(m.rows.map((r) => r.pitch), [49, 46, 42, 38, 45, 36, 99]);
  assert.deepEqual(m.rows.map((r) => r.name).slice(0, 6), ['吊镲', '开镲', '闭镲', '军鼓', '低通鼓', '底鼓']);
  assert.equal(m.rows[6].name, '鼓件99');
  assert.equal(m.rows[6].known, false);
  assert.equal(m.rowIndex[42], 2);
  assert.equal(m.rowIndex[36], 5);
  const hitByPitch = {};
  m.hits.forEach((h) => { if (hitByPitch[h.pitch] === undefined) hitByPitch[h.pitch] = h; });
  assert.equal(hitByPitch[42].row, 2);
  assert.equal(hitByPitch[42].col, 2);
  assert.equal(hitByPitch[46].row, 1);
  assert.equal(hitByPitch[46].col, 6);
  assert.equal(hitByPitch[38].row, 3);
  assert.equal(hitByPitch[38].col, 0);
  assert.equal(hitByPitch[99].row, 6);
  assert.equal(hitByPitch[99].col, 16);
  assert.equal(hitByPitch[42].drum.name, '闭镲');
  assert.equal(m.hits.length, 7);
  assert.equal(m.gridStep, 0.25);
  assert.equal(m.gridCols, 64);
  assert.equal(m.bpb, 4);
  // 非网格起点（0.45 拍）落到第 1 格
  const odd = I.notesToDrumModel(p, notesOf([[0.45, 0.25, 38]]));
  assert.equal(odd.hits[0].col, 1);
  // 空轨
  const empty = I.notesToDrumModel(p, []);
  assert.equal(empty.rows.length, 0);
  assert.equal(empty.hits.length, 0);
  assert.equal(empty.gridCols, 64);
  // drumInfo
  assert.equal(I.drumInfo(42).name, '闭镲');
  assert.equal(I.drumInfo(42).group, 'hat');
  assert.equal(I.drumInfo(36).group, 'kick');
  assert.equal(I.drumInfo(123).name, '鼓件123');
  assert.equal(I.drumInfo(123).known, false);
});

/* ---------------- 15. SVG 渲染器 Node 侧冒烟（无 DOM） ---------------- */

function makeTrack(over) {
  return Object.assign({
    id: 'lead_tin_whistle', name: '主旋律 · 锡笛', role: 'lead', instrument_id: 'tin_whistle',
    instrument: '锡笛', kind: 'melodic', notes: []
  }, over || {});
}
function renderState(project, track, notes, over) {
  const ids = notes.map((_, i) => i + 101);
  return Object.assign({
    project, track, instrument: null, notes, ids, selectedId: null, containerWidth: 850,
    range: null, trackColor: '#bd5b35', editable: true, duration: 1
  }, over || {});
}
function countOccurrences(str, re) {
  const m = str.match(re);
  return m ? m.length : 0;
}

test('渲染器：五线谱/六线谱/简谱/钢琴卷帘/鼓谱 SVG 结构、data 标识与选中态（含空轨）', () => {
  const p = projD();
  const leadNotes = notesOf([[0, 0.5, 78], [0.5, 0.5, 79], [1, 1, 81], [2, 0.5, 83], [2.5, 0.5, 85], [3, 1, 86]]);
  const track = makeTrack();
  const base = renderState(p, track, leadNotes, { instrument: { id: 'tin_whistle', range: [74, 98] }, range: [74, 98] });

  // 五线谱
  let out = I.renderStaffSvg(base);
  assert.equal(typeof out.svg, 'string');
  assert.match(out.svg, /^<svg[^>]+class="notation-svg"/);
  assert.match(out.svg, /<title>五线谱/);
  assert.equal(countOccurrences(out.svg, /data-notation-note="staff"/g), leadNotes.length);
  assert.ok(out.svg.includes('data-note-pitch="78"'));
  assert.ok(out.svg.includes('aria-label="F#5，第 0 拍，时值 0.5 拍"'));
  assert.equal(out.hitPoints.length, leadNotes.length);
  assert.ok(out.svg.includes('notation-notehead'));
  assert.ok(out.svg.includes('\uD834\uDD1E'), '高音谱号字符');
  assert.ok(out.svg.includes('>4</text>') && out.svg.includes('>4</text>'), '拍号');
  assert.ok(!out.svg.includes('NaN') && !out.svg.includes('undefined'));
  assert.ok(out.ctx.width >= 850);
  // 选中态
  const sel = I.renderStaffSvg(Object.assign({}, base, { selectedId: 103 }));
  assert.ok(sel.svg.includes('is-selected'));
  // 低音谱号
  const bassOut = I.renderStaffSvg(renderState(p, makeTrack({ instrument_id: 'bass', role: 'bass', name: '低音 · 贝斯' }), notesOf([[4, 1, 40], [5, 1, 43]]), { instrument: { id: 'bass', range: [28, 67] }, range: [28, 67] }));
  assert.ok(bassOut.svg.includes('\uD834\uDD22'), '低音谱号字符');
  // 3/4 拍号
  const p34 = proj34();
  const out34 = I.renderStaffSvg(renderState(p34, track, notesOf([[0, 1, 62]]), { range: [60, 100] }));
  assert.ok(out34.svg.includes('>3</text>'), '3/4 拍号');
  assert.ok(out34.svg.includes('data-note-start="0"'));
  // 长曲：96 拍 → 横向滚动宽度
  const longProject = projD({ total_beats: 96, form: [
    { id: 'intro', name: '前奏', start_beat: 0, duration_beats: 12 },
    { id: 'A', name: 'A 段', start_beat: 12, duration_beats: 24 },
    { id: 'A2', name: 'A′ 段', start_beat: 36, duration_beats: 24 },
    { id: 'B', name: 'B 段', start_beat: 60, duration_beats: 18 },
    { id: 'A3', name: 'A″ 段', start_beat: 78, duration_beats: 12 },
    { id: 'outro', name: '尾奏', start_beat: 90, duration_beats: 6 }
  ] });
  const longNotes = [];
  for (let b = 0; b < 96; b += 0.5) longNotes.push({ start: b, dur: 0.5, pitch: 74 + ((b * 2) % 12) });
  const longOut = I.renderStaffSvg(renderState(longProject, track, longNotes, { instrument: { id: 'tin_whistle', range: [74, 98] }, range: [74, 98] }));
  assert.ok(longOut.ctx.width > 3000, '长曲应横向滚动：' + longOut.ctx.width);
  assert.equal(countOccurrences(longOut.svg, /data-notation-note="staff"/g), longNotes.length);

  // 六线谱（吉他）
  const guitarNotes = notesOf([[0, 1, 40], [1, 1, 60], [2, 1, 67], [3, 1, 88], [4, 1, 89]]);
  const gTrack = makeTrack({ id: 'guitar', name: '木吉他', role: 'harmony', instrument_id: 'acoustic_guitar', kind: 'melodic' });
  const gState = renderState(p, gTrack, guitarNotes, { instrument: { id: 'acoustic_guitar', range: [40, 88] }, range: [40, 88] });
  out = I.renderTabSvg(gState);
  assert.match(out.svg, /data-notation-note="tab"/);
  assert.equal(countOccurrences(out.svg, /data-notation-note="tab"/g), 4);
  assert.equal(out.hitPoints.length, 4);
  assert.equal(out.model.omitted.length, 1);
  assert.ok(out.svg.includes('data-note-fret="0"'));
  assert.ok(out.svg.includes('data-note-fret="24"'));
  assert.ok(out.svg.includes('>E4</text>') && out.svg.includes('>E2</text>'), '弦名');
  assert.ok(!out.svg.includes('data-note-pitch="89"'), '超音域音符不画');
  // 贝斯四线谱
  const bTrack = makeTrack({ id: 'bass', name: '贝斯', role: 'bass', instrument_id: 'bass', kind: 'melodic' });
  const bOut = I.renderTabSvg(renderState(p, bTrack, notesOf([[0, 1, 28], [1, 1, 43], [2, 1, 67]]), { instrument: { id: 'bass', range: [28, 67] }, range: [28, 67] }));
  assert.equal(countOccurrences(bOut.svg, /data-notation-note="tab"/g), 3);
  assert.ok(bOut.svg.includes('>G2</text>') && bOut.svg.includes('>E1</text>'));
  assert.equal(bOut.hitPoints.length, 3);

  // 简谱
  out = I.renderJianpuSvg(renderState(p, track, notesOf([[0, 1, 62], [1, 0.5, 64], [1.5, 0.5, 66], [2, 0.5, 74], [2.5, 0.5, 61]])));
  assert.equal(countOccurrences(out.svg, /data-notation-note="jianpu"/g), 5);
  assert.ok(out.svg.includes('data-jp-degree="1"'));
  assert.ok(out.svg.includes('data-jp-octave="1"'));
  assert.ok(out.svg.includes('data-jp-octave="-1"'));
  assert.match(out.svg, /<title>简谱 · 1=D · 4\/4 拍/);
  assert.ok(!out.svg.includes('NaN') && !out.svg.includes('undefined'));
  // 空轨简谱：休止 0 仍在
  const emptyJp = I.renderJianpuSvg(renderState(p, track, []));
  assert.equal(countOccurrences(emptyJp.svg, /notation-jp-rest/g), 4);

  // 钢琴卷帘
  out = I.renderRollSvg(renderState(p, track, leadNotes, { instrument: { id: 'tin_whistle', range: [74, 98] }, range: [74, 98] }));
  assert.equal(countOccurrences(out.svg, /data-notation-note="roll"/g), leadNotes.length);
  assert.ok(out.svg.includes('data-roll-w=') && out.svg.includes('data-roll-h='));
  assert.ok(out.svg.includes('data-roll-resize="1"'));
  assert.equal(out.hitPoints.length, leadNotes.length);
  assert.ok(out.svg.includes('>D5</text>') || out.svg.includes('>F#5</text>'));
  assert.ok(!out.svg.includes('NaN'));
  // 选中态
  const selRoll = I.renderRollSvg(Object.assign({}, renderState(p, track, leadNotes, { range: [74, 98] }), { selectedId: 101 }));
  assert.ok(selRoll.svg.includes('is-selected'));
  // 空轨卷帘：仍有网格与行
  const emptyRoll = I.renderRollSvg(renderState(p, track, [], { range: [74, 98] }));
  assert.equal(emptyRoll.hitPoints.length, 0);
  assert.ok(emptyRoll.ctx.nRows >= 12);
  // 长曲卷帘
  const longRoll = I.renderRollSvg(renderState(longProject, track, longNotes, { range: [74, 98] }));
  assert.ok(longRoll.ctx.width > 3000);

  // 鼓谱
  const drumTrack = { id: 'drum', name: '鼓 · 架子鼓', role: 'rhythm', instrument_id: 'drum_kit', kind: 'percussion', notes: [] };
  const drumNotes = notesOf([[0, 0.25, 36], [0.5, 0.25, 42], [1, 0.25, 38], [1.5, 0.25, 46], [2, 0.25, 49]]);
  const dOut = I.renderDrumSvg(renderState(p, drumTrack, drumNotes, { editable: false }));
  assert.equal(countOccurrences(dOut.svg, /data-notation-note="drum"/g), 5);
  assert.ok(dOut.svg.includes('data-drum-name="闭镲"'));
  assert.ok(dOut.svg.includes('data-note-pitch="36"'));
  assert.ok(dOut.svg.includes('底鼓') && dOut.svg.includes('吊镲'));
  assert.ok(!dOut.svg.includes('NaN'));
  // 空鼓轨：提示文字与占位行
  const emptyDrum = I.renderDrumSvg(renderState(p, drumTrack, [], { editable: false }));
  assert.ok(emptyDrum.svg.includes('这一轨还没有鼓点'));
  assert.equal(emptyDrum.hitPoints.length, 0);
});

test('渲染器：多声部和弦、二度叠放、极低/极高音、长时值均不崩', () => {
  const p = projD();
  const track = makeTrack({ id: 'piano', name: '钢琴', role: 'harmony', instrument_id: 'piano', kind: 'melodic' });
  // 密集和弦 + 二度 + 加线极值 + 长音 + 非标准时值
  const notes = [
    { start: 0, dur: 4, pitch: 84 }, { start: 0, dur: 4, pitch: 88 },
    { start: 4, dur: 0.25, pitch: 60 }, { start: 4, dur: 0.25, pitch: 61 }, { start: 4, dur: 0.25, pitch: 62 },
    { start: 4, dur: 0.25, pitch: 63 }, { start: 4, dur: 0.25, pitch: 64 },
    { start: 5, dur: 0.45, pitch: 90 }, { start: 5.45, dur: 0.5, pitch: 21 }, { start: 6, dur: 2.5, pitch: 108 },
    { start: 8, dur: 0.125, pitch: 50 }, { start: 8.125, dur: 0.125, pitch: 51 }
  ];
  const st = renderState(p, track, notes, { instrument: { id: 'piano', range: [21, 108] }, range: [21, 108] });
  const staff = I.renderStaffSvg(st);
  assert.equal(countOccurrences(staff.svg, /data-notation-note="staff"/g), notes.length);
  assert.ok(!staff.svg.includes('NaN') && !staff.svg.includes('undefined'));
  const roll = I.renderRollSvg(st);
  assert.equal(countOccurrences(roll.svg, /data-notation-note="roll"/g), notes.length);
  assert.equal(roll.ctx.nRows, 108 - 21 + 1);
  const jp = I.renderJianpuSvg(st);
  assert.ok(!jp.svg.includes('NaN') && !jp.svg.includes('undefined'));
  const tab = I.renderTabSvg(st);
  assert.ok(!tab.svg.includes('NaN') && !tab.svg.includes('undefined'));
  assert.equal(tab.hitPoints.length + tab.model.omitted.length, notes.length);
  // 空项目 / 缺字段不崩
  const bare = renderState({}, makeTrack({ instrument_id: 'x', role: 'harmony', kind: 'melodic' }), []);
  assert.doesNotThrow(() => I.renderStaffSvg(bare));
  assert.doesNotThrow(() => I.renderTabSvg(bare));
  assert.doesNotThrow(() => I.renderJianpuSvg(bare));
  assert.doesNotThrow(() => I.renderRollSvg(bare));
  assert.doesNotThrow(() => I.renderDrumSvg(bare));
});

/* ---------------- 16. 不变量：模型/操作不修改输入 ---------------- */

test('不变量：模型与写谱操作不修改 project/track/notes（深比较）', () => {
  const p = projD();
  const track = makeTrack({ notes: notesOf([[1, 0.5, 76], [0, 0.5, 74], [2, 1, 78]]) });
  const project = Object.assign({}, p, { tracks: [track] });
  const before = JSON.stringify(project);
  const notesArr = track.notes;
  const notesBefore = JSON.stringify(notesArr);
  I.notesToStaffModel(project, notesArr, { track });
  I.notesToTabModel(project, notesArr, { track });
  I.notesToJianpuModel(project, notesArr);
  I.notesToRollModel(project, notesArr, {});
  I.notesToDrumModel(project, notesArr);
  I.addNote(notesArr, { start: 3, dur: 1, pitch: 80 }, { form: project.form });
  I.moveNote(notesArr, 0, { start: 1 }, { form: project.form });
  I.resizeNote(notesArr, 0, 0.25, { form: project.form });
  I.removeNoteAt(notesArr, 0);
  assert.equal(JSON.stringify(notesArr), notesBefore, 'notes 数组被修改');
  assert.equal(JSON.stringify(project), before, 'project/track 被修改');
  assert.equal(JSON.stringify(track.notes), notesBefore);
});
