from __future__ import annotations

import os
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version


def application_version() -> str:
    try:
        return package_version("policy-review")
    except PackageNotFoundError:  # pragma: no cover - unpackaged source tree
        return "0.7.0"


def release_metadata() -> dict[str, str | None]:
    return {
        "version": application_version(),
        "releasedAt": os.getenv("APP_RELEASED_AT") or None,
        "deployedAt": os.getenv("APP_DEPLOYED_AT") or None,
    }
