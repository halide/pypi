#!/usr/bin/env python3
"""Canonical wheel-build platform definitions shared across CI and local builds."""

from __future__ import annotations

import argparse
from collections.abc import Iterable

PLATFORMS: tuple[dict[str, object], ...] = (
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


def select_platforms(
    platform_names: Iterable[str] | None = None,
    *,
    llvm: bool = False,
) -> tuple[dict[str, object], ...]:
    """Return canonical platform entries, optionally filtered and customized for LLVM."""
    if platform_names:
        requested = list(platform_names)
        by_name = {str(entry["platform"]): entry for entry in PLATFORMS}
        unknown = [name for name in requested if name not in by_name]
        if unknown:
            raise ValueError(f"Unknown platform(s): {', '.join(unknown)}")
        selected: Iterable[dict[str, object]] = (by_name[name] for name in requested)
    else:
        selected = PLATFORMS

    result: list[dict[str, object]] = []
    for entry in selected:
        item = dict(entry)
        if llvm:
            item["toolchain"] = f"{item['platform']}.cmake"
            # VS 2022 is intentionally pinned for LLVM to match Halide's toolset.
            if str(item["platform"]).endswith("-windows"):
                item["runner"] = "windows-2022"
        result.append(item)
    return tuple(result)


def platform(platform_name: str) -> dict[str, object]:
    """Return one canonical platform definition."""
    for entry in PLATFORMS:
        if entry["platform"] == platform_name:
            return dict(entry)
    raise ValueError(f"Unknown platform: {platform_name}")


def platform_value(platform_name: str, field: str) -> str:
    """Return a shell-friendly platform property for local build tooling."""
    entry = platform(platform_name)
    if field == "image":
        value = entry.get("container") or entry.get("docker_image")
    elif field == "needs_gcc12":
        value = bool(entry.get("container") or entry.get("pin_gcc12"))
    else:
        value = entry.get(field)
    if value is None:
        raise ValueError(f"{platform_name}: no {field}")
    return str(value).lower() if isinstance(value, bool) else str(value)


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Query canonical wheel platforms.")
    parser.add_argument("platform")
    parser.add_argument("field", choices=("image", "manylinux_plat", "needs_gcc12"))
    parsed = parser.parse_args(arguments)
    print(platform_value(parsed.platform, parsed.field))


if __name__ == "__main__":
    main()
