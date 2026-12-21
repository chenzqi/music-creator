# CONTRACT_V1_2 — 子风格/调式/多版本 + 编曲台与手写乐谱（扩展契约）

> 在已交付的 MuseSmith v1（`docs/CONTRACT.md`）之上做扩展。**旧契约中未被本文档覆盖的内容仍然有效**；旧接口/旧行为必须继续工作（除"8 个曲风"相关的测试更新为 24 个之外）。所有用户可见文案用中文，代码保持可读。
> 工作目录：`D:\dsh\music-agent`；Python：`C:\Users\ThinkPad\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`（下称 `$PY`）；Node：`C:\Users\ThinkPad\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe`。
> **改动前先读本文件 + 原 `docs/CONTRACT.md` 相关章节 + 目标文件当前代码**。发现契约有洞/接口冲突：先给 lead 发消息，不要擅自改字段名/文件名。
> 写入范围严格按 §10；不要改别人的文件；不要提交 `.env`/`runtime/`；不要 `git commit`（lead 统一提交）。

## 1. 本次交付范围（用户原话）

用户先要 **v1.2**：子风格扩展、显式调式/调号/BPM/拍号、情绪走向、多版本生成。然后要：
1. **一个"像音乐制作软件一样能看到不同乐器音轨"的界面**：编曲台（多轨时间线 + 分轨音频 + 静音/独奏/音量 + 同步试听）；
2. **各个乐器的乐谱**：每件乐器/每条轨都能看乐谱（简谱、五线谱、吉他六线谱、鼓谱、钢琴卷帘）；
3. **乐谱可以自己写**：用户能直接在五线谱/六线谱/钢琴卷帘上写谱（增删、移动、改时值等），保存后重新合成、更新试听与制作包。

非目标（本次不做，别擅自开大坑）：真实人声演唱/自动修音、AI 图像封面、完整混音台（EQ/压缩/母带链）、MP3 编码、平台发布、五声/都节/木卡姆等非七声调式（调式选项见 §3；其余记入路线图）。

## 2. 数据：24 个曲风（8 大类）+ 选项

### 2.1 `data/styles.json`：8 个现有 + 16 个新子风格 = 24 个

**每个风格（含旧 8 个）新增字段**：
- `"category"`：以下 8 个中文类别之一（顺序即展示顺序）：
  `流行`、`电子`、`国风与融合`、`世界民族`、`摇滚与独立`、`嘻哈/R&B`、`纯音乐与氛围`、`古典与戏剧`
- `"family"`：现有 8 个 id 之一（`celtic/medieval/baroque/egyptian/opera/rock/pop/fusion`）——表示引擎/封面主题谱系（新子风格取最接近的家族）。
- `"cover_theme"`：现有 8 个封面主题之一（`celtic/medieval/baroque/egyptian/opera/rock/pop/fusion`）——封面模块按它选构图；可用 `family`。新子风格尽量选合适主题（如 arabic→egyptian、japanese→celtic、healing_piano→baroque、epic→opera、synthwave→fusion、lofi→pop、guofeng/ink/newfolk→fusion、britpop/postrock→rock、rnb→pop）。若 audio-export 额外加新主题需先和音乐引擎/lead 对齐。

**24 个 id、类别、family、cover_theme、建议方向**（音乐引擎可微调内容参数，但 **id / category / 名称建议**不要变；`category` 与顺序按本表）：

| 类别 | id | 名称 | family | cover_theme | 建议默认调/拍号/编制（可微调，须满足校验） |
|---|---|---|---|---|---|
| 流行 | `pop`（已有） | 流行 | pop | pop | 原样保留 |
| 流行 | `pop_ballad` | 抒情流行 | pop | pop | C major；4/4（可含 3/4）；voice, piano, strings, bass, drum_kit（4–5 件，默认建议 voice+piano+bass+drum_kit 或含 strings；允许列表含 acoustic_guitar/strings） |
| 流行 | `pop_healing` | 治愈流行 | pop | pop | G major；4/4；voice, acoustic_guitar, piano, bass, drum_kit |
| 流行 | `pop_retro` | 复古流行 | pop | pop | D major；4/4；voice, synth_pad, electric_guitar, bass, drum_kit |
| 电子 | `lofi` | Lofi 低保真 | pop | pop | D dorian；4/4；piano, acoustic_guitar, synth_pad, bass, drum_kit（lead 建议 piano 或 acoustic_guitar 之一；顺序要让 lead 合理） |
| 电子 | `synthwave` | Synthwave 合成器浪潮 | fusion | fusion | A minor；4/4；synth_lead, synth_pad, electric_guitar, bass, drum_kit |
| 电子 | `ambient_electronic` | 氛围电子 | fusion | fusion | C lydian；4/4；piano, synth_pad, synth_lead, harp（无鼓或轻框鼓均可；至少 lead+和声） |
| 国风与融合 | `fusion`（已有） | 现代融合 | fusion | fusion | 原样保留 |
| 国风与融合 | `guofeng` | 古风 | fusion | fusion | D major；4/4；dizi, guzheng, erhu, cello, frame_drum（lead dizi） |
| 国风与融合 | `ink_ambient` | 水墨空灵 | fusion | fusion | E minor；4/4；dizi, guzheng, harp, synth_pad, strings（无鼓；lead dizi） |
| 国风与融合 | `newfolk` | 新民乐 | fusion | fusion | D major；4/4；dizi, erhu, guzheng, bass, drum_kit |
| 世界民族 | `celtic`（已有） | 凯尔特民谣 | celtic | celtic | 原样保留 |
| 世界民族 | `egyptian`（已有） | 古埃及风格 | egyptian | egyptian | 原样保留 |
| 世界民族 | `japanese` | 和风 | medieval | celtic | A minor；4/4；flute, guzheng, harp, frame_drum（lead flute；可用 recorder/strings/cello） |
| 世界民族 | `arabic` | 阿拉伯/中东 | egyptian | egyptian | D phrygian_dominant；4/4；ney, lyre, cello, frame_drum（lead ney；可用 harp/choir） |
| 摇滚与独立 | `rock`（已有） | 摇滚 | rock | rock | 原样保留 |
| 摇滚与独立 | `britpop` | 英伦摇滚 | rock | rock | G major；4/4；electric_guitar, acoustic_guitar, bass, drum_kit |
| 摇滚与独立 | `postrock` | 后摇 | rock | rock | A minor；4/4；electric_guitar, strings, bass, drum_kit, synth_pad（可 4–5 件） |
| 嘻哈/R&B | `rnb` | 舒缓 R&B | pop | pop | A minor 或 D dorian；4/4；voice, piano, synth_pad, bass, drum_kit |
| 纯音乐与氛围 | `healing_piano` | 治愈钢琴 | pop | baroque | C major；4/4（可含 3/4）；piano, strings, cello, harp |
| 纯音乐与氛围 | `epic` | 史诗管弦 | opera | opera | D minor；4/4；fiddle, strings, choir, timpani, harp（lead fiddle） |
| 古典与戏剧 | `medieval`（已有） | 中世纪 | medieval | medieval | 原样保留 |
| 古典与戏剧 | `baroque`（已有） | 巴洛克 | baroque | baroque | 原样保留 |
| 古典与戏剧 | `opera`（已有） | 歌剧 | opera | opera | 原样保留 |

要求：
- 新风格的每张知识卡内容齐全：tagline/icon/palette/cover_scene/mood_words/description/history/sound/rhythm/instruments_guide/focus_terms/keywords/caveat/sources/bpm_range/default_bpm/meters/default_meter/default_key/default_instruments/instruments/music。内容准确、像样、有区分，**古埃及/和风/阿拉伯等加 culture caveat**（如"和风以多利亚/小调与五声色彩模拟，不等同于都节/琉球调式"等，别把未实现的调式说成已精确复原）。不要编造来源。
- 新风格的 `instruments` 必须是 25 件乐器中的合法 id；`default_instruments ⊆ instruments`，含至少 1 件 lead 能力乐器；引擎现有的角色分配/演奏规则保证能出声、validate 修复后为空。
- 新风格的 `music`：复用引擎当前支持的 `lead_style / accompaniment / percussion_pattern / bass_pattern` 等取值（或由音乐引擎扩展后使用新取值）；`progression` 必须与其 `default_key` 的调内和弦一致（测试会检查）；`motif_rhythm` 等必须与其拍号匹配。
- **3/4 拍**：引擎必须真正支持（见 §3.2）。至少以下风格 `meters` 含 `"3/4"`：`pop_ballad`、`healing_piano`、`baroque`（可再加 `medieval`/`opera` 等；由音乐引擎确保可用）。其他风格可继续只有 4/4 或 6/8。
- **6/8**：`celtic`/`medieval` 保持 6/8 默认（可含 4/4）；新风格按建议。
- 旧 8 个风格的 `music`/`default_*`/知识内容尽量保持不变（只新增 category/family/cover_theme 三个字段；允许修 bug/微调使得 3/4 可用）。旧测试期望的 8 个 id 仍存在且顺序可按类别重排；相关测试由各自 owner 更新。

### 2.2 `data/options.json`（新文件）

```json
{
  "keys": ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"],
  "modes": [
    {"id":"major","name":"大调（伊奥尼亚）","name_en":"Ionian / Major","mood":"明亮、阳光、治愈、积极"},
    {"id":"minor","name":"小调（爱奥尼亚 / 自然小调）","name_en":"Aeolian / Natural Minor","mood":"忧伤、安静、低沉、温柔伤感"},
    {"id":"dorian","name":"多利亚调式","name_en":"Dorian","mood":"温柔小调、带希望、民谣、治愈、空灵"},
    {"id":"phrygian","name":"弗里吉亚调式","name_en":"Phrygian","mood":"异域、紧张、神秘、暗黑、中东感"},
    {"id":"lydian","name":"利底亚调式","name_en":"Lydian","mood":"梦幻、漂浮、奇幻、空灵"},
    {"id":"mixolydian","name":"混合利底亚调式","name_en":"Mixolydian","mood":"复古、松弛、慵懒、摇滚、乡村"},
    {"id":"locrian","name":"洛克里亚调式","name_en":"Locrian","mood":"诡异、悬疑（极少用）"},
    {"id":"harmonic_minor","name":"和声小调","name_en":"Harmonic Minor","mood":"戏剧、古典、异域"},
    {"id":"phrygian_dominant","name":"弗里吉亚属（Hijaz / 木卡姆色彩）","name_en":"Phrygian Dominant","mood":"阿拉伯、埃及、西域、神秘"}
  ],
  "emotion_arcs": [
    {"id":"steady","name":"平稳推进","description":"默认：前奏轻 → A/A′ 逐步加厚 → B 推高 → A″ 最饱满 → 尾奏收束"},
    {"id":"rise","name":"平淡→渐燃","description":"前半克制，后半逐渐升温"},
    {"id":"calm_to_burst","name":"安静→爆发","description":"低能量开场，B 段起明显爆发"},
    {"id":"sad_to_relief","name":"忧伤→释然","description":"低回开场，后段转暖升华、轻轻放下"},
    {"id":"happy_to_soft","name":"欢快→温柔收尾","description":"中段热闹，后段回柔、温暖结束"},
    {"id":"intense_to_calm","name":"热烈→平静","description":"开场饱满，后段逐步收束"}
  ]
}
```
`keys` 为升号侧音名（避免等音拼写混乱；`Bb` 请用 `A#`）。`modes` 的 id 即请求值。可加额外字段，但不要改 id 名。

### 2.3 `data/instruments.json`：不改（25 件）。新风格只能选现有乐器。

### 2.4 `music_agent/knowledge.py` 新增/变更

```python
CATEGORY_ORDER = ["流行","电子","国风与融合","世界民族","摇滚与独立","嘻哈/R&B","纯音乐与氛围","古典与戏剧"]
STYLE_ORDER = [...]  # 24 个 id，按上面类别顺序（流行4、电子3、国风4、世界4、摇滚3、嘻哈1、纯音乐2、古典3）
def get_style_categories() -> list[dict]  # [{"name": 类别, "style_ids": [...]}, ...]（按 CATEGORY_ORDER）
def get_options() -> dict                 # data/options.json 内容
def get_mode_options() -> list[dict]
def get_key_options() -> list[str]
def get_emotion_arc_options() -> list[dict]
```
`get_styles()` 仍返回全部（按 STYLE_ORDER）。`get_style()` 对 24 个 id 有效。

## 3. 音乐引擎 v1.2（music-engine）

### 3.1 `compose_song(request)` 新增可选参数

旧字段全部保留：`style_id, instruments, mood, duration_seconds, complexity, bpm, title, seed, draft`。新增：

| 参数 | 取值 | 语义 |
|---|---|---|
| `key` | `"auto"`/空/None，或主音如 `"D"`，或完整调性如 `"D major"` / `"D dorian"` / `"D phrygian_dominant"` | 默认用风格 `default_key`。若为完整调性且未给 `mode`，采用其中的主音+调式；若同时给 `mode`，以 `mode` 为准。 |
| `mode` | `"auto"`/空/None，或 `options.modes` 的 id | 默认用风格默认调式（由 `default_key` 解析）。可与 `key` 组合：`tonic = key 的根音或风格默认根音`，`mode = mode 或 key 的调式或风格默认调式`。最终 `project.key = f"{tonic} {mode}"`（如 `"D dorian"`）。 |
| `meter` | `"auto"`/空/None，或风格 `meters` 中的拍号 | 默认风格 `default_meter`；不在风格 `meters` 内 → 抛中文 ValueError 列出可选拍号。 |
| `emotion_arc` | `"auto"`/空/None，或 `options.emotion_arcs` 的 id | 默认 `steady`。仅改变段落能量曲线/配器密度/力度（见 §3.3），不改调式/和弦/曲式。 |
| `bpm` | 旧行为（50–180 显式覆盖；否则风格默认） | UI 会传整数或省略。 |

- 非法值（未知 key/mode/meter/emotion_arc）必须抛中文 `ValueError`（不能静默回退）。`"auto"`/None/"" 视为未指定。
- **默认请求**（style/instruments/mood/duration/complexity，都不带新参数）必须尽量保持旧行为：project.key 仍与风格 `default_key` 完全一致（如 `"D major"`、`"E minor"`）；旧 8 风格的和弦/能量/测试尽量不变。
- 新增 project 字段（额外字段，旧字段保留）：
  ```
  "tonic": "D",
  "mode": "major",              # 选择的调式 id（major/minor/dorian/...）
  "key_display": "D 大调",      # 中文显示（用 theory.key_display_cn；多利亚→"D 多利亚调式" 等）
  "emotion_arc": {"id": "steady", "name": "平稳推进"},
  ```
  `style` 对象增加 `"category"`、`"family"`、`"cover_theme"`（保留 id/name/name_en/tagline）。
  `project.key` 改为最终调性（默认仍等于 style.default_key）。
- `scale_notes` 按最终 key；`meter`/`total_beats`/`form` 按最终拍号；校验/修改/渲染/简谱/指南须使用最终值。

### 3.2 调性与和弦的通用化

- `theory.SCALES` 新增：`locrian` [0,1,3,5,6,8,10]、`harmonic_minor` [0,2,3,5,7,8,11]、`phrygian_dominant` [0,1,4,5,7,8,10]；补齐 `MODE_ALIASES`/`MODE_CN`（含 `phrygian_dominant` 可用 `"phrygian_dominant"`/`"phrygian dominant"`/`"Hijaz"` 等别名；中文显示见 options）。`parse_key`/`scale_pcs`/`scale_notes`/`key_display_cn` 支持这些模式；`key_display_cn` 输出如 `D 多利亚调式`、`D 弗里吉亚属`、`D 和声小调`、`D 大调`、`D 小调`。
- **和弦重映射**：风格 `progression` 是以其 `default_key` 写出的调内和弦（D、G、Bm…）。当最终 key/mode 与风格 default 不同，需要把 A/B 两段进行按"音级关系"搬到新调/调式，并按目标音阶构造调内三和弦（根音用升号拼写；m/dim 等后缀按目标音阶叠三度结果决定）。可用以下规则：
  1. 用风格 `default_key` 的音阶，把每个和弦根音换成级数 0..6（例：D major 里 G=3、Bm=5、A=4；E minor 里 C=5、D=6、G=2、Em=0）；
  2. 在目标 key 的音阶上，用同一级数构造三和弦：取 scale[(d+2)%7] 与 scale[(d+4)%7] 得三度/五度，判断大/小/减/增（增和弦若引擎/解析不支持，可降级为对应大三和弦，测试接受且和弦音都在目标调内）；生成符号（`D` / `Dm` / `Ddim` 等）与 voicing；
  3. 默认 target key == 风格 default key 时，直接沿用原 progression（保证旧行为/测试不变）；只有用户真的改了 key/mode 才做映射。
  - 和弦必须全部是目标 `scale_notes` 的调内音（避免 `invalid_chords`）。若某模式（如 phrygian_dominant）的某个级数三和弦含调外音——不会，叠三度都在音阶内；注意 `chord_voicing` 可能补音，需保证组成音都在音阶内。
  - 旋律/动机/伴奏/低音/鼓 继续使用目标 `scale_pcs` 与 `chords`；修复/校验逻辑不变。
  - 测试：至少对 `D dorian`、`A phrygian`、`C lydian`、`G mixolydian`、`B locrian`、`A harmonic_minor`、`D phrygian_dominant` 分别生成并 select/fix→validate=[]；旧 8 风格默认 key 输出保持不变。

### 3.3 拍号 3/4 与情绪走向

- **拍号**：支持 `4/4`、`6/8`、`3/4`。`compose_song` 的 `meter` 仅允许风格 `meters` 中列出的；对每个 `meters` 中含 `"3/4"` 的风格，`meter="3/4"` 时 30/45/60/90 秒均须能生成：形式为偶数小节、时长偏差 ≤28%、音符/和弦/段落不变量成立、`validate`→`fix_issues`→`validate=[]`、lead 在 A/A2/B/A3 有音符。节奏/伴奏/低音/鼓/和弦等所有时间计算必须基于 `bpb=3`（不能偷偷按 4 拍产生越界/错位）。必要时为 3/4 提供按 bpb 自适应的 rhythm cells（例如把 2 小节节奏适配成 6 拍，或按风格节奏比例缩放）；由音乐引擎选择实现方式。
- **情绪走向**：`emotion_arc` 修改各段能量（基于风格能量曲线按比例/映射，clamp 0.25–1.0），并让音频能量/力度/加花等随之变化；不同 arc 的能量曲线必须不同，默认 `steady` 与旧曲线一致。建议映射（可微调，但要体现方向且各 arc 有差异；测试会断言排序/差异）：
  - `steady`: 1.0× 原曲线；
  - `rise`: intro↓、A 略低、A2 保持、B↑、A3↑↑、outro↓；
  - `calm_to_burst`: intro/A 更低，B/A3 显著更高；
  - `sad_to_relief`: A/A2 稍低，B/A3 升高（尤其 A3），outro 温柔；
  - `happy_to_soft`: intro/A/A2/B 较饱满，A3 回落、outro 更轻；
  - `intense_to_calm`: A/B 高，A3 回落、outro 轻。
  能量变化需进入 project.form 的 `energy`（简谱/指南/音频都读它）。`project["emotion_arc"]={"id","name"}`。合法性：未知 id → ValueError。**不要求**改旋律/和弦；只需能量曲线 & 由能量驱动的配器/力度/装饰音生效（若引擎某些部分不看 energy 也 OK，但至少 form energy 不同且音频 render 后有差异；测试可断言 energy 序列不同）。
- 注意 `_ensure_draft_warnings`/`draft` 机制、`fix_issues` 语义、`revision.count`（fix_issues 不计数）保持旧契约。

### 3.4 变体辅助（供多版本）

新增（放在 `music_agent/music/variants.py` 并从 `music_agent.music` 导出，或放 engine 并导出；名字固定）：
```python
def make_variant_project(project: dict, kind: str) -> dict:
    """返回用于渲染的派生工程（深拷贝，不修改入参，不写盘/不存 store）。
    kind:
      - "full": 返回 project 深拷贝；
      - "simple": 用 同一 style/instruments/mood/target_duration/seed/bpm/key/mode/meter/emotion_arc/title，
                  以 complexity="simple" 重新 compose（draft=True 后 apply fix_issues，保证 validate 为空；标题保持原标题）；
      - "accompaniment": 去掉 role=="lead" 的轨（其余轨保留；若没有剩余轨 → ValueError("这首曲子没有可用的伴奏轨…")）；
      - "no_drums": 去掉 kind=="percussion" 以及 instrument_id=="timpani" 的轨（若本就没有 → ValueError("本曲没有鼓/打击乐轨…")）；
      其他 kind → ValueError。
    """
```
- 结果工程应保持 form/bpm/meter/key/total_beats 等，只改 tracks（以及相应 instruments 元数据可保留/裁剪均可），确保 `audio.synth.render_preview(variant, out_dir)` 与 `audio.midi.write_midis(variant, out_dir)` 可正常工作。simple 变体需 validate 为空（可 fix）。
- climax（高潮切片）由后端直接切 master 音频，不需要 `make_variant_project`。

### 3.5 测试更新
- 更新 `tests/test_data_knowledge.py`：24 风格、类别、new fields、options、default key 可解析、progression 调内、default instruments 合法含 lead、知识字段齐全。
- 更新 `tests/test_music_*`：把遍历 STYLE_ORDER 的用例改为涵盖 24 个（可控制 30/45/60/90 组合数量避免测试过慢，但 24 风格至少各测一个默认时长且 8 个旧风格全时长；新风格 4 个时长抽样/轮换）；加调式/调号/3/4/emotion_arc/变体测试；旧断言（8 风格数等）更新。
- 性能：音乐测试总时长尽量 < 90s。

## 4. 音频/封面/导出（audio-export）

### 4.1 封面
- `cover.py` 主题解析：`theme = project.style.cover_theme`（若存在且是已知主题）→ 否则 `project.style.id`（旧项目兼容）→ 否则 `family` → 否则 fallback `"pop"`。`_STYLE_PALETTES` 仍作默认；project.cover.palette/scene/标题照旧。保证 24 风格的项目都能生成 1024×1024 封面；新风格至少 4–6 个代表（lofi/guofeng/japanese/arabic/epic/healing_piano 等）做冒烟测试（可复用主题构图但配色/标题不同）。不需要新主题设计（如时间充裕可加，但不要破坏现有 8 个）。
- 标题/风格英文名/中文名/调性显示按 project 字段（新项目 style 含 category 等，无影响）。

### 4.2 分轨 WAV（stems）
```python
# music_agent/audio/synth.py
def render_stems(project: dict, out_dir) -> list[str]:
    """为每条轨写 <out_dir>/stems/<track_id>.wav（44.1kHz/16bit/立体声）。
    每轨 stem = 该轨在最终混音里的实际贡献（含自身 gain/声像/混响发送与渐入渐出等；
    所有 stems 按单位增益相加应近似 master preview（允许 master 限幅带来的微小差异）。
    返回相对路径列表（按 tracks 顺序，如 "stems/lead_tin_whistle.wav"）。
    必须支持 4/4、6/8、3/4、任意 BPM、打击乐轨、timpani；不写进 preview.wav；不修改 project。
    空轨/无轨：尽量不崩（返回已写出的列表）。
    """
```
- 从 `music_agent.audio` 导出 `render_stems`。性能：60s 歌曲（3–5 轨）尽量 ≤ 2× 原 render 时间；不必追求毫秒级。保持确定性；stems 不必写入 package/zip，也不要加入 `/api/projects/<id>` 的 `files` 清单（由后端单独提供）。
- 测试：真实 engine 项目（至少 celtic 60s 与一个 5 轨风格）生成 stems：每轨文件存在、时长为 total_beats*60/bpm、非静音、无 NaN/削波；所有 stems 相加峰值/RMS 在主 mix 附近（合理误差）；4/4/6/8/3/4 至少各一例。

### 4.3 新调式/拍号/风格在 score/guide/MIDI 中
- 简谱/指南/MIDI 必须支持新调式（`key_display_cn`、`key` 字符串、`scale_notes`）、3/4 拍（拍号说明、数拍文字、曲式表、MIDI time signature）、新风格（能量/标题/调式/乐器等，不依赖旧 8 风格硬编码）。`jianpu` 的 1=主音规则对多利亚/和声小调等可用；`#/b` 标记自洽。guide 里风格相关提示按 style 动态；新风格不崩、读得通。测试覆盖一个 3/4 + 一个多利亚 + 新风格（guofeng/japanese）。
- `score.md`/`guide.md` 仍按 lead 轨生成主旋律简谱；无改动需求（编曲台里的每轨乐谱由前端 notation 模块做）。

### 4.4 测试
- 更新 audio 测试：不要因 STYLE_ORDER 变 24 而让集成测试超时；用 8 个代表风格（含新风格）测封面/音频；保留旧 49 项并新增 stems/3-4/多利亚/新风格测试。所有测试必须绿。

## 5. Agent 后端 / 服务端（agent-backend）

### 5.1 参数贯通
- `/api/agent/run` 的 `params` 增加可选字段：`key`（"auto"或主音/完整调性）、`mode`（"auto"或调式 id）、`meter`（"auto"或拍号）、`emotion_arc`（"auto"或 arc id）；`bpm` 已有。工具 `compose_song` 的 schema/参数新增 `key/mode/meter/emotion_arc`；本地规划器把 params 中这些值透传给 `compose_song`（"auto"/None/"" 不传）；LLM prompts/工具 schema 同步加入，并在系统提示词里告知可选调式/调号/拍号/情绪走向（从 knowledge/options 动态取）。本地规划器在新建歌曲的交付说明/摘要中提到最终调性、拍号、BPM、情绪走向（若与默认不同）。修改流程（`revise_song`）不变；不需要支持改调式/曲风的动作（想换调式就重新生成）。
- 本地 `intent.extract_song_params` 可选择性解析消息里的调式词（多利亚/弗里吉亚/利底亚/混合利底亚/洛克里亚/和声小调/弗里吉亚属）、"3/4"、情绪走向词；非必需但加分；UI 以 params 为主。
- 新歌曲 `params` 中出现非法值时，工具报错→本地规划器给出中文提示并回退默认/缺省；不要崩。
- `/api/bootstrap`：`styles` 现在 24 个（带 category/family/cover_theme 等全部展示字段，去掉 music）；新增：
  ```json
  "options": {
    "keys": [...], "modes": [...], "emotion_arcs": [...],
    "categories": [{"name":"流行","style_ids":[...]}, ...]
  }
  ```
  （直接来自 knowledge）。`/api/config` 不变。旧字段保留。

### 5.2 编曲台（studio）接口

**`GET /api/projects/<id>/studio`** → 200：
```json
{
  "ok": true,
  "project": { ...完整 project（含 tracks/notes/form/chords/key/mode/...）... },
  "stems": [
    {"track_id": "lead_tin_whistle", "url": "/files/<id>/stems/lead_tin_whistle.wav?v=<updated_at>", "duration_seconds": 60.0}
  ],
  "master_url": "/files/<id>/preview.wav?v=<updated_at>",
  "zip_url": "/api/projects/<id>/package.zip",
  "files": [ ...同 /api/projects/<id> 的 files 清单... ],
  "validation": {"passed": true, "errors": 0, "warnings": 0, "issues": []}
}
```
- 必须确保 stems 当前有效：若缺任何轨 stem、或 stems 记录的最后渲染版本与 `project.updated_at` 不一致，则调用 `audio.synth.render_stems(project, project_dir)`（用锁防止并发重复渲染）；把 `<project_dir>/.stems_state.json`（`{"updated_at": ...}`）作为缓存状态（隐藏文件，不进 files/package）。首次为旧作品生成 stems 可能需几秒，接受。
- 需要保证 `preview.wav`、`cover.png` 等存在（旧项目已有）；若缺 preview，可调用 render_preview 补齐。
- `validation` = `validator.validate(project)` 的结果；正常项目的 issues 为空；手写编辑后可能带 warning。
- 提供 stems 文件访问：`GET /files/<id>/stems/<track_id>.wav`；以及 variants 文件：`GET /files/<id>/variants/<kind>/preview.wav`（由现有 `/files/` 路由支持或显式允许，注意防路径穿越；仅允许工程目录内、隐藏文件不提供；MIME audio/wav）。
- 并发：对同一工程的 studio/notes/variants/agent 操作加简单互斥（可选但推荐）。

**`POST /api/projects/<id>/studio/notes`** 手写乐谱保存：
- 请求体：`{"track_id": "lead_tin_whistle", "notes": [{"start": 8.0, "dur": 0.5, "pitch": 74, "vel": 90}, ...]}`（`vel` 可省，默认 88；也接受只有 start/dur/pitch）。
- 规则与校验（失败 → HTTP 400 `{"ok":false,"error":"中文原因"}`）：
  - 工程/轨必须存在；track 必须 `kind != "percussion"`（打击乐轨暂不支持手写；返回中文说明）。
  - `notes` 必须 list，长度 ≤ 3000；每项 start/dur 为数字、pitch 为整数；`dur > 0`；`start >= 0`；pitch 在乐器 `range` 内（instrument 从 knowledge 查；找不到则放行但范围 0–127）；`start+dur` 不超过该 start 所在 section 的末尾（允许跨小节、不能跨段；误差 1e-6）；否则 400 并指出第几个音符/原因。
  - 写入：为每音补 `name`（midi_to_name）、`vel`（默认 88，clamp 1–127）、`section`（按 start 所在段）；按 start,pitch 排序；替换该轨 `notes`；不自动 fix、不自动改 motif/chords/其他轨。
  - 记录修订：`project.revision.count += 1`，`revision.history.append({"at": iso, "summary": "手动编辑「<track.name>」：N 个音符", "actions": [{"type":"manual_edit","track_id":..., "note_count":N}]})`；`updated_at` 由 store.save 更新。若 notes 与原轨完全一致 → 可 no-op（不计数，直接返回）。
  - 重新生成产物：保存 project.json，然后 `render_preview`、`render_stems`、`write_midis`、`write_score`、`write_guide`、`export_package`（封面不变可复用缓存；`.audio_state.json`/`.stems_state.json` 同步）；然后返回与 GET studio 相同结构 + `"saved": true`。注意调用 audio 前先 `store.save(project)` 更新 updated_at，并保证 audio 指纹用新工程（export_package 会基于指纹重渲染/重打 zip；确保不因缓存发旧音频）。要刷新 `stems` 状态文件。
  - 若新 notes 导致 validator 有 warnings：照常保存并返回 validation（UI 显示提示）；不报错。
- 返回 200：`{ok:true, saved:true, project, stems, master_url, zip_url, files, validation}`。

### 5.3 多版本接口

**`POST /api/projects/<id>/variants`**（同步执行，前端超时 ≥ 180s）：
- 生成并写：
  - 完整版：不复制；返回 master preview URL + track MIDI? 只返回预览 URL；`duration_seconds`。
  - `simple` 精简版：`make_variant_project(project, "simple")` → 渲染到 `<proj>/variants/simple/`（调用 `audio.synth.render_preview(v, dir)`，可另写 `<dir>/tracks/*.mid` via write_midis）；返回 `preview.wav` URL。
  - `accompaniment` 纯伴奏：`make_variant_project(project, "accompaniment")` → 渲染到 `variants/accompaniment/`；若 ValueError → `available:false, reason`。
  - `no_drums` 无鼓版：`make_variant_project(project, "no_drums")` → 渲染到 `variants/no_drums/`；不可用则 available:false。
  - `climax` 高潮切片：切 master `preview.wav` 的声音：从 B 段起点到 A3 段终点（含）；加 0.15s 淡入 / 0.4s 淡出；用 numpy+wave 或等价实现；写 `variants/climax/preview.wav`；`duration_seconds` = 切片时长；若 master 缺失先 render_preview；若 B/A3 缺失则 available:false。切片应保持 44.1k/16bit/立体声。
  - 若某变体渲染失败/不可用：不影响其他版本，该条 `available:false` + `reason`；整体仍 200（全部失败才 500/error）。
  - 写 `<proj>/variants/index.json`：`{"project_updated_at": <project.updated_at>, "generated_at": iso, "versions": [...]}`；版本条目：
    ```json
    {"id":"simple","name":"精简版","description":"配器更清爽、层次更简洁的版本","available":true,"url":"/files/<id>/variants/simple/preview.wav?v=<updated_at>","duration_seconds":57.6,"midi_files":[{"path":"variants/simple/tracks/01_lead_....mid","url":"/files/..."}]}
    ```
    full 条目的 url = master preview URL；midi_files 对 climax 可空数组。
  - 返回：`{"ok":true,"project_id":id,"generated_at":...,"versions":[...]}`。`url` 必须是可直接访问的 URL（带 `?v=` 防缓存）。文件名固定 `variants/<kind>/preview.wav`；MIDI 在 `variants/<kind>/tracks/`。
- **`GET /api/projects/<id>/variants`**：读取 index；若 `project_updated_at == project.updated_at` → 200 `{"ok":true,"project_id":id,"versions":[...]}`；否则 `{"ok":true,"project_id":id,"versions":[],"stale":true}`（不重新生成）。若没有 index → versions=[]。
- 版本生成的文件不加入 `/api/projects/<id>` 的 files 清单、不打进主 package.zip。任何笔记保存/agent 修改导致项目的 updated_at 变化后，旧 index 自动视为 stale（GET 返回空）。
- 测试：celtic 项目生成 5 版（full/simple/accompaniment/no_drums/climax 均 available）；无鼓的 style（如 medieval 默认无鼓？medieval default 有框鼓；用 ambient_electronic 或 healing_piano 测 unavailable）；切片时长 = B+A3 时长（±0.05s）；stems/variants URL 可 GET；`.audio_state`/`.stems_state` 不暴露；防穿越。测试用 15–30s 短曲降低耗时。

### 5.4 文件服务与安全
- `/files/<id>/<path>` 允许访问工程目录内普通文件（preview、cover、tracks、stems、variants 等）；继续拒绝路径穿越；隐藏文件（`.` 开头）拒绝；支持 `?download=1`。`files` 清单仍只包含业务文件（不含 stems/variants/project.json/package.zip/隐藏状态）。
- `/api/projects/<id>` 返回保持旧结构（project、files、zip_url、guide、score）；不要破坏前端旧逻辑。可增加 `has_stems` 等可选字段，但不必。
- `/api/bootstrap` 更新见 §5.1；`/api/projects` 摘要保持。
- 更新 `tests/test_server.py` 里对 8 风格的断言；新增 studio/stems/notes/variants e2e 测试（临时 runtime、临时端口、15–30s 曲目，控制耗时；可只用本地规划器生成）。
- CLI/app 仍可用；不必为 studio/variants 增加 CLI。
- 更新 `music_agent/agent/prompts.py` 工具 schema：`compose_song` 新增 `key/mode/meter/emotion_arc` 参数描述；系统提示词列出调式/情绪走向/各风格可用拍号，并要求尊重 UI 已选值。`get_style_card` 含 category/meters 等。LLM/本地测试相应更新；不要破坏 LLM mock 测试。

## 6. 乐谱与写谱模块（notation；新文件）

文件：`web/notation.js`、`web/notation.css`（+ 可选测试 `tests/notation_pure.test.cjs`）。无外部依赖、无构建；通过 `<script src="/static/notation.js">` 加载（在 arrange.js/app.js 之前）。
对外：`window.MuseNotation`（并支持 CommonJS `module.exports` 以便 Node 测试纯函数）。

### 6.1 API
```js
const ctrl = window.MuseNotation.mount(container, {
  project,      // 完整 project（含 tracks/form/chords/key/scale_notes/meter/bpm/total_beats）
  track,        // 选中的一条 track（含 notes/role/instrument_id/kind/name）
  instrument,   // 可选：乐器元数据（至少 {id,name,range:[lo,hi],roles,...}）
  editable: true,
  onChange: (notes) => {},   // 每次增删改后回调，传完整 notes 拷贝（不改原数组）
  onError: (message) => {}   // 可选：新增失败/越界等提示
});
// ctrl: { setView(view), getView(), setEditable(bool), setNotes(notes), getNotes(), deleteSelected(), undo(), redo(), downloadSVG(filename?), destroy() }
```
- 模块自己渲染：视图 tabs + 编辑工具条 + 乐谱/卷帘 SVG；样式全部用 `.notation-*` 前缀，变量带 fallback（可参考 `web/styles.css` 的颜色/字体 token 但不要依赖未定义变量）。容器宽度自适应（945px 可用），长曲可横向滚动；设计风格与现有产品一致（奶油纸/墨绿/陶土橙/衬线标题）。不要用外部字体/图片/CDN。
- **视图**：
  - 对 `track.kind !== "percussion"`：`staff`（五线谱）、`tab`（吉他/贝斯六线/四线谱）、`jianpu`（简谱）、`roll`（钢琴卷帘）。默认 `staff`。
  - 对 `track.kind === "percussion"`：只显示 `drum`（鼓谱/节奏网格，读）；不提供写谱。
  - 每轨的乐谱都是**该轨自己的音符**（`track.notes`）；标题显示 track.name/instrument 名称。
- **只读/可写**：`editable` 时，`staff`、`tab`、`roll` 可编辑；`jianpu` 只读；`drum` 只读。`editable` 为 false 时全部只读（仍可切换视图/下载）。调式/拍号/和弦/段落标记按 project 显示；不修改 project/track 原对象（内部深拷贝后再改）。
- **读谱渲染要求（必须清晰、正确、不崩）**：
  - `staff`：五线谱；高音/低音谱号按乐器音域/角色选择（cello/bass 类用低音谱号；其余高音）；显示调名（project.key_display 或 key）、拍号、小节线、小节号、段落标记；音符按实际时值画（全/二分/四分/八分等；带符干；可用简化符尾）；变音号、加线（ledger lines）；同时发声音符（和弦/多声部）尽量纵向叠放；音符可选中高亮。简化可接受（不需要出版级排版），但音高与时间必须对应、可读。建议无调号、用临时升降号（#）标出所有变化音；按调内音写谱映射（见下）。 
  - `tab`：吉他 6 线或贝斯 4 线（`instrument_id=="bass"` 用 4 线 E A D G；原声/电吉他及"吉他改编"用 6 线标准调弦 E A D G B E，从低到高 MIDI 40,45,50,55,59,64）；每条弦一行、品位数字落在对应节拍位置；小节线、品位数字可读；映射选取合理品位（0–19/24），尽量低把位/少跳动；超出吉他音域的音符可省略并在视图上方提示（不能崩）。显示弦名（E A D G B E / E A D G）。
  - `jianpu`：1=主音；数字 1–7 按 `project.scale_notes` 的级数（或等价：首调音级）；高低八度用点/撇号；显示小节线、时值（下划线或标注拍数，参照 `score.md` 风格）、休止/延音可简化；调外音用 #/b 标记；标题显示 `1=<主音>`、拍号。
  - `roll`：竖向音高网格（范围覆盖乐器/音符，行高可读）+ 横向时间网格（拍/小节/段落阴影、小节号）；音符为圆角矩形（按 track 颜色或主题色）；可点击添加/选择、拖动移动、拖动右边缘改时值；选中高亮；显示音名/时间提示。长曲横向可滚动；尽量保持可见范围合理（不需要完美滚动定位）。
  - `drum`：鼓谱/节奏网格：行 = 本轨出现的鼓件（kick/snare/hat 等，按 GM 键位映射名称；未知键位标 "鼓件N"），列 = 小节/拍；命中的格子高亮；显示小节线与图例；只读。
- **写谱交互（editable）**：
  - 工具条：视图 tabs；时值选择（0.25/0.5/0.75/1/1.5/2/4 拍，默认 1 拍；标签如 十六分/八分/附点八分/四分/附点四分/二分/全音符）；`tab` 视图显示品位输入（0–19，默认 0）；`undo` / `redo` / `删除所选` / `下载 SVG`（当前视图）；可加简短操作提示。
  - 点击空白处新增音符（`staff`、`tab`、`roll`）：`start` 为点击位置吸附到网格（建议 0.25 拍或 0.5 拍，取整到最近合法网格）；`dur` 为当前时值；`vel` 默认 90。新增必须落在某个 section 内且 `start+dur ≤ section 结束`；否则不新增并调用 `onError("超出段落范围…")`（或自动缩短，但要一致且提示）。同一位置重复点击同音高的处理：避免重复叠加（若已存在同 start 且同 pitch 的音，选中它）。
    - `staff`：点击处 y → 音高（建议吸附到当前调式 `scale_notes` 内的音；用临时升降号显示；若点击位置附近已有音符则选中它而不是新增）；x → start。工具条时值作为 dur。点击已有音符选中；Delete/Backspace 删除选中（编辑器聚焦时）。
    - `tab`：点击某弦某拍位置 → 音高 = 该弦空弦 + 当前品位；单击已有品位数字选中；Delete 删除。
    - `roll`：点击网格 → 按行音高/列时间新增；点击音符选中；拖动移动（时间吸附网格、音高吸附半音或音阶？用半音/半音行）；拖动右边缘改 dur（吸附网格，≥0.25）；Delete 删除。
  - `jianpu` 只读；`drum` 只读。
  - 增删改后：`onChange(notes)`（完整 notes 数组拷贝，带 `{start,dur,pitch,name,vel,section}`；保持按 start,pitch 排序；不修改其它轨/工程）。`name` 用 `C4=60` MIDI 规则；`section` 由 start 所在段得出。维护 undo/redo 栈（可 cap 50）；每次操作可撤销。切换视图保留当前编辑数据；`setNotes(notes)` 重置数据与历史（arrange 保存/重置时用）。
  - 不调用后端、不发网络请求；不写全局 document 事件（键盘监听只绑定在容器/聚焦元素上，避免干扰 app.js）；操作后不抢全局快捷键。
  - 纯函数导出：`MuseNotation._internals`（如 `midiToName`, `nameToMidi`, `findSection`, `snap`, `notesToStaffModel`, `notesToTabModel`, `notesToJianpuModel`, `notesToDrumModel`, `normalizeNotes`, `mapToGuitar`, `mapToBass` 等），至少覆盖：音名/MIDI、段落判定、吸附、吉他/贝斯映射（含边界）、jianpu 数字/八度、音符归一化/排序/边界校验、增删移动的核心逻辑；写 Node 测试并在完成报告中给出运行命令与结果（可 `node --test`；CommonJS 导出）。如时间紧至少做纯函数测试 + `node --check`。
  - 空轨（notes=[]）时所有视图正常显示空谱/提示，不崩；多轨切换由 arrange 重新 mount。

## 7. 编曲台模块（arrange；新文件）

文件：`web/arrange.js`、`web/arrange.css`。通过 `<script src="/static/arrange.js">` 加载（在 notation.js 之后、app.js 之前）；依赖 `window.MuseNotation`。全局：`window.MuseArrange`。

```js
const ctrl = window.MuseArrange.mount(container, {
  projectId,            // 必填
  instruments,          // bootstrap 的乐器数组（或 map；用于名称/音域）；可缺省，缺省时从 /api/bootstrap 兜底
  onBack: () => {},     // 点击"返回制作台"
  onToast: (msg, type) => {},   // 可选；type: 'info'|'success'|'error'
  onProjectUpdated: (project) => {}  // 保存成功后回调（app.js 用来更新结果卡/状态）
});
// ctrl: { destroy(), refresh() }
```
- `mount` 内部请求 `GET /api/projects/<id>/studio`；加载中显示骨架/旋转提示；错误显示中文错误 + 重试；404 提示作品不存在。
- 页面由 arrange 自己在 container 内渲染（app.js 只提供空容器和进入/离开控制）。视觉与现有产品一致：奶油底、墨绿/炭黑、陶土橙，衬线标题，细线/编号；可用 `web/styles.css` 的 CSS 变量但加 fallback；离线无外链。
- **布局/功能**：
  1. 头部：eyebrow "编曲台 / ARRANGE"；作品标题；meta chips（曲风、调性/key_display、BPM、拍号、时长、修订次数）；`返回制作台` 按钮（调 onBack）。
  2. 传输条：播放/暂停按钮、当前时间/总时长、点击进度条跳转（可选）、重播；播放使用 **WebAudio**：并行 fetch 每条轨的 stem WAV → `decodeAudioData` → 每轨一个 `AudioBufferSourceNode` + `GainNode` 同步 `start(0, offset)`；暂停/停止/seek；`requestAnimationFrame` 更新播放头与时间。首次点击播放时 resume AudioContext（用户手势）。Stems 加载中显示 loading；若 WebAudio 不可用/解码失败：提示并 fallback 到 `<audio src=master_url controls>`（静音/独奏禁用），不能崩。 
  3. 多轨时间线：顶部段落带（前奏/A/A′/B/A″/尾奏，按 form 的 start_beat/duration/total_beats 比例）、小节刻度；下方每条 track 一行：轨名（图标+名称/角色/乐器）、Mute（静音）、Solo（独奏）、音量滑块（0–100%，默认 100%）、音符块（颜色按轨/角色，位置/长度按 start/dur 映射到全曲时间轴；percussion 用短块或条纹表示）。被选中的轨高亮；点击轨/音符/空白选中该轨并打开/切换下方编辑器。轨道多时纵向滚动；长曲时时间线横向可滚动（或适应宽度；至少不得把页面撑出横向溢出；在 945px 可用）。播放头竖线随播放移动；点击时间线/小节尺可 seek（可选）。
  4. 音频混音逻辑：每个轨音量/静音/独奏实时作用于 GainNode（`gain = volume * (mute?0:1) * (soloElsewhere?0:1)`）；播放中调整即时生效；solo 规则：有任一轨 solo 时，仅独奏轨可闻（未 solo 轨静音）。默认全部可闻。播放头/时间随播放更新；暂停保留位置或重置（自行决定，需可预期）。播放到结尾自动停止并归零/可重播。切走或 destroy 时停止所有 source/close 或不留定时器。
  5. 乐谱编辑器区：标题"乐谱与写谱" + 当前轨名/乐器 + 提示；容器挂载 `MuseNotation.mount(editorEl, {project: currentProject, track, instrument, editable: track.kind!=="percussion", onChange: handleNotesChange, onError: msg => toast/err})`。乐谱编辑会更新轨道 draft 和时间线音符块（只针对当前选中轨），标记"未保存"；提供 `保存并重新合成` 按钮（POST notes；期间禁用；成功后用返回的 project/stems/validation 刷新全部：时间线、播放器（重新加载 stems，停止当前播放）、编辑器（setNotes/重新 mount）、验证问题展示；`onProjectUpdated(project)`；toast 成功）；`放弃修改`（重新从服务器取 studio 或恢复原 notes，重建编辑器）。切换轨道时若当前轨有未保存修改：用 `window.confirm("当前轨有未保存的修改，切换将丢弃，继续吗？")`（可测试；Playwright 会处理 dialog），或禁用切换并提示——二选一，需明确且不丢数据（推荐 confirm）。 
  6. 验证提示：显示 `validation.issues`（若无问题显示"乐谱校验通过"；有 warning 列出前若干条并提示"手写音符不会被自动改动；可继续修改或回到制作台让 AI 修正"）；`out_of_scale`/`strong_beat_non_chord` 等可能出现在手写后。不要显示原始英文 code 给用户（可小字）。 
  7. 保存 API：`POST /api/projects/<id>/studio/notes`，body `{track_id, notes}`；超时 120s；注意处理 400 中文错误（toast/错误条）。保存返回结构见 §5.2；保存后 `updated_at` 变化，stems URL 带新 `?v=`。重新加载音频时清空旧 AudioBuffers。
  8. 可访问性：按钮 title/aria-label；键盘 Delete 在编辑器内生效；不要因全局事件导致页面其它区域输入受影响。响应式：桌面 945–1400 正常；窄屏（<860）堆叠；不横向溢出整个页面（时间线自身可滚动）。
  9. 可测试的 DOM 标识（供 lead Playwright）：`#arrangeRoot`（app.js 容器）、arrange 根 `.arr-root`、播放按钮 `[data-arr="play"]`、轨行 `[data-arr-track="<track_id>"]`、静音 `[data-arr="mute"]`、独奏 `[data-arr="solo"]`、音量 `[data-arr="vol"]`、保存按钮 `[data-arr="save"]`、放弃 `[data-arr="reset"]`、验证区域 `[data-arr="validation"]`、返回 `[data-arr="back"]`、时间线容器 `[data-arr="timeline"]`、编辑器容器 `[data-arr="editor"]`；notation tabs/controls 由 notation 定义（建议 `data-notation-view`, `data-notation-duration`, `data-notation-fret`, `data-notation-undo`, `data-notation-redo`, `data-notation-delete`, `data-notation-download`）。请在完成消息中列出自测结果与标识。 
- arrange 不直接改 app.js；与 frontend 的接口仅上述 mount/callback 与 DOM 容器。`onBack` 由 app.js 切回制作台并销毁/保留 controller（销毁请调 ctrl.destroy() 停音频）。 
- arrange 用到的 API 字段若与后端实现有出入，先消息 agent-backend/lead。

## 8. 主应用前端（frontend）

写作用域：`web/index.html`、`web/styles.css`、`web/app.js`。不要重写 notation/arrange；但要在 index.html 引入：
```html
<link rel="stylesheet" href="/static/notation.css">
<link rel="stylesheet" href="/static/arrange.css">
...
<script src="/static/notation.js"></script>
<script src="/static/arrange.js"></script>
<script src="/static/app.js"></script>
```
（顺序：notation → arrange → app；CSS 可放在 styles.css 前后，注意作用域。）

### 8.1 子风格选择
- `/api/bootstrap` 返回 24 styles（含 `category`、`family` 等）与 `options`（keys/modes/emotion_arcs/categories）。兼容旧后端：若缺字段，可回退旧 8 风格逻辑。
- 左侧「曲风」区改为：**类别选择**（8 个类别 chips/tabs，显示名称 + 数量可省）+ **该类别下的子风格选择**（紧凑卡片/列表，保持现有视觉风格）。选中子风格后展示知识卡摘要（同现有 styleNote 逻辑：tagline/description/BPM/调式/拍号/代表乐器/caveat/"在图鉴里读完整故事"）。默认选中当前 `state.styleId` 的类别；切换类别时可选该类别的默认第一个或保持原选择（若原选择不属于本类）。加载作品时自动定位到该风格所属类别。
- 风格图鉴页：按 8 大类别分组展示 24 张卡（保留现有 atlas 卡片内容与"用这个曲风创作"按钮）；索引导航按类别分组或列出全部；标题/文案把"八间/8 种"更新为 24 种/8 大类。保持美观与可读；长页面没问题。 
- 首页/步骤/示例文案更新："24 种风格（8 大类）"；4 个灵感卡可换成有代表性的（例如 雨夜凯尔特 / 霓虹古风或现代融合 / 治愈钢琴 / Lofi 夜行 / 巴洛克晨光 / 古埃及…；示例必须来自实际存在的 style id，一键设置类别+子风格+乐器+情绪+时长；点击后按现有逻辑直接运行）。 
- 乐器的默认选择、风格切换重置逻辑沿用（使用所选 style 的 default_instruments/instruments、meters 等）。

### 8.2 进阶设定（新参数）
在左侧面板（可放在"编曲复杂度"之后，或可折叠的「进阶设定」区块，默认折叠也可，但必须能发现、易用；945px 下不拥挤）：
- **调式**：下拉（`options.modes`；第一项"AI 自动（随曲风）"→ `mode:'auto'`）。可附当前选择说明。
- **调号（主音）**：下拉（`options.keys`；"AI 自动（随曲风）"→ `key:'auto'`）。
- **速度 BPM**：默认"自动（随曲风）"；可切到手动并用数字输入/滑杆（50–180）。用 state.bpm（null=auto）；切换风格时保留 auto/手动值（合法范围内）。
- **拍号**：选项来自当前风格 `style.meters`（加"AI 自动（随曲风）"→ `meter:'auto'`）；若当前手选值不在新风格 meters 内，切风格时重置为 auto。至少支持 4/4、6/8、3/4（按风格可用列表显示）。
- **情绪走向**：下拉（`options.emotion_arcs`；"AI 自动（平稳推进）"→ `emotion_arc:'auto'`）。
- 状态与发送：`state` 增加 `mode`, `key`, `bpm`, `meter`, `emotionArc`（默认 auto/null）；生成请求 `params` 增加这些字段（auto/空值不要传或传 null，具体与 agent-backend 约定：建议 auto 时省略字段、bpm 自动时省略、其它传字符串；与 agent-backend 对齐）。加载已有工程时从 `project.mode`/`project.tonic`/`project.key`/`project.emotion_arc`/`project.bpm`/`project.meter` 回填控件（旧项目缺少时从 key 解析，mode/emotion_arc 缺省 auto/steady）；"再做一首"清空或保留用户当前设定（保持可预期；建议保留设定，仅清空结果）。 
- 作品卡 meta：调式显示用 `project.key_display || project.key`（如 "D 多利亚调式"）；BPM/拍号/时长仍显示实际值；如果用户选了非默认，可显示与目标一致；可以在 meta 中显示"情绪走向"（若有）。 
- 生成运行中的旁白/交付说明由后端负责；前端不必额外拼。

### 8.3 多版本（结果卡）
- `RESULT_TABS` 增加 `{"id":"versions","label":"多版本"}`（或放在"制作包"内；tab 更清晰，放在 tabs 最后）；该面板显示：
  - 说明："同一首曲子的多个版本：完整版、精简版、纯伴奏、无鼓版、高潮切片。"
  - 按钮 `生成多版本`（id 如 `versionsGenerateBtn`）；点击 `POST /api/projects/<id>/variants`（超时 ≥180s；loading/禁用；错误提示）。进入该 tab 时可先 `GET /api/projects/<id>/variants` 取缓存（若 stale/空则显示生成按钮）。生成后缓存到 state（按 project id+updated_at），渲染 5 个版本卡：名称、描述、时长、`<audio controls>`（或简单播放按钮；用返回 url，旧项目无版本时按钮可用）、`下载 WAV` 链接；不可用版本显示原因。生成/修改/载入新工程后重置版本缓存。若保留失败重试。 
  - 版本卡视觉与页面一致（可参考制作包文件列表），不要求复杂波形。 
  - 确保同一页面已有 `<audio id="audioEl">` 用于主播放器；多版本卡片用独立的 `<audio controls preload="none" src=...>`；不冲突。
- 结果卡"制作包"文件清单仍来自 `/api/projects/<id>` 的 files（不含 stems/variants）；不要把它改成版本列表。

### 8.4 编曲台接入
- 顶部导航 `VIEWS` 增加 `'arrange'`，label "编曲台"；index.html 增加导航项 `<a class="nav-link" data-view="arrange">05 编曲台</a>`（编号按现有规律调整；原来 01–04，新增 05；样式延续）。新增 `<section class="view" id="view-arrange" hidden>`，内含标题/说明/`<div id="arrangeRoot"></div>`（arrange 会填满/自行渲染；也可只放容器让 arrange 全权渲染，但保留与其它 view 一致的 padding/居中外层或让 arrange 自己处理外层；设计好容器在 945px 下无横向溢出）。 
- 结果卡操作区增加按钮 `打开编曲台`（id 如 `openArrangeBtn`；有当前作品时可见/可用）；点击后 `navigate('arrange')`。作品集/历史：载入作品卡后"打开编曲台"可用；用户也可点导航"编曲台"——若当前没有作品，显示空态（提示先生成或到作品集选择）而不是报错；若已有当前作品则挂载。 
- 导航到 arrange 时：若 `state.project`（或当前作品 id）存在，调用 `window.MuseArrange.mount(document.getElementById('arrangeRoot'), { projectId, instruments: state.instruments, onBack: () => navigate('studio'), onToast: toast, onProjectUpdated: (project) => { /* 更新 state / 标记结果需要刷新 */ } })`；切换离开时调用上次 controller.destroy()（停音频），再次进入重新 mount（或 refresh）。若 `window.MuseArrange` 未加载，显示友好错误。 
- 从编曲台返回制作台后，结果卡应能反映保存后的工程（可重新 GET `/api/projects/<id>` 并更新 state.project/渲染结果卡；或至少 audio src 版本变化；若不好做，至少在下次操作/载入时刷新）。由 `onProjectUpdated` 更新 state 中的 project 摘要（title/updated_at 等），返回时不需要完整重绘也可，但要确保用户回到制作台能听到/下载最新版本（重新 fetch detail + 更新 result 数据）。实现方式自定，验收会检查：在编曲台保存后返回制作台，结果卡播放/下载 zip 对应新音频（或至少刷新后一致）。 
- 作品加载后页面切换：现有 `navigate(view)` 逻辑、hash、滚动行为扩展；确保 `view-arrange` 的显示/隐藏、导航高亮正常；不要破坏原有四个视图。
- 键盘/焦点：编曲台的键（Delete 等）不要抢制作台输入框；离开时清理。 
- 可测试标识：`#view-arrange`、`#arrangeRoot`、`#openArrangeBtn`、`#versionsGenerateBtn`、版本卡 `[data-version-id]`、结果卡保持旧 id。提供完成报告（改了哪些函数/测试/截图）。

### 8.5 其他
- 既有功能（欢迎页、生成、修改、问制作人、作品集、图鉴、小课堂、设置/LLM、多版本、响应式、无外链）不能回归。保持 945px 完整体验（新增内容可滚动，但页面不得横向溢出）。 
- 长文案/标题仍要精致、面向零基础；键盘可操作、aria-label；错误/加载状态清晰。 

## 9. 验收（lead 会做）

1. 全量 `$PY -m unittest discover -s tests` 全绿（至少含旧 334 项更新 + 新增测试）；`node --check web/app.js web/notation.js web/arrange.js`；`node --test` 纯函数测试（notation）通过。
2. 24 风格 × 默认编制 compose→validate→fix→validate 为空；时长/不变量；新调式/keys/3/4/情绪走向抽测；`make_variant_project` 测试；stems 测试；server 新接口测试。
3. Playwright（lead，1280/945/390）：
   - 类别/子风格选择与生成（例如 guofeng、lofi、japanese、epic）；
   - 进阶设定：选 D 多利亚、拍号 3/4（在支持风格）、手动 BPM、情绪走向 → 生成；结果 meta/简谱/指南/封面显示正确；validate 修复循环正常；LLM 模式 mock/本地不受影响；
   - 多版本 tab 生成 5 版，可播放/下载；
   - 编曲台：加载工程（含旧作品），各轨 stem 加载，播放/暂停/seek 可选，mute/solo/音量生效（至少有 DOM/状态验证与音频元素/时间走动），轨道切换，乐谱 4 视图 + 鼓谱，五线谱/六线谱/钢琴卷帘写谱（添加/删除/撤销），保存后重新合成、返回制作台后结果卡更新，校验 warnings 展示；
   - 无 console/page 错误、无横向溢出、旧功能回归。
4. 文档/截图/示例/评估更新（lead 负责）；最终 8420 服务运行验证；提交 git。

## 10. 写作用域（严格）

| 成员 | 可写文件 |
|---|---|
| music-engine | `data/styles.json`、`data/options.json`、`data/instruments.json`（尽量不改）、`music_agent/knowledge.py`、`music_agent/music/**`、`tests/test_music*.py`、`tests/test_data*.py` |
| audio-export | `music_agent/audio/**`、`tests/test_audio*.py` |
| agent-backend | `music_agent/agent/**`、`music_agent/store.py`、`music_agent/server.py`、`app.py`、`cli.py`、`tests/test_agent*.py`、`tests/test_intent.py`、`tests/test_server.py`（可新增 `tests/test_variants*.py`、`tests/test_studio*.py`） |
| frontend | `web/index.html`、`web/styles.css`、`web/app.js` |
| notation | `web/notation.js`、`web/notation.css`、`tests/notation_pure.test.*` |
| arrange | `web/arrange.js`、`web/arrange.css` |
| lead | `docs/**`、`README.md`、`scripts/**`、`examples/**`、`tests/test_integration*`、`.github/**`、`requirements*`、`.env.example`、`run.bat`、`docs/CONTRACT*.md` |

**通用要求**：不要改别人的文件；需要变更接口先消息 lead 并更新本契约；不要 `git commit`；不要删除现有 runtime 作品（lead 负责）；测试用临时目录/临时端口（不要占用 8420；`runtime/_v12_test` 之类用完清理）；不要引入新第三方依赖（Python 仅 numpy+Pillow；前端原生 JS）；不要外链/CDN。完成后向 lead 发 **简洁报告**：完成内容、关键文件、测试命令与结果、已知风险/未完成项。遇到阻塞/契约冲突立即消息 lead。

## 11. 快速时间线建议

- music-engine / audio-export 先落数据/引擎/音频接口（其余人按契约并行，可先用契约中的 mock/桩做界面；最终必须真实联调）。 
- agent-backend 的 studio/variants 接口可与前端并行；arrange/notation 可先用 `/api/projects/<id>` 结构与 mock；lead 在关键接口落盘后做联调与 Playwright。 
- 尽量在完成第一个可联调版本时先消息 lead，而不是全部做完才汇报。
