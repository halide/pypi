import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import publish_releases


def make_wheel(directory: Path, filename: str, name: str, version: str) -> Path:
    wheel = directory / filename
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(
            f"{name.replace('-', '_')}-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        )
    return wheel


class PublishReleasesTest(unittest.TestCase):
    def test_distribution_directory_defaults_to_dist(self):
        self.assertEqual(publish_releases.distribution_directory({}), Path("dist"))
        self.assertEqual(
            publish_releases.distribution_directory({"DIST_DIR": "artifacts"}),
            Path("artifacts"),
        )

    def test_groups_wheels_by_embedded_metadata_not_filename(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            first = make_wheel(
                directory, "unexpected-name-one.whl", "Example-Project", "1.2.3"
            )
            second = make_wheel(
                directory, "unexpected-name-two.whl", "Example-Project", "1.2.3"
            )
            other = make_wheel(directory, "another-file.whl", "other.project", "4.5.6")
            grouped = publish_releases.wheels_by_release([first, second, other])

        self.assertEqual(set(grouped), {"Example-Project@1.2.3", "other.project@4.5.6"})
        self.assertEqual(set(grouped["Example-Project@1.2.3"]), {first, second})

    def test_complete_releases_keeps_everything_without_expected_count(self):
        releases = {"a@1": [Path("a.whl")]}
        self.assertEqual(publish_releases.complete_releases(releases, None), releases)

    def test_complete_releases_drops_partial_platform_sets(self):
        releases = {
            "full@1": [Path("a.whl"), Path("b.whl")],
            "partial@2": [Path("c.whl")],
        }
        self.assertEqual(
            publish_releases.complete_releases(releases, 2),
            {"full@1": releases["full@1"]},
        )

    def test_validate_expected_project_accepts_matching_normalized_names(self):
        releases = {
            "halide-llvm@22.1.8.post1": [Path("a.whl")],
            "Halide_LLVM@23.1.8": [Path("b.whl")],
        }
        self.assertEqual(
            publish_releases.validate_expected_project(releases, "halide-llvm"),
            releases,
        )
        self.assertEqual(
            publish_releases.validate_expected_project(releases, None),
            releases,
        )

    def test_validate_expected_project_rejects_unexpected_packages(self):
        releases = {
            "halide-llvm@23.1.8": [Path("a.whl")],
            "halide-zlib@1.3.2": [Path("b.whl")],
        }
        with self.assertRaisesRegex(RuntimeError, "halide-zlib@1.3.2"):
            publish_releases.validate_expected_project(releases, "halide-llvm")

    def test_existing_release_uploads_and_missing_release_creates(self):
        calls = []

        class Result:
            def __init__(self, returncode):
                self.returncode = returncode

        def run(command, **kwargs):
            calls.append((command, kwargs))
            if command[:3] == ["gh", "release", "view"]:
                return Result(0 if command[3] == "existing@1" else 1)
            return Result(0)

        publish_releases.publish_releases(
            {"existing@1": [Path("existing.whl")], "new@2": [Path("new.whl")]},
            "halide/pypi",
            "Build wheels",
            run=run,
        )

        commands = [command for command, _ in calls]
        self.assertIn(
            [
                "gh",
                "release",
                "upload",
                "existing@1",
                "existing.whl",
                "--repo",
                "halide/pypi",
                "--clobber",
            ],
            commands,
        )
        self.assertIn(
            [
                "gh",
                "release",
                "create",
                "new@2",
                "new.whl",
                "--repo",
                "halide/pypi",
                "--title",
                "new@2",
                "--notes",
                "Automated build from Build wheels",
            ],
            commands,
        )

    def test_write_published_output_records_flag_when_github_output_is_set(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_file = Path(temporary_directory) / "github_output"
            publish_releases.write_published_output(
                False, {"GITHUB_OUTPUT": str(output_file)}
            )
            publish_releases.write_published_output(
                True, {"GITHUB_OUTPUT": str(output_file)}
            )
            self.assertEqual(
                output_file.read_text(), "published=false\npublished=true\n"
            )

        # No-op when GITHUB_OUTPUT is unset.
        publish_releases.write_published_output(True, {})


if __name__ == "__main__":
    unittest.main()
