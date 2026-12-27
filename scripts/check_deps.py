#!/usr/bin/env python3
"""Build the dependency-wheel matrix for package versions not yet released."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable, Iterable
from pathlib import Path

from github_releases import GitHubReleases
from package_metadata import project_identity as read_project_identity
from package_metadata import wheel_prefix
from platforms import PLATFORMS, select_platforms


def project_identity(package_dir: Path) -> tuple[str, str]:
    return read_project_identity(package_dir / "pyproject.toml")


def missing_package_matrix(
    packages: Iterable[Path],
    release_exists: Callable[[str], bool],
    platforms: Iterable[dict[str, object]] = PLATFORMS,
) -> list[dict[str, object]]:
    selected_platforms = tuple(platforms)
    matrix: list[dict[str, object]] = []
    for package in packages:
        name, version = project_identity(package)
        tag = f"{name}@{version}"
        needed = not release_exists(tag)
        print(f"{tag}: {'needed' if needed else 'already released'}")
        if needed:
            prefix = wheel_prefix(name)
            matrix.extend(
                {"pkg": package.name, "wheel_prefix": prefix, **platform}
                for platform in selected_platforms
            )
    return matrix


def github_release_exists(tag: str) -> bool:
    return GitHubReleases.from_env().release_exists(tag)


def parse_args(arguments: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the dependency-wheel matrix for missing package releases."
    )
    parser.add_argument(
        "--platform",
        action="append",
        dest="platforms",
        help="Restrict the matrix to the specified platform (repeatable).",
    )
    parser.add_argument(
        "packages",
        nargs="+",
        type=Path,
        help="One or more package directories.",
    )
    return parser.parse_args(arguments)


def main(arguments: list[str] | None = None) -> None:
    parsed = parse_args(arguments)
    platforms = select_platforms(parsed.platforms)
    matrix = missing_package_matrix(
        parsed.packages, github_release_exists, platforms=platforms
    )
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"should_build={'true' if matrix else 'false'}\n")
        output.write(f"platform_count={len(platforms)}\n")
        if len(parsed.packages) == 1:
            name, _ = project_identity(parsed.packages[0])
            output.write(f"project_name={name}\n")
        output.write(
            f"matrix={json.dumps({'include': matrix}, separators=(',', ':'))}\n"
        )


if __name__ == "__main__":
    main()
