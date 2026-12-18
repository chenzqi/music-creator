# 谱梦师 MuseSmith — 内部开发契约（Single Source of Truth）

> 本文件是团队协作的唯一接口约定。所有同学先读完本文件再动手；**不要修改本文件**（发现需要变更，先给 lead 发消息，由 lead 更新）。
> 工作目录：`D:\dsh\music-agent`。运行/测试请用带 numpy + Pillow 的 Python：
> `C:\Users\ThinkPad\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`
> （下称 `$PY`；仓库对外的运行方式仍是 `python app.py`，`requirements.txt` 只依赖 numpy + Pillow，LLM 调用用标准库 urllib，不依赖 openai 包。）

## 0. 产品一句话

**谱梦师 MuseSmith**：面向零基础用户的 AI 编曲制作陪练。用户选曲风、乐器、情绪、时长 → Agent 制定计划、调用音乐知识/作曲/校验/渲染/封面/打包工具 → 输出可试听草稿 + 可导入 DAW 的分轨 MIDI + 制作指南 + 封面 + 标题 + 可继续修改的工程 → 用户用自然语言让 Agent 局部修改 → 导出"单曲制作包"。

两个运行模式：
- **大模型模式（LLM mode）**：配置任意 OpenAI 兼容接口后，由大模型作为决策大脑（规划、选工具、根据校验结果修正、局部修改）。
- **本地规划模式（local mode，默认无需 Key）**：内置规则规划器，用同一套工具与 Agent 循环完成全流程（离线可用、演示稳定；UI 必须明确标注当前模式）。

课程定位：Agent 作品。必须让"计划 → 工具调用 → 观察/校验 → 修正/重试 → 交付 → 记忆/局部修改"这条循环清晰可见，并有可见的 trace。

## 1. 仓库结构与所有权（写作用域，禁止越界改别人的文件）

```
music-agent/
├─ app.py                          # [agent-backend] 启动网页服务：python app.py [--port 8420] [--host 127.0.0.1] [--no-open]
├─ cli.py                          # [agent-backend] 命令行入口（可选但请实现：便于测试/生成示例）
├─ requirements.txt                # [lead]
├─ README.md                       # [lead]
├─ docs/                           # [lead]（CONTRACT.md 已存在）
├─ data/
│  ├─ styles.json                  # [music-engine] 8 个曲风卡（知识 + music 参数）
│  ├─ instruments.json             # [music-engine] 乐器表
│  └─ lexicon.json                 # [music-engine] 音乐小课堂词条 + 音乐地图
├─ music_agent/
│  ├─ __init__.py                  # [lead]
│  ├─ config.py                    # [lead] 路径/版本/LLM 环境变量读取
│  ├─ knowledge.py                 # [music-engine] 读取 data/*.json 的公共接口
│  ├─ music/                       # [music-engine]
│  │  ├─ __init__.py
│  │  ├─ theory.py                 # 音名/MIDI/音阶/和弦工具
│  │  ├─ engine.py                 # compose_song + 工具函数
│  │  ├─ revise.py                 # apply_revision + fix_issues
│  │  └─ validator.py              # validate
│  ├─ audio/                       # [audio-export]
│  │  ├─ __init__.py
│  │  ├─ synth.py                  # render_preview（numpy 合成 WAV）
│  │  ├─ midi.py                   # write_midis（标准库写 MIDI）
│  │  ├─ cover.py                  # generate_cover（Pillow 出 PNG）+ cover_prompt
│  │  ├─ score.py                  # 简谱/音名/和弦/曲式 markdown
│  │  ├─ guide.py                  # 制作指南 markdown（含 DAW/录音/混音/Suno）
│  │  └─ package.py                # export_package（所有文件 + zip）
│  ├─ agent/                       # [agent-backend]
│  │  ├─ __init__.py
│  │  ├─ tools.py                  # 工具注册表/执行器（事件化）
│  │  ├─ runtime.py                # run_agent 调度、事件发射、结果汇总
│  │  ├─ local_planner.py          # 规则规划脑：生成/修改/知识问答
│  │  ├─ llm.py                    # OpenAI 兼容 Chat Completions 客户端（urllib）
│  │  ├─ llm_agent.py              # LLM tool-calling 循环
│  │  ├─ intent.py                 # 中文指令解析（修改意图、目标解析）
│  │  └─ prompts.py
│  ├─ store.py                     # [agent-backend] 工程持久化
│  └─ server.py                    # [agent-backend] 标准库 HTTP 服务 + API + 静态文件
├─ web/                            # [frontend] 单页应用（原生 HTML/CSS/JS，无构建步骤、无 CDN）
│  ├─ index.html
│  ├─ styles.css
│  └─ app.js
├─ tests/                          # 各自加自己的测试；lead 负责集成测试
├─ examples/                       # [lead] 成功生成的示例制作包
├─ .github/workflows/ci.yml        # [lead]
├─ .gitignore / .env.example / LICENSE / run.bat  # [lead]
```

`data/*.json` 与 `music_agent/*` 的接口严格按第 2–7 节。发现契约有洞，**发消息给 lead**，不要擅自改字段名。

## 2. 核心数据模型：Project（`project.json`）

所有模块围绕同一个 project dict 工作。字段（**必须全部存在**；允许额外字段）：

```json
{
  "schema_version": 1,
  "id": "20261218-143512-a1b2c3",
  "created_at": "2026-12-18T14:35:12+08:00",
  "updated_at": "2026-12-18T14:35:12+08:00",
  "title": "雨落凯尔特",
  "title_options": ["雨落凯尔特", "雾谷锡笛", "风从海上来"],
  "style": {"id": "celtic", "name": "凯尔特民谣", "name_en": "Celtic Folk", "tagline": "..."},
  "mood": "雨夜、温暖、怀旧",
  "keywords": ["celtic folk", "tin whistle", "fiddle", "harp", "warm", "rainy night"],
  "bpm": 96,
  "meter": "4/4",
  "key": "D major",
  "scale_notes": ["D", "E", "F#", "G", "A", "B", "C#"],
  "target_duration": 60,
  "duration_seconds": 57.6,
  "complexity": "standard",
  "seed": 20261218,
  "instruments": [
    {"id": "tin_whistle", "name": "锡笛", "name_en": "Tin Whistle", "role": "lead", "icon": "🪈"},
    {"id": "harp", "name": "竖琴", "name_en": "Harp", "role": "harmony", "icon": "🪕"},
    {"id": "bodhran", "name": "宝思兰鼓", "name_en": "Bodhrán", "role": "rhythm", "icon": "🥁"}
  ],
  "form": [
    {"id": "intro", "name": "前奏", "bars": 2, "start_bar": 0, "start_beat": 0.0, "duration_beats": 8.0, "energy": 0.42, "description": "竖琴铺底，宝思兰鼓轻轻进入"},
    {"id": "A",   "name": "A 段", "bars": 4, "start_bar": 2, "start_beat": 8.0, "duration_beats": 16.0, "energy": 0.68, "description": "..."},
    {"id": "A2",  "name": "A′ 段", "bars": 4, "start_bar": 6, "start_beat": 24.0, "duration_beats": 16.0, "energy": 0.76, "description": "..."},
    {"id": "B",   "name": "B 段", "bars": 4, "start_bar": 10, "start_beat": 40.0, "duration_beats": 16.0, "energy": 0.88, "description": "..."},
    {"id": "A3",  "name": "A″ 段", "bars": 4, "start_bar": 14, "start_beat": 56.0, "duration_beats": 16.0, "energy": 0.92, "description": "..."},
    {"id": "outro", "name": "尾奏", "bars": 2, "start_bar": 18, "start_beat": 72.0, "duration_beats": 8.0, "energy": 0.40, "description": "..."}
  ],
  "total_beats": 72.0,
  "motif": {
    "name": "雨后初晴", "description": "两小节的核心记忆点……",
    "notes": [{"pitch": 74, "name": "D5", "beats": 0.5}, {"pitch": 76, "name": "E5", "beats": 0.5}]
  },
  "rhythm_pattern": {"name": "轻快八分音符", "description": "...", "pattern": ["0.5", "0.5", "1.0", "1.0"]},
  "chords": [
    {"bar": 0, "beat": 0.0, "duration_beats": 4.0, "symbol": "D", "name": "D 大三和弦", "notes": [50, 54, 57]}
  ],
  "tracks": [
    {
      "id": "lead_tin_whistle", "name": "主旋律 · 锡笛", "role": "lead",
      "instrument_id": "tin_whistle", "instrument": "锡笛", "kind": "melodic",
      "channel": 0, "program": 78, "gain": 0.92, "pan": 0.0,
      "notes": [
        {"start": 8.0, "dur": 0.5, "pitch": 74, "name": "D5", "vel": 92, "section": "A"}
      ]
    }
  ],
  "cover": {
    "image": "cover.png",
    "prompt": "Square album cover, Celtic folk, rainy dusk ... no text ...",
    "palette": ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"],
    "scene": "misty green hills, rain, warm lantern",
    "tagline": "雨的尽头，是一支锡笛"
  },
  "suno": {
    "style_prompt": "Celtic folk, tin whistle, harp, bodhran, warm, nostalgic, 96 BPM, instrumental",
    "lyrics": "[Instrumental]",
    "exclude": "vocals, heavy drums, distorted guitar"
  },
  "revision": {"count": 0, "history": []}
}
```

### 2.1 不变量（硬约束）

1. **form 恒为 6 段**，顺序固定：`intro, A, A2, B, A3, outro`；名称显示为 `前奏、A 段、A′ 段、B 段、A″ 段、尾奏`。每段 `bars >= 1`；`start_bar` 连续；`start_beat` 连续；`duration_beats = bars * beats_per_bar`；`total_beats = sum`。
2. `beats_per_bar = 拍号分子 * 4 / 分母`（4/4→4；6/8→3；3/4→3）。所有时间单位都是"四分音符拍"（float）。
3. 音符：`start >= section.start_beat` 且 `start + dur <= section.start_beat + section.duration_beats + 1e-6`（音符不得跨段）；`dur > 0`；`pitch` 为 MIDI 号；`name` 为音名（如 `D5`，打击乐可为 `"kick"` 等）。
4. **每个音符带 `section` 字段**（所属段 id）；`start` 是相对全曲起点的拍数。
5. `chords` 每小节恰好 1 个，`bar` 从 0 递增，覆盖全曲；`beat = bar * beats_per_bar`；`duration_beats = beats_per_bar`。和弦音为 MIDI 号列表（≥3 个音，且 pitch class 在 `scale_notes` 中）。
6. 所有 **旋律/和声/低音轨** 的音符 pitch class 必须在 `scale_notes` 中；**打击乐轨（kind=="percussion"）除外**（其 pitch 是 GM 鼓键位：kick=36, snare=38, closed hat=42, open hat=46, crash=49, ride=51, tom=45/47/50, clap=39, tambourine=54 等）。
7. 音域：旋律轨音高落在对应乐器 `range` 内（打击乐除外）。
8. `tracks` 至少包含 1 条 `role=="lead"` 的旋律轨；每段内至少有一条轨有音符。每条轨 `notes` 非空；`channel`：旋律轨用 0–8 中不重复的通道（顺序递增）；打击乐轨 `channel=9, kind="percussion"`；`program` 为 0-based GM program（见 instruments.json 的 `gm_program`）。
9. 时长接近目标：`abs(duration_seconds - target_duration) / target_duration <= 0.28`，其中 `duration_seconds = total_beats * 60 / bpm`（±0.1 秒内的舍入即可）。
10. `motif.notes` 总时长恰为 2 小节（`2 * beats_per_bar`），仅用 `scale_notes`、落在 lead 乐器音域内；`motif` 是 A 段材料来源。
11. 同一 `seed` + 同样请求 ⇒ 确定性输出（除 id/created_at/updated_at 外可完全复现；id 可在 engine 外部由 store 覆盖或 engine 生成，测试时比较除 id/时间戳外内容）。
12. 8 个曲风 id 固定：`celtic, medieval, baroque, egyptian, opera, rock, pop, fusion`（顺序即展示顺序）。
13. `revision.count` 初始 0，只统计**用户发起的修改动作**：每次用户修改（非 `fix_issues`）成功 +1，并 append `{"at": iso, "summary": "中文摘要", "actions": [...]}`。**内部自动修复 `fix_issues` 不增加 `revision.count`、不写 history**（它属于草稿质量修复，由校验/修改流程自动触发）；`fix_issues` 只更新 `updated_at` 并修正音符。若一条用户指令同时含实质动作与 `fix_issues`，count 只 +1。

### 2.2 段落中文别名（修改指令/模板会用）

`前奏→intro`, `A段/A 段/主歌/第一段→A`, `A′段/A'段/A2/A2段→A2`, `B段/B 段/副歌/高潮/桥段→B`, `A″段/A''段/A3/A3段→A3`, `尾奏→outro`。

## 3. 数据文件（music-engine 产出）

### 3.1 `data/styles.json`（数组，顺序 = 展示顺序，8 个）

每项字段（UI/Agent 都会用，名称必须一致）：

```json
{
  "id": "celtic",
  "name": "凯尔特民谣",
  "name_en": "Celtic Folk",
  "tagline": "风从海上来，锡笛与竖琴的对话",
  "icon": "🍀",
  "palette": ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"],
  "cover_scene": "misty green hills, rain, warm lantern, celtic knot motif",
  "mood_words": ["温暖", "怀旧", "辽阔", "雨夜", "自由", "乡愁"],
  "description": "面向零基础用户的 1–2 句听感描述",
  "history": "起源/时代/地域（2–4 句）",
  "sound": "音乐特征（2–3 句）",
  "rhythm": "节奏/律动说明（1–2 句）",
  "instruments_guide": "乐器与分工说明（1–2 句）",
  "focus_terms": ["锡笛", "宝思兰鼓", "卷轴装饰音", "调式"],
  "keywords": ["celtic folk", "tin whistle", "fiddle", "harp", "bodhran", "warm"],
  "caveat": "准确性/文化说明（如：凯尔特音乐是 19–20 世纪复兴标签……）；没有则空串",
  "sources": ["Britannica: Celtic music", "《西方音乐史》相关章节（教学性概述）"],
  "bpm_range": [84, 116],
  "default_bpm": 96,
  "meters": ["4/4", "6/8"],
  "default_meter": "4/4",
  "default_key": "D major",
  "default_instruments": ["tin_whistle", "harp", "bodhran"],
  "instruments": ["tin_whistle", "fiddle", "harp", "bodhran", "acoustic_guitar", "flute", "cello"],
  "music": {
    "progression": {"A": ["D", "G", "D", "A"], "B": ["Bm", "G", "D", "A"]},
    "accompaniment": "arpeggio_8",
    "percussion_pattern": "bodhran_basic",
    "lead_style": "folk_ornament",
    "energy_curve": {"intro": 0.42, "A": 0.68, "A2": 0.76, "B": 0.88, "A3": 0.92, "outro": 0.4}
  }
}
```

- `instruments` 必须都是 `instruments.json` 里存在的 id，且至少一个 lead 能力乐器；`default_instruments` 必须是 `instruments` 子集且包含 lead 能力乐器。
- `music` 是给 engine 用的内部参数，UI/LLM 不需要显示；字段可自定扩展。
- 8 个曲风的知识内容要准确、像样、为课程加分：`celtic`（凯尔特民谣）、`medieval`（中世纪）、`baroque`（巴洛克）、`egyptian`（古埃及风格，**必须写清无录音留存、属复原想象**）、`opera`（歌剧）、`rock`（摇滚）、`pop`（流行）、`fusion`（现代融合）。
- 每个曲风的知识要覆盖：起源、听感、节奏、乐器、关键词、注意点、参考来源。不要编造不存在的书名/网址。

### 3.2 `data/instruments.json`（对象：id → 乐器）

```json
{
  "tin_whistle": {
    "id": "tin_whistle", "name": "锡笛", "name_en": "Tin Whistle",
    "icon": "🪈", "family": "wind", "roles": ["lead"],
    "timbre": "tin_whistle", "gm_program": 78,
    "range": [74, 98],
    "pan": 0.0, "gain": 0.9,
    "description": "音色清亮、带气声的凯尔特旋律乐器，适合演奏装饰音和快速舞曲。"
  }
}
```

- 必须包含（至少）以下 25 个 id（可增减但须保证下方曲风可用）：
  `tin_whistle, flute, recorder, ney, dizi, fiddle, cello, harp, lyre, acoustic_guitar, electric_guitar, bass, piano, harpsichord, guzheng, erhu, choir, voice, strings, timpani, synth_pad, synth_lead, drum_kit, bodhran, frame_drum`
- `roles` 是能力集合，取自 `lead / harmony / bass / rhythm`。约定：
  - 只能 lead：tin_whistle, flute, recorder, ney, dizi, erhu, voice
  - lead+harmony：fiddle, harp, lyre, piano, harpsichord, guzheng, acoustic_guitar, synth_lead, strings
  - harmony：choir, synth_pad
  - bass：bass, cello（cello 可 `["bass","harmony"]`）
  - rhythm：bodhran, frame_drum, drum_kit（`family: "percussion"`，`kind` 由 family 推导）；timpani（`["rhythm"]`，有固定音高，按 melodic 轨处理，音域如 D2–A3）
  - 至少各曲风默认组合能产生 lead + 和声/节奏的合理编制。
- `range` 为 `[min_midi, max_midi]`，要符合乐器真实音域（可略宽）；`timbre` 是 audio-export 的合成音色 id：**与 id 同名**（audio 端按 id/ family 映射实现，未知 timbre 回退到通用音色）。
- `gm_program` 用 **0-based** MIDI program（例：piano=0, harpsichord=6, acoustic_guitar=24, electric_guitar=30, bass=33, fiddle=40, cello=42, harp=46, timpani=47, strings=48, choir=52, voice=53, flute=73, recorder=74, ney=75, tin_whistle=78, synth_lead=81, synth_pad=89, dizi=72/73, lyre=45, guzheng=106, erhu=110, drum/bodhran/frame_drum=0 且 channel=9）。

### 3.3 `data/lexicon.json`

```json
{
  "title": "音乐小课堂",
  "intro": "...",
  "terms": [
    {"id": "motif", "name": "动机", "name_en": "Motif",
     "plain": "2–5 个音组成的记忆点，像一句话的开头。",
     "example": "《命运交响曲》开头“短短短长”就是动机。",
     "in_this_app": "Agent 先写一个 2 小节动机，再把它重复、变化成整首歌。"}
  ],
  "map": [
    {"family": "西方古典脉络", "items": [{"name": "中世纪", "note": "..."}, {"name": "文艺复兴", "note": "..."}, ...]}
  ]
}
```

- 至少 10 个术语：动机、乐句、节奏型、拍号与节拍、速度/BPM、音阶与调式、和弦与和声进行、曲式、配器/织体、音色、旋律、力度/能量、前奏与尾奏（可合并）。
- `map` 至少 5 大族（西方古典、世界传统/历史、流行与根源、戏剧/影像/功能、融合与跨界），覆盖你之前提到的曲风并补充常见类型；每项一句中文注解。要"总结全一点"但精选、不堆砌。

## 4. 音乐引擎接口（music-engine）

模块 `music_agent/music/`；数据读取走 `music_agent/knowledge.py`。

### 4.1 `music_agent/knowledge.py`

```python
STYLE_ORDER = ["celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion"]
def get_styles() -> list[dict]                 # 全部风格（含 music 字段），顺序同 STYLE_ORDER
def get_style(style_id: str) -> dict | None    # 不存在返回 None
def get_instruments() -> dict[str, dict]       # id -> 乐器
def get_instrument(instrument_id: str) -> dict | None
def get_lexicon() -> dict
```
实现可带缓存；返回深拷贝，避免调用方改动全局数据。

### 4.2 `music_agent/music/engine.py`

```python
def compose_song(request: dict) -> dict
```

`request` 字段（都可选，缺失用默认）：
`style_id`（必填或由 agent 传入；缺失抛 ValueError）、`instruments`（list[str]，缺省=风格 `default_instruments`；只允许风格 `instruments` 里的 id；未知/不允许 → ValueError，中文消息）、`mood`（str，默认取风格 mood_words 组合）、`duration_seconds`（int，默认 60，范围 15–180）、`complexity`（"simple"|"standard"，默认 "standard"）、`bpm`（int，缺省=风格 default_bpm，范围 50–180；越界可 clamp 或 ValueError，保持可预期）、`title`（str，缺省自动生成）、`seed`（int，缺省按当前时间生成）、`draft`（bool，默认 True——见下）。

职责：
- 选定调性/调式、拍号（按风格，一般用风格 default_meter；可固定）、BPM、曲式 bar 数（使总时长落在目标 ±28% 内）、每小节和弦。
- 生成 lead 轨（动机→A/A2→B→A3→outro 的乐句/变奏）、和声/伴奏（arpeggio/和弦铺底/对位）、低音（若有 bass 乐器）、节奏（若有 percussion/timpani 乐器）。每件选中的乐器都至少出现在一条轨里；保证有 lead（若选中列表无 lead 能力乐器 → ValueError 中文提示"请选择至少一件旋律乐器…"）。若没有和声乐器但 lead 本身可和声（如竖琴/钢琴/吉他独奏），允许同一乐器同时有 lead 与 harmony 轨；没有低音乐器时可在和声轨里包含低音根音。
- **draft=True 时**：所有硬约束满足，但强拍允许出现"非和弦音"（生成时采用约 50–65% 的和弦音偏好，而不是 100%），作为初稿供校验器发现、Agent 修正；不要刻意制造太多错误，保证修完后仍然好听（强拍对齐和弦音）。`draft=False` 时直接生成接近修完的版本。
- 生成 title_options（≥3 个，中文，贴合风格+情绪）、keywords、cover.prompt/scene/tagline、suno 字段、form 每段的 description。
- 写 `id`（未提供时生成唯一 id，格式 `YYYYMMDD-HHMMSS-xxxxxx`）、`created_at`/`updated_at`（ISO8601，带时区，用 `datetime.now().astimezone().isoformat(timespec="seconds")`）。
- 输出必须经得起 `validate(project)` 检查；初稿可能带可修复 warning（见 §5）。

### 4.3 `music_agent/music/validator.py`

```python
def validate(project: dict) -> list[dict]
```
返回 issue 列表，每条：
```python
{"severity": "warning" | "error", "code": "...", "message": "中文、可行动的描述", "section": "B"|None, "track": "lead_tin_whistle"|None}
```
检查项与 code（必须实现）：
- 结构 error：`no_sections`、`missing_section`、`no_lead`、`empty_track`、`empty_section`、`unknown_instrument`、`invalid_form`（时间/拍号不一致）。
- 软约束 warning（**agent 会调用 fix_issues 修正**）：
  - `strong_beat_non_chord`：lead 轨音符若起始于小节强拍（每小节第 0 拍，以及 4/4 的第 2 拍、6/8 的第 1.5 拍、3/4 的第 0 与 2 拍——即 bar 起点与中点），其音高须是该小节和弦的和弦音（pitch class 属于 chords[bar].notes 的 pitch class 集合）。message 如"B 段第 3 小节强拍音 F# 不是 D 和弦的和弦音"。
  - `out_of_range`：旋律轨音高不在乐器 range 内。
  - `out_of_scale`：旋律轨音高不在 `scale_notes` 内。
  - `monophonic_overlap`：lead 轨同音高时间重叠/先后音符重叠。
  - `bar_overrun`：音符超出所在 section 范围（或 dur<=0）。
- 判定成功的标准：`validate` 返回空列表（对引擎生成的正常工程，fix 后必须为空）。打击乐轨跳过 out_of_scale/out_of_range/strong_beat；timpani 按旋律轨检查。

### 4.4 `music_agent/music/revise.py`

```python
def apply_revision(project: dict, actions: list[dict]) -> dict
```
返回**新 project**（深拷贝，不改入参）。支持 action（全部实现，未知 type 抛 ValueError 中文消息）：
- `{"type": "fix_issues"}`：基于当前 `validate(project)` 自动修复所有 warning（强拍对齐最近和弦音、超音域整体移八度/夹到范围、越界音符裁剪或移回段内、lead 重叠截短、调外音改最近调内音等），并返回修完的工程；若存在 error 无法修则抛 ValueError。
- `{"type": "set_bpm", "value": int}`（50–180；同步更新 duration_seconds，不重写音符）
- `{"type": "set_energy", "section": "B", "delta": 0.12}`（delta ∈ [-0.35, 0.35]，energy clamp 到 0.2–1.0；**只重新生成该段**的音符，保持其他段一致；section 支持别名）
- `{"type": "regenerate_section", "section": "B", "seed": optional}`（只重生成该段音符）
- `{"type": "regenerate_all", "seed": optional}`（保留风格/乐器/BPM/曲式/energy，重生成所有音符与动机；同步更新 motif）
- `{"type": "add_instrument", "instrument_id": "fiddle"}`（只在风格允许列表内；新增 project.instruments 条目与对应轨并生成全曲音符；乐器角色判定见 §2/§3，若该乐器 lead 能力但已有 lead，则作为和声/对位轨）；已存在则 no-op 或抛 ValueError（建议 no-op 并在 history 注明）
- `{"type": "remove_instrument", "instrument_id": "harp"}`（移除其所有轨；若会移除唯一 lead → ValueError）
- `{"type": "replace_instrument", "from": "harp", "to": "fiddle"}`（替换指定乐器/其轨，保留角色，重生成对应轨；`to` 须风格允许且未在编制中）
- `{"type": "replace_lead", "instrument_id": "fiddle"}`（把 lead 轨换成指定乐器并重生成 lead；更新 instruments 列表/轨道）
- `{"type": "set_mood", "value": "..."}`（更新 mood/keywords/cover.prompt/tagline；不重写音符）
- `{"type": "set_title", "value": "..."}`（更新 title；同步 cover.prompt/标题选项首项）
- `{"type": "new_title"}`（从 title_options 选下一个未用标题，更新 title 与 cover）
- `{"type": "set_complexity", "value": "simple"|"standard"}`（重生成全部音符，保持风格/乐器/BPM/曲式）
- 任何修改成功后：`revision.count += 1`、追加 history（含中文摘要）、更新 `updated_at`、同步派生字段（duration_seconds、suno、cover.prompt、keywords 等）。修改后的工程应能通过 fix_issues → validate 清空。
- `seed` 派生保持确定性：同工程同 actions 结果一致。

### 4.5 音乐质量要求（重要）

- 8 个风格听感要真正有区分：和声进行、调式、节奏型、主奏乐器写法、伴奏织体、速度、能量曲线不同。不能 8 个风格只换音色。
- 旋律动机 2 小节，A 段 = 动机 + 应答/变奏；A2 变化；B 对比（新动机或新和声/音区/节奏）；A3 回归加厚；intro/outro 用素材片段（渐入/渐出、节奏+和声、动机片段）。
- 伴奏：竖琴/钢琴/羽管键琴/吉他琶音或柱式，弦乐/pad 长音，bass 根音/五音，鼓/框鼓/宝思兰鼓有风格化 pattern；注意不要盖过 lead 音量（写进 vel/gain）。
- 避免不协和：旋律强拍以和弦音为主（修完后），调内音，跳进后反向级进，乐句收束在稳定音；不要出现刺耳的高音区密集音。
- 音量/能量：intro 低 → A → A2 → B 高点 → A3 最饱满 → outro 收；动机可识别（A 与 A3 相似度明显高于 B）。
- 6/8 至少用于 celtic（也可 medieval/egyptian）；其它可 4/4。6/8 节奏用八分音符（0.5 拍）网格。
- `duration_seconds` 与目标偏差 ≤28%。

## 5. 音频/封面/导出接口（audio-export）

模块 `music_agent/audio/`。**不要修改 project 数据模型**（输入只读，可返回生成信息）；所有输出写到调用方给的 `out_dir`（一个工程目录）。

```python
# audio/synth.py
def render_preview(project: dict, out_dir: str) -> str
    # 合成全曲 → <out_dir>/preview.wav（44.1kHz，16-bit，立体声；时长=total_beats*60/bpm，误差 <0.05s）
    # 返回 "preview.wav"（相对文件名）

# audio/midi.py
def write_midis(project: dict, out_dir: str) -> list[str]
    # 每轨一个标准 MIDI 文件：<out_dir>/tracks/<NN>_<track.id>.mid，如 01_lead_tin_whistle.mid
    # 用标准库手写 SMF format 0（或 1）：速度、拍号、音轨名、note on/off、program change；channel 9 为打击乐
    # 返回相对路径列表（按 tracks 顺序）

# audio/cover.py
def generate_cover(project: dict, out_dir: str) -> str
    # 用 Pillow 生成 1024×1024 专辑封面 <out_dir>/cover.png（程序化设计，按风格/情绪/标题/乐器；中文标题用系统字体，Windows 用 msyh.ttc/msyhbd.ttc/simhei.ttf，回退 DejaVu，再回退默认字体；不能崩）
    # 另写 <out_dir>/cover_prompt.txt（来自 project.cover.prompt + 标题叠加提示）
    # 返回 "cover.png"

# audio/score.py
def write_score(project: dict, out_dir: str) -> str
    # 写 <out_dir>/score.md：曲式表、每段动机/乐句说明、主旋律简谱（数字谱 + 音名 + 时值，按小节对齐）、和弦进行、B 段说明
    # 返回 "score.md"

# audio/guide.py
def write_guide(project: dict, out_dir: str) -> str
    # 写 <out_dir>/guide.md：中文、零基础友好的制作指南：
    #   1) 你的歌是什么（曲风/情绪/BPM/调式/曲式/乐器）
    #   2) 音乐小知识（动机/乐句/分句/前奏尾奏怎么来的）
    #   3) 用 BandLab / 库乐队(GarageBand) 从零做出自己的版本（导入 MIDI 或照简谱录、替换真实乐器、按段落录制、乐句连接）
    #   4) 录音与混音小抄（音量平衡、声像、混响、常见问题）
    #   5) 如何做封面/命名/发布（自己画或用 AI 出图：给提示词）
    #   6) 让 AI 唱出来（Suno 提示词，来自 project.suno）
    # 返回 "guide.md"

# audio/package.py
def export_package(project: dict, out_dir: str) -> dict
    # 保证 preview.wav、tracks/*.mid、cover.png、cover_prompt.txt、score.md、guide.md 都已写（缺失则调用以上函数），
    # 再写：project.json（当前工程）、titles.txt（标题备选）、suno_prompt.txt、README.md（制作包索引/使用说明），
    # 并打包 <out_dir>/package.zip（包含上述全部业务文件，不含 package.zip 自身）。
    # 返回 {"zip": "package.zip", "files": [{"path": "preview.wav", "label": "试听音频"}, ...]}
```

- `out_dir` 即工程目录（内含 `project.json` 与输出文件）。若 project 已在 out_dir 有 `project.json`，写入时覆盖为当前版本。
- 输出文件**固定英文文件名**（避免下载/编码问题）：`preview.wav`, `cover.png`, `cover_prompt.txt`, `cover.md`(可选不要), `score.md`, `guide.md`, `titles.txt`, `suno_prompt.txt`, `README.md`, `project.json`, `tracks/01_<track.id>.mid`, `package.zip`。
- 用户可下载的单文件清单及中文标签由 server 定义（见 §6），audio 只负责产出文件。
- **预览音频质量**：这是用户第一反馈，必须用心：
  - numpy 合成；不要外部依赖/soundfont；44.1kHz stereo 16-bit；峰值归一化约 0.9，避免削波/NaN/静音/爆音；整体 RMS 合理（约 0.06–0.18）。
  - 乐器音色要可辨、有表现力（建议用加法/减法合成：笛类带气音与轻颤音；提琴/二胡锯齿谐波+颤音；竖琴/吉他/古筝/羽管键琴用拨弦衰减谐波或 Karplus-Strong 变体；钢琴用衰减谐波；bass 圆润；鼓用噪声+正弦扫频；pad/choir 用柔和合奏/共振峰；管风琴/羽管键琴有亮度）。所有音色都得"能听"、不刺耳、无混叠（谐波数限制在 Nyquist 下）。
  - 旋律轨清晰靠前；伴奏/鼓/低音音量从属；轻混响/延迟（简单算法）、声像、淡入淡出、避免咔哒声；按段落能量缩放；支持 6/8 与任意 BPM；音高按 MIDI 号计算；和弦/多音轨叠加正确。
  - 60 秒歌曲渲染最好 < 10 秒（numpy 向量化；注意大数组内存；可按音符分块累加）。
  - 打击乐：`kind=="percussion"` 轨按 pitch 映射鼓件；`instrument_id` 为 `drum_kit`/`bodhran`/`frame_drum` 区分音色；timpani 按音高发声。
  - 写出后可自检：时长、峰值、非静音、无 NaN；测试里断言。
- **封面**：程序化生成也要有设计感：按曲风 palette + 主题场景做渐变/纹理/几何/星点/山峦/拱门/五线谱/圆环/胶片颗粒等；标题居中/排布；风格名英文小字；不要依赖网络图片。字体缺失要有回退。1024×1024 PNG。封面生成要快（<2s）。
- **score.md**：简谱要真能看懂：`1=D` 调号、拍号、速度；数字 1–7、`0` 休止、高低音点可用文字（如 `1'` 高音、`1,` 低音）、时值用下划线文字或"八分/四分"说明；至少给出主旋律按段的简谱表格（每小节一格）；音名版可选。实现不必完美排版，但要准确对应 lead 轨音符，并解释读法。
- **guide.md**：内容详实、步骤清晰、中文；出现"动机/乐句/曲式"等术语时用大白话解释；DAW 指南针对 BandLab（网页/手机，免费）与 GarageBand（库乐队，Apple），再给 LMMS/Cakewalk 备选；包含录音（手机/麦克风）、对齐小节、替换音色、调整平衡、混音小抄和导出设置。
- 所有 markdown 用 UTF-8、中文；不要引用不存在的链接。

## 6. Agent 运行时 + HTTP API（agent-backend）

### 6.1 工具（name + 参数；LLM function schema 同名同参）

所有工具通过统一 `ToolContext` 操作"当前工程"（新建时由 compose 产生；修改时载入已有 project_id）。工具返回统一结构：
```json
{"ok": true, "summary": "中文一句话", "data": {...}}
```
失败：`{"ok": false, "error": "中文错误", "data": {}}`。**工具内部负责调用 store 保存 project.json**；渲染/封面/打包写文件到工程目录。

| 工具 | 参数 | 说明 |
|---|---|---|
| `get_style_card` | `style_id` | 返回风格知识卡（去掉 `music` 内部字段；含 name/tagline/description/history/sound/rhythm/instruments_guide/focus_terms/caveat/sources/default_instruments/bpm_range/key/meter） |
| `compose_song` | `style_id`, `instruments[]`(可选), `mood`(可选), `duration_seconds`(可选), `complexity`(可选), `bpm`(可选), `title`(可选), `seed`(可选) | 生成草稿并设为当前工程；校验/修正由后续步骤完成；返回 project_id + 摘要（form/bpm/instruments/motif） |
| `validate_song` | 无 | 返回 `{issues:[...], passed: bool, errors:int, warnings:int}` |
| `revise_song` | `actions: [...]` | 应用 §4.4 动作；返回摘要；`fix_issues` 也走这里 |
| `render_preview` | 无 | 调用 audio.render_preview + write_midis + write_score；返回文件列表；同步写 project.json |
| `make_title_cover` | 无 | 确保 title_options / cover 字段；调用 audio.cover.generate_cover；返回标题备选+封面文件；同步写 project.json |
| `export_package` | 无 | 调用 audio.package.export_package；返回 zip 与文件清单；同步写 project.json |
| `get_music_terms` | `topic`(可选) | 返回 lexicon（全部或匹配术语），用于知识问答 |

新歌标准流程（本地规划器必须实现；LLM 系统提示词也要求）：
1. `compose_song`（草稿）
2. `validate_song` → 若有 issues（warning/error）→ `revise_song([{"type":"fix_issues"}])` → `validate_song` 再查（最多 2 轮；若仍有 error → `revise_song([{"type":"regenerate_all"}])` 再 validate fix）
3. `render_preview`
4. `make_title_cover`
5. `export_package`
6. 输出最终中文交付说明（作品亮点、使用方式、怎么继续改）。

修改流程：`load project` → 解析为 actions（LLM 或本地 intent）→ `revise_song(actions)` → validate → fix_issues → validate → render_preview → make_title_cover → export_package → 说明改了什么。
**注意**：如果用户只要求"更活泼/换乐器"等，`apply_revision` 会重生成对应音符；必须重新渲染、封面（标题/风格/情绪可能变）并重新打包。

修复语义：`validate_song` 返回的 issues 必须作为工具结果交给 LLM/本地规划器；本地规划器在 `revise_song fix_issues` 后再次 validate，trace 中展示 "发现 → 修正 → 通过"。

### 6.2 事件（供前端轮询展示；按发生顺序 append）

每个事件是 JSON dict，至少含 `type`；建议字段如下（前端按此渲染，可容忍缺失/未知字段）：
- `{"type":"plan","steps":[{"id":"understand","label":"理解你的想法"}, ...],"mode":"local"|"llm"}` —— 开场计划清单（中文步骤；可含 5–7 项）。
- `{"type":"narration","text":"..."}` —— 制作人第一人称的简短旁白/说明（final 之前的阶段性话术）。
- `{"type":"tool_start","tool":"compose_song","label":"作曲引擎","summary":"正在编织动机与乐句…","args":{...}}`
- `{"type":"tool_end","tool":"compose_song","ok":true,"label":"作曲引擎","summary":"初稿完成：24 小节 / 4/4 / 96 BPM","detail":{...}}`（detail 截断/摘要，不要塞巨量 notes）
- `{"type":"validation","ok":false,"issues":[{...}],"attempt":1}` 或 `{"type":"validation","ok":true,"issues":[],"attempt":2}`；issues 为 validate 的完整列表。
- `{"type":"revision","summary":"把 B 段改得更活泼","actions":[...],"ok":true}` —— 用户修改被应用（可选）。
- `{"type":"warning","text":"大模型调用失败，已切换本地规划模式"}` 等。
- `{"type":"result","project_id":"...","message":"最终交付说明（中文，含亮点+下一步）"}` —— 成功结束。
- `{"type":"error","message":"中文错误"}` —— 失败结束（HTTP job 状态 error）。
- `{"type":"knowledge","answer":"...","message":"..."}` —— 纯知识问答可走 `result`（project_id 为 null，message 在 UI 里显示为回复）；为简化：知识问答最终也发 `result` with `project_id: null` + `message`，可带 `answer`。前端兼容。

前端轮询 `GET /api/jobs/<job_id>` 拿全部事件。**不需要 SSE**。

### 6.3 本地规划器（local_planner.py）行为

输入：`message`（用户自由文本）、`params`（来自表单的对象或 None）、`project_id`（None=新歌）、`store`、`emit`、`llm_config`(忽略)。
- 若 `project_id` 为空：
  - 判断知识问答：`message` 无生成/修改意图，且含"介绍/是什么/什么是/特点/讲讲/科普/乐器/风格/历史/为什么/怎么"等，可调用 knowledge/lexicon 回答 → `result(project_id=None, message=answer)`。
  - 否则新歌：合并 `params` 与从 `message` 解析的曲风/乐器/情绪词（例如 message 里出现"凯尔特/巴洛克/摇滚…"、"锡笛/小提琴/竖琴…"、时长"30秒/60秒/90秒"、"简单"）。缺 `style_id` 且无法解析 → 可默认 `celtic` 并在旁白说明（表单默认会传）；乐器缺省用风格 `default_instruments`；若乐器里没有 lead 能力乐器，自动加入风格 `default_instruments` 的 lead 并说明。调用标准流程。
  - 生成完成后，`result.message` 用中文总结：曲风、BPM/调式、曲式、动机说明、出现过的校验修正、文件清单、如何用 BandLab/库乐队继续做、可以怎么让它改（给 3 个修改命令示例）。要让人有正反馈、听得懂。
- 若 `project_id` 存在：修改流程。解析中文指令为 actions（`intent.py` 规则即可，需覆盖）：
  - "B 段/副歌/高潮 + 更活泼/更燃/更激烈/能量更高" → `set_energy` delta +0.12；"温柔/安静/收一点/舒缓" → delta −0.12；
  - "快一点/加快/更快/慢一点/慢一点/放慢" → `set_bpm`（±8，夹在 50–180）；
  - "加/加入/增加 + 乐器名" → `add_instrument`；
  - "去掉/删掉/不要/移除 + 乐器名" → `remove_instrument`；
  - "把 X 换成 Y" / "X 换成 Y" / "用 Y 代替 X" → `replace_instrument`（from=X,to=Y）；"主旋律/主奏 换成 Y" → `replace_lead`；
  - "重新生成/重做/再来一遍 + [段名/整首]" → `regenerate_section` 或 `regenerate_all`；"换一种感觉/全部重来" → regenerate_all；"换一个标题/改名" → `new_title` 或 `set_title`（若给了引号/书名号内文字）；
  - "改成简单/标准" → `set_complexity`；"情绪/氛围 改成 X" → `set_mood`；"标题改成 X" → `set_title`；
  - 一条指令可含多个 action（如"B 段更活泼，加一把小提琴"）；无法解析 → 回复友好提示与支持的修改示例（不要报错崩溃）。
  - 重新渲染/封面/打包后交付说明（改了什么、现在听感怎样、下一步建议）。
- 所有阶段 emit 对应事件；异常时 emit `error`（或友好 result）并确保 job 结束；不要无限循环。
- 本地规划器的"思考"通过 plan/narration/tool 事件可见，而不是隐藏思维链；旁白要像制作人，简短自然、不油腻。

### 6.4 LLM 模式

- 配置来源优先级：请求体 `llm`（前端设置，仅本次请求使用，**不落盘**）> 环境变量/.env（`MUSIC_AGENT_LLM_BASE_URL`、`MUSIC_AGENT_LLM_API_KEY`、`MUSIC_AGENT_LLM_MODEL`；兼容 `OPENAI_BASE_URL`、`OPENAI_API_KEY`、`OPENAI_MODEL`；默认 base_url=`https://api.openai.com/v1`，model=`gpt-4o-mini`）。`base_url` 末尾 `/` 去掉；请求 `{base_url}/chat/completions`。
- 用标准库 `urllib.request` POST JSON；header `Authorization: Bearer <key>`、`Content-Type: application/json`；支持 `tools`（OpenAI function schema）、`tool_choice:"auto"`、`messages`；超时 60s。解析 `choices[0].message`（`content` 与 `tool_calls`，`arguments` 为 JSON 字符串，需容错）。错误信息中**不得包含 API Key**。
- 系统提示词（`prompts.py`）要求：
  - 身份：谱梦师 MuseSmith 的制作人 Agent；中文、简洁、温暖；目标是把用户想法变成"单曲制作包"。
  - 工具使用规则：必须用工具完成作曲/校验/渲染/封面/打包；不得自己编造音符、文件或结果；新歌按 §6.1 流程；需要时按 validate 结果调用 `revise_song({"actions":[{"type":"fix_issues"}]})` 并重新 validate；只有 `export_package` 成功后才算交付；修改既有工程时只调用必要的 revise 动作，然后重新校验/渲染/封面/打包。
  - 用户界面已选参数会附在 user 消息里；尊重用户选择；若乐器不合法/缺 lead，调整并说明；知识问答可直接回答，涉及具体风格时用 `get_style_card`/`get_music_terms`。
  - 最终回答：中文交付说明（亮点、使用方法、可继续怎么改），不复述整个 JSON。
  - 提供全部可用曲风 id、名称、可用乐器 id/名称与能力、工具说明，减少无效调用。
  - 修改时向模型提供当前工程摘要（标题/风格/乐器/BPM/曲式/各段energy/已选轨道/最近校验），不要塞完整 notes。
- 运行：最多 12 轮工具调用；每轮把 tool_calls 逐个执行，结果以 `role:"tool"` 回填。执行工具时 emit 与本地模式相同的 `tool_start`/`tool_end`/`validation` 事件。最终 content emit `narration`/`result`。
- **护栏/兜底**：模型若在已有工程（新歌或修改）时提前停下而未完成必要步骤，运行时自动补齐（validate→fix→render→make_title_cover→export）并 emit 相应事件/`warning`，绝不返回"成功"但缺少文件的结果；模型若未创建任何工程（纯知识问答）则直接返回其文本；LLM 调用失败：emit `warning("大模型接口调用失败：… 已切换本地规划模式")` 后回退本地规划器完成（不暴露 Key）；知识问答失败则返回错误/友好提示。LLM 产生的无效工具参数 → 把错误 JSON 作为工具结果回给模型/本地修复。
- 回复中如果 LLM 想"直接改音符"——不允许；只能通过工具 actions。

### 6.5 持久化（store.py）

工程目录：`<runtime>/projects/<project_id>/`；runtime 默认 `<repo>/runtime`（可用 `config.RUNTIME_DIR`，测试可传自定义 root 或 `MUSIC_AGENT_RUNTIME` 环境变量）。文件：`project.json`（当前状态）+ 输出文件（由 audio 写）。
- `ProjectStore(root: str | Path)`：`save(project)`（原子写）、`load(project_id)->dict`、`exists(id)`、`list()->list[summary]`、`dir(id)->Path`、`delete(id)`（可选）、`new_project_id()`。
- summary 字段：`{"id","title","style_id","style_name","bpm","mood","created_at","updated_at","revision_count","cover_url","preview_url","instrument_names":[...],"duration_seconds"}`；按 updated_at 倒序。
- 初始 `project.updated_at` 更新；`project.json` 与 audio 输出目录一致。

### 6.6 HTTP API（server.py；标准库 `ThreadingHTTPServer`）

所有 JSON UTF-8；错误 JSON `{"ok":false,"error":"中文"}` 并给合理状态码。静态文件：
- `GET /` → `web/index.html`；`GET /static/<name>` → `web/` 下文件（防目录穿越；MIME 正确）。`GET /favicon.ico` 可 204 或内联 SVG。
- `GET /api/health` → `{"ok":true,"version":"1.0.0","app":"谱梦师 MuseSmith"}`
- `GET /api/bootstrap` → `{"styles":[风格卡（含除 music 外全部展示字段或完整卡均可）],"instruments":[乐器列表],"lexicon":{...},"config":{"llm_configured":bool,"base_url":..., "model":..., "mode":"llm"|"local"}}`；**不要返回 API Key**。`llm_configured` 依据环境变量/.env。
- `GET /api/config` → 同上 config。
- `POST /api/config/test` 体 `{"base_url","api_key","model"}` → 用 LLM 客户端发一条极短请求，`{"ok":true,"message":"连接成功：<model>"}` 或 `{"ok":false,"error":"..."}`；不写日志泄露 Key；超时 20s。
- `POST /api/agent/run` 体：`{"message": str, "params": {...}|null, "project_id": str|null, "llm": {"base_url","api_key","model"}|null}` → 校验必要字段后创建 job，返回 `{"ok":true,"job_id":"..."}`（HTTP 202/200）。同一时间允许多 job；job 列表保存在内存（重启丢失没关系，工程在磁盘）。
- `GET /api/jobs/<job_id>` → `{"ok":true,"job_id":"...","status":"running"|"done"|"error","events":[...],"result":{"project_id":..., "message":...}|null,"error":...|null,"created_at":...}`；前端每 ~250ms 轮询到 done/error。
- `GET /api/projects` → `{"ok":true,"projects":[summary,...]}`
- `GET /api/projects/<id>` → `{"ok":true,"project":{...},"files":[{"path","label","url","size"}],"zip_url":"/api/projects/<id>/package.zip","guide":"<guide.md 文本>","score":"<score.md 文本>"}`；project 可含 notes（前端可忽略）；若缺文件 files 只列出存在的。
- `GET /files/<id>/<relpath>` → 服务工程目录文件（白名单/防穿越）：preview.wav（inline）、cover.png（inline）、*.mid（attachment?）、*.md/txt（text/plain; charset=utf-8）。支持 `?download=1` 作为 attachment。404 JSON/文本。
- `GET /api/projects/<id>/package.zip` → 若存在直接返回（`application/zip`，`Content-Disposition: attachment; filename="<id>.zip"` 或 `musicsmith-<title>.zip`——确保可下载；中文名用 ASCII 安全回退）；不存在 404。
- 可选 `DELETE /api/projects/<id>`（清理作品集；前端可不做）。
- `app.py`：参数 `--port`（默认 8420）、`--host`（默认 127.0.0.1）、`--no-open`、`--runtime`(可选)；启动后打印可点击的本地 URL；默认尝试 `webbrowser.open`（除非 `--no-open` 或环境 `MUSIC_AGENT_NO_OPEN=1`；测试时用 `--no-open`）。`cli.py` 支持：`python cli.py "目标"` 生成；`--style --instruments --mood --duration --out`；`--revision "B段更活泼" --project <dir>`（可选，尽量实现）。生成示例/测试可用。
- 日志简洁（stdout），不打印 API Key/Authorization。并发：store 操作加锁或原子写；job 线程异常必须捕获并置 error。
- 监听地址/端口冲突时给出清晰中文错误。

## 7. 前端（web/，frontend）

无构建、无 CDN、无外部字体/图片；原生 ES6+；中文界面。视觉方向：**温暖、有唱片封套/编辑排版感的音乐工作室**（避免通用紫蓝 AI 渐变）。参考设计语言：奶油纸感底色、墨绿/炭黑主色、陶土橙点缀；标题用衬线中文（font stack 带 "Songti SC","STSong","SimSun",Georgia）；正文用系统黑体（"PingFang SC","Microsoft YaHei",...）；曲风色板来自 style.palette；细节：细线、编号、留白、圆角适度、唱片/波形/五线谱 SVG 装饰。整体要像一个完整产品，不是 demo 拼盘。

- 顶部：品牌（谱梦师 MuseSmith + 小标 "AI 编曲制作陪练"），导航标签（制作台 / 风格图鉴 / 音乐小课堂 / 作品集），模式徽标（本地规划模式 / 大模型模式），设置按钮（齿轮）。
- **制作台**（默认）：
  - 初始欢迎态：大标题一句话（如"把一句想法，做成一首属于你的歌"）、作品示例/说明、4 个示例灵感卡片（点击自动填表并直接运行）：雨夜凯尔特、巴洛克、古埃及、动感摇滚；清楚说明 3 步：选风格和乐器 → Agent 作曲试听 → 下载制作包去 DAW 做自己的版本。
  - 左侧"创作设定"面板：曲风选择（8 个色卡/卡片，选中展开短知识：tagline、description、BPM/调式/代表乐器、注意点）；乐器 chips（当前风格可用乐器，初始选中 style.default_instruments；显示角色 emoji/名称；至少 1 个、建议 1–5 个；显示提示"含主旋律乐器"）；情绪输入（默认占位 + style.mood_words 快选 chips）；时长分段（30/45/60/90 秒）；复杂度（简单/标准）；主按钮"生成我的歌 →"；生成中禁用 + loading 状态。表单选择变化要实时更新（换风格时重置乐器为该风格默认，保留情绪文本）。
  - 右侧"制作台"：运行后展示事件流（时间线）：计划清单（来自 plan）、旁白、工具卡片（label + 状态点 + summary；可展开 args/detail；校验卡片显示 issue 列表、成功/修正后的状态）、修改记录；运行中显示"制作人正在…"进度状态；自动滚动到底部。
  - 结果"作品卡"：封面（fetch 或 /files 路径）、标题（可换）、meta（曲风/情绪/BPM/调式/拍号/时长/乐器）、**音频播放器**（原生 audio 或自绘；必须能播放、显示时长、有 loading/错误提示）、操作按钮：下载完整制作包（zip）、"继续修改"输入框（发送 revision，带快捷 chips：B 段更活泼 / 节奏快一点 / 加一把小提琴 / 换成小提琴主奏 / 重新生成 B 段 / 换一个标题）、"再做一首"（保留或重置表单）；结果区 tabs：制作包（文件列表带下载链接、大小）、制作指南（渲染 guide.md 文本，简单 markdown 转 HTML 或 pre-wrap 可读排版）、简谱与和弦（score.md）、封面与标题（标题备选可点击换标题 → 触发修改指令 "标题改成…” 或直接展示 title_options + cover 提示词 + Suno 提示词）。文件下载按钮用 `/files/<id>/<path>?download=1`；zip 用 `/api/projects/<id>/package.zip`。
  - 修改操作时复用事件流，完成后刷新结果；失败有 toast/错误面板；保留旧结果。
  - 刷新页面后可从"作品集"恢复作品；作品集卡片显示封面、标题、曲风、BPM、时间，点击载入制作台。
  - API 模式：`/api/bootstrap` 取风格/乐器/词典/配置；`/api/agent/run` 发起；轮询 `/api/jobs/<id>`（250ms）；`/api/projects/<id>` 取详情。llm 设置从 localStorage 读取；发送 run 时带 `llm`（如有）；未设置则不传。若后端 `llm_configured` 或本地设置存在，顶部显示"大模型模式"，否则"本地规划模式"（并在设置里提示可启用）。
  - 知识问答：底部/顶部的一个自由输入？简化：制作台下方或主区域内提供"问制作人"小输入（调用 `/api/agent/run`，无 params/project_id、message=问题），结果消息显示在事件流中。可选但建议；如果不做独立输入，至少"风格图鉴/音乐小课堂"已覆盖知识介绍。
  - 设置弹窗：说明两种模式；Preset 按钮（OpenAI、DeepSeek、通义千问、智谱 +「自定义（OpenAI 兼容）」——可只给 base_url/model 预填；Key 由用户填；GitHub Models 已于 2026 年退役，不保留其预设）；字段 base_url / model / api_key（password，可显示切换）；"测试连接"（POST /api/config/test，展示结果）；"保存设置"→localStorage；"清除"；明确提示：Key 只保存在本机浏览器并随本次请求发给本机后端，不会写入仓库/工程文件。保存后刷新模式徽标。
  - 风格图鉴：8 张曲风大卡（palette 头图/装饰、名称中英文、tagline、description、history、sound、rhythm、instruments_guide、focus_terms、caveat、sources、BPM/调式/代表乐器），每张有"用这个曲风创作"按钮（切到制作台、选中风格+默认乐器）。内容来自 bootstrap.styles。
  - 音乐小课堂：lexicon.intro、词条网格（name/name_en/plain/example/in_this_app）、音乐地图 families。排版易读。
  - 响应式：≥1200 舒适两栏；945px 宽（用户屏幕）仍要完整可用（左栏约 300px + 右栏；或合理自适应）；<860px 单栏堆叠；导航在窄屏可换行。无横向溢出。
  - 空/加载/错误状态、键盘可用、aria-label、按钮 hover/active/focus 可见；toast 反馈；确认可下载。
  - 前端可在后端未就绪时用 mock 数据自测，但最终必须对接真实 API。

## 8. 测试与验收

- 各模块提供 **stdlib `unittest`** 测试（环境未装 pytest；用 `$PY -m unittest discover -s tests -v` 运行）。测试类继承 `unittest.TestCase`，不要依赖 pytest fixture/插件（CI 也用 unittest）。
- 单元测试最低覆盖：
  - music：8 风格 compose 成功且 `validate` 在 fix 后为空；时长偏差 ≤28%；不变量（form/notes/section/chords/scale/range）；确定性；draft 模式产生 warning 且 fix 后清空；每个乐器/风格默认编制；revise 各动作（set_bpm、set_energy 只改目标段、add/remove/replace/replace_lead、set_mood、set_title/new_title、set_complexity、regenerate_*）；fix_issues 对注入错误有效；知识数据完整性与 8 风格字段。
  - audio：WAV 时长/峰值/RMS/无 NaN；MIDI 文件头/轨道数/基本事件；封面 PNG 尺寸；score/guide 含关键内容；zip 完整；不同风格生成差异（至少和声/节奏/音色不雷同）。
  - agent：本地新歌流程事件顺序与产物；修改流程；知识问答；校验失败→修复事件；LLM 循环用 fake LLM/本地 mock server（工具调用解析、工具执行、兜底、失败回退）；intent 解析覆盖主要中文指令。
  - server：e2e HTTP（启动临时端口/临时 runtime）：bootstrap、run→poll→project 详情→文件→zip；`/api/config/test` 可跳过联网。测试不得依赖外网。
  - 前端：至少 `node --check web/app.js`；lead 用 Playwright 做浏览器验证。
- 性能：本地新歌端到端（含 60s 渲染）≤ ~20s（目标 < 10s）；实际在用户机器测。
- 不要提交 API Key；不要提交 `runtime/` 大文件；示例体积控制（`examples/` 放 1–2 个，wav 可保留但注意总量 < 25MB）。
- 每个 teammate 完成后给 lead 发消息：完成内容、测试命令与结果、遗留/风险点。

## 9. 验收清单（Lead 用）

1. `$PY -m unittest discover -s tests -v` 全绿（或仓库根目录 `python -m unittest discover -s tests`）。
2. `$PY app.py --port 8420 --no-open` 启动；`/api/health` OK。
3. 浏览器（Playwright）完整走通：选凯尔特→生成→trace 出现计划/校验/修正/渲染/封面/打包→试听可播→下载 zip 完整→修改"B 段更活泼，加一把小提琴"→重新生成→封面/标题→作品集；8 个风格各跑一遍接口层。
4. 检查音频/封面/指南/简谱质量；检查 UI 在 945px 视觉。
5. README/设计文档/评估文档/示例/CI/`.env.example`/LICENSE 齐备。
6. 本地模式默认可用；配置 mock LLM 测试大模型模式；文档说明如何配置真实 API。
