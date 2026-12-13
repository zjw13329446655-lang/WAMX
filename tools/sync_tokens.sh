#!/bin/bash
# WAMX · token 单源同步（无构建、纯 cp）
#   design/design-tokens.css  唯一手写源
#   design/theme.js           唯一手写源
# 生成物：
#   web/static/tokens.css     （web 用 /static/tokens.css 引用）
#   web/static/theme.js
# 用法：bash tools/sync_tokens.sh   （改完 design-tokens.css 后必须跑一次）
set -euo pipefail
cd "$(dirname "$0")/.."

cp design/design-tokens.css web/static/tokens.css
cp design/theme.js          web/static/theme.js

cmp design/design-tokens.css web/static/tokens.css
cmp design/theme.js          web/static/theme.js

echo "OK: design/design-tokens.css -> web/static/tokens.css (+ theme.js)"
