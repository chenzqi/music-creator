"""程序化专辑封面（Pillow + numpy，1024×1024 PNG）+ cover_prompt.txt。

generate_cover(project, out_dir) -> "cover.png"

设计思路：
- 先以 2048×2048 内部画布做渐变 / 光晕 / 山峦 / 拱门 / 唱片 / 波形 / 颗粒等程序化美术，
  再绘制中文标题与英文小字，最后缩小到 1024×1024 → 边缘与文字自然抗锯齿。
- 8 个曲风各有独立场景构图与配色，使用 project.cover.palette / scene / title / style；
  字段缺失或字体缺失时都有回退，绝不抛异常。
- 同时写 cover_prompt.txt：AI 出图提示词 + 标题后期叠加说明。
"""
from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .state import update_state, write_bytes_atomic, write_text_atomic

OUT_SIZE = 1024
_SS = 2
S = OUT_SIZE * _SS  # 2048 内部画布
PI2 = 2.0 * math.pi

COVER_VERSION = 5

# ---------------------------------------------------------------------------
# 字体
# ---------------------------------------------------------------------------

_FONT_DIRS = [
    r"C:\Windows\Fonts",
    "/Library/Fonts",
    "/System/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
    "/usr/share/fonts",
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/noto",
    "/usr/share/fonts/opentype/noto",
    "/usr/share/fonts/truetype/wqy",
    "/usr/local/share/fonts",
]

_FONT_FILES = {
    "serif": ["STZHONGS.TTF", "STSONG.TTF", "simsun.ttc", "NotoSerifCJK-Bold.ttc", "NotoSerifSC-Bold.otf",
              "msyhbd.ttc", "simhei.ttf"],
    "kai": ["STKAITI.TTF", "simkai.ttf", "STXINGKA.TTF", "STSONG.TTF", "simsun.ttc", "msyhbd.ttc"],
    "bold": ["msyhbd.ttc", "Dengb.ttf", "simhei.ttf", "NotoSansCJK-Bold.ttc", "NotoSansSC-VF.ttf", "wqy-zenhei.ttc", "msyh.ttc"],
    "display": ["STHUPO.TTF", "msyhbd.ttc", "Dengb.ttf", "simhei.ttf"],
    "sans": ["msyh.ttc", "Deng.ttf", "simhei.ttf", "NotoSansSC-VF.ttf", "NotoSansCJK-Regular.ttc", "wqy-zenhei.ttc"],
    "en_serif": ["georgiab.ttf", "georgia.ttf", "timesbd.ttf", "times.ttf", "DejaVuSerif-Bold.ttf", "DejaVuSerif.ttf"],
    "en_sans": ["segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"],
}

_FALLBACK_FILES = ["msyhbd.ttc", "msyh.ttc", "simhei.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf",
                   "NotoSansCJK-Regular.ttc", "NotoSansSC-VF.ttf", "LiberationSans-Regular.ttf"]


def _find_font_paths(names) -> list:
    found = []
    for name in names:
        for directory in _FONT_DIRS:
            path = Path(directory) / name
            try:
                if path.is_file():
                    found.append(str(path))
                    break
            except OSError:
                continue
    return found


_FONT_PATHS = {family: _find_font_paths(files) for family, files in _FONT_FILES.items()}
_FALLBACK_PATHS = _find_font_paths(_FALLBACK_FILES)
# 再兜底：搜一下系统里任何 DejaVu / 中文字体（有限深度，避免慢）
for _base in (r"C:\Windows\Fonts", "/usr/share/fonts", "/Library/Fonts"):
    try:
        _p = Path(_base)
        if _p.is_dir():
            for _pat in ("*DejaVuSans*.ttf", "*msyh*.ttc", "*SimHei*.ttf", "*NotoSansCJK*.ttc", "*wqy*.ttc"):
                for _hit in sorted(_p.glob(_pat))[:2]:
                    if str(_hit) not in _FALLBACK_PATHS:
                        _FALLBACK_PATHS.append(str(_hit))
    except OSError:
        pass

_FONT_CACHE: dict = {}


def _font(family: str, size: int):
    """取字体；族不存在时按 回退族 → 系统字体 → PIL 默认字体 的顺序降级，绝不抛异常。"""
    size = max(6, int(size))
    key = (family, size)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    order = list(_FONT_PATHS.get(family, [])) + list(_FONT_PATHS.get("bold", [])) + list(_FONT_PATHS.get("sans", []))
    order += _FALLBACK_PATHS
    seen = set()
    font = None
    for path in order:
        if path in seen:
            continue
        seen.add(path)
        try:
            font = ImageFont.truetype(path, size)
            break
        except Exception:
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=size)
        except Exception:
            try:
                font = ImageFont.load_default()
            except Exception:
                font = None
    _FONT_CACHE[key] = font
    return font


# ---------------------------------------------------------------------------
# 颜色 / 画布工具
# ---------------------------------------------------------------------------

def _parse_hex(value, default=(0.15, 0.25, 0.2)):
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            if all(isinstance(c, (int, float)) for c in value[:3]):
                return tuple(float(c) / 255.0 if max(value[:3]) > 1.0 else float(c) for c in value[:3])
        except Exception:
            pass
    text = str(value or "").strip().lstrip("#")
    try:
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        if len(text) >= 6:
            return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except (ValueError, TypeError):
        pass
    return tuple(default)


def _mix(a, b, t: float):
    t = max(0.0, min(1.0, float(t)))
    return tuple(a[i] * (1.0 - t) + b[i] * t for i in range(3))


def _clampc(c, lo=0.0, hi=1.0):
    return tuple(max(lo, min(hi, x)) for x in c)


def _rgba(color, alpha: int = 255):
    r, g, b = (int(round(max(0.0, min(1.0, c)) * 255)) for c in color[:3])
    return (r, g, b, int(max(0, min(255, alpha))))


def _lum(color) -> float:
    return 0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]


def _lightest(pal) -> tuple:
    return max(pal, key=_lum)


def _darkest(pal) -> tuple:
    return min(pal, key=_lum)


def _accent_color(pal) -> tuple:
    """从调色板里挑一个“又亮又有颜色”的强调色（不假设调色板顺序）。"""
    return max(pal, key=lambda c: 0.6 * (max(c) - min(c)) + 0.4 * _lum(c))


def _title_light(pal) -> tuple:
    """深色背景上的标题色：取调色板最亮的颜色，必要时再提亮一点。"""
    light = _lightest(pal)
    if _lum(light) < 0.86:
        light = _mix(light, (1.0, 1.0, 1.0), 0.18)
    return light


def _light_accent(pal) -> tuple:
    """装饰 / 小字用的亮强调色（把强调色往最亮色调和，保证在深底上可读）。"""
    return _mix(_accent_color(pal), _lightest(pal), 0.30)


_STYLE_PALETTES = {
    "celtic": ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"],
    "medieval": ["#2b1d14", "#e6d3a3", "#8b2e1f", "#b08d3f"],
    "baroque": ["#2a1320", "#f0e2c4", "#8c1c2b", "#c9a55a"],
    "egyptian": ["#1f2a2a", "#e8c98a", "#c9772e", "#3f8f8a"],
    "opera": ["#1a0b12", "#f2e3c8", "#8e1b2c", "#c9a45c"],
    "rock": ["#0d0d0f", "#f2ede4", "#e2432b", "#f0a02a"],
    "pop": ["#2a1a3a", "#ffd9c7", "#ff6f91", "#ffc75f"],
    "fusion": ["#0e1a24", "#e9e2d0", "#ff7a45", "#3fb8af"],
    "default": ["#1d3b2f", "#e8d8b0", "#c9823b", "#7fb3a3"],
}


_COVER_THEMES = ("celtic", "medieval", "baroque", "egyptian", "opera", "rock", "pop", "fusion")

# v1.2 的 24 个风格 id → 封面主题（与 CONTRACT_V1_2 §2.1 表一致）。
# 当 project.style 还没带 cover_theme / family（旧引擎或旧项目）时按 id 兜底，保证 24 风格封面正确。
_STYLE_THEME_BY_ID = {
    "pop": "pop", "pop_ballad": "pop", "pop_healing": "pop", "pop_retro": "pop",
    "lofi": "pop", "rnb": "pop", "healing_piano": "baroque",
    "synthwave": "fusion", "ambient_electronic": "fusion", "fusion": "fusion",
    "guofeng": "fusion", "ink_ambient": "fusion", "newfolk": "fusion",
    "celtic": "celtic", "japanese": "celtic",
    "egyptian": "egyptian", "arabic": "egyptian",
    "rock": "rock", "britpop": "rock", "postrock": "rock",
    "opera": "opera", "epic": "opera",
    "medieval": "medieval", "baroque": "baroque",
}


def _theme_id(project: dict) -> str:
    """封面主题解析（v1.2）：style.cover_theme → style.id → family → 24 风格 id 兜底 → "pop"。

    旧 8 风格项目没有 cover_theme 时用 style.id，行为与 v1 完全一致；
    24 风格的子风格通过 cover_theme 复用 8 个主题构图（配色/标题来自 project）。
    """
    project = project if isinstance(project, dict) else {}
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    candidates = (
        style.get("cover_theme"),
        style.get("id"),
        project.get("style_id"),
        style.get("family"),
    )
    for raw in candidates:
        sid = str(raw or "").strip().lower()
        if sid in _COVER_THEMES:
            return sid
    for raw in (style.get("id"), project.get("style_id"), style.get("family"), style.get("cover_theme")):
        sid = str(raw or "").strip().lower()
        if sid in _STYLE_THEME_BY_ID:
            return _STYLE_THEME_BY_ID[sid]
    return "pop"


def _style_id(project: dict) -> str:
    """兼容旧内部调用：v1.2 起返回封面主题 id（cover_theme 优先）。"""
    return _theme_id(project)


def _palette(project: dict) -> list:
    cover = project.get("cover") if isinstance(project.get("cover"), dict) else {}
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    default = _STYLE_PALETTES.get(_theme_id(project), _STYLE_PALETTES["pop"])
    raw = cover.get("palette") or style.get("palette") or default
    out = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if len(out) >= 4:
                break
            if isinstance(item, str) and item.strip().startswith("#"):
                out.append(_parse_hex(item, _parse_hex(default[len(out) % 4])))
    while len(out) < 4:
        out.append(_parse_hex(default[len(out) % 4]))
    return out


# 归一化坐标
_X = np.linspace(0.0, 1.0, S, dtype=np.float32)
_Y = np.linspace(0.0, 1.0, S, dtype=np.float32)


def _gradient(stops) -> np.ndarray:
    pos = [float(p) for p, _ in stops]
    cols = [c for _, c in stops]
    canvas = np.empty((S, S, 3), dtype=np.float32)
    for ch in range(3):
        vals = np.interp(_Y, pos, [c[ch] for c in cols]).astype(np.float32)
        canvas[:, :, ch] = vals[:, None]
    return canvas


def _add_glow(canvas, cx, cy, radius, color, strength=0.5, mode="add"):
    radius = max(float(radius), 1e-6)
    # 光晕是平滑函数：在 512² 上算再双三次放大，几乎无损且快 16 倍
    n = 512
    xs = np.linspace(0.0, 1.0, n, dtype=np.float32)
    d2 = (xs[None, :] - cx) ** 2 + (xs[:, None] - cy) ** 2
    small = np.exp(-0.5 * d2 / (radius * radius)).astype(np.float32)
    mask = np.array(Image.fromarray(small, mode="F").resize((S, S), Image.BICUBIC), dtype=np.float32)
    np.clip(mask, 0.0, 1.0, out=mask)
    col = np.asarray(color, dtype=np.float32)
    if mode == "add":
        canvas += mask[:, :, None] * col * strength
    else:
        canvas *= (1.0 - mask[:, :, None] * strength)
        canvas += mask[:, :, None] * col * strength


def _shade_bottom(canvas, start=0.5, strength=0.55):
    t = np.clip((_Y - start) / max(1.0 - start, 1e-3), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    canvas *= (1.0 - strength * t)[:, None, None]


def _shade_top(canvas, end=0.16, strength=0.35):
    t = np.clip(1.0 - _Y / max(end, 1e-3), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    canvas *= (1.0 - strength * t)[:, None, None]


def _vignette(canvas, strength=0.4, inner=0.45):
    d = np.sqrt((_X[None, :] - 0.5) ** 2 + (_Y[:, None] - 0.5) ** 2) / 0.7071
    t = np.clip((d - inner) / (1.0 - inner), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    canvas *= (1.0 - strength * t)[:, :, None].astype(np.float32)


def _lowfreq(rng, cells=24) -> np.ndarray:
    """低分辨率随机噪声，双三次放大 → 平滑纹理，范围约 [-0.5, 0.5]。"""
    cells = max(2, int(cells))
    arr = rng.standard_normal((cells, cells)).astype(np.float32)
    arr = (arr - arr.min()) / (arr.max() - arr.min() + 1e-6)
    img = Image.fromarray((arr * 255.0).astype(np.uint8), mode="L").resize((S, S), Image.BICUBIC)
    return np.asarray(img, dtype=np.float32) / 255.0 - 0.5


def _add_stars(canvas, rng, count, color, y_range=(0.03, 0.5), x_range=(0.03, 0.97)):
    col = np.asarray(color, dtype=np.float32)
    for _ in range(int(count)):
        cx = rng.uniform(*x_range)
        cy = rng.uniform(*y_range)
        sigma = rng.uniform(0.0007, 0.0030)
        amp = rng.uniform(0.18, 0.75)
        px, py = int(cx * S), int(cy * S)
        r = int(max(2, sigma * S * 3.5))
        x0, x1 = max(0, px - r), min(S, px + r + 1)
        y0, y1 = max(0, py - r), min(S, py + r + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        xs = np.arange(x0, x1, dtype=np.float32) / S - cx
        ys = np.arange(y0, y1, dtype=np.float32) / S - cy
        patch = np.exp(-0.5 * (xs[None, :] ** 2 + ys[:, None] ** 2) / (sigma * sigma))
        canvas[y0:y1, x0:x1, :] += patch[:, :, None] * col * amp


def _to_pil(canvas) -> Image.Image:
    arr = np.clip(canvas, 0.0, 1.0)
    return Image.fromarray((arr * 255.0 + 0.5).astype(np.uint8), mode="RGB")


def _overlay() -> Image.Image:
    return Image.new("RGBA", (S, S), (0, 0, 0, 0))


def _comp(base: Image.Image, overlay: Image.Image) -> Image.Image:
    return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")


def _poly_mask(points) -> Image.Image:
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon([(float(x), float(y)) for x, y in points], fill=255)
    return mask


def _bezier(p0, p1, p2, steps=24):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        a = (1 - t) ** 2
        b = 2 * (1 - t) * t
        c = t * t
        pts.append((a * p0[0] + b * p1[0] + c * p2[0], a * p0[1] + b * p1[1] + c * p2[1]))
    return pts


# ---------------------------------------------------------------------------
# 各曲风美术
# ---------------------------------------------------------------------------

def _art_celtic(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    top = _mix(p0, (0.03, 0.06, 0.10), 0.35)
    mid = _mix(p0, p3, 0.38)
    horizon = _mix(p2, p1, 0.30)
    canvas[:] = _gradient([(0.0, top), (0.40, mid), (0.56, _mix(mid, horizon, 0.65)), (0.66, horizon),
                           (0.80, _mix(p0, p2, 0.25)), (1.0, _mix(p0, (0, 0, 0), 0.35))])
    _add_glow(canvas, 0.68, 0.565, 0.16, p1, 0.20)
    _add_glow(canvas, 0.68, 0.565, 0.055, p2, 0.55)
    _add_glow(canvas, 0.5, 0.60, 0.42, p1, 0.08)
    _add_stars(canvas, rng, 80, p1, y_range=(0.02, 0.46))
    # 层叠远山
    ridge_defs = [(0.600, 0.016, 0.9, 0.17, 3.0), (0.655, 0.020, 0.70, 0.35, 5.5), (0.730, 0.024, 0.48, 0.60, 8.0),
                  (0.820, 0.028, 0.26, 0.86, 12.0)]
    for base_y, amp, light, phase, freq in ridge_defs:
        prof = base_y + amp * np.sin(PI2 * freq * _X + phase) + amp * 0.45 * np.sin(PI2 * (freq * 2.1) * _X + phase * 1.7)
        mask = np.clip((_Y[:, None] - prof[None, :]) * 190.0, 0.0, 1.0).astype(np.float32)
        col = _mix(p3, p0, 1.0 - light)
        col = _mix(col, (0.02, 0.04, 0.03), 0.35)
        canvas *= (1.0 - mask[:, :, None] * 0.97)
        canvas += mask[:, :, None] * np.asarray(col, dtype=np.float32)
    _shade_bottom(canvas, 0.50, 0.56)
    _shade_top(canvas, 0.14, 0.35)
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 雨丝
    for _ in range(150):
        x = rng.uniform(0.02, 0.98) * S
        y = rng.uniform(0.0, 0.62) * S
        length = rng.uniform(0.018, 0.05) * S
        alpha = int(rng.uniform(18, 58))
        d.line([(x, y), (x - length * 0.20, y + length)], fill=_rgba(p1, alpha), width=1 if rng.random() < 0.7 else 2)
    # 凯尔特结环（顶部）
    cx, cy, r = 0.5 * S, 0.145 * S, 0.036 * S
    gold = _light_accent(pal)
    for rad, w, a in ((r, 4, 190), (r * 0.72, 2, 150), (r * 0.44, 2, 130)):
        d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=_rgba(gold, a), width=w)
    for k in range(4):
        ang = k * math.pi / 2 + math.pi / 4
        px, py = cx + math.cos(ang) * r * 0.72, cy + math.sin(ang) * r * 0.72
        rr = r * 0.20
        d.ellipse([px - rr, py - rr, px + rr, py + rr], outline=_rgba(gold, 130), width=2)
    # 暖灯小光点
    for _ in range(26):
        x = rng.uniform(0.06, 0.94) * S
        y = rng.uniform(0.60, 0.86) * S
        rr = rng.uniform(0.8, 2.6) * _SS
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=_rgba(_mix(p2, p1, 0.5), int(rng.uniform(50, 150))))
    light = _title_light(pal)
    return _comp(base, ov), {"title_family": "kai", "title_cy": 0.675, "title_max": 0.152, "title_tracking": 0.025,
                             "text": light, "sub": light, "accent": gold, "shadow": (0.0, 0.0, 0.0, 175),
                             "stroke": 0.012, "en_family": "en_serif", "rule": True, "footer_y": 0.955,
                             "en_color": gold, "tagline_gap": 0.032}


def _art_medieval(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    ink = _mix(_darkest(pal), (0.02, 0.01, 0.0), 0.35)
    gold = _mix(p2, p1, 0.35)
    # 羊皮纸底
    canvas[:] = np.asarray(_mix(p1, (0.98, 0.93, 0.80), 0.25), dtype=np.float32)[None, None, :]
    canvas += _lowfreq(rng, 18)[:, :, None] * 0.10
    canvas += _lowfreq(rng, 90)[:, :, None] * 0.035
    _add_glow(canvas, 0.30, 0.25, 0.50, (1.0, 0.95, 0.80), 0.14)
    _vignette(canvas, 0.55, 0.38)
    # 做旧斑渍（只更新局部窗口，避免整幅 2048² 反复指数运算）
    stain_col = np.asarray(_mix(p3, p2, 0.35), dtype=np.float32)
    for _ in range(20):
        cx, cy = rng.uniform(0, 1), rng.uniform(0, 1)
        rr = rng.uniform(0.025, 0.11)
        strength = rng.uniform(0.02, 0.06)
        px, py = int(cx * S), int(cy * S)
        rad = int(rr * S * 2.6)
        x0, x1 = max(0, px - rad), min(S, px + rad + 1)
        y0, y1 = max(0, py - rad), min(S, py + rad + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        xs = np.arange(x0, x1, dtype=np.float32) / S - cx
        ys = np.arange(y0, y1, dtype=np.float32) / S - cy
        m = np.exp(-0.5 * (xs[None, :] ** 2 + ys[:, None] ** 2) / (rr * rr)) * strength
        patch = canvas[y0:y1, x0:x1, :]
        patch *= (1.0 - m[:, :, None] * 0.9)
        patch += m[:, :, None] * stain_col * 0.5
    base = _to_pil(canvas)

    # --- 拱门内的小画面 ---
    x0, x1 = 0.275, 0.725
    y_base, y_spring, y_apex = 0.590, 0.345, 0.125
    left = _bezier((x0, y_spring), (x0 + 0.02, y_apex + 0.075), (0.5, y_apex))
    right = _bezier((0.5, y_apex), (x1 - 0.02, y_apex + 0.075), (x1, y_spring))
    arch_pts = [(x0, y_base), (x0, y_spring)] + left[1:] + right[1:] + [(x1, y_base)]
    arch_poly = [(px * S, py * S) for px, py in arch_pts]
    mask = _poly_mask(arch_poly)
    scene = canvas.copy()
    # 夜空渐变 + 星（只在拱门包围盒内做像素运算，省时）
    night_top = _mix(ink, (0.10, 0.15, 0.32), 0.55)
    night_bot = _mix(p2, p1, 0.45)
    grad = _gradient([(0.10, night_top), (0.36, _mix(night_top, p2, 0.35)), (0.50, _mix(p2, p1, 0.30)), (0.62, night_bot), (0.70, p0)])
    bx0, bx1 = max(0, int(0.25 * S)), min(S, int(0.75 * S))
    by0, by1 = max(0, int(0.10 * S)), min(S, int(0.62 * S))
    m_arr = np.asarray(mask, dtype=np.float32)[by0:by1, bx0:bx1] / 255.0
    sub = scene[by0:by1, bx0:bx1, :]
    sub *= (1.0 - m_arr[:, :, None])
    sub += grad[by0:by1, bx0:bx1, :] * m_arr[:, :, None]
    _add_stars(scene, rng, 55, p1, y_range=(0.13, 0.40), x_range=(0.29, 0.71))
    # 月亮/太阳（局部窗口）
    scx, scy = int(0.5 * S), int(0.285 * S)
    sun_r = 0.052 * S
    pad = int(0.02 * S)
    wx0, wx1 = max(0, scx - int(sun_r) - pad), min(S, scx + int(sun_r) + pad + 1)
    wy0, wy1 = max(0, scy - int(sun_r) - pad), min(S, scy + int(sun_r) + pad + 1)
    yy, xx = np.ogrid[wy0:wy1, wx0:wx1]
    dm = np.sqrt((xx - scx).astype(np.float32) ** 2 + (yy - scy).astype(np.float32) ** 2)
    sm = np.clip((sun_r - dm) / (0.004 * S), 0.0, 1.0).astype(np.float32)
    patch = scene[wy0:wy1, wx0:wx1, :]
    patch *= (1.0 - sm[:, :, None])
    patch += np.asarray(_mix(p3, p1, 0.55), dtype=np.float32) * sm[:, :, None]
    _add_glow(scene, 0.5, 0.285, 0.085, _mix(p3, p1, 0.4), 0.22)
    # 城堡与山丘剪影
    scene_img = _to_pil(scene)
    sov = _overlay()
    sd = ImageDraw.Draw(sov)

    def _sil(color_c, alpha=255):
        return _rgba(color_c, alpha)

    hill_col = _mix(ink, p0, 0.25)
    sd.polygon([(0.20 * S, 0.60 * S), (0.34 * S, 0.535 * S), (0.48 * S, 0.565 * S), (0.62 * S, 0.53 * S),
                (0.80 * S, 0.60 * S), (0.80 * S, 0.65 * S), (0.20 * S, 0.65 * S)], fill=_sil(hill_col))
    # 城堡主体
    ccol = _mix(ink, (0.0, 0.0, 0.0), 0.2)
    sd.rectangle([0.435 * S, 0.395 * S, 0.565 * S, 0.575 * S], fill=_sil(ccol))
    for tx, tw, top_y in ((0.405, 0.045, 0.345), (0.455, 0.040, 0.315), (0.505, 0.040, 0.325), (0.552, 0.045, 0.355)):
        sd.rectangle([tx * S, top_y * S, (tx + tw) * S, 0.575 * S], fill=_sil(ccol))
        # 城垛
        for k in range(3):
            bx = tx + 0.004 + k * 0.014
            sd.rectangle([bx * S, (top_y - 0.012) * S, (bx + 0.009) * S, top_y * S], fill=_sil(ccol))
        # 尖顶
        sd.polygon([((tx - 0.004) * S, top_y * S), ((tx + tw / 2) * S, (top_y - 0.045) * S),
                    ((tx + tw + 0.004) * S, top_y * S)], fill=_sil(_mix(ccol, p2, 0.25)))
    # 窗灯
    for wx, wy in ((0.475, 0.44), (0.52, 0.47), (0.49, 0.51), (0.535, 0.40)):
        sd.rectangle([wx * S, wy * S, (wx + 0.012) * S, (wy + 0.022) * S], fill=_rgba(_mix(p3, p1, 0.45), 235))
    # 旗帜
    sd.line([(0.578 * S, 0.70 * S), (0.578 * S, 0.335 * S)], fill=_sil(ink), width=3)
    sd.polygon([(0.578 * S, 0.335 * S), (0.622 * S, 0.352 * S), (0.578 * S, 0.372 * S)], fill=_rgba(p2, 240))
    scene_img = _comp(scene_img, sov)
    # 拱门内画合成到羊皮纸上
    base = Image.composite(scene_img, base, mask)

    # --- 边框与装饰 ---
    ov = _overlay()
    d = ImageDraw.Draw(ov)
    ink_rgba = _rgba(ink, 220)
    d.rectangle([0.045 * S, 0.045 * S, 0.955 * S, 0.955 * S], outline=ink_rgba, width=7)
    d.rectangle([0.060 * S, 0.060 * S, 0.940 * S, 0.940 * S], outline=_rgba(_mix(ink, p3, 0.25), 170), width=2)
    d.rectangle([0.068 * S, 0.068 * S, 0.932 * S, 0.932 * S], outline=_rgba(ink, 120), width=1)
    # 拱门描边：墨线 + 金线
    d.line(arch_poly + [arch_poly[0]], fill=ink_rgba, width=9, joint="curve")
    d.line(arch_poly + [arch_poly[0]], fill=_rgba(gold, 220), width=3, joint="curve")
    # 四角饰件
    for cx_n, cy_n in ((0.045, 0.045), (0.955, 0.045), (0.045, 0.955), (0.955, 0.955)):
        r = 0.016 * S
        d.rectangle([cx_n * S - r, cy_n * S - r, cx_n * S + r, cy_n * S + r], fill=_rgba(gold, 255), outline=ink_rgba, width=3)
        r2 = 0.006 * S
        d.rectangle([cx_n * S - r2, cy_n * S - r2, cx_n * S + r2, cy_n * S + r2], fill=ink_rgba)
    # 上下左右中点菱形
    for cx_n, cy_n in ((0.5, 0.045), (0.5, 0.955), (0.045, 0.5), (0.955, 0.5)):
        r = 0.012 * S
        d.polygon([(cx_n * S, cy_n * S - r), (cx_n * S + r, cy_n * S), (cx_n * S, cy_n * S + r), (cx_n * S - r, cy_n * S)],
                  fill=_rgba(gold, 255), outline=ink_rgba)
    # 火漆印
    seal_c = (0.862 * S, 0.868 * S)
    for rad, col, a in ((0.042 * S, _mix(p2, ink, 0.25), 255), (0.036 * S, p2, 255), (0.033 * S, _mix(p2, ink, 0.15), 255)):
        d.ellipse([seal_c[0] - rad, seal_c[1] - rad, seal_c[0] + rad, seal_c[1] + rad], fill=_rgba(col, a))
    d.ellipse([seal_c[0] - 0.027 * S, seal_c[1] - 0.027 * S, seal_c[0] + 0.027 * S, seal_c[1] + 0.027 * S],
              outline=_rgba(_mix(p2, gold, 0.5), 220), width=3)
    seal_font = _font("en_serif", int(0.034 * S))
    if seal_font is not None:
        d.text((seal_c[0], seal_c[1] - 0.001 * S), "M", font=seal_font, fill=_rgba(_mix(p1, gold, 0.55), 240), anchor="mm")
    base = _comp(base, ov)
    return base, {"title_family": "serif", "title_cy": 0.712, "title_max": 0.150, "title_tracking": 0.05,
                  "text": ink, "sub": _mix(ink, p2, 0.22), "accent": _mix(p2, ink, 0.15),
                  "shadow": None, "stroke": 0.0, "en_family": "en_serif", "rule": False, "footer_y": 0.922,
                  "en_color": ink, "meta_color": _mix(ink, p0, 0.1), "footer_dark": True, "meta_dark": True}


def _art_baroque(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    gold = _mix(p1, p3, 0.70)
    canvas[:] = _gradient([(0.0, _mix(p0, (0, 0, 0), 0.35)), (0.42, _mix(p0, p2, 0.38)), (0.68, _mix(p0, p2, 0.18)),
                           (1.0, _mix(p0, (0, 0, 0), 0.45))])
    _add_glow(canvas, 0.5, 0.36, 0.38, _mix(p2, p1, 0.25), 0.30)
    _add_glow(canvas, 0.5, 0.49, 0.24, p1, 0.12)
    _vignette(canvas, 0.5, 0.42)
    _shade_bottom(canvas, 0.62, 0.30)
    _shade_top(canvas, 0.12, 0.30)
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 大马士革暗纹
    for gy in range(11):
        for gx in range(8):
            cx = (0.07 + gx * 0.123 + (0.061 if gy % 2 else 0.0)) * S
            cy = (0.09 + gy * 0.081) * S
            r = 0.017 * S
            col = _rgba(gold, 17)
            for k in range(4):
                ang = k * math.pi / 2 + math.pi / 4
                px, py = cx + math.cos(ang) * r, cy + math.sin(ang) * r
                d.ellipse([px - r * 0.55, py - r * 0.55, px + r * 0.55, py + r * 0.55], outline=col, width=2)
            d.ellipse([cx - r * 0.35, cy - r * 0.35, cx + r * 0.35, cy + r * 0.35], outline=col, width=2)
    # 放射光芒（从顶部徽章向外）
    cx0, cy0 = 0.5 * S, 0.135 * S
    for k in range(28):
        ang = -math.pi * 0.96 + k * (math.pi * 1.92 / 27)
        x1 = cx0 + math.cos(ang) * 1.15 * S
        y1 = cy0 + math.sin(ang) * 1.15 * S
        xa = cx0 + math.cos(ang - 0.018) * 0.75 * S
        ya = cy0 + math.sin(ang - 0.018) * 0.75 * S
        xb = cx0 + math.cos(ang + 0.018) * 0.75 * S
        yb = cy0 + math.sin(ang + 0.018) * 0.75 * S
        d.polygon([(xa, ya), (x1, y1), (xb, yb)], fill=_rgba(gold, 12))
    # 金色双线边框 + 角花
    d.rectangle([0.035 * S, 0.035 * S, 0.965 * S, 0.965 * S], outline=_rgba(gold, 210), width=5)
    d.rectangle([0.048 * S, 0.048 * S, 0.952 * S, 0.952 * S], outline=_rgba(gold, 140), width=2)
    for cx_n, cy_n in ((0.035, 0.035), (0.965, 0.035), (0.035, 0.965), (0.965, 0.965)):
        cx, cy = cx_n * S, cy_n * S
        for rad, w in ((0.030 * S, 3), (0.019 * S, 2)):
            d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=_rgba(gold, 200), width=w)
        d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=_rgba(gold, 230))
    # 顶部圆形徽章 + 竖琴意象
    badge_r = 0.060 * S
    d.ellipse([cx0 - badge_r, cy0 - badge_r, cx0 + badge_r, cy0 + badge_r], fill=_rgba(_mix(p0, p2, 0.35), 255),
              outline=_rgba(gold, 230), width=4)
    d.ellipse([cx0 - badge_r * 0.82, cy0 - badge_r * 0.82, cx0 + badge_r * 0.82, cy0 + badge_r * 0.82],
              outline=_rgba(gold, 160), width=2)
    # 竖琴：外框弧 + 琴弦
    hr = badge_r * 0.55
    d.arc([cx0 - hr, cy0 - hr * 1.05, cx0 + hr * 0.95, cy0 + hr * 1.15], start=170, end=350, fill=_rgba(gold, 235), width=4)
    d.line([(cx0 - hr * 0.92, cy0 - hr * 0.05), (cx0 - hr * 0.52, cy0 + hr * 0.92)], fill=_rgba(gold, 235), width=4)
    d.line([(cx0 + hr * 0.86, cy0 - hr * 0.10), (cx0 - hr * 0.52, cy0 + hr * 0.92)], fill=_rgba(gold, 235), width=4)
    for k in range(5):
        xx = cx0 - hr * 0.58 + k * hr * 0.31
        d.line([(xx, cy0 - hr * 0.42 + k * 0.06 * hr), (xx, cy0 + hr * 0.86)], fill=_rgba(gold, 190), width=2)
    # 标题上下分隔饰线
    for yy, w in ((0.615, 0.14), (0.615, 0.0)):
        pass
    for side in (-1, 1):
        xa = 0.5 * S + side * 0.055 * S
        xb = 0.5 * S + side * 0.20 * S
        d.line([(xa, 0.612 * S), (xb, 0.612 * S)], fill=_rgba(gold, 170), width=3)
        d.ellipse([xb - 5, 0.612 * S - 5, xb + 5, 0.612 * S + 5], fill=_rgba(gold, 200))
    d.polygon([(0.5 * S, 0.612 * S - 9), (0.5 * S + 9, 0.612 * S), (0.5 * S, 0.612 * S + 9), (0.5 * S - 9, 0.612 * S)],
              fill=_rgba(gold, 230))
    # 底部卷草纹
    for side in (-1, 1):
        for k in range(3):
            rx = (0.5 + side * (0.06 + k * 0.045)) * S
            ry = (0.905 - k * 0.004) * S
            rad = (0.022 + k * 0.004) * S
            start, end = (200, 380) if side > 0 else (160, 340)
            d.arc([rx - rad, ry - rad * 0.55, rx + rad, ry + rad * 0.55], start=start, end=end,
                  fill=_rgba(gold, 170), width=3)
    base = _comp(base, ov)
    light = _title_light(pal)
    return base, {"title_family": "serif", "title_cy": 0.50, "title_max": 0.155, "title_tracking": 0.06,
                  "text": light, "sub": _mix(light, gold, 0.35), "accent": gold,
                  "shadow": (0.0, 0.0, 0.0, 185), "stroke": 0.008, "en_family": "en_serif", "rule": False,
                  "footer_y": 0.952, "en_color": gold}


def _art_egyptian(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    gold = _mix(_accent_color(pal), _lightest(pal), 0.35)
    sky_top = _mix(p0, (0.02, 0.05, 0.09), 0.45)
    canvas[:] = _gradient([(0.0, sky_top), (0.28, _mix(p0, p3, 0.35)), (0.48, _mix(p3, p2, 0.55)),
                           (0.58, _mix(p2, p1, 0.55)), (0.66, _mix(p2, p1, 0.25)), (0.78, _mix(p2, p0, 0.35)),
                           (1.0, _mix(p0, p2, 0.22))])
    _add_glow(canvas, 0.5, 0.415, 0.24, p1, 0.30)
    _add_glow(canvas, 0.5, 0.415, 0.12, gold, 0.25)
    _add_stars(canvas, rng, 55, p1, y_range=(0.04, 0.36))
    _shade_bottom(canvas, 0.66, 0.50)
    _shade_top(canvas, 0.10, 0.30)
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 落日圆盘
    sun_c, sun_r = (0.5 * S, 0.405 * S), 0.130 * S
    d.ellipse([sun_c[0] - sun_r, sun_c[1] - sun_r, sun_c[0] + sun_r, sun_c[1] + sun_r], fill=_rgba(_mix(p1, gold, 0.55), 245))
    d.ellipse([sun_c[0] - sun_r * 0.80, sun_c[1] - sun_r * 0.80, sun_c[0] + sun_r * 0.80, sun_c[1] + sun_r * 0.80],
              fill=_rgba(_mix(p1, (1.0, 0.96, 0.80), 0.4), 235))
    # 太阳横纹（落日感）
    for k in range(5):
        yy = sun_c[1] + sun_r * (0.18 + 0.16 * k)
        half = math.sqrt(max(0.0, 1.0 - ((yy - sun_c[1]) / sun_r) ** 2)) * sun_r
        d.line([(sun_c[0] - half * 0.96, yy), (sun_c[0] + half * 0.96, yy)], fill=_rgba(_mix(p2, p0, 0.35), 120), width=5)
    # 金字塔（两面向光）
    def pyramid(apex_x, apex_y, base_y, half_w, light_side):
        apex = (apex_x * S, apex_y * S)
        bl = ((apex_x - half_w) * S, base_y * S)
        br = ((apex_x + half_w) * S, base_y * S)
        mid = (apex_x * S, base_y * S)
        d.polygon([apex, bl, br], fill=_rgba(_mix(p0, (0, 0, 0), 0.30), 252))
        lit = [apex, bl if light_side < 0 else br, mid]
        d.polygon(lit, fill=_rgba(_mix(p0, p2, 0.42), 252))
        # 石纹
        for k in range(4):
            t = 0.2 + 0.18 * k
            y = apex[1] + (base_y * S - apex[1]) * t
            d.line([(apex[0] - half_w * S * t, y), (apex[0] + half_w * S * t, y)], fill=_rgba(p0, 70), width=2)

    pyramid(0.235, 0.315, 0.655, 0.175, -1)
    pyramid(0.545, 0.455, 0.655, 0.130, 1)
    pyramid(0.795, 0.500, 0.655, 0.105, -1)
    # 沙丘
    for layer, (base_y, amp, col, alpha) in enumerate((
            (0.685, 0.020, _mix(p2, p0, 0.30), 255),
            (0.760, 0.024, _mix(p1, p2, 0.45), 255),
            (0.865, 0.022, _mix(p2, p0, 0.45), 255))):
        pts = []
        phase = rng.uniform(0, PI2)
        for i in range(0, 65):
            x = i / 64.0
            y = base_y + amp * math.sin(PI2 * (1.1 + layer * 0.3) * x + phase) + amp * 0.4 * math.sin(PI2 * 2.7 * x + phase * 1.3)
            pts.append((x * S, y * S))
        pts += [(S, S), (0, S)]
        d.polygon(pts, fill=_rgba(col, alpha))
        # 沙丘高光
        d.line(pts[:65], fill=_rgba(_mix(p1, gold, 0.4), 70), width=3)
    # 象形文字装饰带（上下）
    def glyph_band(y0, y1):
        d.rectangle([0.0, y0 * S, S, y1 * S], fill=_rgba(_mix(p0, (0, 0, 0), 0.3), 235))
        d.line([(0, y0 * S), (S, y0 * S)], fill=_rgba(gold, 170), width=3)
        d.line([(0, y1 * S), (S, y1 * S)], fill=_rgba(gold, 170), width=3)
        h = (y1 - y0) * S
        mid_y = (y0 + y1) / 2 * S
        n = 26
        for i in range(n):
            cx = (i + 0.5) / n * S
            col = _rgba(gold, 205)
            kind = i % 6
            r = h * 0.20
            if kind == 0:  # 太阳
                d.ellipse([cx - r, mid_y - r, cx + r, mid_y + r], outline=col, width=3)
                d.ellipse([cx - r * 0.3, mid_y - r * 0.3, cx + r * 0.3, mid_y + r * 0.3], fill=col)
            elif kind == 1:  # 水波
                for dy in (-0.3, 0.25):
                    pts = [(cx - r * 1.1 + k * r * 2.2 / 8, mid_y + dy * r + math.sin(k * 1.6) * r * 0.28) for k in range(9)]
                    d.line(pts, fill=col, width=3)
            elif kind == 2:  # 安卡
                d.ellipse([cx - r * 0.55, mid_y - r * 1.0, cx + r * 0.55, mid_y - r * 0.05], outline=col, width=3)
                d.line([(cx, mid_y - r * 0.05), (cx, mid_y + r * 1.0)], fill=col, width=3)
                d.line([(cx - r * 0.75, mid_y + r * 0.1), (cx + r * 0.75, mid_y + r * 0.1)], fill=col, width=3)
            elif kind == 3:  # 三角
                d.polygon([(cx, mid_y - r), (cx - r, mid_y + r), (cx + r, mid_y + r)], outline=col, width=3)
            elif kind == 4:  # 眼睛
                d.arc([cx - r * 1.15, mid_y - r * 0.8, cx + r * 1.15, mid_y + r * 0.8], start=200, end=340, fill=col, width=3)
                d.ellipse([cx - r * 0.32, mid_y - r * 0.20, cx + r * 0.32, mid_y + r * 0.34], fill=col)
            else:  # 竖线/点
                d.line([(cx, mid_y - r), (cx, mid_y + r)], fill=col, width=3)
                d.ellipse([cx - r * 0.28, mid_y - r * 0.2, cx + r * 0.28, mid_y + r * 0.36], fill=col)

    glyph_band(0.020, 0.058)
    glyph_band(0.958, 0.994)
    # 侧边细线
    for xx in (0.028, 0.972):
        d.line([(xx * S, 0.075 * S), (xx * S, 0.94 * S)], fill=_rgba(gold, 90), width=2)
    base = _comp(base, ov)
    light = _title_light(pal)
    return base, {"title_family": "serif", "title_cy": 0.720, "title_max": 0.112, "title_tracking": 0.035,
                  "text": light, "sub": _mix(light, gold, 0.45), "accent": gold,
                  "shadow": (0.0, 0.0, 0.0, 190), "stroke": 0.012, "en_family": "en_serif", "rule": True,
                  "footer_y": 0.938, "en_color": gold, "tagline_gap": 0.032}


def _art_opera(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    gold = _mix(_accent_color(pal), _lightest(pal), 0.25)
    # 丝绒幕布褶皱
    fold = 0.5 + 0.5 * np.sin(PI2 * (7.0 * _X[None, :] + 0.10 * np.sin(PI2 * 1.2 * _Y[:, None] + 0.5)))
    shade = (0.42 + 0.58 * np.power(fold, 1.25)).astype(np.float32)
    base_col = np.asarray(_mix(p2, p0, 0.30), dtype=np.float32)
    canvas[:] = base_col[None, None, :] * shade[:, :, None]
    _add_glow(canvas, 0.5, 0.02, 0.45, p1, 0.16)
    _add_glow(canvas, 0.5, 0.56, 0.34, _mix(p1, p3, 0.4), 0.14)
    _shade_bottom(canvas, 0.58, 0.55)
    _shade_top(canvas, 0.10, 0.30)
    _vignette(canvas, 0.45, 0.45)
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 聚光灯光锥
    d.polygon([(0.47 * S, 0.10 * S), (0.53 * S, 0.10 * S), (0.87 * S, 0.84 * S), (0.13 * S, 0.84 * S)],
              fill=_rgba(_mix(p1, (1, 1, 1), 0.3), 16))
    d.polygon([(0.485 * S, 0.10 * S), (0.515 * S, 0.10 * S), (0.72 * S, 0.84 * S), (0.28 * S, 0.84 * S)],
              fill=_rgba(_mix(p1, (1, 1, 1), 0.3), 12))
    # 顶部帷幔（扇贝形）
    val_y = 0.115
    pts = [(0, 0), (S, 0), (S, val_y * S)]
    n = 6
    for i in range(n - 1, -1, -1):
        x_c = (i + 0.5) / n * S
        w = S / n
        for k in range(13):
            a = math.pi * k / 12
            pts.append((x_c + math.cos(a) * w * 0.52, val_y * S + math.sin(a) * 0.052 * S))
    pts.append((0, val_y * S))
    d.polygon(pts, fill=_rgba(_mix(p2, p0, 0.50), 255))
    # 帷幔金边
    trim = [(x, y) for x, y in pts[3:]]
    d.line(trim, fill=_rgba(gold, 220), width=6)
    for i in range(n):
        x_c = (i + 0.5) / n * S
        y_c = (val_y + 0.052) * S
        d.line([(x_c, y_c), (x_c, y_c + 0.020 * S)], fill=_rgba(gold, 220), width=4)
        d.ellipse([x_c - 0.008 * S, y_c + 0.020 * S - 0.008 * S, x_c + 0.008 * S, y_c + 0.020 * S + 0.008 * S],
                  fill=_rgba(gold, 235))
    # 金色舞台拱
    for width, alpha, inset in ((7, 230, 0.0), (2, 170, 0.016)):
        bbox = [(0.095 + inset) * S, (0.20 + inset) * S, (0.905 - inset) * S, (1.02 - inset) * S]
        d.arc(bbox, start=198, end=342, fill=_rgba(gold, alpha), width=width)
        d.arc(bbox, start=18, end=162, fill=_rgba(gold, 0) if False else _rgba(gold, alpha), width=width)
    # 吊灯
    lx, ly = 0.5 * S, 0.135 * S
    d.line([(lx, 0.108 * S), (lx, ly + 0.05 * S)], fill=_rgba(gold, 220), width=4)
    for tier, (ty, half) in enumerate(((ly + 0.012 * S, 0.060 * S), (ly + 0.038 * S, 0.040 * S), (ly + 0.060 * S, 0.020 * S))):
        d.line([(lx - half, ty), (lx + half, ty)], fill=_rgba(gold, 220), width=4)
        for k in range(tier + 3):
            px = lx - half + k * (2 * half / (tier + 2))
            d.ellipse([px - 5, ty - 5, px + 5, ty + 5], fill=_rgba(_mix(p1, gold, 0.4), 240))
            d.line([(px, ty), (px, ty + 0.014 * S)], fill=_rgba(gold, 200), width=2)
            d.ellipse([px - 4, ty + 0.014 * S - 4, px + 4, ty + 0.014 * S + 4], fill=_rgba(p1, 230))
    # 侧幕系带
    for side in (-1, 1):
        ex = (0.5 + side * 0.455) * S
        for dy in (0.50, 0.55):
            d.arc([ex - 0.045 * S, dy * S, ex + 0.045 * S, (dy + 0.06) * S], start=0 if side > 0 else 180,
                  end=180 if side > 0 else 360, fill=_rgba(gold, 190), width=5)
    # 舞台地板线
    d.line([(0.10 * S, 0.845 * S), (0.90 * S, 0.845 * S)], fill=_rgba(gold, 120), width=3)
    # 标题上下的金色细线
    for side in (-1, 1):
        d.line([((0.5 + side * 0.065) * S, 0.605 * S), ((0.5 + side * 0.22) * S, 0.605 * S)], fill=_rgba(gold, 170), width=3)
        d.ellipse([(0.5 + side * 0.22) * S - 5, 0.605 * S - 5, (0.5 + side * 0.22) * S + 5, 0.605 * S + 5],
                  fill=_rgba(gold, 220))
    base = _comp(base, ov)
    light = _title_light(pal)
    return base, {"title_family": "serif", "title_cy": 0.515, "title_max": 0.160, "title_tracking": 0.06,
                  "text": light, "sub": _mix(light, gold, 0.35), "accent": gold,
                  "shadow": (0.0, 0.0, 0.0, 200), "stroke": 0.010, "en_family": "en_serif", "rule": False,
                  "footer_y": 0.950, "en_color": gold}


def _art_rock(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    canvas[:] = _gradient([(0.0, _mix(p0, (0, 0, 0), 0.35)), (0.45, _mix(p0, (0, 0, 0), 0.12)),
                           (0.78, _mix(p0, p2, 0.26)), (1.0, _mix(p0, (0, 0, 0), 0.30))])
    _add_glow(canvas, 0.5, 0.74, 0.44, p2, 0.30)
    _add_glow(canvas, 0.14, 0.14, 0.26, p3, 0.12)
    canvas += _lowfreq(rng, 26)[:, :, None] * 0.035
    _shade_top(canvas, 0.16, 0.35)
    _vignette(canvas, 0.45, 0.42)
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 斜向碎片
    d.polygon([(0.60 * S, 0.0), (0.98 * S, 0.0), (0.80 * S, 0.36 * S), (0.66 * S, 0.22 * S)], fill=_rgba(p2, 42))
    d.polygon([(0.0, 0.42 * S), (0.26 * S, 0.30 * S), (0.10 * S, 0.70 * S), (0.0, 0.66 * S)], fill=_rgba(p3, 30))
    d.polygon([(0.72 * S, 0.70 * S), (1.0, 0.58 * S), (1.0, 0.92 * S), (0.82 * S, 0.92 * S)], fill=_rgba(p2, 46))
    # 左上斜线
    for k in range(7):
        x0 = (0.035 + k * 0.022) * S
        d.line([(x0, 0.16 * S), (x0 + 0.16 * S, 0.02 * S)], fill=_rgba(p3, 95), width=3)
    # 标题圆环 + 放射线
    cx, cy, r = 0.5 * S, 0.475 * S, 0.30 * S
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=_rgba(p1, 62), width=4)
    d.ellipse([cx - r * 0.87, cy - r * 0.87, cx + r * 0.87, cy + r * 0.87], outline=_rgba(p1, 30), width=2)
    for k in range(48):
        ang = k * PI2 / 48
        r1 = r * 1.16
        r2 = r * 1.28 if k % 4 == 0 else r * 1.21
        d.line([(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1), (cx + math.cos(ang) * r2, cy + math.sin(ang) * r2)],
               fill=_rgba(p1, 70), width=3)
    # 闪电
    bolt = [(0.795, 0.085), (0.875, 0.085), (0.745, 0.345), (0.825, 0.345), (0.615, 0.705), (0.705, 0.435), (0.625, 0.435)]
    d.polygon([(x * S, y * S) for x, y in bolt], fill=_rgba(p2, 225))
    bolt2 = [(0.812, 0.10), (0.852, 0.10), (0.735, 0.33), (0.775, 0.33), (0.66, 0.60), (0.72, 0.41), (0.675, 0.41)]
    d.polygon([(x * S, y * S) for x, y in bolt2], fill=_rgba(_mix(p2, p1, 0.55), 200))
    # 半调网点（右上、左下）
    for (gx0, gy0, nx, ny, dx, dy) in ((0.62, 0.13, 13, 7, 0.021, 0.021), (0.06, 0.72, 11, 6, 0.022, 0.022)):
        for iy in range(ny):
            for ix in range(nx):
                px = (gx0 + ix * dx) * S
                py = (gy0 + iy * dy) * S
                rad = (0.0052 - 0.00034 * iy) * S * (0.6 + 0.4 * (1 - ix / nx))
                if rad > 0.8:
                    d.ellipse([px - rad, py - rad, px + rad, py + rad], fill=_rgba(p1, 70))
    # 底部均衡器条
    bars = 46
    rng_bars = np.random.default_rng(4242)
    for i in range(bars):
        x = (0.06 + i * 0.88 / (bars - 1)) * S
        hgt = (0.018 + 0.060 * abs(math.sin(i * 0.55)) * (0.45 + 0.55 * rng_bars.random())) * S
        base_y = 0.905 * S
        col = p2 if i % 3 else p3
        d.rectangle([x - 0.006 * S, base_y - hgt, x + 0.006 * S, base_y], fill=_rgba(col, 175))
    d.line([(0.06 * S, 0.905 * S), (0.94 * S, 0.905 * S)], fill=_rgba(p1, 90), width=2)
    base = _comp(base, ov)
    light = _title_light(pal)
    accent = _light_accent(pal)
    return base, {"title_family": "bold", "title_cy": 0.475, "title_max": 0.170, "title_tracking": 0.03,
                  "text": light, "sub": _mix(light, accent, 0.25), "accent": accent,
                  "shadow": (0.0, 0.0, 0.0, 220), "stroke": 0.016, "en_family": "en_sans", "rule": True,
                  "footer_y": 0.955, "en_color": accent, "tagline_gap": 0.062}


def _art_pop(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    # 流行曲风的调色板可能是“浅色系”（如奶油/粉/黄），也可能是“深色系”；两种都保证可读
    light_bg = _lum(p0) > 0.50 or _lum(p0) > _lum(p1) + 0.22
    if light_bg:
        canvas[:] = _gradient([(0.0, _mix(p2, p1, 0.35)), (0.32, _mix(p2, p0, 0.55)), (0.64, _mix(p0, p1, 0.32)),
                               (1.0, _mix(p2, p1, 0.30))])
        _add_glow(canvas, 0.18, 0.20, 0.34, (1.0, 0.98, 0.92), 0.45)
        _add_glow(canvas, 0.82, 0.24, 0.26, p2, 0.30)
        _add_glow(canvas, 0.12, 0.84, 0.30, p1, 0.18)
        _shade_bottom(canvas, 0.46, 0.24)
        _shade_top(canvas, 0.14, 0.18)
        dark = _mix(_darkest(pal), (0.05, 0.04, 0.09), 0.38)
        text_col = dark
        sub_col = dark
        en_col = _mix(p1, dark, 0.30)
        accent = p1
        shadow_rgba = (1.0, 0.97, 0.90, 185)
        stroke_frac = 0.010
        vcol = _mix(_darkest(pal), (0.03, 0.03, 0.06), 0.62)
        groove_col = (1.0, 0.96, 0.88)
        bubble_col = (1.0, 0.97, 0.90)
        sparkle_cols = (p1, (1.0, 1.0, 1.0))
        label1, label2 = p1, p2
    else:
        canvas[:] = _gradient([(0.0, _mix(p2, p0, 0.10)), (0.35, _mix(p2, p3, 0.38)), (0.68, _mix(p3, p1, 0.38)),
                               (1.0, _mix(p2, p1, 0.25))])
        _add_glow(canvas, 0.16, 0.20, 0.30, p1, 0.42)
        _add_glow(canvas, 0.84, 0.26, 0.26, p3, 0.36)
        _add_glow(canvas, 0.12, 0.84, 0.30, p0, 0.22)
        _shade_bottom(canvas, 0.40, 0.52)
        _shade_top(canvas, 0.15, 0.46)
        text_col = _title_light(pal)
        sub_col = _mix(text_col, (1.0, 1.0, 1.0), 0.2)
        en_col = _light_accent(pal)
        accent = _light_accent(pal)
        shadow_rgba = (0.0, 0.0, 0.0, 215)
        stroke_frac = 0.020
        vcol = _mix(p0, (0.03, 0.02, 0.05), 0.35)
        groove_col = p1
        bubble_col = p1
        sparkle_cols = (p1, p3)
        label1, label2 = p2, p3
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 右下黑胶唱片（半露）
    vc, vc_y, vr = 0.925 * S, 0.655 * S, 0.335 * S
    d.ellipse([vc - vr, vc_y - vr, vc + vr, vc_y + vr], fill=_rgba(vcol, 255))
    for k in range(11):
        rr = vr * (0.42 + 0.052 * k)
        d.ellipse([vc - rr, vc_y - rr, vc + rr, vc_y + rr], outline=_rgba(groove_col, 38), width=2)
    # 唱片高光弧
    d.arc([vc - vr * 0.93, vc_y - vr * 0.93, vc + vr * 0.93, vc_y + vr * 0.93], start=195, end=250,
          fill=_rgba(groove_col, 70), width=10)
    # 唱片标签
    lr = vr * 0.30
    d.ellipse([vc - lr, vc_y - lr, vc + lr, vc_y + lr], fill=_rgba(label1, 255))
    d.ellipse([vc - lr * 0.62, vc_y - lr * 0.62, vc + lr * 0.62, vc_y + lr * 0.62], fill=_rgba(label2, 255))
    d.ellipse([vc - lr * 0.12, vc_y - lr * 0.12, vc + lr * 0.12, vc_y + lr * 0.12], fill=_rgba(vcol, 255))
    # 气泡
    for _ in range(18):
        cx, cy = rng.uniform(0.05, 0.95), rng.uniform(0.12, 0.88)
        rr = rng.uniform(0.012, 0.065)
        d.ellipse([(cx - rr) * S, (cy - rr) * S, (cx + rr) * S, (cy + rr) * S],
                  fill=_rgba(bubble_col, int(rng.uniform(12, 40))), outline=_rgba(bubble_col, int(rng.uniform(50, 120))), width=2)
    # 四角星闪光
    def sparkle(cx, cy, r, alpha=220, color=None):
        col = _rgba(color or bubble_col, alpha)
        pts = []
        for k in range(8):
            ang = k * math.pi / 4
            rad = r if k % 2 == 0 else r * 0.28
            pts.append(((cx + math.cos(ang) * rad) * S, (cy + math.sin(ang) * rad) * S))
        d.polygon(pts, fill=col)

    for _ in range(12):
        sparkle(rng.uniform(0.06, 0.94), rng.uniform(0.10, 0.90), rng.uniform(0.008, 0.026),
                alpha=int(rng.uniform(140, 235)), color=_mix(sparkle_cols[0], sparkle_cols[1], rng.uniform(0, 0.5)))
    # 顶部波浪线
    for k in range(3):
        pts = []
        for i in range(61):
            x = i / 60.0
            y = 0.115 + 0.010 * k + 0.012 * math.sin(PI2 * 2.2 * x + k * 0.8)
            pts.append((x * S, y * S))
        d.line(pts, fill=_rgba(groove_col, 70 - k * 16), width=3)
    # 左下网点
    for iy in range(6):
        for ix in range(12):
            px = (0.055 + ix * 0.031) * S
            py = (0.70 + iy * 0.031) * S
            rad = (0.006 - 0.00055 * iy) * S
            d.ellipse([px - rad, py - rad, px + rad, py + rad], fill=_rgba(groove_col, 62))
    base = _comp(base, ov)
    return base, {"title_family": "display", "title_cy": 0.495, "title_max": 0.172, "title_tracking": 0.02,
                  "text": text_col, "sub": sub_col, "accent": accent,
                  "shadow": shadow_rgba, "stroke": stroke_frac, "en_family": "en_sans", "rule": True,
                  "footer_y": 0.955, "en_color": en_col, "meta_color": sub_col, "tagline_gap": 0.058}


def _art_fusion(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    canvas[:] = _gradient([(0.0, _mix(p0, (0.02, 0.03, 0.06), 0.35)), (0.48, _mix(p0, p3, 0.20)),
                           (0.80, _mix(p0, p2, 0.20)), (1.0, _mix(p0, (0, 0, 0), 0.25))])
    _add_glow(canvas, 0.20, 0.26, 0.34, p3, 0.42)
    _add_glow(canvas, 0.84, 0.20, 0.30, p2, 0.36)
    _add_glow(canvas, 0.52, 0.80, 0.40, _mix(p2, p0, 0.45), 0.28)
    canvas += _lowfreq(rng, 30)[:, :, None] * 0.025
    _shade_bottom(canvas, 0.52, 0.55)
    _shade_top(canvas, 0.14, 0.32)
    _vignette(canvas, 0.35, 0.46)
    base = _to_pil(canvas)

    ov = _overlay()
    d = ImageDraw.Draw(ov)
    # 斜向色带
    for k, (col, alpha, off) in enumerate(((p3, 34, 0.0), (p2, 30, 0.14), (p1, 16, 0.30))):
        x0 = 0.08 + off
        d.polygon([(x0 * S, 0.0), ((x0 + 0.10) * S, 0.0), ((x0 - 0.26) * S, S), ((x0 - 0.36) * S, S)], fill=_rgba(col, alpha))
    # 圆环 / 波形
    cx, cy = 0.5 * S, 0.455 * S
    for rr, w, al in ((0.275 * S, 4, 95), (0.225 * S, 2, 70), (0.170 * S, 2, 55)):
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=_rgba(p1, al), width=w)
    for k in range(60):
        ang = k * PI2 / 60
        r1 = 0.284 * S
        r2 = 0.300 * S if k % 5 == 0 else 0.292 * S
        d.line([(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1), (cx + math.cos(ang) * r2, cy + math.sin(ang) * r2)],
               fill=_rgba(p1, 70), width=3)
    # 波形线（穿过圆环）
    for wave_i, (col, alpha, amp, freq) in enumerate(((p1, 165, 0.050, 5.5), (p2, 150, 0.032, 8.0), (p3, 130, 0.020, 12.0))):
        pts = []
        for i in range(121):
            x = i / 120.0
            env = math.sin(math.pi * x) ** 0.6
            y = 0.455 + amp * env * math.sin(PI2 * freq * x + wave_i * 0.9)
            pts.append((x * S, y * S))
        d.line(pts, fill=_rgba(col, alpha), width=4 if wave_i == 0 else 2)
    # 网格点阵（左下）
    for iy in range(7):
        for ix in range(9):
            px = (0.07 + ix * 0.032) * S
            py = (0.68 + iy * 0.032) * S
            rad = (0.0032 - 0.00022 * iy) * S
            d.ellipse([px - rad, py - rad, px + rad, py + rad], fill=_rgba(p1, 62))
    # 故障条
    for (yy, x0, w, col, alpha) in ((0.19, 0.055, 0.12, p3, 120), (0.235, 0.08, 0.06, p1, 70), (0.73, 0.72, 0.14, p2, 130),
                                     (0.765, 0.78, 0.08, p1, 70)):
        d.rectangle([x0 * S, yy * S, (x0 + w) * S, (yy + 0.008) * S], fill=_rgba(col, alpha))
    # 四角小点
    for cx_n, cy_n in ((0.05, 0.05), (0.95, 0.05), (0.05, 0.95), (0.95, 0.95)):
        d.ellipse([cx_n * S - 5, cy_n * S - 5, cx_n * S + 5, cy_n * S + 5], fill=_rgba(p1, 150))
    base = _comp(base, ov)
    light = _title_light(pal)
    accent = _light_accent(pal)
    return base, {"title_family": "bold", "title_cy": 0.565, "title_max": 0.158, "title_tracking": 0.03,
                  "text": light, "sub": _mix(light, accent, 0.35), "accent": accent,
                  "shadow": (0.0, 0.0, 0.0, 200), "stroke": 0.014, "en_family": "en_sans", "rule": True,
                  "footer_y": 0.955, "en_color": accent}


def _art_default(canvas, rng, pal, project):
    p0, p1, p2, p3 = pal
    canvas[:] = _gradient([(0.0, _mix(p0, (0.02, 0.04, 0.07), 0.4)), (0.48, _mix(p0, p3, 0.35)),
                           (0.62, _mix(p2, p1, 0.30)), (0.80, _mix(p0, p2, 0.25)), (1.0, _mix(p0, (0, 0, 0), 0.35))])
    _add_glow(canvas, 0.68, 0.56, 0.16, p2, 0.45)
    _add_stars(canvas, rng, 70, p1, y_range=(0.03, 0.45))
    for base_y, amp, phase, freq, col in ((0.60, 0.02, 0.2, 4.0, _mix(p3, p0, 0.25)), (0.70, 0.024, 0.7, 6.0, _mix(p3, p0, 0.55)),
                                          (0.82, 0.028, 1.1, 9.0, _mix(p0, (0, 0, 0), 0.25))):
        prof = base_y + amp * np.sin(PI2 * freq * _X + phase)
        mask = np.clip((_Y[:, None] - prof[None, :]) * 190.0, 0.0, 1.0).astype(np.float32)
        canvas *= (1.0 - mask[:, :, None] * 0.96)
        canvas += mask[:, :, None] * np.asarray(col, dtype=np.float32)
    _shade_bottom(canvas, 0.48, 0.55)
    _shade_top(canvas, 0.14, 0.35)
    base = _to_pil(canvas)
    ov = _overlay()
    d = ImageDraw.Draw(ov)
    cx, cy, r = 0.5 * S, 0.155 * S, 0.042 * S
    gold = _light_accent(pal)
    for rad, w, a in ((r, 4, 170), (r * 0.62, 2, 130)):
        d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=_rgba(gold, a), width=w)
    base = _comp(base, ov)
    light = _title_light(pal)
    return base, {"title_family": "kai", "title_cy": 0.66, "title_max": 0.155, "title_tracking": 0.025,
                  "text": light, "sub": light, "accent": gold, "shadow": (0.0, 0.0, 0.0, 180),
                  "stroke": 0.012, "en_family": "en_serif", "rule": True, "footer_y": 0.955, "en_color": gold}


_ART = {
    "celtic": _art_celtic, "medieval": _art_medieval, "baroque": _art_baroque, "egyptian": _art_egyptian,
    "opera": _art_opera, "rock": _art_rock, "pop": _art_pop, "fusion": _art_fusion,
}


# ---------------------------------------------------------------------------
# 文字排版
# ---------------------------------------------------------------------------

def _text_w(draw, text: str, font, tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    if tracking:
        return sum(draw.textlength(ch, font=font) for ch in text) + tracking * (len(text) - 1)
    return float(draw.textlength(text, font=font))


def _draw_line(draw, text: str, font, x: float, y: float, fill, anchor: str = "mm", tracking: float = 0.0,
               shadow=None, shadow_dx: float = 0.0, shadow_dy: float = 0.0, stroke: int = 0, stroke_fill=None):
    """画一行文字（支持字距、阴影、描边）；anchor: mm / lm / rm。y 为垂直中心。"""
    if not text or font is None:
        return
    total = _text_w(draw, text, font, tracking)

    def _x0():
        if anchor == "mm":
            return x - total / 2.0
        if anchor == "rm":
            return x - total
        return x

    def _one(off_x, off_y, col, st, st_col):
        if tracking:
            cx = _x0() + off_x
            for ch in text:
                draw.text((cx, y + off_y), ch, font=font, fill=col, anchor="lm", stroke_width=st, stroke_fill=st_col)
                cx += draw.textlength(ch, font=font) + tracking
        else:
            draw.text((_x0() + off_x, y + off_y), text, font=font, fill=col, anchor="lm", stroke_width=st, stroke_fill=st_col)

    if shadow is not None:
        _one(shadow_dx, shadow_dy, shadow, stroke, shadow if stroke_fill is None else shadow)
    _one(0.0, 0.0, fill, stroke, stroke_fill)


def _wrap_chars(draw, text: str, font, max_width: float, tracking: float, max_lines: int):
    """按字符（中文）贪心折行；尽量在空格处断行。返回行列表或 None。"""
    if _text_w(draw, text, font, tracking) <= max_width:
        return [text]
    lines = []
    cur = ""
    for ch in text:
        cand = cur + ch
        if cur and _text_w(draw, cand, font, tracking) > max_width:
            # 若当前字符是空格，直接换行并丢弃行首空格
            if ch == " ":
                lines.append(cur.rstrip())
                cur = ""
                continue
            # 英文尽量在最近空格处断行
            if " " in cur and ch.isascii():
                head, tail = cur.rsplit(" ", 1)
                if head.strip():
                    lines.append(head.rstrip())
                    cur = tail + ch
                    continue
            lines.append(cur.rstrip())
            cur = ch.lstrip() if ch == " " else ch
        else:
            cur = cand
    if cur.strip():
        lines.append(cur.rstrip())
    if len(lines) > max_lines:
        return None
    return lines


def _layout_title(draw, text: str, family: str, max_width: float, max_size: int, tracking_frac: float):
    """选择标题字号/折行：短标题单行尽量大，长标题折成两行；返回 (lines, font, size, tracking)。"""
    # 1) 单行（短标题尽量大；8 字以上自动折两行，更有海报排版感）
    size = max_size
    step = max(2, int(max_size * 0.03))
    while size >= int(max_size * 0.68):
        font = _font(family, size)
        tr = tracking_frac * size
        if _text_w(draw, text, font, tr) <= max_width:
            return [text], font, size, tr
        size -= step
    # 2) 两行
    size = int(max_size * 0.92)
    while size >= int(max_size * 0.45):
        font = _font(family, size)
        tr = tracking_frac * size
        lines = _wrap_chars(draw, text, font, max_width, tr, 2)
        if lines is not None and len(lines) == 2:
            return lines, font, size, tr
        size -= 4
    # 3) 三行
    size = int(max_size * 0.70)
    while size >= 40:
        font = _font(family, size)
        tr = tracking_frac * size
        lines = _wrap_chars(draw, text, font, max_width, tr, 3)
        if lines is not None:
            return lines, font, size, tr
        size -= 4
    # 4) 兜底：单行（可能略微超宽，但不崩）
    font = _font(family, max(36, int(max_size * 0.42)))
    return [text], font, max(36, int(max_size * 0.42)), 0.0


def _fit_single(draw, text: str, family: str, max_width: float, max_size: int, min_size: int, tracking_frac: float = 0.0):
    size = max_size
    while size > min_size:
        font = _font(family, size)
        tr = tracking_frac * size
        if _text_w(draw, text, font, tr) <= max_width:
            return font, size, tr
        size -= 2
    font = _font(family, min_size)
    return font, min_size, tracking_frac * min_size


def _clean_title(project: dict) -> str:
    title = str(project.get("title") or "").strip()
    if not title:
        style = project.get("style") if isinstance(project.get("style"), dict) else {}
        title = str(style.get("name") or "无题").strip() or "无题"
    title = title.replace("\n", " ").replace("\r", " ").strip()
    title = title.strip("\"'“”‘’《》<>")
    return title[:24] if len(title) > 24 else title


def _instrument_line(project: dict) -> str:
    names = []
    instruments = project.get("instruments")
    if isinstance(instruments, list):
        for item in instruments:
            if isinstance(item, dict):
                nm = str(item.get("name") or "").strip()
            else:
                nm = str(item or "").strip()
            if nm and nm not in names:
                names.append(nm)
    if not names:
        tracks = project.get("tracks")
        if isinstance(tracks, list):
            for track in tracks:
                if isinstance(track, dict):
                    nm = str(track.get("instrument") or "").strip()
                    if nm and nm not in names:
                        names.append(nm)
    return " · ".join(names[:6])


def _typography(base_img, project, theme, rng):
    overlay = _overlay()
    draw = ImageDraw.Draw(overlay)
    w = S
    title = _clean_title(project)
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    style_en = str(style.get("name_en") or style.get("id") or "").strip()
    style_name = str(style.get("name") or "").strip()
    cover = project.get("cover") if isinstance(project.get("cover"), dict) else {}
    tagline = str(cover.get("tagline") or "").strip()
    if len(tagline) > 40:
        tagline = tagline[:39] + "…"
    instruments = _instrument_line(project)

    text_col = theme.get("text")
    sub_col = theme.get("sub", text_col)
    accent = theme.get("accent", sub_col)
    en_col = theme.get("en_color", accent)
    shadow = theme.get("shadow")
    stroke_frac = float(theme.get("stroke", 0.0) or 0.0)
    dark_theme = bool(theme.get("footer_dark"))

    # 顶部小字：风格英文名（左） + BPM/拍号/调性（右）
    top_y = 0.076 * w
    if style_en:
        fam = theme.get("en_family", "en_sans")
        font, size, tr = _fit_single(draw, style_en.upper(), fam, 0.44 * w, int(0.0168 * w), int(0.011 * w), 0.26)
        _draw_line(draw, style_en.upper(), font, 0.065 * w, top_y, _rgba(en_col, 232), anchor="lm", tracking=tr)
    meta_parts = []
    bpm = project.get("bpm")
    if bpm not in (None, ""):
        try:
            meta_parts.append(f"{float(bpm):g} BPM")
        except (TypeError, ValueError):
            pass
    meter = str(project.get("meter") or "").strip()
    if meter:
        meta_parts.append(meter)
    key = str(project.get("key") or "").strip()
    if key:
        meta_parts.append(key)
    meta_text = "  ·  ".join(meta_parts)
    if meta_text:
        fam = "en_sans" if not theme.get("meta_dark") else "bold"
        font, size, tr = _fit_single(draw, meta_text, fam, 0.40 * w, int(0.0150 * w), int(0.010 * w), 0.14)
        _draw_line(draw, meta_text, font, 0.935 * w, top_y, _rgba(theme.get("meta_color", sub_col), 215),
                   anchor="rm", tracking=tr)

    # 标题
    max_w = 0.80 * w
    max_size = int(theme.get("title_max", 0.155) * w)
    lines, font, size, tr = _layout_title(draw, title, theme.get("title_family", "serif"), max_w, max_size,
                                         float(theme.get("title_tracking", 0.03)))
    line_h = size * 1.14
    cy = float(theme.get("title_cy", 0.60)) * w
    total_h = line_h * len(lines)
    y = cy - total_h / 2.0 + line_h / 2.0
    stroke = int(round(stroke_frac * size))
    shadow_col = None
    sdx = sdy = 0.0
    if shadow is not None:
        shadow_col = _rgba(shadow[:3], int(shadow[3]) if len(shadow) > 3 else 180)
        sdx = size * 0.018
        sdy = size * 0.045
    for line in lines:
        _draw_line(draw, line, font, 0.5 * w, y, _rgba(text_col, 255), anchor="mm", tracking=tr,
                   shadow=shadow_col, shadow_dx=sdx, shadow_dy=sdy, stroke=stroke,
                   stroke_fill=shadow_col if shadow_col is not None else None)
        y += line_h
    title_bottom = cy + total_h / 2.0

    # 分隔饰线
    cur_y = title_bottom
    if theme.get("rule"):
        ry = cur_y + size * 0.24
        ex = min(0.20 * w, max(0.10 * w, size * 0.9))
        for side in (-1, 1):
            xa = 0.5 * w + side * 0.024 * w
            xb = 0.5 * w + side * (0.024 * w + ex)
            draw.line([(xa, ry), (xb, ry)], fill=_rgba(accent, 165), width=3)
            draw.ellipse([xb - 5, ry - 5, xb + 5, ry + 5], fill=_rgba(accent, 195))
        rr = 0.0065 * w
        draw.polygon([(0.5 * w, ry - rr), (0.5 * w + rr, ry), (0.5 * w, ry + rr), (0.5 * w - rr, ry)], fill=_rgba(accent, 225))
        cur_y = ry + size * 0.20
    else:
        cur_y = title_bottom + size * 0.16

    fy = float(theme.get("footer_y", 0.952)) * w
    # 标语
    if tagline:
        gap = float(theme.get("tagline_gap", 0.040)) * w
        ty = min(cur_y + gap * 0.5 + 0.010 * w, fy - 0.095 * w)
        fam = theme.get("tagline_family", "sans")
        font2, size2, tr2 = _fit_single(draw, tagline, fam, 0.78 * w, int(0.0235 * w), int(0.014 * w), 0.05)
        _draw_line(draw, tagline, font2, 0.5 * w, ty, _rgba(sub_col, 240), anchor="mm", tracking=tr2,
                   shadow=shadow_col, shadow_dx=0, shadow_dy=size2 * 0.035)
        cur_y = ty + size2 * 0.9
    # 乐器（始终保持在页脚上方，避免叠字）
    if instruments:
        iy = min(cur_y + 0.036 * w, fy - 0.038 * w)
        fam = "sans" if not dark_theme else "bold"
        font3, size3, tr3 = _fit_single(draw, instruments, fam, 0.72 * w, int(0.0160 * w), int(0.0105 * w), 0.10)
        _draw_line(draw, instruments, font3, 0.5 * w, iy, _rgba(sub_col, 205), anchor="mm", tracking=tr3,
                   shadow=shadow_col, shadow_dx=0, shadow_dy=size3 * 0.03)

    # 页脚
    footer = "谱梦师 MuseSmith · AI 编曲制作陪练"
    fam = "bold" if dark_theme else "sans"
    ff, fs, ft = _fit_single(draw, footer, fam, 0.70 * w, int(0.0135 * w), int(0.009 * w), 0.22)
    _draw_line(draw, footer, ff, 0.5 * w, fy, _rgba(sub_col, 175), anchor="mm", tracking=ft,
               shadow=None)

    return _comp(base_img, overlay)


# ---------------------------------------------------------------------------
# 提示词文本
# ---------------------------------------------------------------------------

def _prompt_text(project: dict, pal: list) -> str:
    cover = project.get("cover") if isinstance(project.get("cover"), dict) else {}
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    title = _clean_title(project)
    style_name = str(style.get("name") or "").strip()
    style_en = str(style.get("name_en") or style.get("id") or "").strip()
    tagline = str(cover.get("tagline") or "").strip()
    scene = str(cover.get("scene") or "").strip()
    prompt = str(cover.get("prompt") or "").strip()
    instruments = _instrument_line(project)
    mood = str(project.get("mood") or "").strip()
    hexes = ["#%02x%02x%02x" % tuple(int(round(max(0.0, min(1.0, c)) * 255)) for c in col) for col in pal]
    if not prompt:
        prompt = (f"Square album cover, {style_en or style_name or 'music'} style, {scene or 'atmospheric music scene'}, "
                  f"mood: {mood or 'expressive'}, instruments: {instruments or 'acoustic instruments'}, "
                  f"color palette: {', '.join(hexes)}, no text, no watermark, cinematic lighting, fine art poster, "
                  f"high detail, 1:1")
    lines = [
        "【AI 出图提示词 / Cover Image Prompt】",
        "把下面这段英文提示词整段复制给 AI 绘图工具（Midjourney、DALL·E、即梦、通义万相、Stable Diffusion 等均可）：",
        "",
        prompt,
        "",
        "【标题叠加说明 / Title Overlay】",
        "AI 出图时请让它“不要生成任何文字”；标题、风格名和标语在后期排版叠加，避免 AI 写出乱码字。",
        f"- 专辑标题（中文主标题）：{title}",
        f"- 曲风名（小字，英文）：{style_en}（中文：{style_name or '—'}）",
        f"- 标语（副标题）：{tagline or '—'}",
        f"- 乐器（小字）：{instruments or '—'}",
        f"- 风格名（英文小字）：{style_en or '—'}",
        "- 排版建议：1024×1024 正方形（AI 出图建议 ≥1024px，2:1 正方形构图）；主标题居中或偏下，留出四周安全边距；",
        "  中文建议用思源宋体 / 华文中宋 / 微软雅黑粗体，英文小字加大字距；浅色背景配深色字，深色背景配米白字，并加轻微投影保证可读。",
        f"- 配色（可直接作为调色板）：{'  '.join(hexes)}",
        f"- 画面主题（scene）：{scene or '—'}",
        f"- 情绪（mood）：{mood or '—'}",
        "",
        "【负面提示 / Negative Prompt】",
        "text, letters, words, typography, watermark, signature, logo, extra fingers, deformed, low contrast, blurry, "
        "cheap clipart, oversaturated neon, frame, border text",
        "",
        "【使用小贴士】",
        "1. 先生成无字底图，再把标题文字叠上去；如果 AI 生成了乱码文字，建议重新生成或把文字区域裁掉/盖住后再排版。",
        "2. 想让封面更贴近这首歌，可以把曲风、情绪、乐器换成你喜欢的词，保留“no text”和正方形构图要求。",
        "3. 本制作包里的 cover.png 是程序自动生成的封面，可直接用；也可以用它当作参考图（image prompt）让 AI 再创作。",
        "4. 发布到音乐平台时，请确认封面尺寸为正方形（建议 1024×1024 或 3000×3000）且不含未授权素材。",
    ]
    return "\n".join(lines) + "\n"


def cover_fingerprint(project: dict) -> str:
    """与封面外观有关的 project 字段指纹（判断 cover.png 是否需要重画）。"""
    project = project if isinstance(project, dict) else {}
    cover = project.get("cover") if isinstance(project.get("cover"), dict) else {}
    style = project.get("style") if isinstance(project.get("style"), dict) else {}
    instruments = project.get("instruments") if isinstance(project.get("instruments"), list) else []
    payload = {
        "v": COVER_VERSION,
        "title": project.get("title"),
        "title_options": project.get("title_options"),
        "style": [style.get("id"), style.get("name"), style.get("name_en"), style.get("cover_theme"),
                  style.get("family"), style.get("category")],
        "palette": cover.get("palette") or style.get("palette"),
        "scene": cover.get("scene"),
        "prompt": cover.get("prompt"),
        "tagline": cover.get("tagline"),
        "mood": project.get("mood"),
        "bpm": project.get("bpm"),
        "meter": project.get("meter"),
        "key": project.get("key"),
        "instruments": [i.get("name") if isinstance(i, dict) else i for i in instruments],
        "tracks": [t.get("instrument") for t in (project.get("tracks") or []) if isinstance(t, dict)],
        "seed": project.get("seed"),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:20]


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def generate_cover(project: dict, out_dir) -> str:
    """生成 <out_dir>/cover.png（1024×1024）与 <out_dir>/cover_prompt.txt；返回 "cover.png"。"""
    project = project if isinstance(project, dict) else {}
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    sid = _theme_id(project)
    pal = _palette(project)
    seed = project.get("seed")
    try:
        seed_int = abs(int(seed)) & 0x7FFFFFFF
    except (TypeError, ValueError):
        seed_int = 20261218
    rng = np.random.default_rng((seed_int ^ 0xC0FFEE) & 0x7FFFFFFF)
    art_fn = _ART.get(sid, _art_default)
    try:
        # 美术：渐变/光晕/纹理 + 矢量装饰
        base_canvas = _gradient([(0.0, _mix(pal[0], (0, 0, 0), 0.25)), (1.0, _mix(pal[0], pal[2], 0.25))])
        img, theme = art_fn(base_canvas, rng, pal, project)
    except Exception:
        # 美术层任何意外都退回到简单的通用构图
        try:
            fallback_canvas = _gradient([(0.0, _mix(pal[0], (0, 0, 0), 0.3)), (0.55, _mix(pal[0], pal[3], 0.4)), (1.0, _mix(pal[0], (0, 0, 0), 0.4))])
            img, theme = _art_default(fallback_canvas, rng, pal, project)
        except Exception:
            img = Image.new("RGB", (S, S), _rgba(pal[0])[:3])
            theme = {"title_family": "bold", "title_cy": 0.6, "text": pal[1], "sub": pal[1], "accent": pal[2],
                     "shadow": (0, 0, 0, 180), "stroke": 0.01, "rule": True}
    img = _typography(img, project, theme, rng)
    # 缩小到 1024 → 加颗粒
    out_img = img.resize((OUT_SIZE, OUT_SIZE), Image.LANCZOS)
    arr = np.asarray(out_img, dtype=np.float32) / 255.0
    grain = rng.standard_normal((OUT_SIZE, OUT_SIZE, 1)).astype(np.float32) * 0.016
    # 轻微暗角
    yy = np.linspace(-1, 1, OUT_SIZE, dtype=np.float32)
    vig = 1.0 - 0.10 * (yy[:, None] ** 2 + yy[None, :] ** 2) * 0.5
    arr = np.clip(arr + grain, 0.0, 1.0) * vig[:, :, None]
    final = Image.fromarray((np.clip(arr, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8), mode="RGB")
    buf = io.BytesIO()
    final.save(buf, format="PNG", compress_level=5)
    write_bytes_atomic(out_path / "cover.png", buf.getvalue())
    write_text_atomic(out_path / "cover_prompt.txt", _prompt_text(project, pal))
    update_state(out_path, cover=cover_fingerprint(project))
    return "cover.png"


__all__ = ["generate_cover", "cover_fingerprint"]
