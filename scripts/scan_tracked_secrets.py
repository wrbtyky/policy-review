"""Fail CI for real credentials or operator-specific infrastructure identifiers.

This intentionally prints only file/line/pattern names, never the matched value.
Gitleaks still runs in CI for entropy and reachable-history scanning.
"""

from __future__ import annotations

import re
import subprocess
from ipaddress import ip_address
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

IPV4_PATTERN = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}[.]){3}[0-9]{1,3}(?![0-9.])")
HOME_PATH_PATTERN = re.compile(r"/home/([A-Za-z0-9._-]+)")
ALLOWED_HOME_USERS = {"app", "node", "nobody", "policy-review", "YOUR_SSH_USER"}
PERSONAL_DOMAIN_SUFFIX = "".join(("self", "eve", ".com"))
PERSONAL_DOMAIN_PATTERN = re.compile(
    rf"(?i)(?:[a-z0-9-]+[.])*{re.escape(PERSONAL_DOMAIN_SUFFIX)}"
)


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / value.decode("utf-8") for value in result.stdout.split(b"\0") if value]


def scan_text(relative: str, text: str) -> list[tuple[int, str]]:
    findings: list[tuple[int, str]] = []
    if relative not in SKIP_FILES and not relative.startswith(SKIP_PREFIXES):
        for pattern_name, pattern in PATTERNS.items():
            findings.extend((match.start(), pattern_name) for match in pattern.finditer(text))

    for match in IPV4_PATTERN.finditer(text):
        try:
            address = ip_address(match.group(0))
        except ValueError:
            continue
        if address.is_global:
            findings.append((match.start(), "public-server-ip"))

    findings.extend(
        (match.start(), "personal-domain") for match in PERSONAL_DOMAIN_PATTERN.finditer(text)
    )
    for match in HOME_PATH_PATTERN.finditer(text):
        if match.group(1) not in ALLOWED_HOME_USERS:
            findings.append((match.start(), "operator-home-path"))
    return findings


def main() -> int:
    findings: list[tuple[str, int, str]] = []
    for path in tracked_files():
        relative = path.relative_to(ROOT).as_posix()
        if path.suffix.lower() in {".pdf", ".xlsx", ".xls", ".db", ".sqlite", ".dump"}:
            findings.append((relative, 1, "private-source-or-data-artifact"))
            continue
        try:
            if path.stat().st_size > 5_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for offset, pattern_name in scan_text(relative, text):
            findings.append((relative, text.count("\n", 0, offset) + 1, pattern_name))
    for relative, line, pattern_name in findings:
        print(f"{relative}:{line}: possible {pattern_name} (value redacted)")
    if findings:
        print(f"Tracked-source safety scan failed with {len(findings)} finding(s).")
        return 1
    print("Tracked-source credential and infrastructure scan passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
