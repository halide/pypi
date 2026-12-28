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


def _wheel_tag_fragments(platform: dict[str, object]) -> tuple[str, ...]:
    """Substrings that must all appear in a wheel filename for this platform.

    macOS needs two fragments because the deployment-target version sits
    between the OS and arch in the tag (macosx_11_0_arm64), and matching the
    arch alone would collide with Linux wheels (arm64 in aarch64, x86_64 in
    manylinux_*_x86_64).
    """
    if tag := platform.get("manylinux_plat"):
        return (str(tag),)
    if tag := platform.get("wheel_plat"):
        return (str(tag),)
    plat = str(platform["platform"])
    if plat.endswith("-windows"):
        arch = {"amd64": "win_amd64", "arm64": "win_arm64"}.get(
            str(platform.get("msvc_arch", ""))
        )
        return (arch,) if arch else ()
    if plat.endswith("-macos"):
        arch = "x86_64" if plat.startswith("x86") else "arm64"
        return ("macosx", f"_{arch}")
    return ()


def missing_package_matrix(
    packages: Iterable[Path],
    release_asset_names: Callable[[str], list[str]],
    platforms: Iterable[dict[str, object]] = PLATFORMS,
) -> list[dict[str, object]]:
    selected_platforms = tuple(platforms)
    matrix: list[dict[str, object]] = []
    for package in packages:
        name, version = project_identity(package)
        tag = f"{name}@{version}"
        prefix = wheel_prefix(name)
        asset_names = release_asset_names(tag)
        for platform in selected_platforms:
            fragments = _wheel_tag_fragments(platform)
            needed = not any(
                n.startswith(prefix) and all(f in n for f in fragments)
                for n in asset_names
            )
            print(
                f"{tag} / {platform['platform']}: "
                f"{'needed' if needed else 'already released'}"
            )
            if needed:
                matrix.append({"pkg": package.name, "wheel_prefix": prefix, **platform})
    return matrix


def github_release_asset_names(tag: str) -> list[str]:
    name, version = tag.split("@", 1)
    all_assets = GitHubReleases.from_env().release_asset_names(name)
    return [a for a in all_assets if f"-{version}-" in a]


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
        parsed.packages, github_release_asset_names, platforms=platforms
    )
    # Count how many platforms are being built per package (consistent across
    # packages in practice). publish_releases.py uses this to verify all
    # expected wheels are present before publishing.
    pkgs_in_matrix = {entry["pkg"] for entry in matrix}
    platform_count = len(matrix) // len(pkgs_in_matrix) if pkgs_in_matrix else 0
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"should_build={'true' if matrix else 'false'}\n")
        output.write(f"platform_count={platform_count}\n")
        if len(parsed.packages) == 1:
            name, _ = project_identity(parsed.packages[0])
            output.write(f"project_name={name}\n")
        output.write(
            f"matrix={json.dumps({'include': matrix}, separators=(',', ':'))}\n"
        )


if __name__ == "__main__":
    main()
