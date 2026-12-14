"""Build a private, hash-verified server update from source and an already built web UI."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIXES = ("apps/api/", "apps/web/src/")
FILES = {
    "pyproject.toml",
    "uv.lock",
    "Caddyfile",
    "Dockerfile.api",
    "apps/web/Dockerfile",
    "apps/web/package.json",
    "apps/web/package-lock.json",
    "apps/web/vite.config.ts",
    "scripts/smoke_api_in_container.py",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-archive", type=Path)
    parser.add_argument("--baseline-sha256")
    args = parser.parse_args()
    previous_manifest = None
    if args.baseline_archive:
        if (
            not args.baseline_sha256
            or hashlib.sha256(args.baseline_archive.read_bytes()).hexdigest()
            != args.baseline_sha256
        ):
            raise SystemExit("Baseline archive checksum does not match")
        with zipfile.ZipFile(args.baseline_archive) as archive:
            previous_manifest = json.loads(archive.read("manifest.json"))
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    paths = (
        subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
        )
        .decode()
        .split("\0")
    )
    entries = {}
    baseline = {}
    for relative in sorted(set(paths)):
        if not (relative in FILES or relative.startswith(PREFIXES)):
            continue
        path = ROOT / relative
        data = path.read_bytes().replace(b"\r\n", b"\n")
        entries[f"project/{relative}"] = data
        if previous_manifest is not None:
            baseline[relative] = previous_manifest["files"].get(f"project/{relative}")
        else:
            previous = subprocess.run(
                ["git", "show", f"HEAD:{relative}"], cwd=ROOT, capture_output=True
            )
            baseline[relative] = (
                hashlib.sha256(previous.stdout.replace(b"\r\n", b"\n")).hexdigest()
                if previous.returncode == 0
                else None
            )
    dist = ROOT / "apps/web/dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("Build the frontend before packaging")
    for path in sorted(dist.rglob("*")):
        if path.is_file():
            entries[f"web/{path.relative_to(dist).as_posix()}"] = path.read_bytes()
    entries["Dockerfile.update-api"] = b"""ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG UPDATED_AT
ARG SOURCE_HASH
ENV APP_RELEASED_AT=${UPDATED_AT}
LABEL io.policy-review.source-tree-sha256=${SOURCE_HASH} org.opencontainers.image.version="__VER__"
COPY --chown=10001:10001 project/apps/api /app/apps/api
COPY --chown=10001:10001 project/pyproject.toml project/uv.lock /app/
""".replace(b"__VER__", version.encode())
    entries["Dockerfile.update-web"] = b"""ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG SOURCE_HASH
LABEL io.policy-review.source-tree-sha256=${SOURCE_HASH} org.opencontainers.image.version="__VER__"
COPY --chown=101:101 web/ /usr/share/nginx/html/
""".replace(b"__VER__", version.encode())
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(entries.items())}
    tree = hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()
    manifest = {
        "version": version,
        "createdAt": datetime.now(UTC).isoformat(),
        "sourceHash": tree,
        "files": digests,
        "baseline": baseline,
    }
    output = ROOT / "tmp/server-update" / tree[:16]
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "update.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in entries.items():
            target.writestr(name, data)
        target.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                "archive": archive.relative_to(ROOT).as_posix(),
                "sourceHash": tree,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "version": version,
                "files": len(entries),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
