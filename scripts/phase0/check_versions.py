"""Print pinned Phase 0 dependency versions and license metadata."""

from __future__ import annotations

import importlib.metadata as metadata


PACKAGES = [
    "langgraph",
    "langgraph-checkpoint-postgres",
    "langgraph-checkpoint",
    "langchain-core",
    "litellm",
    "langfuse",
    "psycopg",
]


def main() -> None:
    for package in PACKAGES:
        try:
            meta = metadata.metadata(package)
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            print(f"{package}: NOT_INSTALLED")
            continue
        license_name = meta.get("License-Expression") or meta.get("License") or "UNKNOWN"
        print(
            f"{package}=={version} license={license_name} "
            f"requires_python={meta.get('Requires-Python')}"
        )


if __name__ == "__main__":
    main()
