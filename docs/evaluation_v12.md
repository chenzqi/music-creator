# v1.2 扩展评估：24 曲风 / 调式 / 多版本 / 编曲台与手写乐谱

> 评估时间：2026-12-21（Asia/Shanghai）  
> 环境：Windows 11 · Python 3.12.14 · numpy 2.3.5 · Pillow 12.3.0 · Node 24 · Chromium（Playwright）  
> 自动测试最终结果：`Ran 435 tests in 288.266s — OK`；Node 乐谱测试 `45/45`  
> 服务：`127.0.0.1:8423`（独立、全新临时 runtime，本地规划模式）；另用 `127.0.0.1:8422` 做浏览器 QA  
> 复现：`python scripts/evaluate_v12.py --base http://127.0.0.1:8423 --duration 30 --out docs/evaluation_v12_data.json`  
> 原始数据：[`docs/evaluation_v12_data.json`](evaluation_v12_data.json)；浏览器 E2E 与截图见 §7、[`screenshots/`](screenshots/)  
> v1.0（8 风格基础版）评估见 [`evaluation.md`](evaluation.md)。

## 1. 目的与方法

回答四个问题：

1. **扩展是否真的可用**：16 个新增子风格、9 种调式/12 个调、3/4 拍、6 种情绪走向是否都能从"用户选择"走到"完整交付"？
2. **多版本是否可用**：5 个版本是否全部生成、可试听、可下载？无鼓曲风是否正确说明不可用？
3. **编曲台是否可用**：分轨 WAV、多轨时间线、WebAudio 同步试听、静音/独奏/音量、逐轨乐谱与手写保存重渲染是否在真实浏览器里工作？
4. **有没有回归**：旧 8 风格默认行为、旧工程、旧 API、旧测试是否保持？

方法：

- **自动测试**：`unittest` 全量（435 项）+ Node 乐谱纯函数测试（45 项）；由各模块所有者与 Lead 分别运行。
- **API 端到端**（`scripts/evaluate_v12.py`）：对全新服务发真实 HTTP 请求；记录 run 事件（计划/工具/校验）、工程字段、时长、文件；对 stems/variants WAV 用 `wave`+numpy 检查格式/时长/峰值/RMS；检查 notes 保存与修订计数；检查 variants 的 index/stale/文件。
- **真实浏览器 E2E**（Playwright + Chromium，连真实后端）：1280×900 走完整流程与编曲台写谱保存；945×863 与 390×844 做响应式与溢出检查；无 console/page 错误、无 HTTP≥400。
- **人工目检**：截图检查五线谱/六线谱/简谱/钢琴卷帘/时间线/多版本卡片/进阶设定/风格图鉴等视觉。

## 2. 新子风格生成（16/16）

口径：全新 runtime、30 秒目标、默认乐器、本地规划模式；每个请求都完整执行 `compose → validate → fix → validate → render → cover → package`。时长偏差 = (实际-目标)/目标；引擎在 28% 以内（30 秒慢歌常通过风格 BPM 范围内提速，得到 28–38 秒）。

| 子风格 | 类别 | 调性 | 拍号 / BPM | 时长（目标 30s） | run 耗时 | 轨数 | 初稿提示→修复后 |
|---|---|---|---|---|---|---|---|
| 抒情流行 pop_ballad | 流行 | C major | 4/4 / 76 | 37.9s (+26.3%) | 6.19s | 5 | 3→0 |
| 治愈流行 pop_healing | 流行 | G major | 4/4 / 96 | 30.0s (0%) | 3.88s | 5 | 4→0 |
| 复古流行 pop_retro | 流行 | D major | 4/4 / 112 | 30.0s (0%) | 5.94s | 5 | 4→0 |
| Lofi 低保真 lofi | 电子 | D dorian | 4/4 / 82 | 35.1s (+17.1%) | 5.63s | 5 | 2→0 |
| Synthwave synthwave | 电子 | A minor | 4/4 / 100 | 28.8s (-4.0%) | 5.62s | 5 | 2→0 |
| 氛围电子 ambient_electronic | 电子 | C lydian | 4/4 / 76 | 37.9s (+26.3%) | 7.43s | 4 | 4→0 |
| 古风 guofeng | 国风与融合 | D major | 4/4 / 88 | 32.7s (+9.1%) | 3.85s | 5 | 3→0 |
| 水墨空灵 ink_ambient | 国风与融合 | E minor | 4/4 / 76 | 37.9s (+26.3%) | 8.71s | 5 | 6→0 |
| 新民乐 newfolk | 国风与融合 | D major | 4/4 / 108 | 31.1s (+3.7%) | 4.10s | 5 | 7→0 |
| 和风 japanese | 世界民族 | A minor | 4/4 / 84 | 34.3s (+14.3%) | 4.35s | 4 | 5→0 |
| 阿拉伯/中东 arabic | 世界民族 | D phrygian_dominant | 4/4 / 88 | 32.7s (+9.1%) | 3.12s | 4 | 5→0 |
| 英伦摇滚 britpop | 摇滚与独立 | G major | 4/4 / 120 | 28.0s (-6.7%) | 3.39s | 4 | 6→0 |
| 后摇 postrock | 摇滚与独立 | A minor | 4/4 / 112 | 30.0s (0%) | 7.66s | 5 | 9→0 |
| 舒缓 R&B rnb | 嘻哈/R&B | A minor | 4/4 / 80 | 36.0s (+20.0%) | 7.19s | 5 | 3→0 |
| 治愈钢琴 healing_piano | 纯音乐与氛围 | C major | 4/4 / 76 | 37.9s (+26.3%) | 4.86s | 4 | 5→0 |
| 史诗管弦 epic | 纯音乐与氛围 | D minor | 4/4 / 92 | 31.3s (+4.3%) | 7.91s | 5 | 3→0 |

- **16/16 成功**；全部初稿各 2 条以上可修复提示、修复后 `validation = []`；全部时长偏差 ≤28%。
- 平均单首全流程 **4.87s**（3.08–8.71s），最慢出现在氛围/史诗/后摇等 5 轨 + 复杂配器（含定音鼓/长混响）。
- 24 个风格（含旧 8）的默认 `compose`、30/45/60/90 秒、调式、3/4、变体由单元测试（160 项）逐一断言；本表只列全新 16 个在真实服务上的端到端结果。

## 3. 调式 / 调号（8/8）

用 `pop`、`rock`、`healing_piano`、`britpop`、`baroque`、`arabic`、`japanese` 等适用风格测试，全部 30 秒：

| 请求 | 生成 `key` | 结果 | run 耗时 |
|---|---|---|---|
| pop + D dorian | D dorian | ✅ validate 4→0 | 3.84s |
| rock + A phrygian | A phrygian | ✅ 5→0 | 4.35s |
| healing_piano + C lydian | C lydian | ✅ 5→0 | 5.87s |
| britpop + G mixolydian | G mixolydian | ✅ 5→0 | 3.85s |
| pop + B locrian | B locrian | ✅ 5→0 | 3.83s |
| baroque + A harmonic_minor | A harmonic_minor | ✅ 3→0 | 3.83s |
| arabic + D phrygian_dominant | D phrygian_dominant | ✅ 2→0 | 3.08s |
| japanese + F# dorian | F# dorian | ✅ 4→0 | 4.60s |

- 8/8 成功；`project.key` 与 `key_display`、`tonic/mode` 一致；`score/guide/MIDI` 能正确显示多利亚/利底亚/和声小调/弗里吉亚属等调式。
- 调号处理：12 个主音可用（`Db`/`Bb` 等降号写法归一到升号侧）；换调/调式时和弦按级数重映射并保持调内，可能出现 `Ddim`/`F#aug` 等记号（音频按 `chord.notes` 渲染、文档可读）。
- 旧 8 风格默认调性/和声/能量保持不变（单元测试断言）。

## 4. 3/4 拍（3/3）

| 请求 | 实际时长 | 曲式小节 | 结果 |
|---|---|---|---|
| pop_ballad + 3/4（BPM 默认 76→自动 90） | 30.0s | [2,2,2,2,2,2] | ✅ 2→0 |
| healing_piano + 3/4 | 30.0s | [2,2,2,2,2,2] | ✅ 2→0 |
| baroque + 3/4 | 32.4s | [2,4,4,2,4,2] | ✅ 2→0 |

- 3/4 在 `pop_ballad`、`healing_piano`、`baroque` 可用；六段曲式、A/A′/B/A″ 偶数小节、2 小节前奏/尾奏保持；30/45/60/90 秒全部通过（单元测试）。
- 实现为"按拍号缩放节奏型 + 过滤到每小节 3 拍"，并非独立 3/4 节奏库（听感成立，织体比 4/4 略简，已在设计文档说明）。
- MIDI 拍号 `(3,2,24,8)`、marker、简谱 `bpb=3`、指南"3/4 数：强—弱—弱"、封面与校验（强拍 0/2）均已适配。

## 5. 情绪走向（5/5；`steady` 作为默认已有单测）

同一曲风（celtic，6/8，33.75s，5 组同种子）只改变 `emotion_arc` 的段落能量：

| 情绪走向 | intro | A | A′ | B | A″ | outro | 曲线形态 |
|---|---|---|---|---|---|---|---|
| rise 平淡→渐燃 | 0.36 | 0.62 | 0.73 | 0.90 | 0.99 | 0.34 | 前半克制、后半升到接近满 |
| calm_to_burst 安静→爆发 | 0.32 | 0.56 | 0.68 | 0.92 | 1.00 | 0.30 | 开场最低、B 段明显爆发 |
| sad_to_relief 忧伤→释然 | 0.38 | 0.60 | 0.67 | 0.89 | 1.00 | 0.34 | 低回开场、后段转暖升华 |
| happy_to_soft 欢快→温柔收尾 | 0.46 | 0.72 | 0.80 | 0.90 | 0.88 | 0.32 | 中段热闹、后段回落 |
| intense_to_calm 热烈→平静 | 0.46 | 0.74 | 0.81 | 0.91 | 0.85 | 0.30 | 开场饱满、后段收束 |

- 5 种非默认曲线两两不同；`steady` 与 v1 曲线完全一致（单元测试断言）；只改 `form.energy` 与力度/密度，不改调式/和弦/曲式（集成测试验证音频 hash/能量差异）。
- 注：以上能量数字来自 `docs/evaluation_v12_data.json` 的 `arc_energy`。

## 6. 编曲台：分轨、手写保存与多版本（API 级）

评估工程：celtic 33.75s（3 轨：tin_whistle / harp / bodhran），来自上面 celtic `rise` 用例。

### 6.1 分轨 stems

`GET /api/projects/<id>/studio` 返回 200；首次生成 stems（约 4.9s 含整包渲染），再取命中缓存（<0.1s）。3 个 stems 全部 200、WAV 44.1kHz/16bit/2ch：

| 轨 | 时长 | peak | RMS |
|---|---|---|---|
| lead_tin_whistle | 33.75s | 0.725 | 0.114 |
| harmony_harp | 33.75s | 0.435 | 0.089 |
| rhythm_bodhran | 33.75s | 0.565 | 0.063 |

- 各 stems 与 master 同长；全部非静音、不削波；`sum(stems)` 与 master 的 RMS 比 0.998–1.000、波形相关 0.9994+（`test_audio_stems` 断言）。
- 3–5 轨 24–60s 歌曲生成 stems 0.75–6.43s（≤ 普通 render 的 2 倍）；内存中暂存全部 stems（60s/5 轨约数百 MB，已在局限中说明）。

### 6.2 手写保存（`POST /studio/notes`）

- 对 celtic 主旋律轨（tin_whistle）在当前段落空隙新增 1 个音符：`notes 80 → 81`；返回 200、`saved:true`；`revision.count` 0→1，history 记 `manual_edit`；`updated_at` 刷新；preview/stems/MIDI/score/guide/package 全部重渲染；`validation: {passed:true, errors:0, warnings:0}`。
- 在真实浏览器中（pop_ballad 5 轨、D dorian、3/4、90 BPM，钢琴卷帘写谱）：
  - 点击空白新增音符成功（58→59），`未保存` 出现、保存按钮启用；
  - 保存后 `dirty=false`、保存按钮禁用；编辑器上方出现校验提示（该次点击写到调外音行，提示"G# 不在 D 多利亚调式音阶内"），前端明确说明"手写音符不会自动修"；
  - 返回制作台后结果卡自动刷新（`已修订 1 次`、音频 `?v=` 更新）。
- 非法请求（跨段、越音域、鼓轨、坏 track/notes、超 3000 音等）返回 400 中文原因；同内容提交 no-op 不计数（`test_studio` 17 类校验 + UI 关联路径）。
- 手写模式不自动修正 warnings（与 Agent 的 `fix_issues` 不同），保证"用户写的就是用户写的"；这也在 UI 与文档中写明。

### 6.3 多版本

`POST /api/projects/<id>/variants`（celtic 33.75s，含鼓）：

| 版本 | available | 时长 | WAV 格式 | peak / RMS | 备注 |
|---|---|---|---|---|---|
| full 完整版 | ✅ | 37.90s | 44.1k/16bit/2ch | 0.9 / 0.114 | 与主试听相同文件 |
| simple 精简版 | ✅ | 37.90s | 44.1k/16bit/2ch | 0.9 / 0.116 | 同参数 simple 复杂度重新编配 |
| accompaniment 纯伴奏 | ✅ | 37.90s | 44.1k/16bit/2ch | 0.9 / 0.117 | 去掉 lead 轨 |
| no_drums 无鼓版 | ✅ | 37.90s | 44.1k/16bit/2ch | 0.9 / 0.119 | 去掉打击乐轨 |
| climax 高潮切片 | ✅ | 12.63s | 44.1k/16bit/2ch | 0.9 / 0.141 | B 段→A″ 段；0.15s 淡入/0.4s 淡出 |

- 5/5 available；`GET /variants` 返回 5 个缓存版本；`GET` 状态 200；文件全部可下载/可 Range。
- `baroque`（无鼓）在浏览器中 `no_drums` 显示"这首曲子没有鼓/打击乐轨，无法生成无鼓版"（available:false + reason）；其余 4 版可用（`test_variants` 断言）。
- 手写保存/Agent 修改后 `project.updated_at` 变化 → `GET /variants` 返回 `stale:true, versions:[]`；重新 POST 生成后 URL 的 `?v=` 更新（`test_variants` 与前端 jsdom 验证）。
- 并发/文件替换稳定性：修复了 Windows 上"固定 `.tmp` + 读取中的文件句柄"竞态——`_send_file` 先读入内存关闭句柄；所有落盘用唯一 `.tmp-<hex>` + `os.replace` 重试；`test_variants` 增加"预览响应未读完时立即重新生成"与连续生成用例，全部通过；Lead 的多次实际生成未再复现 `WinError 5`。

## 7. 真实浏览器 E2E（Playwright + Chromium）

工具：`D:\dsh\node_modules\playwright`（Chromium headless）；对真实服务 8422（最新代码）执行。全部通过，**无 console/page 错误、无 HTTP≥400、无横向溢出**。

| 场景 | 结果 |
|---|---|
| 1280 欢迎/制作台 | 8 个类别 chips、按类别切换子风格、4 张灵感卡、知识卡随风格切换 |
| 进阶设定 | 选 baroque + D dorian + 3/4 + 100 BPM + calm_to_burst；预览"将生成：D 多利亚调式 · 3/4 拍 · 100 BPM · 情绪走向 安静→爆发"；生成结果 meta 正确显示"D 多利亚调式 / 3/4 / 100 BPM / 安静→爆发" |
| 新子风格 UI | pop_ballad + D dorian + 3/4 + 90 BPM + sad_to_relief：结果卡显示"抒情流行 / D 多利亚调式 / 3/4 / 90 BPM / 忧伤→释然"，14 个交付文件；多版本 5 版全部可用并带独立 `<audio>` 与下载 |
| 编曲台加载 | 5 轨（lead_voice / harmony_piano / harmony_strings / bass_bass / rhythm_drum_kit）；`data-audio-mode=webaudio`、`data-audio-stage=buffers`；无 WebAudio 回退发生 |
| 播放/混音 | 点击播放后 `data-playing=true`、时间从 0:00.0 前进到 0:00.6；静音第二轨后 `data-audible=false`；独奏第一轨后仅第一轨 `data-audible=true`；暂停正常 |
| 逐轨乐谱 | 四视图切换（staff/tab/jianpu/roll）均渲染 SVG，badge 正确（"可写谱"/"简谱 · 只读"）；鼓轨鼓谱、贝斯四线、低音谱号、加线、和弦标记、升降号、3/4、多利亚等目检通过 |
| 手写乐谱 | 钢琴卷帘空白点击新增（58→59）→ `未保存` → 保存按钮启用；保存 POST 200 → 重渲染 → `data-dirty=false`、提示 1 条调外音校验警告；返回制作台自动刷新（`已修订 1 次`、音频 `?v=` 更新） |
| 写谱校验 | 五线谱点写 80→81；保存后出现 2 条 `monophonic_overlap`（因点击位置与前音重叠），界面清楚展示中文原因并说明手写不会自动修；不阻塞保存 |
| 945px | 欢迎/图鉴（24 卡 8 组）/小课堂/作品集/制作台/结果/多版本/编曲台：`scrollWidth == innerWidth`，无横向溢出；顶栏 5 项不拥挤；图鉴 24 卡、8 个分类组 |
| 390px | 欢迎/图鉴/小课堂/作品集：无横向溢出；导航与内容单列可用 |
| 编曲台 945px | 多轨时间线仍可读（段落带/小节尺/音符块/轨头 M/S/音量）；无页面横向溢出（时间线自身横向滚动） |
| 旧工程/旧路径 | 在最终 8420 服务上载入 v1 旧工程《雨夜·锡笛》（60s 凯尔特）：结果卡正常、meta 回退 `D major`；进入编曲台后 3 轨 stems 实时生成（webaudio/buffers）、五线谱渲染、无溢出、无错误；旧后端缺 options 时回退旧 8 卡平面网格（frontend jsdom 23 项） |
| 最终 8420 服务（作品集/新展示曲） | 6 首作品（v1 3 首 + v1.2 3 首：古风《月下·古卷》、Lofi《深夜·夜行》、巴洛克 3/4 多利亚《清晨·赋格》）；作品集 6 卡；新曲结果卡显示 3/4、D 多利亚调式、安静→爆发；945/390 下结果卡与编曲台 `scrollWidth == innerWidth`、无 console 错误 |

**视觉截图**（`docs/screenshots/`）：`11-welcome-v12.png`、`12-result-v12.png`、`13-versions.png`、`14-arrange-staff.png`、`15-arrange-tab.png`、`16-arrange-piano-roll.png`、`17-arrange-jianpu.png`、`18-arrange-945.png`、`19-arrange-overview.png`、`20-arrange-write-validation.png`、`21-works-v12.png`、`22-arrange-390.png`、`23-arrange-390-editor.png`、`24-atlas-945.png`、`25-arrange-old-project.png`、`26-result-390.png`、`27-welcome-390.png`、`28-advanced-settings.png`。

**前端/组件补充测试**（非 Lead 浏览器；均在各自环境通过）：
- frontend jsdom 主流程 99/99、回退 23/23（真实 8422 后端 + 真实 POST notes）；含类别/子风格、进阶参数实际发送、auto 字段省略、多版本缓存/stale、编曲台 mount/destroy/onProjectUpdated。
- arrange jsdom 187/187（假 WebAudio/notation + 真实后端）+ 真实后端 34/34（5 轨 stems、同步起播、mute/solo、真实保存重渲染、真实 400、放弃恢复、destroy）。
- notation 纯函数 Node 测试 **45/45**；另有 74 个真实 SVG 渲染、108 组 key×mode × 88 音高矩阵、300 个随机工程渲染零异常。

## 8. 自动测试与最终回归

| 测试组 | 数量 | 结果 |
|---|---|---|
| 音乐引擎 + 数据（`test_music*` + `test_data*`） | 160 + 30 | ✅ 全绿（music 约 45s，data 0.3s） |
| 音频（`test_audio*`，含 stems / 24 风格 / 3/4 / 调式） | 69 | ✅ 全绿（约 138s） |
| Agent / 意图 / 服务端 / 编曲台 / 多版本（`test_intent` `test_agent_*` `test_server` `test_studio` `test_variants`） | 47+58+37+17+11+6 = 176 | ✅ 全绿（约 235s） |
| **unittest 合计** | **435** | **✅ 全绿（最终一次本机 288.3s；另一次并发负载下 336s）** |
| 乐谱纯函数（Node，`node --test tests/notation_pure.test.cjs`） | 45 | ✅ 全绿 |
| 前端/编曲台组件 jsdom（各自环境） | 99+23 / 187+34 | ✅ 全绿 |

- 全量命令：`python -m unittest discover -s tests`；Node：`node --test tests/notation_pure.test.cjs`（本机沙箱内 `node --test` 因 spawn EPERM 改用 `node tests/notation_pure.test.cjs` 进程内等价运行，均已通过）。
- 唯一出现过的偶发失败是封面计时断言在并发负载下超时；已改为 CPU 时间（两次取较小值 <6s）+ 墙钟 <20s 的宽松防回归断言，之后并发/单独运行均稳定通过。
- CI（`.github/workflows/ci.yml`）已加入 Python 编译检查、unittest 全量、三份前端 JS `node --check`、Node 乐谱测试与 CLI 冒烟；**未在 GitHub Actions 上实际运行过**（提交环境无远程 CI 运行），本地按相同命令验证。

## 9. 已知局限与风险（如实说明）

1. **时长偏差**：30 秒目标下最大 +26.3%（37.9s，慢歌风格在自身 BPM 范围内无法更短）；旧 8 风格 60 秒偏差 ≤5.9%。3/4 的织体由 4/4 节奏型缩放/裁剪而来，较 4/4 略简；3/4 仅 3 个风格支持。
2. **调式覆盖**：9 种七声调式（含和声小调/弗里吉亚属）；中式五声/七声、都节/阳旋/琉球、木卡姆、甘美兰等非七声体系未实现；和风/阿拉伯是风格化模拟而非精确复原。换调式后的 dim/aug 和弦在 MIDI 调号中按母大调近似（音高数据正确）。
3. **多版本**：`simple` 为重新编配（不是简单降轨），`climax` 为音频切片（不重新编曲）；版本不进入主 zip；无鼓风格不可用并说明原因。
4. **编曲台**：轻量工作台而非完整 DAW——无 EQ/压缩/延迟/自动化包络、无多轨剪切/复制、无跨轨撤销、无分段循环；鼓轨只读、简谱只读；五线谱/六线谱/简谱/卷帘为单行横向滚动，不画连音线/符杠，谱号依赖系统音乐字体（Windows 已确认有字形，缺失字体的机器可能显示方框）；手写可能产生 warning（调外音/重叠），系统不自动修；保存为整曲重渲染（数秒）；首次为旧工程生成 stems 需数秒。
5. **WebAudio**：首次播放需解码全部分轨（1–2s 等待），6 轨×60s 约百 MB 级内存；任一轨 stem 失败则整体回退主试听，此时 M/S/音量禁用；混音状态不持久化（页面内保留）；无 WebAudio 的浏览器只能整曲试听。
6. **音频**：仍为纯代码合成草稿，非采样/真人；无法在本环境做人耳试听，仅做客观指标与结构验证；未实现 MP3、MV、真实人声/自动修音、AI 图像封面、完整混音母带链、素材采集与平台发布。
7. **大模型模式**：所有本地测试与评估使用本地规划模式；LLM 模式用本地 mock OpenAI 服务验证工具循环/护栏/回退，**未对真实第三方模型线上实测**。前端对旧后端/缺失 options 有回退。
8. **测试成本**：全量 unittest 本机 288.3s（音频渲染为主，并发负载下曾 336s）；CI 机器可能更慢。`node --test` 在本会话沙箱因进程 spawn EPERM 不能直接运行，改用等价进程内方式；GitHub Actions 未实际运行。
9. **数据一致性**：`stems`、`variants` 不进主 zip；`/files` 隐藏状态文件与穿越拒绝；手写与 Agent 修改共用工程锁；`POST /studio/notes` 对不存在工程按契约返回 400（GET studio/variants 为 404）；极端外部播放器长期占用文件仍可能替换失败，音频层唯一 tmp+重试兜底。

## 10. 复现

```bash
# 起一个全新临时 runtime 的服务
python app.py --port 8423 --no-open --runtime runtime_v12_eval

# 跑 v1.2 API 评估（16 新风格 + 8 调式 + 3 个 3/4 + 5 条情绪走向 + studio/notes + variants）
python scripts/evaluate_v12.py --base http://127.0.0.1:8423 --duration 30 --out docs/evaluation_v12_data.json

# 全量自动测试
python -m unittest discover -s tests

# 乐谱纯函数测试（用户/CI 环境）
node --test tests/notation_pure.test.cjs
```

浏览器截图与 v1.2 关键路径已由 Lead 在真实服务上验证；视觉最终以 `docs/screenshots/` 为准。
