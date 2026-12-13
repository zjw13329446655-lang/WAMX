#!/usr/bin/env bash
# 生成合成测试素材：3 个不同底色的竖屏场景（红/绿/蓝），
# 每个场景带一句 macOS `say` 合成的中文口播，拼接成一条 18 秒的测试成片。
# 用途：验证 M0 的拆条 -> 转写 -> 字幕 -> 拼接链路，无需真实素材。
set -euo pipefail

FF="${QCMIX_FFMPEG_DIR:-tools/ffmpeg/darwin-arm64}/ffmpeg"
FONT="/System/Library/Fonts/Hiragino Sans GB.ttc"
WORK="$(mktemp -d)"
mkdir -p samples

VOICE=$(say -v '?' 2>/dev/null | awk '$2 ~ /zh_CN/ {print $1; exit}')
[ -z "$VOICE" ] && VOICE=Tingting

say -v "$VOICE" -o "$WORK/a.aiff" "今天给大家推荐一款特别好用的收纳盒，颜值高，容量大。"
say -v "$VOICE" -o "$WORK/b.aiff" "它采用加厚材质，非常结实耐用，能装下家里各种杂物。"
say -v "$VOICE" -o "$WORK/c.aiff" "现在下单还有限时优惠，喜欢的朋友赶紧点击下方链接。"

make_scene() { # $1=颜色 $2=标签 $3=音频 $4=输出
  "$FF" -y -hide_banner -loglevel error \
    -f lavfi -i "color=c=$1:s=720x1280:d=6" \
    -i "$3" \
    -vf "drawtext=fontfile=$FONT:text='$2':fontsize=72:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2" \
    -c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p \
    -c:a aac -ar 44100 -ac 2 -b:a 160k \
    "$4"
}

make_scene red   "场景A·钩子" "$WORK/a.aiff" samples/sA.mp4
make_scene green "场景B·卖点" "$WORK/b.aiff" samples/sB.mp4
make_scene blue  "场景C·促销" "$WORK/c.aiff" samples/sC.mp4

printf "file '%s'\n" \
  "$PWD/samples/sA.mp4" \
  "$PWD/samples/sB.mp4" \
  "$PWD/samples/sC.mp4" > "$WORK/list.txt"

"$FF" -y -hide_banner -loglevel error \
  -f concat -safe 0 -i "$WORK/list.txt" -c copy \
  samples/sample_source.mp4

rm -rf "$WORK"
echo "已生成 samples/sample_source.mp4"
"$FF" -hide_banner -i samples/sample_source.mp4 2>&1 | grep -E "Duration|Stream" | head -3 || true
