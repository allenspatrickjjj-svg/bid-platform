"""Non-destructive HTTP acceptance checks for the local production-like stack."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


BASE_URL = os.environ.get("LOCAL_PROD_BASE_URL", "http://127.0.0.1:18080").rstrip("/")


def request(path: str, payload: dict | None = None) -> tuple[int, dict]:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def main() -> int:
    checks: dict[str, str] = {}
    for name, path in (("live", "/api/live"), ("ready", "/api/ready")):
        status, _ = request(path)
        checks[name] = "PASS" if status == 200 else f"FAIL({status})"
    password = os.environ.get("LOCAL_PROD_ADMIN_PASSWORD", "")
    if password:
        status, body = request("/api/auth/login", {"username": "admin", "password": password})
        checks["admin_login"] = "PASS" if status == 200 and body.get("token") else f"FAIL({status})"
    else:
        checks["admin_login"] = "SKIP(no runtime password supplied)"
    print(json.dumps({"base_url": BASE_URL, "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if all(value.startswith(("PASS", "SKIP")) for value in checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
