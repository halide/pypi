"""Read, validate, and normalize Python project metadata."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import tomllib


def normalize_project_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


def wheel_prefix(name: str) -> str:
    """Return the normalized wheel filename prefix for a distribution name."""
    return normalize_project_name(name).replace("-", "_")


def project_metadata(path: Path) -> dict[str, Any]:
    """Return the ``[project]`` table from a pyproject.toml file."""
    with path.open("rb") as file:
        return tomllib.load(file)["project"]


def project_identity(path: Path) -> tuple[str, str]:
    """Return a project's static name and version, or raise a clear error."""
    project = project_metadata(path)
    name, version = project.get("name"), project.get("version")
    if not name or not version:
        raise ValueError(f"{path}: project name and version are required")
    return name, version
