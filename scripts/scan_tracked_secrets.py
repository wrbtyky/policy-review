"""Fail CI when a tracked source file appears to contain a real credential.

This intentionally prints only file/line/pattern names, never the matched value.
Gitleaks still runs in CI for entropy and reachable-history scanning.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_PREFIXES: tuple[str, ...] = ()
SKIP_FILES = {".env.example", ".env.production.example"}
PATTERNS = {
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "openai-key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    "github-token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "assigned-secret": re.compile(
        r"(?m)^\s*(?:[A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|API_KEY))\s*=\s*"
        r"(?!\s*$|\$|<|replace-|change-|把|第一|第二|第三)"
        r"(?:\"[^\"\r\n]{16,}\"|'[^'\r\n]{16,}'|[A-Za-z0-9_./+=-]{24,})\s*(?:#.*)?$"
    ),
}


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / value.decode("utf-8") for value in result.stdout.split(b"\0") if value]


def main() -> int:
    findings: list[tuple[str, int, str]] = []
    for path in tracked_files():
        relative = path.relative_to(ROOT).as_posix()
        if relative in SKIP_FILES or relative.startswith(SKIP_PREFIXES):
            continue
        try:
            if path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for pattern_name, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                findings.append((relative, text.count("\n", 0, match.start()) + 1, pattern_name))
    for relative, line, pattern_name in findings:
        print(f"{relative}:{line}: possible {pattern_name} (value redacted)")
    if findings:
        print(f"Secret scan failed with {len(findings)} possible credential(s).")
        return 1
    print("Tracked-source secret scan passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
