"""玻璃强度样张 · 材质近似（Mica / Acrylic，浅色主题）

用途：把用户真实蓝壁纸处理成「窗口材质」近似图，供 make_shots.py 叠在页面玻璃下面，
      比较不同玻璃强度的观感。**这是近似模拟，不是真机 DWM 输出**：
      - Win11 Mica  = 取桌面壁纸 → 大半径模糊 + 强去饱和 + 主题色 tint（近不透明淡色面）；
      - Win10/11 Acrylic = 窗后内容模糊 + 轻去饱和 + 白色 tint + 细噪声（比 Mica 更「透」）。
真机对比仍需 WAMX_MATERIAL=mica|acrylic 实拍。

输出：materials/{mica,acrylic}-light.jpg（1366×800，与窗口内容尺寸一致）
用法：.venv/bin/python work/mockups/2026-12-12-玻璃强度/simulate_materials.py
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

MOCK = Path(__file__).resolve().parent
WALL = MOCK / "wallpaper-blue.jpg"
OUT = MOCK / "materials"
SIZE = (1366, 800)          # 窗口内容尺寸（CSS px）
TINT_LIGHT = (243, 244, 247)  # 浅色主题 tint（接近 tokens --bg-0 #f5f5f7）


def cover(path: Path, size=SIZE) -> Image.Image:
    """壁纸按 cover 裁到窗口尺寸（模拟窗口居中盖住桌面的一块）。"""
    im = Image.open(path).convert("RGB")
    return ImageOps.fit(im, size, method=Image.LANCZOS, centering=(0.5, 0.5))


def mica(base: Image.Image) -> Image.Image:
    """Mica：半径大（≈120）、去饱和到 15%，再向浅色 tint 混合 72%（壁纸只留 28%）。"""
    b = base.filter(ImageFilter.GaussianBlur(78))
    b = ImageEnhance.Color(b).enhance(0.15)          # 强去饱和
    b = ImageEnhance.Brightness(b).enhance(1.06)
    out = Image.blend(b, Image.new("RGB", b.size, TINT_LIGHT), 0.68)
    # 再轻微压对比，让明暗差更接近 Mica 的「几乎均匀」
    return ImageEnhance.Contrast(out).enhance(0.78)


def acrylic(base: Image.Image) -> Image.Image:
    """Acrylic：半径小（≈22）、去饱和 20%，向白色 tint 混合 46%（壁纸留 54%）+ 细噪声。"""
    b = base.filter(ImageFilter.GaussianBlur(22))
    b = ImageEnhance.Color(b).enhance(0.80)
    out = Image.blend(b, Image.new("RGB", b.size, (255, 255, 255)), 0.46)
    # 细噪声（Acrylic 的 2% 颗粒感）
    rnd = random.Random(7)
    px = out.load()
    w, h = out.size
    for y in range(0, h, 1):
        for x in range(0, w, 1):
            n = rnd.randint(-2, 2)
            r, g, bl = px[x, y]
            px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, bl + n)))
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = cover(WALL)
    base.save(OUT / "wallpaper-cover-1366x800.jpg", quality=94)
    mica(base).save(OUT / "mica-light.jpg", quality=94)
    acrylic(base).save(OUT / "acrylic-light.jpg", quality=94)
    print("materials ->", OUT)


if __name__ == "__main__":
    main()
