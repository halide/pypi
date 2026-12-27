import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from github_releases import GitHubReleases


class GitHubReleasesTest(unittest.TestCase):
    def test_releases_paginates_until_an_empty_page(self):
        client = GitHubReleases("halide/pypi")
        paths = []

        def get(path):
            paths.append(path)
            return [[{"tag_name": "one"}], [{"tag_name": "two"}], []][len(paths) - 1]

        client.get = get

        self.assertEqual(
            [release["tag_name"] for release in client.releases()], ["one", "two"]
        )
        self.assertEqual(len(paths), 3)

    def test_release_exists_only_swallows_not_found(self):
        client = GitHubReleases("halide/pypi")
        not_found = urllib.error.HTTPError(
            "https://example.test", 404, "not found", {}, None
        )

        def get_404(_):
            raise not_found

        client.get = get_404
        self.assertFalse(client.release_exists("missing@1"))
        not_found.close()

        server_error = urllib.error.HTTPError(
            "https://example.test", 500, "boom", {}, None
        )

        def get_500(_):
            raise server_error

        client.get = get_500
        with self.assertRaises(urllib.error.HTTPError):
            client.release_exists("broken@1")
        server_error.close()

    def test_release_asset_names_filters_by_project_prefix(self):
        client = GitHubReleases("halide/pypi")
        pages = [
            [
                {
                    "tag_name": "halide-llvm@22.1.8",
                    "assets": [{"name": "halide_llvm-22.1.8-py3-none-win_amd64.whl"}],
                },
                {
                    "tag_name": "halide-zlib@1.3.2",
                    "assets": [{"name": "halide_zlib-1.3.2-py3-none-win_amd64.whl"}],
                },
            ],
            [],
        ]
        client.get = lambda _: pages.pop(0)

        self.assertEqual(
            client.release_asset_names("halide-llvm"),
            ["halide_llvm-22.1.8-py3-none-win_amd64.whl"],
        )


if __name__ == "__main__":
    unittest.main()
