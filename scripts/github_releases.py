"""Small GitHub Releases API client shared by release tooling."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

API_BASE = "https://api.github.com"


def get_json(url: str, token: str | None = None, *, timeout: float = 30) -> Any:
    """GET a GitHub API JSON endpoint with standard headers."""
    request = urllib.request.Request(url)
    request.add_header("Accept", "application/vnd.github+json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


class GitHubReleases:
    def __init__(self, repository: str, token: str | None = None) -> None:
        self.repository = repository
        self.token = token

    @classmethod
    def from_env(cls, default_repository: str | None = None) -> GitHubReleases:
        if default_repository is not None:
            repository = os.environ.get("GITHUB_REPOSITORY", default_repository)
        else:
            repository = os.environ["GITHUB_REPOSITORY"]
        return cls(repository, os.environ.get("GITHUB_TOKEN"))

    def get(self, path: str) -> Any:
        return get_json(f"{API_BASE}{path}", token=self.token)

    def releases(self) -> Iterator[dict[str, Any]]:
        page = 1
        while batch := self.get(
            f"/repos/{self.repository}/releases?per_page=100&page={page}"
        ):
            yield from batch
            page += 1

    def release_exists(self, tag: str) -> bool:
        try:
            self.get(f"/repos/{self.repository}/releases/tags/{tag}")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise
        return True

    def release_asset_names(self, project: str) -> list[str]:
        prefix = f"{project}@"
        return [
            asset["name"]
            for release in self.releases()
            if release["tag_name"].startswith(prefix)
            for asset in release.get("assets", [])
        ]
