# WAMX 品牌资产生成脚本 v3（源图：wamx-brand-source.jpg）
# 运行：python3 design/logo/gen_assets.py
# 依赖：Pillow + numpy
#
# 拆分策略：
#   · 故障风 W 标 → 图标标：顶栏 / favicon / 应用图标 / 库文件夹图标 / 启动页
#   · WAMX → 字标：顶栏文字、启动页、品牌页
#   · 纵向锁版（W 标在上、WAMX 在下）→ 启动页 / 品牌展示
import os
import numpy as np
from PIL import Image, ImageDraw

OUT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(OUT, "wamx-brand-source.jpg")
BLACK = (0, 0, 0, 255)

def to_alpha_art(rgb):
    """白底黑图 → 透明底黑稿：alpha 与亮度成反比，保留故障风的灰阶残影"""
    gray = rgb.mean(axis=2)
    alpha = np.clip(255 - gray, 0, 255)
    alpha[alpha < 12] = 0
    art = np.zeros((*gray.shape, 4), dtype=np.uint8)
    art[..., 3] = alpha.astype(np.uint8)
    return Image.fromarray(art, "RGBA")

def recolor(img, color):
    arr = np.asarray(img).copy()
    arr[..., 0], arr[..., 1], arr[..., 2] = color
    return Image.fromarray(arr, "RGBA")

def trim(img, pad=8):
    a = np.asarray(img)[..., 3]
    ys, xs = np.where(a > 6)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    x0 = max(0, x0 - pad); y0 = max(0, y0 - pad)
    x1 = min(img.width - 1, x1 + pad); y1 = min(img.height - 1, y1 + pad)
    return img.crop((x0, y0, x1 + 1, y1 + 1))

def square_pad(img, ratio=1.14):
    s = int(max(img.width, img.height) * ratio)
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    canvas.paste(img, ((s - img.width) // 2, (s - img.height) // 2), img)
    return canvas

src = Image.open(SRC).convert("RGB")
arr = np.asarray(src).astype(int)
gray = arr.mean(axis=2)
dark = gray < 100

# 自动找 mark 与字标之间的空白带
rows = dark.sum(axis=1)
runs = []; in_gap = False; start = 0
for y, v in enumerate(rows):
    if v == 0 and not in_gap: in_gap = True; start = y
    if v > 0 and in_gap: in_gap = False; runs.append((start, y - 1))
split = None; best = 0
for a, b in runs:
    if b - a > best and a > 200 and b < len(rows) - 100:
        best = b - a; split = (a + b) // 2
print("split_y =", split)

art = to_alpha_art(arr)
def crop_region(y0, y1):
    sub = gray[y0:y1]
    m = sub < 220
    ys, xs = np.where(m)
    return art.crop((xs.min(), y0 + ys.min(), xs.max() + 1, y0 + ys.max() + 1))

MARK = trim(crop_region(200, split), 6)
WORD = trim(crop_region(split + 20, 2048), 6)
print("mark:", MARK.size, " wordmark:", WORD.size)

MARK.save(os.path.join(OUT, "wamx-mark.png"))
recolor(MARK, (255, 255, 255)).save(os.path.join(OUT, "wamx-mark-white.png"))
WORD.save(os.path.join(OUT, "wamx-wordmark.png"))
recolor(WORD, (255, 255, 255)).save(os.path.join(OUT, "wamx-wordmark-white.png"))

paw_sq = square_pad(MARK)
for s in (16, 24, 32, 48, 64, 128, 256, 512, 1024):
    paw_sq.resize((s, s), Image.LANCZOS).save(os.path.join(OUT, f"wamx-mark-sq-{s}.png"))

for h in (32, 48, 64, 96):
    w = int(WORD.width * h / WORD.height)
    WORD.resize((w, h), Image.LANCZOS).save(os.path.join(OUT, f"wamx-wordmark-h{h}.png"))

# 启动动画（开屏固定黑底）用的 2x 反白尺寸：W 标显示 190×125、字标显示 150×45
# 文件名里的 h250 / h91 是导出像素高；web/static/logo/ 放同一批文件
for img, w, out_name in (
    (recolor(MARK, (255, 255, 255)), 380, "wamx-mark-white-h250.png"),
    (recolor(WORD, (255, 255, 255)), 300, "wamx-wordmark-white-h91.png"),
):
    img.resize((w, int(img.height * w / img.width)), Image.LANCZOS).save(os.path.join(OUT, out_name))

# 纵向锁版（W 标在上、字标在下，间距 = mark 高度 15%）
def v_lockup(mark_img, word_img, out_name):
    mh = 512; mw = int(mark_img.width * mh / mark_img.height)
    mark_img = mark_img.resize((mw, mh), Image.LANCZOS)
    wh = 240; ww = int(word_img.width * wh / word_img.height)
    word_img = word_img.resize((ww, wh), Image.LANCZOS)
    gap = int(mh * 0.15)
    W = max(mw, ww); H = mh + gap + wh
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(mark_img, ((W - mw) // 2, 0), mark_img)
    canvas.paste(word_img, ((W - ww) // 2, mh + gap), word_img)
    canvas.save(os.path.join(OUT, out_name))

v_lockup(MARK, WORD, "wamx-lockup.png")
v_lockup(recolor(MARK, (255, 255, 255)), recolor(WORD, (255, 255, 255)), "wamx-lockup-white.png")

# 横向锁版（mark 左、字标右）
def h_lockup(out_name):
    mh = 420; mw = int(MARK.width * mh / MARK.height)
    mk = MARK.resize((mw, mh), Image.LANCZOS)
    wh = 220; ww = int(WORD.width * wh / WORD.height)
    wd = WORD.resize((ww, wh), Image.LANCZOS)
    gap = int(wh * 0.4)
    W = mw + gap + ww; H = mh
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(mk, (0, (H - mh) // 2), mk)
    canvas.paste(wd, (mw + gap, (H - wh) // 2), wd)
    canvas.save(os.path.join(OUT, out_name))
h_lockup("wamx-lockup-h.png")

# 应用图标：黑底白标
def app_icon(size):
    S = 1024
    icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    d.rounded_rectangle([48, 48, 976, 976], radius=256, fill=BLACK)
    wm = recolor(MARK, (255, 255, 255))
    h = 560; w = int(wm.width * h / wm.height)
    wm = wm.resize((w, h), Image.LANCZOS)
    icon.paste(wm, ((S - w) // 2, (S - h) // 2), wm)
    return icon if size == S else icon.resize((size, size), Image.LANCZOS)

# 库文件夹：黑文件夹 + 白标
def folder_icon(size):
    S = 1024
    icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    d.rounded_rectangle([64, 240, 960, 944], radius=80, fill=BLACK)
    d.rounded_rectangle([64, 150, 430, 330], radius=60, fill=BLACK)
    wm = recolor(MARK, (255, 255, 255))
    h = 360; w = int(wm.width * h / wm.height)
    wm = wm.resize((w, h), Image.LANCZOS)
    icon.paste(wm, ((S - w) // 2, 620 - h // 2), wm)
    return icon if size == S else icon.resize((size, size), Image.LANCZOS)

sizes = [16, 32, 48, 64, 128, 256, 512, 1024]
apps = {s: app_icon(s) for s in sizes}
for s in sizes:
    apps[s].save(os.path.join(OUT, f"wamx-appicon-{s}.png"))
apps[256].save(os.path.join(OUT, "wamx-appicon.ico"), format="ICO",
    sizes=[(16, 16), (32, 32), (48, 48), (128, 128), (256, 256)],
    append_images=[apps[16], apps[32], apps[48], apps[128]])

fols = {s: folder_icon(s) for s in sizes}
for s in sizes:
    fols[s].save(os.path.join(OUT, f"wamx-folder-{s}.png"))
fols[256].save(os.path.join(OUT, "wamx-folder.ico"), format="ICO",
    sizes=[(16, 16), (32, 32), (48, 48), (128, 128), (256, 256)],
    append_images=[fols[16], fols[32], fols[48], fols[128]])

print("done:", len([f for f in os.listdir(OUT) if f.endswith((".png", ".ico"))]), "files")
