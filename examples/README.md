# 示例作品

这里是由 MuseSmith 真实流程生成的 3 首示例（可直接试听；封面、简谱、制作指南、工程数据都在各自目录）。

| 目录 | 曲风 | 标题 | 速度 / 拍号 / 调 | 时长（目标） | 配器 |
|---|---|---|---|---|---|
| [`celtic-rainy-night/`](celtic-rainy-night/) | 凯尔特民谣 | 雨夜·锡笛 | 96 BPM · 6/8 · D major | 60.0s（60s） | 锡笛、竖琴、宝思兰鼓 |
| [`fusion-neon/`](fusion-neon/) | 现代融合 | 霓虹·潮汐 | 102 BPM · 4/4 · B minor | 32.9s（30s） | 笛子、古筝、合成器铺底、贝斯、架子鼓 |
| [`egyptian-moonlight/`](egyptian-moonlight/) | 古埃及风格 | 沙丘·尼罗河 | 84 BPM · 4/4 · A minor | 34.3s（30s） | 奈伊笛、里拉琴、框鼓 |

每个目录包含：

- `preview.wav`：**先听这个**（44.1kHz / 16-bit / 立体声）
- `cover.png`：专辑封面（1024×1024）
- `score.md`：简谱与和弦（可照谱弹奏/录制）
- `guide.md`：零基础制作指南（BandLab / 库乐队 / 录音混音 / 封面 / Suno）
- `project.json`：完整工程（可被 MuseSmith 读取继续修改）
- `tracks/*.mid`：每轨一个 MIDI 文件
- `titles.txt`、`cover_prompt.txt`、`suno_prompt.txt`、`README.md`

> 为控制 GitHub 仓库体积，示例中**没有提交 `package.zip`**（也没有内部缓存 `.audio_state.json`）；在应用里生成/修改时会自动打包，`runtime/` 里的真实工程也保留着 zip。用下面的命令可在 `--out` 目录重新得到包含 zip 的完整制作包（同 seed 可复现同一首）：

```bash
python cli.py --style celtic --instruments tin_whistle,harp,bodhran --mood "雨夜、温暖、怀旧" --duration 60 --seed 20261218 --out /tmp/celtic-rainy-night
python cli.py --style fusion --instruments dizi,guzheng,synth_pad,bass,drum_kit --mood "霓虹、国风、未来" --duration 30 --seed 20261219 --out /tmp/fusion-neon
python cli.py --style egyptian --instruments ney,lyre,frame_drum --mood "沙丘、神秘、月光" --duration 30 --seed 20261220 --out /tmp/egyptian-moonlight
```

（Windows 下把 `/tmp/...` 换成本地目录，如 `D:\tmp\celtic-rainy-night`。）

说明：`preview.wav` 是代码合成的"编曲草稿"级试听，不是真人录音；它的作用是让你听清旋律、节奏与结构，并拿着分轨去 DAW 里换成真实音色/自己的演奏。古埃及风格为复原式想象（无录音留存），详见 `guide.md` 与「风格图鉴」。
