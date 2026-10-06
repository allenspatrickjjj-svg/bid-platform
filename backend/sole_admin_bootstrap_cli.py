"""Deployment-controlled SOLE-ADMINISTRATOR identity bootstrap recovery CLI.

控制面边界（TASK-LOCAL-SOLE-ADMIN-IDENTITY-BOOTSTRAP-003）：

- 本 CLI 属于**部署/运维控制面**，不是业务 REST 端点，不注册任何路由。
- 常规身份绑定仍然双人治理：``uid == actor.id`` → 禁止自我签发身份绑定。
  本 CLI **不修改**该规则（NORMAL_SELF_BINDING_ALLOWED = 0 恒定）。
- 仅用于解除「合法唯一管理员」的初始/恢复死锁：
  管理员可认证 + 业务租户/TenantUser/租户 RBAC 已由既有治理流程建立 +
  不存在第二合法签发主体，但 Identity Bridge 仍未绑定。
- 不创建任何权限：不建角色、不授权限、不建治理主体、不建账号、不改 schema。
- 操作者证明 = 当前管理员口令（口令从不出现在 argv；由环境变量或 stdin 提供）。

用法（部署本地执行，示例在容器内）::

    python sole_admin_bootstrap_cli.py \\
        --user-id 1 --tenant-id 3 --tenant-user-id 2 \\
        --operator-password-env ADMIN_PASSWORD \\
        --reason "..." --confirm-sole-admin-recovery
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from database import SessionLocal
from identity_binding import (
    IdentityBindingError,
    bind_principal_sole_admin_bootstrap,
)


def _resolve_password(args: argparse.Namespace) -> str:
    """口令来源优先级：环境变量 > stdin；绝不从 argv 取值。"""
    if args.operator_password_env:
        value = os.environ.get(args.operator_password_env, "")
        if not value:
            raise SystemExit(
                f"环境变量 {args.operator_password_env} 未提供操作者口令")
        return value
    if args.operator_password_stdin:
        return getpass.getpass("操作者口令: ")
    raise SystemExit("必须指定 --operator-password-env 或 --operator-password-stdin")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deployment-controlled sole-admin identity bootstrap recovery")
    parser.add_argument("--user-id", type=int, required=True,
                        help="目标 legacy User id（必须是系统治理主体）")
    parser.add_argument("--tenant-id", type=int, required=True,
                        help="目标业务租户 id")
    parser.add_argument("--tenant-user-id", type=int, required=True,
                        help="目标 TenantUser id（须已具备租户 RBAC）")
    parser.add_argument("--operator-password-env", default="ADMIN_PASSWORD",
                        help="读取操作者口令的环境变量名（默认 ADMIN_PASSWORD）")
    parser.add_argument("--operator-password-stdin", action="store_true",
                        help="改为从 stdin 交互读取操作者口令")
    parser.add_argument("--reason", default="",
                        help="引导原因（写入审计 reason，会加引导标记前缀）")
    parser.add_argument("--confirm-sole-admin-recovery", action="store_true",
                        help="显式确认执行 SOLE ADMIN RECOVERY（必须提供）")
    args = parser.parse_args(argv)

    password = _resolve_password(args)

    db = SessionLocal()
    try:
        result = bind_principal_sole_admin_bootstrap(
            db,
            user_id=args.user_id,
            tenant_id=args.tenant_id,
            tenant_user_id=args.tenant_user_id,
            operator_password=password,
            reason=args.reason,
            confirm=args.confirm_sole_admin_recovery,
        )
    except IdentityBindingError as exc:
        # 失败即关闭：不写任何状态
        print(json.dumps({"status": "DENIED", "error": str(exc)},
                         ensure_ascii=False, indent=2))
        return 2
    except Exception as exc:  # pragma: no cover - defensive
        print(json.dumps({"status": "ERROR", "error": str(exc)},
                         ensure_ascii=False, indent=2))
        return 3
    finally:
        db.close()

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
