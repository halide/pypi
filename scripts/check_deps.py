#!/usr/bin/env python3
"""Build the dependency-wheel matrix for package versions not yet released."""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path

import tomllib

PLATFORMS = (
    {
        "platform": "x86-64-linux",
        "runner": "ubuntu-latest",
        "container": "quay.io/pypa/manylinux_2_28_x86_64",
        "manylinux_plat": "manylinux_2_28_x86_64",
    },
    {
        "platform": "x86-32-linux",
        # Pin to ubuntu-24.04: ubuntu-26.04 ships Docker 29.4.2, whose seccomp
        # profile blocks socketcall(2) and breaks networking in i686 glibc
        # containers (actions/runner-images#14790).
        "runner": "ubuntu-24.04",
        "docker_image": "quay.io/pypa/manylinux_2_28_i686",
        "manylinux_plat": "manylinux_2_28_i686",
        "pin_gcc12": True,
    },
    {
        "platform": "arm-64-linux",
        "runner": "ubuntu-24.04-arm",
        "container": "quay.io/pypa/manylinux_2_28_aarch64",
        "manylinux_plat": "manylinux_2_28_aarch64",
    },
    {
        "platform": "arm-32-linux",
        "runner": "ubuntu-24.04-arm",
        "docker_image": "quay.io/pypa/manylinux_2_31_armv7l",
        "manylinux_plat": "manylinux_2_31_armv7l",
    },
    {"platform": "x86-64-macos", "runner": "macos-15-intel"},
    {"platform": "arm-64-macos", "runner": "macos-15"},
    {"platform": "x86-64-windows", "runner": "windows-latest", "msvc_arch": "amd64"},
    {
        "platform": "arm-64-windows",
        "runner": "windows-11-arm",
        "msvc_arch": "arm64",
        "wheel_plat": "win_arm64",
    },
    {
        "platform": "x86-32-windows",
        "runner": "windows-latest",
        "msvc_arch": "amd64_x86",
        "wheel_plat": "win32",
    },
)


def project_identity(package_dir: Path) -> tuple[str, str]:
    with (package_dir / "pyproject.toml").open("rb") as file:
        project = tomllib.load(file)["project"]
    return project["name"], project["version"]


def select_platforms(
    platform_names: Iterable[str] | None = None,
) -> tuple[dict[str, object], ...]:
    if not platform_names:
        return PLATFORMS
    requested = list(platform_names)
    by_name = {str(platform["platform"]): platform for platform in PLATFORMS}
    unknown = [name for name in requested if name not in by_name]
    if unknown:
        raise ValueError(f"Unknown platform(s): {', '.join(unknown)}")
    return tuple(by_name[name] for name in requested)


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
            matrix.extend(
                {"pkg": package.name, **platform} for platform in selected_platforms
            )
    return matrix


def github_release_exists(tag: str) -> bool:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/releases/tags/{tag}",
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        urllib.request.urlopen(request, timeout=30)
        return True
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise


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
        output.write(
            f"matrix={json.dumps({'include': matrix}, separators=(',', ':'))}\n"
        )


if __name__ == "__main__":
    main()
