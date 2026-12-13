#!/bin/bash
# macOS 开发环境启动脚本：双击即可打开素材库界面
cd "$(dirname "$0")" || exit 1
exec .venv/bin/python -m qcmix.serve
