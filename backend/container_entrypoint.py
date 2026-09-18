"""容器运行入口：兼容迁移数据卷所有权，并在启动应用前永久降权。

旧版镜像以 root 运行，既有 ``appdata`` 卷及 SQLite 文件可能归 root 所有。如果直接在
Dockerfile 中切换 ``USER``，升级后会因无法写 ``/data`` 而启动失败。因此入口只在 PID 1
仍为 root 时修复固定数据目录的所有权，随后清空附加组并降为 UID/GID 10001，再 ``exec``
原命令。业务应用、迁移与健康检查最终都运行在非 root 身份下。

安全边界：只处理固定 ``/data``，不接受请求或环境变量提供的路径，且不跟随符号链接。
"""
from __future__ import annotations

import os
from pathlib import Path
import sys


RUNTIME_UID = 10001
RUNTIME_GID = 10001
DATA_DIR = Path("/data")


def _chown_data_tree() -> None:
    """把真实目录/文件交给运行用户；跳过所有符号链接。"""
    if DATA_DIR.is_symlink():
        raise RuntimeError("container data directory must not be a symbolic link")
    DATA_DIR.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chown(DATA_DIR, RUNTIME_UID, RUNTIME_GID, follow_symlinks=False)

    for root, dirs, files in os.walk(DATA_DIR, followlinks=False):
        for name in (*dirs, *files):
            path = Path(root, name)
            if path.is_symlink():
                continue
            os.chown(path, RUNTIME_UID, RUNTIME_GID, follow_symlinks=False)


def _drop_root() -> None:
    if os.geteuid() != 0:
        return
    _chown_data_tree()
    os.setgroups([])
    os.setgid(RUNTIME_GID)
    os.setuid(RUNTIME_UID)


def main(argv: list[str] | None = None) -> None:
    command = list(sys.argv[1:] if argv is None else argv)
    if not command:
        raise SystemExit("container entrypoint requires a command")
    _drop_root()
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
