"""
halide-v8: Static monolithic V8 distribution for Halide.

This package provides a pre-built static monolithic V8 library
(``libv8_monolith.a``) and public headers configured for embedding in shared
libraries such as ``libHalide.so``. Use the helper functions or CLI to locate
the V8 prefix for CMake (``V8_ROOT`` or ``CMAKE_PREFIX_PATH``).
"""

from __future__ import annotations

import argparse
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from pathlib import Path

try:
    __version__ = version("halide-v8")
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"


def get_root_dir() -> Path:
    """
    Return the path to the V8 installation directory.

    This is the root of the installed V8 tree, containing ``include/``,
    ``lib/``, and ``share/``.
    """
    # V8 is installed into halide_v8/data/ via wheel.install-dir
    package_dir = Path(str(files("halide_v8")))
    data_dir = package_dir / "data"
    if data_dir.exists():
        return data_dir

    raise RuntimeError(
        f"Could not locate halide-v8 data directory. Expected at {data_dir}"
    )


def get_include_dir() -> Path:
    """Return the path to V8's include directory."""
    return get_root_dir() / "include"


def get_lib_dir() -> Path:
    """Return the path to V8's lib directory."""
    return get_root_dir() / "lib"


def get_library_path() -> Path:
    """Return the path to V8's static monolithic archive (``libv8_monolith.a``)."""
    return get_lib_dir() / "libv8_monolith.a"


def get_cmake_dir() -> Path:
    """Return the path to V8's CMake config directory (``lib/cmake/V8``)."""
    return get_root_dir() / "lib" / "cmake" / "V8"


def main(argv: list[str] | None = None) -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="halide-v8",
        description="Print paths to the installed V8 distribution.",
    )
    parser.add_argument("--version", action="version", version=__version__)

    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--prefix", action="store_true", help="Print the installation prefix."
    )
    group.add_argument(
        "--includedir", action="store_true", help="Directory containing V8 headers."
    )
    group.add_argument(
        "--libdir", action="store_true", help="Directory containing V8 libraries."
    )
    group.add_argument(
        "--library",
        action="store_true",
        help="Path to the static monolithic V8 archive (libv8_monolith.a).",
    )
    group.add_argument(
        "--cmakedir",
        action="store_true",
        help="Directory containing V8 CMake config files.",
    )

    args = parser.parse_args(argv)

    if args.prefix:
        print(get_root_dir())
    elif args.includedir:
        print(get_include_dir())
    elif args.libdir:
        print(get_lib_dir())
    elif args.library:
        print(get_library_path())
    elif args.cmakedir:
        print(get_cmake_dir())
    else:
        # Default: print prefix
        print(get_root_dir())


if __name__ == "__main__":
    main()
