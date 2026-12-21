# 谱梦师 MuseSmith

**把一句想法，做成一首属于你的歌。**

面向零基础用户的 AI 编曲制作陪练 Agent。你选曲风、乐器、情绪和时长（v1.2 起还可细选 24 个子风格、调式、调号、BPM、拍号、情绪走向），它像制作人一样**制定计划 → 调用工具 → 写初稿 → 自检 → 修正 → 渲染试听 → 设计封面 → 打包交付**，并支持用一句自然语言继续改歌（"B 段更活泼一点，加一把小提琴"）。最终交给你一个可试听、可导入 DAW、可继续做自己版本的「单曲制作包」；**v1.2 还新增了多版本生成，以及一个能逐轨试听、混音、看谱、直接手写乐谱的「编曲台」**。

> 人工智能导论课程 Agent 项目 · Python 3.10+ · 默认本地规划模式（无需 API Key / 无需联网）· 可选大模型模式 · MIT License

![制作台：从选曲风到作品卡](docs/screenshots/03-result.png)

> 完整截图见 [`docs/screenshots/`](docs/screenshots/)，示例作品见 [`examples/`](examples/)。

---

## 这是什么

| 普通聊天机器人 | 固定表单工具 | **谱梦师 MuseSmith** |
|---|---|---|
| 给一段文字回答 | 点一下出固定结果 | 有目标、计划、工具调用、根据校验结果修正、记忆与局部修改、多步交付 |
| 不能交付可编辑成果 | 不能根据反馈调整 | 交付可试听 WAV + 分轨 MIDI + 简谱 + 制作指南 + 封面 + 标题 + Suno 提示词 + zip；可用自然语言改歌 |
| — | — | 大模型可当"大脑"；不配置 Key 时用内置规则规划器走同一套循环，离线可用 |

**它不是"一句话生成完整成品歌"的 AI 音乐产品**，而是一位"AI 制作人 / 编曲陪练"：先给你一个马上能听的草稿、一份可编辑的乐谱数据和一张封面（正反馈），再手把手教你在 BandLab / 库乐队里换真实乐器、录音、混音，做成真正属于你的作品。

## 核心亮点

- **选得细、也选得简单**：**24 个曲风（8 大类：流行 / 电子 / 国风与融合 / 世界民族 / 摇滚与独立 / 嘻哈 R&B / 纯音乐氛围 / 古典戏剧）** × 25 件乐器 × 9 种调式（大小调 + 教会七调式延伸 + 和声小调 / 弗里吉亚属）× 12 个调 × 拍号（4/4、6/8；部分风格支持 3/4）× 6 种情绪走向（平稳推进 / 平淡→渐燃 / 安静→爆发 / 忧伤→释然 / 欢快→温柔收尾 / 热烈→平静）× 时长（30/45/60/90 秒）× 复杂度（简单/标准）。全部有"AI 自动"默认值。
- **真的能听、能改**：产出完整 `preview.wav` 试听 + 每轨 `.mid` + `score.md` 简谱；编辑工程后自动重新渲染、重画封面、重打包。
- **多版本一键生成**：同一首歌自动派生 **完整版 / 精简版 / 纯伴奏 / 无鼓版 / 高潮切片**（B 段到 A″ 段），逐版试听、下载 WAV 与分轨 MIDI；没有鼓的曲风会说明原因。
- **编曲台（新增）**：像音乐制作软件一样看到**每条乐器的音轨**（段落带、小节尺、音符块、播放头），用分轨 WAV + WebAudio 同步试听，支持**静音 / 独奏 / 音量**实时调节；点击轨道即可看该乐器的**五线谱 / 吉他六线谱（贝斯四线）/ 简谱 / 钢琴卷帘**（鼓轨显示鼓谱）。
- **乐谱可以自己写（新增）**：在五线谱空白处、六线谱空白处或钢琴卷帘上直接点击写音符；支持时值选择（十六分～全音符）、品位输入、选中/删除、拖动移动与改时值、撤销/重做、下载 SVG；保存后自动重渲染试听、分轨、MIDI、简谱、指南与 zip；手动写出的重叠/调外音会给出校验提示而不会被 AI 擅自改掉。
- **Agent 循环看得见**：计划清单 → 工具调用（参数/结果/耗时）→ 乐理校验（问题列表）→ 自动修正 → 复检通过 → 渲染 → 封面 → 打包；每一步都在界面的"制作过程"时间线里。
- **根据结果调整**：初稿会带有若干"强拍非和弦音"等可修复问题，Agent 读取校验结果调用 `fix_issues` 修复并重新校验；每个风格实测每首修复若干项（v1 评估共 101 项）。修改歌曲后也会重走校验。
- **局部修改**：如"B 段更活泼一点，加一把小提琴""节奏快一点""主旋律换成小提琴""换一个标题""情绪改成夏夜、微醺"；只改目标段/轨，其他段落的已有音符保持不变（测试覆盖）。
- **知识也在线**：24 张曲风知识卡 + 15 个音乐术语 + 一张世界音乐地图；「风格图鉴」「音乐小课堂」可随时翻，也可直接问制作人。
- **零基础友好**：约 45KB 的中文《制作指南》教你怎么用 BandLab / GarageBand 导入 MIDI、换音色、分段录音、混音导出；附 Suno 提示词包，想让 AI 唱出来也行。
- **两种大脑**：大模型模式（任意 OpenAI 兼容接口，自主规划 + function calling）与本地规划模式（默认，无需 Key；LLM 失败时自动回退并提示）。
- **可展示、可提交**：1280 / 945px / 390px 响应式界面、Mermaid 架构图、设计文档、演示脚本、自动测试、CI、示例作品一应俱全。

### v1.2 新界面一览

![v1.2 编曲台：多轨时间线与分轨试听](docs/screenshots/19-arrange-overview.png)

![编曲台乐谱：五线谱与手写编辑](docs/screenshots/14-arrange-staff.png)

| 多版本生成 | 编曲台 · 六线谱 / 简谱 / 钢琴卷帘 |
|---|---|
| ![多版本](docs/screenshots/13-versions.png) | ![六线谱](docs/screenshots/15-arrange-tab.png) |
| ![五线谱](docs/screenshots/14-arrange-staff.png) | ![钢琴卷帘](docs/screenshots/16-arrange-piano-roll.png) |
| ![简谱](docs/screenshots/17-arrange-jianpu.png) | ![945px 编曲台](docs/screenshots/18-arrange-945.png) |

## 快速开始

**环境**：Python 3.10+，Windows / macOS / Linux。依赖只有 `numpy` 与 `Pillow`（`pip install -r requirements.txt`）。本地规划模式完全离线可用。

### 方式 A：Windows 双击（推荐零基础）

1. 双击仓库根目录的 **`run.bat`**。
2. 它会寻找带 `numpy`/`Pillow` 的 Python（找不到时尝试本机 DSH 运行时，再找不到会提示 `pip install -r requirements.txt`）。
3. 服务启动后会自动打开 **http://127.0.0.1:8420/**。关闭黑窗口即停止服务；作品保存在 `runtime/projects/`，下次启动仍在「作品集」。

### 方式 B：命令行（所有系统）

```bash
cd music-agent
python -m pip install -r requirements.txt
python app.py                 # 默认 http://127.0.0.1:8420/，自动尝试打开浏览器
# 可选参数：--port 8420  --host 127.0.0.1  --no-open  --runtime ./runtime
```

打开 **http://127.0.0.1:8420/** 即可使用。

> 当前工作区（`D:\dsh\music-agent`）的 `runtime/projects/` 里已有 6 首作品可直接试听/继续改：v1 的 3 首示例（凯尔特《雨夜·锡笛》、现代融合《霓虹·潮汐》、古埃及《沙丘·尼罗河》，示例目录见 [`examples/`](examples/)）+ v1.2 的 3 首展示曲（古风《月下·古卷》、Lofi《深夜·夜行》、巴洛克 3/4 多利亚《清晨·赋格》）；打开「作品集」即可载入并进入编曲台。
>
> 如果端口被占用，换一个：`python app.py --port 8421 --no-open`。

### 不想用浏览器？命令行也能用

```bash
# 生成一首（自动打印过程/交付摘要；--out 会把制作包复制到指定目录）
python cli.py --style celtic --duration 60 --mood "雨夜、温暖、怀旧" --out examples/my-first-song

# 自然语言生成
python cli.py "做一首雨夜的凯尔特民谣，60 秒"

# 修改已有作品（--project 可以是工程目录，也可以是 runtime 里的作品 id）
python cli.py --revision "B 段更活泼一点，加一把小提琴" --project runtime/projects/<作品id>
```

## 启用大模型模式（可选）

默认是**本地规划模式**：无需 Key、无需联网，使用内置规则规划器，界面页头会显示「本地规划模式」。配置大模型后，模型会担任决策大脑：理解需求、制定计划、选择工具与参数、读取校验结果决定修复、撰写交付说明。

**方式一：网页右上角「设置」**（最方便）

1. 点齿轮图标 → 选择预设（OpenAI / DeepSeek / 通义千问 / 智谱）或「自定义（OpenAI 兼容）」。
2. 填 Base URL、Model、API Key → 点「测试连接」→ 保存。
3. 页头徽标变为「大模型模式」。之后发起生成/修改时会带上这份配置。

> Key 只保存在你本机浏览器的 `localStorage`，仅随本次请求发给本机后端（再由后端转发给对应模型服务），**不会写入仓库、工程文件或日志**。界面里也明确说明了这一点；「清除设置」可随时删除。
>
> GitHub Models 已于 2026 年退役，因此预设中不再提供；其它兼容服务用「自定义」填写即可。

**方式二：`.env` 文件**（适合长期配置 / 命令行）

```bash
cp .env.example .env
# 编辑 .env，取消对应注释并填入 Key / Base URL / Model
```

支持 `MUSIC_AGENT_LLM_*` 或 `OPENAI_*` 变量。详见 [`.env.example`](.env.example)。**不要提交 `.env`**（已在 `.gitignore`）。

**行为与兜底**：大模型模式与本地模式共用同一套工具与事件流；若接口失败、模型没有按要求完成步骤，运行时发出 `warning` 并自动补齐/回退本地规划模式，保证你仍能拿到完整制作包。工具层是唯一执行通道，模型不能直接改音符或伪造文件。

## 三分钟上手

1. **选类别、子风格**：在左侧「创作设定」先点 8 大类之一（如"国风与融合"），再点子风格（如"古风"或"现代融合"）；下方会弹出曲风知识卡。挑 1–5 件乐器、写一句心情（或点情绪快选）、选时长与复杂度。
2. **（可选）进阶设定**：展开「进阶设定」可自定义**调式**（大调/小调/多利亚/弗里吉亚/利底亚/混合利底亚/洛克里亚/和声小调/弗里吉亚属）、**调号主音**（C–B 12 个）、**速度 BPM**（自动或手动 50–180）、**拍号**（随风格可选 4/4、6/8、部分风格 3/4）和**情绪走向**（如"忧伤→释然"）；不选则跟随曲风默认。底部会预览"将生成什么"。
3. **点「生成我的歌」**：右侧"制作过程"实时出现计划、旁白、工具调用、校验问题与修正、渲染/封面/打包结果。
4. **听与看**：作品卡里播放试听、看封面与标题、切换「制作包 / 制作指南 / 简谱与和弦 / 封面与标题 / 多版本」标签；下载完整 `zip`。
5. **改**：在作品卡下方输入修改指令，或点快捷 chips：
   - `B 段更活泼`（提高该段能量：旋律/加花/伴奏/鼓点都重新编排）
   - `节奏快一点`（改 BPM，音符位置不变）
   - `加一把小提琴` / `把竖琴换成钢琴` / `主旋律换成小提琴`（配器；需是该风格可用乐器）
   - `重新生成 B 段` / `换一个标题` / `情绪改成夏夜、微醺`
   - 也可以多动作组合：`B 段更活泼一点，加一把小提琴`（只改 B 段与新增乐器，其余保持）
6. **多版本**：点开结果卡的「多版本」→「生成多版本」，得到完整版/精简版/纯伴奏/无鼓版/高潮切片五个版本，逐一试听并下载 WAV（附分轨 MIDI）。
7. **进编曲台**：点「打开编曲台」（或顶部导航「05 编曲台」）——看每条轨的音符块与段落；播放/暂停/拖动进度条；逐轨静音/独奏/调音量；点一条轨切到下方乐谱，切换「五线谱 / 六线谱 / 简谱 / 钢琴卷帘」（鼓轨为鼓谱）；直接点击写谱、选中删除、拖动移动；点「保存并重新合成」后，试听、分轨、MIDI、简谱、指南与 zip 都会刷新。
8. **问**：制作过程下方的「问制作人」可以问音乐知识（如"动机是什么？""古埃及音乐是真实还原吗？"），或点开「风格图鉴」「音乐小课堂」。
9. **做自己的版本**：下载 zip → 打开 `guide.md` → 用 BandLab（网页/手机免费）或库乐队 GarageBand 导入 `tracks/*.mid`、换真实音色/录自己的演奏、按指南混音导出。

### 作品集

每次生成/修改都会保存为独立工程（`runtime/projects/<id>/`）。「作品集」按最近修改倒序展示封面卡片，点任意一张即可载入继续修改/下载。数据全在本机，不上传云端。

## 制作包里有什么

| 文件 | 内容 |
|---|---|
| `preview.wav` | 44.1 kHz / 16-bit 立体声整曲试听（numpy 合成 25 种音色 + 混音 + 轻混响；峰值 0.9 不削波） |
| `tracks/NN_<id>.mid` | 每轨一个标准 MIDI 文件（速度/拍号/调号/段落 marker/音色/音符；打击乐 channel 10） |
| `score.md` | 简谱（`1=D`、数字、音区、拍数、休止、延音）+ 音名对照 + 曲式表 + 和弦进行 + 动机 + 练习建议 |
| `guide.md` | 约 45KB 零基础制作指南：BandLab / GarageBand 步骤、录音混音小抄、封面发布、Suno 提示词与歌词模板、术语表、FAQ |
| `cover.png` | 1024×1024 程序化封面（按曲风/情绪/标题/乐器设计；8 种风格不同构图） |
| `cover_prompt.txt` | AI 出图提示词 + 标题叠加建议（想用图像模型生成别的封面也可以） |
| `titles.txt` | 标题备选 |
| `suno_prompt.txt` | Suno 风格提示词 / 歌词 / 排除项（可选"让 AI 唱出来"） |
| `project.json` | 完整工程数据（曲风、乐器、曲式、和弦、每轨音符、能量、修订历史等）——回到谱梦师可继续改 |
| `README.md` | 制作包索引与快速上手 |
| `package.zip` | 以上业务文件打包（zip 本身不在其中） |

> 仓库里的 `examples/` 为了控制体积**没有提交 `package.zip`**（也没有内部状态文件 `.audio_state.json`）；在应用中生成会自动产出 zip。示例的再现命令见 [`examples/README.md`](examples/README.md)。

## 曲风与音乐知识

**8 个精编曲风**（既能"讲给你听"，也能直接拿来作曲——同一份数据既是知识卡也是作曲参数）：

**24 个曲风 / 8 大类**（每个都有独立知识卡、BPM/调/拍号、默认乐器与作曲参数；这里只列名称与定位）：

| 类别 | 子风格（共 24） | 主要听感与默认方向 |
|---|---|---|
| 流行 | 流行（112 BPM · A major）、抒情流行（76 · C major · 可选 3/4）、治愈流行（96 · G major）、复古流行（112 · D major） | 记忆点、副歌、轻快/抒情/复古合成器 |
| 电子 | Lofi 低保真（82 · D dorian）、Synthwave 合成器浪潮（100 · A minor）、氛围电子（76 · C lydian） | 慵懒律动、霓虹合成器、漂浮氛围 |
| 国风与融合 | 现代融合（102 · B minor）、古风（88 · D major）、水墨空灵（76 · E minor）、新民乐（108 · D major） | 笛子/古筝/二胡 × 合成器/国风抒情/水墨留白 |
| 世界民族 | 凯尔特民谣（96 · 6/8 · D major）、古埃及风格（84 · A minor）、和风（84 · A minor）、阿拉伯/中东（88 · D phrygian_dominant） | 锡笛竖琴宝思兰鼓、奈伊笛/里拉琴、笛子/古筝/框鼓、奈伊笛/乌德色彩 |
| 摇滚与独立 | 摇滚（132 · E minor）、英伦摇滚（120 · G major）、后摇（112 · A minor） | 失真强力和弦、英伦吉他、铺陈式后摇 |
| 嘻哈/R&B | 舒缓 R&B（80 · A minor） | 钢琴/合成器/鼓机式慵懒 R&B |
| 纯音乐与氛围 | 治愈钢琴（76 · C major · 可选 3/4）、史诗管弦（92 · D minor） | 钢琴+弦乐、弦乐/合唱/定音鼓史诗 |
| 古典与戏剧 | 中世纪（104 · 6/8 · E minor）、巴洛克（100 · C major · 可选 3/4）、歌剧（76 · G major） | 古卷调式、羽管键琴通奏低音、咏叹调式戏剧张力 |

- **调式**：9 种可选（大调/小调/多利亚/弗里吉亚/利底亚/混合利底亚/洛克里亚/和声小调/弗里吉亚属）；换调式/调号时会按音级关系重映射和弦进行并保持调内，动机/旋律/伴奏随之重新生成；默认仍按风格原调。**拍号**：4/4、6/8（`celtic`/`medieval` 默认 6/8）；`pop_ballad`、`healing_piano`、`baroque` 额外支持 3/4。**情绪走向**：6 种曲线改变段落能量、力度与配器密度（默认"平稳推进"保持原曲线）。
- **25 件乐器**：锡笛、长笛、竖笛、奈伊笛、笛子、小提琴（民谣提琴）、大提琴、竖琴、里拉琴、木吉他、电吉他、贝斯、钢琴、羽管键琴、古筝、二胡、合唱、人声、弦乐、定音鼓、合成器铺底、合成器主音、架子鼓、宝思兰鼓、框鼓。每件都有音域、角色能力、MIDI 音色、音色描述。
- **15 个音乐术语**：动机、乐句、节奏型、拍号与节拍、速度与 BPM、音阶与调式、和弦与和声进行、曲式、配器与织体、音色、旋律、力度与能量、前奏与尾奏、装饰音、终止式。
- **世界音乐地图**：西方古典脉络 / 世界传统与历史 / 流行与根源 / 戏剧、影像与功能 / 融合与跨界——覆盖凯尔特、中世纪、古埃及、巴洛克、歌剧、摇滚、流行、融合及爵士、布鲁斯、嘻哈、电子、金属、拉丁、印度、甘美兰等常见类型的一句话导读。
- 完整内容见 [`docs/music-basics.md`](docs/music-basics.md)（由 `data/*.json` 自动生成，和界面里的「风格图鉴」「音乐小课堂」同源）以及应用内对应页面。
- **知识严谨性**：每张风格卡带 `caveat` 与 `sources`。例如古埃及音乐没有录音留存、记谱极少，本曲风明确标注为"基于壁画、出土乐器与当代影视配乐想象的复原式想象"；凯尔特是宽泛的复兴与文化标签；中世纪实际演奏方式无定论；和风/阿拉伯等为风格化模拟而非精确复原。这些在生成交付与指南中也会提醒。
- **尚未覆盖（路线图）**：五声/都节/琉球/木卡姆等非七声调式、约 40 个子风格全量、真实人声演唱与自动修音、AI 图像封面、完整混音台/母带链、MV 视频、MP3 编码、平台发布——见 [`docs/vision-and-roadmap.md`](docs/vision-and-roadmap.md)。

## Agent 是怎么工作的

> 更完整的架构、工具约定、设计取舍与答辩 Q&A 见 [`docs/design.md`](docs/design.md)。

```mermaid
flowchart LR
    U[浏览器单页应用<br/>web/] -->|POST /api/agent/run<br/>轮询 /api/jobs| S[HTTP 服务<br/>music_agent/server.py]
    S --> RT[Agent Runtime<br/>agent/runtime.py]
    RT -->|未配置 LLM / 失败回退| LP[本地规划器<br/>agent/local_planner.py]
    RT -->|配置 LLM| LA[LLM 工具循环<br/>agent/llm_agent.py]
    LP --> T[工具层<br/>agent/tools.py]
    LA --> T
    T --> K[音乐知识库<br/>data/styles.json + instruments.json + lexicon.json]
    T --> E[作曲 / 校验 / 修改引擎<br/>music_agent/music/]
    T --> A[音频 / MIDI / 封面 / 简谱 / 指南 / 打包<br/>music_agent/audio/]
    T --> ST[(ProjectStore<br/>runtime/projects/id/)]
    LA -->|OpenAI 兼容接口| M[LLM API]
```

**核心理念：LLM 管决策，代码管乐理。** 不让 LLM 直接写几百个音符（容易时值错误、跑调、格式乱），而是让它解析目标、规划、选择工具与参数、读取校验结果决定修复、写解释；音符与和声由确定性规则引擎生成，校验器兜底，随机种子可复现。

**工具清单**（8 个；LLM function calling 与本地规划器共用同一套）：

| 工具 | 作用 |
|---|---|
| `get_style_card` | 查询曲风知识卡（历史/听感/节奏/乐器/注意点/来源/可用乐器） |
| `get_music_terms` | 查询音乐小课堂词条与音乐地图 |
| `compose_song` | 按曲风/乐器/情绪/时长生成初稿工程（动机、乐句、曲式、和弦、各轨音符、标题备选、封面与 Suno 字段）；v1.2 起支持 `key`（主音）、`mode`（9 种调式）、`meter`（4/4、6/8、3/4）、`emotion_arc`（6 种情绪走向）、`bpm` |
| `validate_song` | 乐理与结构校验：调内音、音域、强拍和弦音、单声部重叠、越界、结构完整性 |
| `revise_song` | 应用修改动作：`fix_issues`、`set_bpm`、`set_energy`、`regenerate_section`、`regenerate_all`、`add/remove/replace_instrument`、`replace_lead`、`set_mood`、`set_title`、`new_title`、`set_complexity` |
| `render_preview` | 合成 `preview.wav` + 每轨 MIDI + 简谱 |
| `make_title_cover` | 确认标题备选与封面字段，生成 `cover.png` + `cover_prompt.txt` |
| `export_package` | 补齐全部文件、写制作包 README/标题/Suno 提示词并打 `package.zip` |

**新歌循环**（本地与 LLM 系统提示词一致）：

```
用户目标 + 表单
  → 规划（曲风/乐器/曲式/BPM/调式/能量）
  → compose_song（初稿）
  → validate_song
       ├─ 有 warning → revise_song(fix_issues) → validate_song（最多 2 轮）
       └─ 有 error   → revise_song(regenerate_all) → validate_song → fix → validate
  → render_preview → make_title_cover → export_package
  → 中文交付说明 + 试听 + 制作包
```

**修改循环**：`project_id + 自然语言` → 解析为 actions（本地 `intent.py` 或 LLM）→ `revise_song(actions)` → 校验/修复 → 重渲染（仅当音频相关字段变化）→ 重画封面（仅当标题/风格/情绪变化）→ 重打包 → 说明改了什么。

### 编曲台、分轨与手写乐谱（v1.2）

这是独立于 Agent 对话的"制作人工作台"，同样基于工程数据与真实音频：

- **分轨 WAV（stems）**：`audio.synth.render_stems(project, out_dir)` 为每条轨写 `stems/<track_id>.wav`（44.1kHz/16bit/立体声，包含该轨 gain/声像/混响/自动平衡；所有 stems 相加≈master）。60 秒 3–5 轨歌曲生成 stems 约 2–6 秒；`GET /api/projects/<id>/studio` 首次会生成并缓存（`.stems_state.json`），之后秒开。
- **多轨试听/混音**：`web/arrange.js` + `web/arrange.css` 渲染多轨时间线（段落带、小节尺、音符块、播放头、选中轨）；用 WebAudio 并行解码每条 stem 并同步 `start`，实现播放/暂停/进度条 seek/从头重播；每轨有静音（M）、独奏（S，优先于静音）与音量滑块，实时作用到对应 `GainNode`；分轨加载/解码失败时回退到主试听 `<audio>` 并给出中文提示。
- **逐轨乐谱**：`web/notation.js` + `web/notation.css`（纯原生 JS + SVG，无外部库）为每条轨渲染 **五线谱**（高/低音谱号、拍号、小节号、段落标记、和弦标记、加线、临时升降号、和弦叠放、时值符干/符尾）、**吉他六线谱**（贝斯用四线；标准调弦、品位映射、超音域提示）、**简谱**（1=主音、音级 1–7、八度、调外 #/b、休止、时值）、**钢琴卷帘**（音高×时间网格、拖动移动、拖右缘改时值）与**鼓谱**（GM 鼓件网格，只读）。
- **手写乐谱**：在五线谱/六线谱/钢琴卷帘的空白处点击即可按当前时值（十六分～全音符）新增音符（调内音吸附；六线谱写谱用当前品位）；点击已有音符选中、Delete 或按钮删除；支持撤销/重做与下载 SVG；简谱与鼓谱只读。`POST /api/projects/<id>/studio/notes` 校验并保存 notes（跨段/越界/越音域/鼓轨拒绝，返回中文原因），不自动"修掉"手写音符；随后重新渲染试听、stems、MIDI、简谱、指南与 zip。手动修改计为一次修订（`revision.count+1`），现有校验 warnings 会展示在编辑器上方。
- **多版本**：`POST /api/projects/<id>/variants` 生成并缓存 `variants/<kind>/preview.wav`（+ MIDI）：`full` 完整版（主试听）、`simple` 精简版（同参数 `complexity=simple` 重编）、`accompaniment` 纯伴奏（去 lead 轨）、`no_drums` 无鼓版（去打击乐/定音鼓；无鼓曲风会说明不可用）、`climax` 高潮切片（B 段到 A″ 段，0.15s 淡入/0.4s 淡出）。`GET /api/projects/<id>/variants` 读取缓存；工程 `updated_at` 变化后返回 `stale:true`，界面提示重新生成。
- **数据一致性**：任何手写编辑/Agent 修改都会更新 `updated_at`，并让旧版本/旧 stems 失效；`/files/<id>/...` 支持 `stems/`、`variants/` 并继续防路径穿越、隐藏文件不对外。

**事件流**：`plan`、`narration`、`tool_start`、`tool_end`、`validation`、`revision`、`warning`、`result`、`error`。界面展示的是可审计的**动作日志与工具结果**，不是模型隐藏思维链；"校验发现问题 → 修复 → 通过"在时间线上清晰可见。

**记忆与状态**：`project.json` 是唯一事实来源；每次生成/修改保存到 `runtime/projects/<id>/`，支持局部重生成、增量渲染、修订历史与随机种子复现。

**一次真实轨迹示例**（界面"制作过程"会显示同类内容）：

```
[plan] 理解你的想法 → 定曲式、写动机 → 乐理校验与修正 → 渲染试听与分轨 → 设计封面与标题 → 打包单曲制作包 → 交付并聊聊下一步
[tool] compose_song  初稿完成：《雨夜·锡笛》/ 凯尔特民谣 / 96 BPM / 6/8 / 约 60 秒
[tool] validate_song 发现 18 个问题（0 个错误，18 个可优化点）
[validation] attempt=1 ok=false issues=18   ← 强拍非和弦音等
[tool] revise_song(fix_issues) 自动修正 18 项校验问题
[tool] validate_song 校验通过 ✓
[validation] attempt=2 ok=true issues=0
[tool] render_preview  试听音频、3 条分轨 MIDI 与简谱已生成（约 60.0 秒）
[tool] make_title_cover 封面已生成，标题《雨夜·锡笛》
[tool] export_package  制作包已打包：12 个文件 + package.zip
[result] 🎉 你的歌《雨夜·锡笛》做好了！…
```

## 测试与评估

### 自动测试

Python 测试只用标准库 `unittest`（**435 项**；本机约 5–6 分钟，音频渲染为主）；另有 **45 项** Node 乐谱纯函数测试：

```bash
python -m unittest discover -s tests -v
node --test tests/notation_pure.test.cjs      # 沙箱内如遇 spawn EPERM，可改用 node tests/notation_pure.test.cjs
```

覆盖范围：
- **音乐引擎 / 数据**（24 风格 × 30/45/60/90 秒、调式/调号/3-4/情绪走向、旧 8 默认行为、变体 `make_variant_project`、不变量、确定性、动机/曲式、全部修改动作、注入错误修复、fix 后校验为空、`revision.count` 语义、`set_energy` 只改目标段且音符可见变化等；160 项 + 数据 30 项）。
- **音频/MIDI/封面/简谱/指南/打包**（stems 与 master 一致性、WAV 格式/时长/峰值/RMS、25 音色、24 风格覆盖、3/4 与 9 调式文档/MIDI、多利亚/弗里吉亚属、dim/aug 和弦、无 lead 变体、zip 完整、增量刷新；69 项）。
- **Agent / 意图 / 服务端 / 编曲台 / 多版本**（本地规划器新歌/修改/知识问答/校验修复循环；新参数透传与非法回退；LLM 客户端与本地 mock OpenAI 服务、tool-calling 循环、护栏补齐、Key 脱敏；中文 intent 47 项；HTTP e2e；`studio` 11 项与 `variants` 6 项；共 176 项）。
- **乐谱 / 编曲台组件**（Node 45 项纯函数：调式/调号、五线谱/六线谱/简谱/卷帘/鼓谱模型与 SVG、重叠/避让、写谱编辑；前端 jsdom 主流程 99 + 回退 23；编曲台 jsdom 187 + 真实后端 34——这些是各组件开发期的补充测试，不在 unittest 计数内）。
- **CI**：`.github/workflows/ci.yml` 在 Ubuntu + Python 3.11/3.12 上执行 `compileall`、全量 unittest、三份前端 JS `node --check`、Node 乐谱测试、CLI 冒烟（生成 30 秒示例并检查文件）。未在 GitHub Actions 上实际运行过（提交环境无远程运行）。

本机最终验证（2026-12-21，Windows 11，Python 3.12.14，numpy 2.3.5，Pillow 12.3.0）：`Ran 435 tests in 288.3s — OK`；`tests/notation_pure.test.cjs` → `45/45 pass`；真实浏览器 E2E 见下。

### 端到端评估

**v1.2 扩展评估**（`scripts/evaluate_v12.py`，全新 runtime 的真实服务；详细结果与复现命令见 [`docs/evaluation_v12.md`](docs/evaluation_v12.md)，原始数据 [`docs/evaluation_v12_data.json`](docs/evaluation_v12_data.json)）：

- **32/32** 次生成成功：16 个新子风格 + 8 个调式用例 + 3 个 3/4 用例 + 5 条情绪走向；平均 **4.87s/首**（3.08–8.71s），全部 30 秒目标时长偏差 ≤28%（平均 10.4%、最大 26.3%）。
- 32 次初稿共发现并自动修复 **157** 项可修复提示（每首 2–9 项），修复后全部 `validate = []`；调式/调号/3-4/情绪走向字段与音频/文档一致。
- **编曲台**：3 轨 stems 全部有效（33.75s，44.1k/16bit/stereo），stems 相加≈master（RMS 比 0.998–1.000、相关 0.9994+）；手写新增 1 个音符保存成功（修订 1 次，重渲染并保持验证通过）。
- **多版本**：5/5 可试听（full/simple/accompaniment/no_drums/climax），climax 12.63s；无鼓风格正确说明不可用；修改后 stale 与重新生成通过。
- **真实浏览器**：1280 下走通类别→子风格、进阶设定（D dorian + 3/4 + 100 BPM + 安静→爆发）→生成→结果 meta→多版本 5 版→编曲台播放/静音/独奏/四视图→卷帘写谱→保存→返回结果刷新；945 与 390 无横向溢出；无 console/page 错误。截图见 `docs/screenshots/11`–`20`。

**v1.0 基线评估**（`scripts/evaluate.py`，8 风格 60 秒生成 + 知识问答 + 4 种修改；详细结果见 [`docs/evaluation.md`](docs/evaluation.md)，原始数据 [`docs/evaluation_data.json`](docs/evaluation_data.json)）。摘要：

- 8/8 风格完成；平均生成耗时 **4.55s**（最快 3.31s，最慢 5.88s）；平均渲染 **2.69s**，最慢 4.06s（<10s 目标）。
- 时长偏差平均 **2.7%**，最大 **5.9%**（8 个风格 60 秒目标）。
- 初稿校验共发现并自动修复 **101** 项可优化点（每首 8–18 项），修复后全部 `validate` 为 0。
- 试听 WAV 全部有效（峰值 0.9、RMS 0.131–0.170、无 NaN/削波/静音）；11–12 个业务文件齐全；zip 全部有效。
- 知识问答 3/3 正确回答（含古埃及 caveat）；修改 4/4 成功（"B 段更活泼+加小提琴"：B 段主旋律 91.9% 音符变化，其他段已有轨逐音符不变；"B 段更激烈+加速"：84.8% 变化、其他段不变；改情绪/换标题不改音符；主旋律换小提琴成功）。
- **真实浏览器 E2E**（Playwright，Chromium）：在 1280×900、945×863、390×844 下完整走通欢迎页 → 设置 → 生成 → 试听（音频实际播放、进度前进）→ 四个结果标签 → 下载 zip → 修改（chips 与自然语言）→ 问制作人 → 风格图鉴 → 音乐小课堂 → 作品集；**无 console/page 错误、无横向溢出**；截图保存在 `docs/screenshots/`。v1 前端的 jsdom 回归另有 176 项主流程 + 29 项边界检查通过；v1.2 前端为 99 + 23 项，编曲台为 187 + 34 项（见 `evaluation_v12.md`）。
- **大模型模式**：工具循环、护栏补齐、失败回退、Key 脱敏、本地 mock OpenAI 服务端到端等测试全部通过。由于提交环境没有可用的外部 LLM API Key，**未对真实第三方模型做线上实测**；配置方式与回退行为已实现并测试，填入自己的 Key 即可体验。

### 已知局限（如实说明）

- `preview.wav` 是**纯代码合成的编曲草稿**，不是真人录音/采样音色库；目的是让你听清旋律、节奏与结构，并拿去 DAW 里换成真实音色。主观听感请以实际试听为准；我们在开发生成环境中无法"听"音频，仅通过客观指标（峰值/RMS/时长/主旋律相对响度/频谱重心分档/能量曲线/无削波）校准。
- 封面是程序化图形设计，不是图像生成模型；同时提供 AI 出图提示词供你自行生成。
- 曲风为 24 个精编风格（8 类），知识卡是教学性精选概述，不是学术百科；子类型与地域差异远多于一张卡。调式覆盖 9 种七声调式（含延伸），**尚未实现**五声/都节/琉球/木卡姆等非七声调式；子风格数量也少于蓝图的约 40 个。
- 大模型模式依赖外部 API 的可用性与额度；本地规划模式是确定性规则系统，不是大模型。
- 演唱人声（除"人声/合唱"合成音色外）不做真实歌声合成；可用 Suno 提示词另做"AI 唱出来"版本（旋律不会与工程一一对应，指南中已说明）。
- **编曲台**是"看轨/试听/写谱/重渲染"的轻量工作台，不是完整 DAW：支持逐轨静音/独奏/音量与 WebAudio 同步试听、逐轨乐谱与手写；不支持分段复制/撤销跨轨/自动化包络/效果器插件；鼓轨为只读鼓谱；手写后由校验给出提示但不会自动修正。保存会重新渲染整曲（约数秒）；首次打开旧作品的编曲台需要先生成分轨（约数秒）。WebAudio 不可用时会自动回退到主试听音频（此时混音开关不可用）。
- **多版本**：`simple` 是"同曲风/乐器/速度/调式用 simple 编配重新作曲"（不是对原曲简单降轨），`accompaniment` 去掉主旋律轨，`no_drums` 去掉打击乐/定音鼓（原本无鼓则不可用），`climax` 是音频切片（B 段到 A″ 段，非重新编曲）；多版本不包含在制作包 zip 中，单独下载。
- 仍未实现（v2/外部依赖）：真实人声/自动修音、AI 图像封面、完整混音台/母带链、MV 视频、MP3 编码、平台发布。
- 没有内置完整 DAW；最终作品建议按指南在 BandLab / 库乐队 / 其它 DAW 中完成。

## 示例作品

[`examples/`](examples/) 中有 3 个由真实流程生成的示例（打开对应 `preview.wav` 即可试听；完整截图/封面在各自目录；为控制仓库体积未包含 `package.zip`）：

| 示例 | 曲风 | 标题 | 速度/拍号 | 时长 | 配器 |
|---|---|---|---|---|---|
| [`examples/celtic-rainy-night/`](examples/celtic-rainy-night/) | 凯尔特民谣 | 雨夜·锡笛 | 96 BPM / 6/8 / D major | 60.0s | 锡笛、竖琴、宝思兰鼓 |
| [`examples/fusion-neon/`](examples/fusion-neon/) | 现代融合 | 霓虹·潮汐 | 102 BPM / 4/4 / B minor | 32.9s（目标 30s） | 笛子、古筝、合成器铺底、贝斯、架子鼓 |
| [`examples/egyptian-moonlight/`](examples/egyptian-moonlight/) | 古埃及风格 | 沙丘·尼罗河 | 84 BPM / 4/4 / A minor | 34.3s（目标 30s） | 奈伊笛、里拉琴、框鼓 |

![封面：霓虹·潮汐](examples/fusion-neon/cover.png)

更多界面截图：v1 的 [欢迎页](docs/screenshots/01-welcome.png) · [设置与连接](docs/screenshots/02-settings.png) · [制作台结果](docs/screenshots/03-result.png) · [封面与 Suno](docs/screenshots/05-cover-and-suno.png) · [简谱](docs/screenshots/06-score.png) · [风格图鉴](docs/screenshots/07-style-atlas.png) · [音乐小课堂](docs/screenshots/08-music-class.png) · [作品集](docs/screenshots/09-works.png) · [945px 结果卡](docs/screenshots/10-result-945.png)；v1.2 的 [新版欢迎页](docs/screenshots/11-welcome-v12.png) · [进阶参数结果卡](docs/screenshots/12-result-v12.png) · [多版本](docs/screenshots/13-versions.png) · [编曲台总览](docs/screenshots/19-arrange-overview.png) · [五线谱与写谱](docs/screenshots/14-arrange-staff.png) · [六线谱](docs/screenshots/15-arrange-tab.png) · [钢琴卷帘](docs/screenshots/16-arrange-piano-roll.png) · [简谱](docs/screenshots/17-arrange-jianpu.png) · [945px 编曲台](docs/screenshots/18-arrange-945.png) · [手写后的校验提示](docs/screenshots/20-arrange-write-validation.png) · [24 风格作品集](docs/screenshots/21-works-v12.png) · [390px 编曲台](docs/screenshots/22-arrange-390.png) · [390px 编曲台乐谱](docs/screenshots/23-arrange-390-editor.png) · [945px 图鉴 8 类 24 卡](docs/screenshots/24-atlas-945.png) · [旧 v1 工程进入编曲台](docs/screenshots/25-arrange-old-project.png) · [390px 结果卡](docs/screenshots/26-result-390.png) · [390px 欢迎页](docs/screenshots/27-welcome-390.png) · [进阶设定](docs/screenshots/28-advanced-settings.png)。

复现示例（会生成同样的工程，并在 `--out` 目录得到完整制作包）：

```bash
python cli.py --style celtic --instruments tin_whistle,harp,bodhran --mood "雨夜、温暖、怀旧" --duration 60 --seed 20261218 --out examples/celtic-rainy-night
python cli.py --style fusion --instruments dizi,guzheng,synth_pad,bass,drum_kit --mood "霓虹、国风、未来" --duration 30 --seed 20261219 --out examples/fusion-neon
python cli.py --style egyptian --instruments ney,lyre,frame_drum --mood "沙丘、神秘、月光" --duration 30 --seed 20261220 --out examples/egyptian-moonlight
```

## 项目结构

```
music-agent/
├─ app.py                    # 启动网页服务（默认 8420）
├─ cli.py                    # 命令行生成/修改
├─ run.bat                   # Windows 双击启动
├─ data/                     # 24 风格卡 / 选项(keys/modes/arcs) / 25 乐器 / 词典 / 音乐小课堂
├─ music_agent/
│  ├─ config.py store.py knowledge.py
│  ├─ music/                 # 乐理/调式、作曲引擎、校验器、修改/修复、变体(make_variant_project)
│  ├─ audio/                 # 音频合成/stems、MIDI、封面、简谱、指南、打包
│  ├─ agent/                 # 工具层、运行时、本地规划器、中文意图、LLM 客户端与循环、提示词、song_options
│  └─ server.py              # 标准库 HTTP 服务 + REST API + 静态资源（含 studio/notes/variants）
├─ web/                      # 单页前端（原生 HTML/CSS/JS，无构建、无外链）
│  ├─ index.html app.js styles.css          # 制作台/图鉴/小课堂/作品集/多版本/编曲台入口
│  ├─ notation.js notation.css              # 五线谱/六线谱/简谱/钢琴卷帘/鼓谱渲染与手写
│  └─ arrange.js arrange.css                # 编曲台：多轨时间线、WebAudio 分轨混音、保存
├─ tests/                    # unittest（音乐/音频/Agent/LLM mock/服务端 E2E）+ notation 纯函数 Node 测试
├─ examples/                 # 3 个示例作品（听感、封面、指南、简谱、工程）
├─ docs/                     # 设计文档、评估、演示脚本、音乐知识、内部契约、全链路路线图、截图
├─ scripts/                  # 评估脚本（v1 + v1.2）、音乐知识文档生成
├─ runtime/                  # 本地作品与产物（git 忽略；首次启动自动创建）
├─ requirements.txt          # numpy + Pillow
├─ .env.example              # 大模型配置示例
└─ .github/workflows/ci.yml  # CI
```

## 提交到 GitHub

本地仓库已经 `git init` 并完成提交（`main` 分支）。**你不需要把 GitHub 账号密码告诉我**；只需要：

1. 用你的 GitHub 账号新建一个空仓库（不要勾选 README / .gitignore / License，避免冲突）。
2. 在 `D:\dsh\music-agent` 里执行（把 URL 换成你的仓库地址）：

```bash
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git branch -M main
git push -u origin main
```

推送时按提示登录（浏览器登录或 Personal Access Token）即可。之后每次改动照常 `git add -A && git commit -m "..." && git push`。

> 仓库不会提交 `.env`、`runtime/`、`__pycache__`（见 `.gitignore`）。示例作品、截图、文档已包含。若想让老师直接看演示，可在仓库页面录制/上传一个 3–5 分钟的视频（分镜见 [`docs/demo-script.md`](docs/demo-script.md)），或把 `preview.wav`、封面与截图放进 GitHub Release/GitHub Pages。
>
> 提交前建议把 README 顶部补上你的姓名/学号/课程名称（如课程要求），课程需要提交的材料以老师要求为准。

## 课程说明与 AI 使用声明

- 本项目是一个"人工智能导论"课程的 Agent 作品：重点不是"生成音乐"本身，而是展示 **LLM/规划器 + 工具调用 + 观察与自检 + 根据结果修正 + 记忆/局部修改 + 多步交付** 的完整 Agent 循环，以及如何用确定性代码约束生成内容、评估系统、诚实说明局限。
- 本项目在开发过程中使用了 AI 编程助手辅助编写代码、测试与文档，课程允许使用 AI 工具；仓库保留了完整设计文档、测试、评估数据与可复现实验命令，所有提交内容均可由本人讲解与修改。
- 示例音乐、封面均为程序生成/程序化设计，不含第三方采样、图片、字体文件或受版权保护素材（封面渲染使用系统字体；简谱/指南为原创文本；BandLab、GarageBand、Suno 等仅作为指南中的第三方工具名称被提及）。
- 如课程对 AI 使用声明格式有要求，请按老师要求补充；如需要，我可以把声明改成课程规定的模板。

## 后续可以做什么

- **全链路产品蓝图与路线图**：从"风格→调式→情绪→配器→编曲→混音/母带→素材/剪辑→MV→封面→发布"的完整愿景、与当前实现的逐项差距（✅/◐/❌）、可行性与分阶段计划见 [`docs/vision-and-roadmap.md`](docs/vision-and-roadmap.md)。
- 更多曲风与子类型、语气/歌词生成、多曲目专辑（作品集现成，只差"把多首歌合成专辑"的打包步骤）。
- 真实采样音色库 / SoundFont 渲染、自动混音分析、MIDI 编辑器。
- 更丰富的大模型模式评测（真实服务商、多模型对比、失败率统计）、图片生成封面接入。
- 把作品集部署为静态展示页（GitHub Pages / Vercel），导出专辑卡片。

## License

[MIT](LICENSE)。欢迎拿去改成你自己的课程作品；如果对你有帮助，给个 Star 或写进你的学习记录 🙂
