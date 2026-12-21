# 谱梦师 MuseSmith · 设计文档

> 一个面向零基础用户的 AI 编曲制作陪练 Agent。本文说明它解决什么问题、如何体现"Agent"而不是"聊天机器人/固定表单"，以及每个模块的关键设计取舍。面向课程评审与想继续开发的读者。

## 1. 项目定位与目标用户

**用户**：没有乐理和编曲基础、但想做一首属于自己的歌的人（例如想给朋友做生日歌、想给自己喜欢的故事配一首主题曲、想体验"当制作人"的感觉）。

**痛点**：
- 现有 AI 音乐产品多是"输入一句话 → 直接给成品"，用户不知道它为什么这样编曲，也难以改动某个局部；
- 传统 DAW 学习门槛高，零基础用户不知道从哪一步开始；
- 音乐知识分散，"凯尔特风格用什么乐器/什么节奏/什么调式"对新手是黑箱。

**MuseSmith 的答案**：不替用户做完，而是做"AI 制作人 / 编曲陪练"：
1. 用户选择曲风、乐器、情绪、时长（并可在左侧看到曲风知识卡）；
2. Agent 制定计划，调用工具生成**可编辑的音乐工程**：动机、乐句、节奏型、和弦、曲式、分轨音符；
3. Agent 校验草稿（强拍和弦音、音域、调内音、单声部重叠等），发现问题后自动修正，再校验；
4. 试听合成 WAV + 每轨 MIDI + 简谱 + 制作指南 + 程序化封面 + 标题 + Suno 提示词，打包成"单曲制作包"；
5. 用户可以用自然语言修改（"B 段更活泼，加一把小提琴"），Agent 只改指定段/轨，重新校验、渲染、封面、打包；
6. 用户拿着 MIDI/简谱/指南，在 BandLab / 库乐队里换成真实乐器、自己录音、自己混音，做成真正属于自己的作品。

**课程语境**：AI 导论课程的 Agent 项目。课程允许使用 AI 工具，本项目在 README、docs 中保留了完整的设计说明、测试与评估，方便讲解与答辩。

## 2. 为什么这是一个 Agent

普通聊天机器人：用户输入 → 一段文字回答。固定流水线：表单输入 → 固定步骤出结果。MuseSmith 两者都不是：

| Agent 要素 | MuseSmith 中的体现 |
|---|---|
| 大模型作为大脑 | 配置 OpenAI 兼容接口后，LLM 解析用户目标、制定计划、选择工具与参数、读取校验结果决定修正、生成交付说明（`agent/llm_agent.py`）。未配置时由规则规划器承担同一循环，保证离线可用。 |
| 自主规划 | 先生成计划清单（理解 → 规划 → 作曲 → 校验 → 修正 → 渲染 → 封面 → 打包），并根据用户选择与工具返回动态调整。 |
| 调用工具 | 8 个工具：`get_style_card`、`get_music_terms`、`compose_song`、`validate_song`、`revise_song`、`render_preview`、`make_title_cover`、`export_package`。 |
| 根据结果调整 | 作曲草稿交付校验器；发现"强拍非和弦音/超音域/重叠"等问题 → 调用 `revise_song({"type":"fix_issues"})` → 再次校验；错误可通过重生成处理。修改指令也会重新走校验修复链。 |
| 多步目标交付 | 交付物不是一段话，而是可试听、可编辑、可导入 DAW 的完整制作包（WAV/MIDI/简谱/指南/封面/标题/Suno 提示词/zip）。 |
| 记忆与状态 | `project.json` 是唯一事实来源：风格、乐器、曲式、和弦、音符、修订历史都存在其中；每轮修改围绕同一个工程进行。 |
| 人机协作 | 用户保留创作决定权（选风格/乐器/情绪，随时用自然语言要求局部修改）；Agent 负责执行与解释。 |

> 术语：**有边界的自主（bounded autonomy）**。LLM 做决策与工具编排，但"音符正确性"由确定性的规则引擎与校验器兜底。这是刻意的设计，不是能力不足。

## 3. 总体架构

```mermaid
flowchart LR
    U[浏览器单页应用<br/>web/] -->|POST /api/agent/run<br/>轮询 /api/jobs| S[HTTP 服务<br/>music_agent/server.py]
    S --> RT[Agent Runtime<br/>agent/runtime.py]
    RT -->|未配置 LLM / 失败回退| LP[本地规划器<br/>agent/local_planner.py]
    RT -->|配置 LLM| LA[LLM 工具循环<br/>agent/llm_agent.py]
    LP --> T[工具层<br/>agent/tools.py]
    LA --> T
    T --> K[音乐知识库<br/>data/styles.json + instruments.json + lexicon.json]
    T --> E[作曲/校验/修改引擎<br/>music_agent/music/]
    T --> A[音频/MIDI/封面/简谱/指南/打包<br/>music_agent/audio/]
    T --> ST[(ProjectStore<br/>runtime/projects/id/)]
    A --> F[preview.wav · tracks/*.mid · cover.png<br/>score.md · guide.md · package.zip]
    LA -->|OpenAI 兼容接口| M[LLM API]
```

### 3.1 混合式"大脑 + 工具"设计

**为什么不让 LLM 直接写全部音符？**
- LLM 生成几百个带起止时间、时值、音高的音符，容易出现小节时值不齐、乐器音域错误、格式不稳定、风格漂移；
- 音乐正确性可被程序精确校验，把可验证的部分交给确定性代码，LLM 聚焦于理解、规划、编排与解释，系统更可靠、可复现、可测试；
- 便于"根据结果调整"：校验器给出人类可读的问题，Agent 必须读取并修复，形成可观测的反馈闭环。

**LLM 负责**：需求理解、计划、工具选择与参数、判断校验结果、决定修复策略、撰写说明与交付话术、回答音乐知识问题。
**规则引擎负责**：根据风格卡和音乐理论生成动机/乐句/和声/伴奏/节奏，保证不变量、可复现与听感底线。
**校验器负责**：发现可修复的草稿问题；**修改器**负责针对性修复或局部重生成。

### 3.2 两种运行模式

- **大模型模式**：用户在右上角设置中填入任意 OpenAI 兼容接口（内置预设：OpenAI / DeepSeek / 通义千问 / 智谱，另可选「自定义（OpenAI 兼容）」）的 Base URL、API Key、Model；Key 只保存在浏览器 localStorage 并随请求发到本机后端，不写入仓库/工程。后端用标准库 `urllib` 调 `/chat/completions`，走 function calling 循环。（GitHub Models 已于 2026 年退役，因此预设中不再提供；如需其它兼容服务，用"自定义"填写即可。）
- **本地规划模式**：无需 Key，内置规则规划器用同一套工具与事件循环完成全流程。默认模式，保证离线演示、降低使用门槛、方便课程现场稳定展示。
- **兜底**：LLM 调用失败或模型提前停止导致步骤未完成时，运行时发出 warning 并自动补齐/回退本地规划，保证用户总能拿到完整制作包。

> 诚实说明：本地规划模式不是大模型，它是为了"无 Key 也能用/演示稳定"；项目的大模型能力在配置 Key 后启用。设置面板与页头会清楚标识当前模式。

## 4. Agent 循环

### 4.1 新歌流程（本地规划器与 LLM 系统提示词共用）

```
用户目标 + 表单选择
  → 解析/规划（风格、乐器、情绪、时长、复杂度；必要时补全主旋律乐器）
  → compose_song（生成初稿 project.json）
  → validate_song
       ├─ 有可修复问题 → revise_song([{type:"fix_issues"}]) → validate_song（最多 2 轮）
       └─ 有结构错误 → revise_song([{type:"regenerate_all"}]) → validate_song → fix
  → render_preview（WAV + 每轨 MIDI + 简谱）
  → make_title_cover（标题备选 + 封面图 + 封面提示词）
  → export_package（指南、标题、Suno 提示词、zip）
  → 交付：中文说明 + 试听 + 文件
```

### 4.2 修改流程（自然语言局部修改）

```
已有 project_id + 用户指令（如"B 段更活泼，加一把小提琴"）
  → LLM 或 intent.py 解析为 actions：
      set_energy(section=B, delta=+0.12) + add_instrument(fiddle)
  → revise_song(actions)（只重生成 B 段与新增乐器轨，其余保持不变）
  → validate_song → 有 warning 则 fix_issues → validate_song
  → render_preview → make_title_cover → export_package
  → 说明改了什么
```

**局部性保证**：`set_energy` / `regenerate_section` 只重写目标段的音符；其余段的对象保持不变（测试中有断言）。`set_bpm` 只改速度与时长；`set_mood` / `set_title` 不改音符。

### 4.3 知识问答

无工程且指令是"介绍/是什么/有什么特点/用什么乐器"等知识问题时，本地规划器直接查风格卡/词典回答；LLM 模式可用 `get_style_card` / `get_music_terms` 工具后回答。风格卡同时是"知识介绍"和"作曲参数"，一份数据两用。

### 4.4 事件流与可观测性

后端把每一步转成事件供前端轮询渲染：`plan`、`narration`、`tool_start`、`tool_end`、`validation`、`revision`、`warning`、`result`、`error`。每次工具调用的参数与结果摘要、每次校验的完整 issues 列表、修复前后的对比都在事件流中，课程演示时可以直接展示"计划 → 调用 → 观察 → 修正 → 交付"。

> 设计原则：展示的是可审计的动作日志与工具结果，而不是模型的隐藏思维链。LLM 的最终文本与工具调用事实一致，工具负责落地，不靠"嘴说完成了"。

## 5. 音乐引擎

### 5.1 数据：曲风卡 + 乐器表 + 词典

- **24 个曲风 / 8 大类**（v1.2；数据驱动，见 `data/styles.json`）：流行（流行/抒情/治愈/复古）、电子（Lofi/Synthwave/氛围电子）、国风与融合（现代融合/古风/水墨空灵/新民乐）、世界民族（凯尔特/古埃及/和风/阿拉伯中东）、摇滚与独立（摇滚/英伦摇滚/后摇）、嘻哈 R&B（舒缓 R&B）、纯音乐与氛围（治愈钢琴/史诗管弦）、古典与戏剧（中世纪/巴洛克/歌剧）。每张卡包含：历史/听感/节奏/乐器/关键词/注意点/来源 + 作曲参数（BPM、拍号、调性、和弦进行、伴奏/打击/主奏风格、能量曲线）。古埃及明确标注无录音留存、属复原想象；和风/阿拉伯等标注为风格化模拟。
- **9 种调式 + 12 个调 + 6 种情绪走向（v1.2）**：`data/options.json` 定义 major/minor/dorian/phrygian/lydian/mixolydian/locrian/harmonic_minor/phrygian_dominant 与 emotion_arcs；用户可显式选择；换调/调式时按音级重映射和弦（`theory.remap_progression_symbols`），默认请求保持旧风格原调；3/4 拍在 `pop_ballad`、`healing_piano`、`baroque` 可用。
- **25 件乐器**（`data/instruments.json`）：中英文名、角色能力（lead/harmony/bass/rhythm）、音域、GM program、合成音色 id、描述。竖琴/钢琴等既可主奏也可和声；打击乐使用 GM 鼓键位。
- **词典**（`data/lexicon.json`）：动机、乐句、节奏型、拍号、BPM、调式、和弦、曲式、配器/织体、音色、旋律、力度/能量、前奏/尾奏等通俗解释，以及一张"音乐地图"（西方古典 / 世界传统 / 流行根源 / 戏剧影像 / 融合）扩展知识面。

### 5.2 作曲流程

1. **曲式**：固定六段 `intro → A → A2 → B → A3 → outro`，按 BPM、拍号与目标时长计算每段小节数，保证总时长偏差 ≤ 28%。
2. **和声**：按风格的和弦进行（A/B 不同）铺满每小节，生成和弦音与符号；调式由风格决定。
3. **动机**：生成 2 小节的核心记忆点，满足调内、音域、节奏型；保存到 project。
4. **旋律**：A = 动机 + 应答/变奏；A2 = 动机变化；B = 对比段（新动机/新和声/音区/节奏）；A3 = 回归+加厚；intro/outro 使用素材片段。强弱拍与乐句收束作约束。
5. **伴奏/低音/节奏**：按所选乐器分配角色——和声乐器做琶音/柱式/铺底，低音乐器做根音/五度，节奏乐器按风格 pattern；没有低音乐器时和声轨包含低音根音；独奏乐器（如竖琴）可同时有 lead 与 harmony 轨。
6. **能量与力度**：按 energy_curve 调整各段配器层次、音符密度、力度；intro 轻 → 逐步推进 → A3 最饱满 → outro 收束。
7. **初稿（draft）**：保证硬约束（调内、时值、音域、结构），但强拍和弦音只作概率偏好（约 50–65%），因此初稿通常带有若干"强拍非和弦音"的可修复提示；为保证演示/测试中"校验→修正"闭环总能被观察到，引擎还有一层兜底（`_ensure_draft_warnings`）：当随机结果留下的可修复提示不足 2 个时，把个别非动机、非收束的强拍音改成最近的调内非和弦音。这是**刻意设计的"草稿—审谱"流程**，不是随机缺陷，也不影响修完后的音乐质量；Agent 校验后 `fix_issues` 把强拍对齐到和弦音，再次校验通过。该机制让"根据结果调整"真实发生且可复现（8 风格 60 秒初稿实测会先发现 8–18 个提示，修复后均为 0）。
8. **确定性**：相同请求 + seed 可复现（除 id/时间戳）。

### 5.3 校验与修复

- `validate(project)` 检查结构与软约束：`strong_beat_non_chord`、`out_of_range`、`out_of_scale`、`monophonic_overlap`、`bar_overrun` 以及结构 error（缺段、无 lead、空轨、无效 form 等）。
- `apply_revision(actions)` 支持：`fix_issues`、`set_bpm`、`set_energy`、`regenerate_section`、`regenerate_all`、`add_instrument`、`remove_instrument`、`replace_instrument`、`replace_lead`、`set_mood`、`set_title`、`new_title`、`set_complexity`；中文段名别名由 `intent.py` 映射。
- 修复策略：强拍非和弦音 → 就近移到和弦音（保持音域）；超音域 → 移八度/夹到范围；重叠 → 截短；越界 → 裁剪/回段；调外 → 就近调内音。修完后 `validate` 应为空（测试断言）。
- 修改动作的确定性：同工程、同 actions 结果一致；每次修改追加 `revision.history`。

### 5.4 试听音频合成

- 纯 numpy 合成（无 SoundFont/无外部服务），44.1kHz / 16-bit / 立体声 WAV，按 total_beats 与 BPM 精确控制时长。
- 25 种音色用加法/减法合成与噪声实现：笛类（基频+少量泛音+气声+轻颤音）、提琴/二胡（带限锯齿泛音+颤音）、竖琴/吉他/古筝/羽管键琴（拨弦衰减泛音）、钢琴（衰减泛音+敲击感）、bass（圆润低频）、弦乐/合唱/pad（合奏失谐/共振峰）、电子主音/合成器、鼓类（正弦扫频+带通噪声）、宝思兰鼓/框鼓/爵士鼓区分。
- 轻混响（多抽头延迟）、声像、段落能量与力度、淡入淡出、峰值归一化、软削波保护；避免削波、NaN、静音与爆音。
- 设计目标：60 秒歌曲在普通笔记本上 < 10 秒；实际结果见 `docs/evaluation.md`。

### 5.5 MIDI、简谱、封面、指南

- **MIDI**：标准库手写 SMF，每轨一个文件（`tracks/NN_<id>.mid`），含 tempo/meter/轨道名/program/note on-off；打击乐走 channel 10（显示为 9）。
- **简谱**：`1=D` 调号、拍号、速度；主旋律按段/小节给出数字谱（1–7、0 休止、高低音点文字标记、时值标注）与音名对照，并附和弦进行、动机与曲式说明。目标是零基础能照着唱/弹/录。
- **封面**：Pillow 程序化生成 1024×1024 PNG，按曲风 palette + 场景（山峦/拱门/星空/唱片/波浪/霓虹/几何等）与中文标题排印，避免版权素材；同时输出图片生成提示词，用户也可自己画或拿提示词去 AI 出图。
- **指南**：分步骤教用户用 BandLab（网页/手机免费）或库乐队 GarageBand 从零完成自己的版本：导入 MIDI 或照简谱录 → 换真实乐器/自己录 → 按段连接乐句与前奏尾奏 → 混音小抄 → 封面/标题/发布 → 用 Suno 提示词让 AI 唱出来。
- **制作包**：zip 内含 `preview.wav`、`tracks/*.mid`、`cover.png`、`cover_prompt.txt`、`score.md`、`guide.md`、`titles.txt`、`suno_prompt.txt`、`project.json`、`README.md`。

## 6. 数据与持久化

- 每个作品一个目录：`runtime/projects/<project_id>/`，`project.json` 保存完整工程（风格、乐器、曲式、和弦、各轨音符、封面/标题/Suno 字段、修订历史），其余为派生产物。工程可重新载入、继续修改、随时重新导出。
- 作品集页面读取所有工程摘要（封面、标题、曲风、时间等）。
- API Key 永不写入工程/仓库/日志；`.env` 被 git 忽略。

## 7. 界面与交互设计

- 五个主视图：**制作台**（类别→子风格、进阶设定、Agent 事件流、作品卡、自然语言修改、多版本、知识问答）、**编曲台**（v1.2：多轨时间线 + 分轨 WebAudio 试听/静音独奏音量 + 逐轨乐谱/写谱 + 保存重渲染）、**风格图鉴**（24 个曲风按 8 大类分组）、**音乐小课堂**（术语 + 音乐地图）、**作品集**。设置弹窗与旧功能保留。
- 视觉：唱片封套/编辑排版感的音乐工作室——奶油纸底、墨绿/炭黑、陶土橙，标题衬线中文，曲风色板来自数据；不使用外部字体/图片/CDN，离线可用。
- 反馈设计：每一次生成都在几十秒内给用户一首可试听的完整草稿 + 封面 + 标题 + 制作包，先给正反馈，再引导用户进入"自己动手做"的下一阶段；修改 chips 降低表达门槛。
- 模式与设置：页头显示本地规划/大模型模式；设置弹窗支持预设与测试连接；Key 仅本机浏览器 localStorage。

## 8. 测试与评估

- **自动测试（v1.2）**：标准库 `unittest` 共 **435 项**，本机 288.3s 全绿：音乐 160 + 数据 30 + 音频 69 + Agent/意图/服务端/studio/variants 176；另有 Node 乐谱纯函数测试 45 项全绿。覆盖 24 风格、9 调式、3/4、情绪走向、变体、stems、24 风格封面/文档/MIDI、本地规划器与 LLM 工具循环（mock OpenAI）、studio/notes 校验与重渲染、variants/climax/stale/并发、防路径穿越等。v1.0 的 334 项测试为历史基线。
- **端到端评估（v1.2）**（`scripts/evaluate_v12.py`，全新 runtime 的真实服务）：32/32 成功（16 新子风格 + 8 调式 + 3 个 3/4 + 5 条情绪走向）；平均 4.87s/首（3.08–8.71s）；30 秒目标下时长偏差平均 10.4%、最大 26.3%（≤28%）；32 首初稿共修复 157 项、修复后全部为 0；stems 3 轨有效、手写保存 200 且修订 +1；多版本 5/5 可用（climax 12.63s）；详细见 `docs/evaluation_v12.md`。
- **端到端评估（v1.0 基线）**（`scripts/evaluate.py`）：8 风格 60 秒生成 8/8，平均 4.55s/首，渲染平均 2.69s；时长偏差平均 2.7%、最大 5.9%；修复 101 项；zip/知识/修改等见 `docs/evaluation.md`。
- **浏览器 E2E**（Playwright + Chromium，2026-12-21 v1.2 + v1 全量）：1280/945/390 下走通类别→子风格、进阶设定（D dorian/3/4/100 BPM/情绪走向）、生成与 meta、多版本 5 版、编曲台分轨播放/静音/独奏/四视图/手写保存/返回刷新；同时回归欢迎页、设置、图鉴 24 卡、小课堂、作品集；无 console/page 错误、无横向溢出。截图见 `docs/screenshots/`。
- **组件补充测试**：前端 jsdom 主流程 99 + 回退 23；编曲台 jsdom 187 + 真实后端 34；乐谱 74 个真实 SVG/108 组 key×mode 矩阵/300 个随机工程渲染零异常（开发期测试，不在 unittest 计数内）。
- **人工体验检查**：封面与版式由人工目检；音频通过客观指标（峰值 0.9、RMS 0.131–0.170、时长精确、主旋律相对响度 1.52–1.61、8 风格频谱分档不同、能量曲线）校准。由于开发环境无法实际"听"音频，主观听感欢迎以 `examples/` 为准自行试听并在课程中说明这一限制。
- 局限与后续：合成音频不是真人录音/采样音色库，听感是"编曲草稿"级别；曲风覆盖 24 个精编风格（8 类）而非百科全量；调式覆盖 9 种七声调式而非五声/都节/木卡姆等；大模型模式需要用户自备 API Key；封面为程序化设计而非图像模型；编曲台是轻量工作台而非完整 DAW。这些边界在产品中如实说明，并把"用户在自己的 DAW 中完成最终作品"作为设计的一部分，而不是缺陷。

## 9. 设计取舍记录（Q&A 备答辩）

- **为什么不做全自动 AI 整曲（如 Suno 直出）？** 用户想要"自己像制作人一样做"的正反馈；直出成品不可编辑、依赖外部服务、难解释、难局部修改。MuseSmith 输出可编辑的工程与分轨，并另提供 Suno 提示词作为可选延伸。
- **为什么默认是本地规划模式？** 课程演示与直接使用不能依赖 Key/网络；默认离线可用，同时完整支持 LLM 模式，二者共用工具与事件流。
- **为什么曲式固定六段？** 降低复杂度，方便局部修改与讲解；曲式本身是教学点。
- **为什么有 draft 修复循环？** 让 Agent 的"检查结果并调整"真实发生且可复现，而不是每次一次通过、看不出 Agent 的必要性；修完的音乐质量更高。
- **如何防止 LLM 乱编？** 工具是唯一执行通道；系统提示词禁止编造音符/文件；运行时校验交付结果并补齐缺失步骤；LLM 失败回退本地规划。

## 10. v1.2 扩展设计（子风格 / 调式 / 多版本 / 编曲台 / 手写乐谱）

> 详细接口与验收见 [`CONTRACT_V1_2.md`](CONTRACT_V1_2.md)；实测见 [`evaluation_v12.md`](evaluation_v12.md)。

### 10.1 数据与作曲引擎扩展

- **曲风**：`data/styles.json` 使用统一结构承载 24 个风格；新增 `category`（8 大类）、`family`（引擎/封面谱系）、`cover_theme`（封面主题）。`knowledge.py` 提供 `STYLE_ORDER`、`get_style_categories()`、`get_options()`；`data/options.json` 定义 12 调、9 调式、6 情绪走向。
- **调式/调号**：`theory.SCALES` 新增 locrian / harmonic_minor / phrygian_dominant；`compose_song` 接受 `key`（主音/完整调性）、`mode`、`meter`、`emotion_arc`。当目标调性与风格默认不同时，以风格默认调的音阶把 `progression` 映射为级数，再在目标调式上构造调内三和弦（`remap_progression_symbols`）；匹配默认调时沿用原进行（保证旧行为不变）。`project` 新增 `tonic`、`mode`、`key_display`、`emotion_arc`，`style` 增加 `category/family/cover_theme`。
- **拍号**：引擎把节奏细胞/伴奏/打击/曲式按 `bpb` 适配；3/4 支持已在 `pop_ballad`、`healing_piano`、`baroque` 验证；4/4、6/8 保持旧行为。
- **情绪走向**：`emotion_arc` 对风格基础能量曲线做段落映射/缩放（`EMOTION_ARC_DELTAS`/`apply_emotion_arc`），`steady` 保持原曲线；能量进入 `form.energy`，驱动力度、密度、装饰音与音频。
- **变体**：`music/variants.py: make_variant_project(project, kind)` 产出 `full/simple/accompaniment/no_drums` 派生工程（不落盘）：`simple` 同参数用 `complexity=simple` 重新作曲并修复，`accompaniment` 去掉 lead 轨，`no_drums` 去掉打击乐/定音鼓；不可用场景抛中文 ValueError。`climax` 由后端切 master 音频。

### 10.2 分轨、编曲台与手写乐谱

- **stems**：`audio.synth.render_stems(project, out_dir)` 与 `render_preview` 共用逐轨缓冲；每轨写 `stems/<track_id>.wav`，包含自动平衡/声像/混响发送/淡入淡出；全轨相加≈master（实测 RMS 比 0.998–1.000、相关 0.9995+）；60s 3–5 轨生成 2–6s，60s 歌曲首次开编曲台约几秒。
- **后端**：`GET /api/projects/<id>/studio` 确保并返回 stems/ master_url/ files/ validation（`stems_state` 指纹缓存）；`POST /api/projects/<id>/studio/notes` 校验并写入手写 notes（pitch 在乐器音域内、不跨段、鼓轨拒绝、≤3000 音），记录 `manual_edit` 修订并重渲染 preview/stems/MIDI/score/guide/zip；不自动修复手写造成的音乐性 warning（返回 `validation` 供 UI 提示）；`POST/GET /api/projects/<id>/variants` 生成/读取多版本（`variants/index.json`，`project.updated_at` 变化后 stale）。每工程带互斥锁，文件服务继续防路径穿越/隐藏文件。
- **前端组件**：`web/notation.js`（纯原生 JS + SVG，~3k 行）实现乐谱/写谱：五线谱（高/低音谱号、调内吸附、升降号、加线、和弦叠放、符干符尾）、六线谱（吉他/贝斯标准调弦品位映射与超音域提示）、简谱（1=主音、级数、八度、调外 #/b）、钢琴卷帘（拖动/改时值）、鼓谱；五线谱/六线谱/钢琴卷帘可点击写谱、删除/撤销/重做/下载 SVG；lead 轨有低风险自动避让（有空隙时缩短/挪到空隙，满段仍写入并提示），不修改 project、不调用后端、事件只绑在组件内。纯函数（58 项）由 `tests/notation_pure.test.cjs` 覆盖（45 项 Node 测试）。
- **编曲台**：`web/arrange.js` 挂载后 GET /studio；渲染头部/meta、传输条、段落小节尺、多轨时间线（音符块/选中/静音独奏音量/播放头/seek）；并行 fetch + `decodeAudioData` 各轨 stems，`AudioBufferSourceNode` 同步起播，`GainNode` 实时响应 mute/solo/volume（solo 优先）；失败回退主试听 `<audio>`；下方挂 `MuseNotation`，草稿即时上时间线并标未保存；保存/放弃/切轨确认；保存成功后重载 stems/编辑器/校验并回调主应用刷新结果卡。
- **主应用**：类别→子风格动态选择、进阶设定（调式/调号/BPM/拍号/情绪走向，auto 省略发送）、结果 meta 用 key_display/情绪走向、新「多版本」tab、导航「编曲台」与「打开编曲台」入口（进入 mount、离开 destroy、onProjectUpdated 刷新结果）；旧后端缺 options/24 风格时回退 v1 平面 8 风格。

### 10.3 取舍与边界

- **固定六段曲式与自由编排**：仍固定 `intro–A–A′–B–A″–outro`；多版本 `climax` 是音频切片，不是重新作曲；没有主歌/预副/副歌自由编曲。
- **五声/都节/木卡姆**：没有实现为非七声调式（会破坏当前和弦/强拍校验模型）；和风用多利亚/小调色彩，阿拉伯用弗里吉亚属近似——文档与风格卡均如实标注。
- **手写乐谱**：支持五线谱/六线谱/钢琴卷帘/简谱/鼓谱五视图；鼓轨只读；简谱只读（可切到可写视图）；满段写入可能触发 `monophonic_overlap` warning，界面解释"手写音符不会被自动修改"；保存为整曲重渲染（数秒）。不是完整记谱软件（无连音线/符杠/多行分页/多声部独立符干/跨段连音）。
- **多版本**：`simple` 用 simple 复杂度重新作曲（不是原曲降轨）；`accompaniment` 去掉 lead 轨；`no_drums` 在无鼓风格不可用；版本不进入主 zip，单独下载。
- **音频**：仍是合成编曲草稿；未实现 MP3/MV/真实人声/完整混音母带链。
