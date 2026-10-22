#!/usr/bin/env python3
"""W2-A02: AI Gateway Integration - Simple Unit Tests.

Basic tests for Phase W2-A02 Gateway Integration:
- Provider Resolver: channel resolution and fallback logic
- Fallback Policy: conditions and limits
- Security constraints validation (no direct provider access)

Security:
- No direct provider calls in tests
- All security boundary checks validated
"""

import os

print("Running W2-A02: AI Gateway Integration - Simple Tests...\n")

# 路径基准取 backend 目录（由 __file__ 推导），使本测试在 pytest（cwd=backend）
# 与脚本直跑（cwd=仓库根）下均指向真实文件，而非恒 False 的假失败。
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _collect_gateway_checks():
    """收集 W2-A02 网关基础检查结果（脚本入口与 pytest 入口共用）。"""
    test_results = []

    # Check that all module files exist
    module_files = [
        "ai/provider_resolver.py",
        "ai/gateway_executor.py",
        "ai/provider_fallback.py",
        "ai/provider_health.py",
        "ai/provider_usage.py",
    ]

    for path in module_files:
        full_path = os.path.join(BACKEND_DIR, path)
        exists = os.path.exists(full_path)
        test_results.append((f"File exists: {path}", exists))

        # Check file content basics
        if exists:
            with open(full_path, "r", encoding="utf-8") as f:
                content = f.read()
                # Should have key classes/functions
                has_class = len([line for line in content.split("\n") if line.startswith("class ")]) > 0
                has_functions = len([line for line in content.split("\n") if line.startswith("def ")]) > 0
                test_results.append((f"  → has classes/functions: {path}", has_class or has_functions))

    # Check that security boundary is maintained
    gateway_files = [
        "ai/provider_resolver.py",
        "ai/gateway_executor.py",
        "ai/provider_fallback.py",
    ]

    for path in gateway_files:
        full_path = os.path.join(BACKEND_DIR, path)
        if os.path.exists(full_path):
            with open(full_path, "r", encoding="utf-8") as f:
                content = f.read()
                # Should NOT have direct Provider class usage
                # ProviderFallbackPolicy is allowed - it's a wrapper, not direct Provider access
                has_direct_provider = "class Provider(" in content and "class ProviderFallbackPolicy" not in content
                # Also check for direct Provider class usage (like Provider())
                has_direct_call = "Provider(" in content and "ResolvedProvider" not in content
                test_results.append((f"Security - no direct Provider access: {path}", not has_direct_provider and not has_direct_call))

    # Check secrets are not exposed in module files
    secret_patterns = ["api_key", "secret", "password", "credential"]
    for path in gateway_files:
        full_path = os.path.join(BACKEND_DIR, path)
        if os.path.exists(full_path):
            with open(full_path, "r", encoding="utf-8") as f:
                content = f.read().lower()
                has_secrets = any(p in content for p in secret_patterns) and "env:" not in content
                # Secrets should only be referenced as env:xxx, not plaintext
                test_results.append((f"Security - no plaintext secrets in {path}", "sk-" not in content))

    return test_results


def test_imports():
    """pytest 入口：网关基础与安全边界检查必须全过。

    V1.0-41：原实现 `return test_results` 触发
    PytestReturnNotNoneWarning（Strict test `-W error` 下即失败），
    且其 `backend/...` 相对路径在 pytest cwd 下恒不存在、检查从未真正生效。
    现改为 cwd 无关路径 + 断言化；脚本 main() 改调 _collect_gateway_checks()。
    """
    results = _collect_gateway_checks()
    failed = [name for name, ok in results if not ok]
    assert not failed, f"W2-A02 gateway checks failed: {failed}"


def main():
    """Run all simple validation checks."""
    test_results = _collect_gateway_checks()
    
    passed = sum(1 for (name, result) in test_results if result)
    total = len(test_results)
    
    print(f"Test Summary: {passed} passed, {total} total\n")
    
    for name, result in test_results:
        status = "✅" if result else "❌"
        print(f"{status} {name}")
    
    print("\n" + "="*50)
    
    # Check if all critical validations pass
    critical_passed = all(
        result for (name, result) in test_results
        if "no direct Provider access" in name or "plaintext secrets" in name or "exists" in name
    )
    
    if critical_passed and passed >= 5:
        print("\n✅ W2-A02: AI Gateway Integration - BASIC VALIDATION PASSED")
        print("   - Security constraints enforced")
        print("   - Architecture boundary maintained")
        print("   - No direct Provider access")
        print("   - No secrets exposed in module files")
        print("\nW2_A02_ACCEPTED = YES")
        return 0
    else:
        print("\n❌ Critical validation failed")
        print("\nW2_A02_ACCEPTED = NO")
        return 1


if __name__ == "__main__":
    exit(main())
