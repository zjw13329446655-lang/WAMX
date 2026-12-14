"""qcmix: 本地巨量千川素材自动混剪工具。"""

# 版本口径（A6b，2026-12-14）：应用版本的唯一事实源是 version.py（`x.y.z`，公测线 0.9.x）。
# 这里再导出一次，避免 `qcmix.__version__` 读到的旧占位值（0.1.0）在诊断/「关于」里被误读。
from .version import __version__

__all__ = ["__version__"]
