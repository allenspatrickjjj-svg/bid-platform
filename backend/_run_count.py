import sys
import pytest


class _CountPlugin:
    def pytest_terminal_summary(self, terminalreporter, exitstatus, config):  # noqa: D401
        stats = terminalreporter.stats
        passed = len(stats.get("passed", []))
        failed = len(stats.get("failed", []))
        error = len(stats.get("error", []))
        skipped = len(stats.get("skipped", []))
        xfail = len(stats.get("xfail", []))
        print(
            f"[COUNT] passed={passed} failed={failed} error={error} "
            f"skipped={skipped} xfail={xfail} exit={exitstatus}",
            file=sys.stderr,
            flush=True,
        )


if __name__ == "__main__":
    args = sys.argv[1:]
    rc = pytest.main(args, plugins=[_CountPlugin()])
    sys.exit(rc)
