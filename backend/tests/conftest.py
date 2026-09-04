"""pytest 共享配置：路径注入。

工厂函数与配置助手在 helpers.py（测试模块显式导入）。
"""
import sys
from pathlib import Path

# 让 `import ai` 与 `import helpers` 在任意目录执行 pytest 时都可用
BACKEND_DIR = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(BACKEND_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)
