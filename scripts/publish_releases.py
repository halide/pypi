#!/usr/bin/env python3
"""Publish wheel files as `<project>@<version>` GitHub releases."""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from email import policy
from email.parser import BytesParser
from pathlib import Path

from package_metadata import normalize_project_name

DEFAULT_DIST_DIR = Path("dist")


def distribution_directory(environment: Mapping[str, str]) -> Path:
    """Return the artifact directory, defaulting to the workflows' dist/ path."""
    return Path(environment.get("DIST_DIR", DEFAULT_DIST_DIR))


def distribution_identity(wheel: Path) -> tuple[str, str]:
    """Read the canonical project name and version from wheel metadata."""
    with zipfile.ZipFile(wheel) as archive:
        metadata_files = [
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        ]
        if len(metadata_files) != 1:
            raise RuntimeError(
                f"{wheel}: expected exactly one .dist-info/METADATA file, "
                f"found {len(metadata_files)}"
            )
        metadata = BytesParser(policy=policy.default).parsebytes(
            archive.read(metadata_files[0])
        )

    name, version = metadata["Name"], metadata["Version"]
    if not name or not version or "@" in name or "@" in version:
        raise RuntimeError(f"{wheel}: invalid release identity {name!r}@{version!r}")
    return name, version


def wheels_by_release(wheels: Iterable[Path]) -> dict[str, list[Path]]:
    """Group wheels using their metadata rather than their normalized filenames."""
    grouped: dict[str, list[Path]] = defaultdict(list)
    for wheel in sorted(wheels):
        name, version = distribution_identity(wheel)
        grouped[f"{name}@{version}"].append(wheel)
    return dict(grouped)


def validate_expected_project(
    releases: dict[str, list[Path]], expected_project: str | None
) -> dict[str, list[Path]]:
    """Reject wheels belonging to any project other than `expected_project`."""
    if not expected_project:
        return releases
    expected = normalize_project_name(expected_project)
    unexpected = [
        tag
        for tag in releases
        if normalize_project_name(tag.split("@", 1)[0]) != expected
    ]
    if unexpected:
        raise RuntimeError(
            f"Unexpected project release(s) for EXPECTED_PROJECT={expected_project!r}: "
            + ", ".join(unexpected)
        )
    return releases


def complete_releases(
    releases: dict[str, list[Path]], expected_count: int | None
) -> dict[str, list[Path]]:
    """Drop releases missing wheels, so a partial platform failure doesn't
    permanently mask the missing platforms from a future retry.

    A release only gets published once every expected platform's wheel is
    present in this run. `expected_count` is None for callers (e.g. plain
    dependency packages) that don't build one ref across a fixed platform
    matrix in a single job, and so have no completeness expectation to check.
    """
    if expected_count is None:
        return releases
    complete, incomplete = {}, {}
    for tag, files in releases.items():
        (complete if len(files) >= expected_count else incomplete)[tag] = files
    for tag, files in incomplete.items():
        print(f"{tag}: only {len(files)}/{expected_count} platforms built, skipping")
    return complete


def publish_releases(
    releases: dict[str, list[Path]],
    repository: str,
    workflow: str,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> None:
    """Create releases or replace their wheel assets with GitHub CLI."""
    for tag, files in releases.items():
        view = run(
            ["gh", "release", "view", tag, "--repo", repository],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if view.returncode == 0:
            command = [
                "gh",
                "release",
                "upload",
                tag,
                *map(str, files),
                "--repo",
                repository,
                "--clobber",
            ]
        else:
            command = [
                "gh",
                "release",
                "create",
                tag,
                *map(str, files),
                "--repo",
                repository,
                "--title",
                tag,
                "--notes",
                f"Automated build from {workflow}",
            ]
        run(command, check=True)


def write_published_output(published: bool, environment: Mapping[str, str]) -> None:
    """Record whether any releases were published in GITHUB_OUTPUT."""
    output_path = environment.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a") as output:
            output.write(f"published={'true' if published else 'false'}\n")


def main() -> None:
    dist_dir = distribution_directory(os.environ)
    wheels = list(dist_dir.glob("*.whl"))
    if not wheels:
        sys.exit(f"No wheels found in {dist_dir}")
    expected_count = os.environ.get("EXPECTED_PLATFORM_COUNT")
    expected_project = os.environ.get("EXPECTED_PROJECT") or None
    releases = complete_releases(
        validate_expected_project(
            wheels_by_release(wheels),
            expected_project,
        ),
        int(expected_count) if expected_count else None,
    )
    publish_releases(
        releases,
        os.environ["GITHUB_REPOSITORY"],
        os.environ["GITHUB_WORKFLOW"],
    )
    write_published_output(bool(releases), os.environ)


if __name__ == "__main__":
    main()
