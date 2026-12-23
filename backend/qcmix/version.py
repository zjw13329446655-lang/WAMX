"""WAMX 应用版本 —— 唯一事实源（程序 / 安装器 / 更新检查 / 关于都读这里）。

版本口径（与设计文档版本 v4.x 不是一回事）：
- **应用版本**（本文件）：semver `x.y.z`，公测线从 `0.9.0` 起；`tauri.conf.json`、`pyproject.toml`
  与这里保持一致（发版前一起改，`tools/wamx_update_release.py` 会校验）。
- 设计规范版本仍写在 `DESIGN.md`（v4.x）与 tokens（v9.x），二者独立演进。
"""
from __future__ import annotations

__version__ = "0.9.11"

#: 更新检查默认通道（一期只做 stable；beta 预留）
CHANNEL_DEFAULT = "stable"
