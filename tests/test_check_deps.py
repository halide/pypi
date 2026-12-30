import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import check_deps


def _platform_wheel_tag(platform):
    """A realistic wheel platform tag for one platform entry."""
    if tag := platform.get("manylinux_plat"):
        return tag
    if tag := platform.get("wheel_plat"):
        return tag
    name = platform["platform"]
    if name.endswith("-windows"):
        return {"amd64": "win_amd64", "arm64": "win_arm64"}[platform["msvc_arch"]]
    arch = "x86_64" if name.startswith("x86") else "arm64"
    return f"macosx_11_0_{arch}"


def released_assets(project, version, platforms=None):
    """Wheel filenames for a fully released project across every platform."""
    prefix = project.replace("-", "_")
    return [
        f"{prefix}-{version}-py3-none-{_platform_wheel_tag(p)}.whl"
        for p in (platforms or check_deps.PLATFORMS)
    ]


class CheckDependenciesTest(unittest.TestCase):
    def test_only_missing_projects_get_platform_matrix_entries(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            flatbuffers = root / "flatbuffers"
            wabt = root / "wabt"
            for package, project, version in (
                (flatbuffers, "halide-flatbuffers", "23.5.26"),
                (wabt, "halide-wabt", "1.0.39"),
            ):
                package.mkdir()
                (package / "pyproject.toml").write_text(
                    f'[project]\nname = "{project}"\nversion = "{version}"\n'
                )

            released = released_assets("halide-flatbuffers", "23.5.26")
            matrix = check_deps.missing_package_matrix(
                [flatbuffers, wabt],
                lambda tag: released if tag == "halide-flatbuffers@23.5.26" else [],
            )

        self.assertEqual(len(check_deps.PLATFORMS), len(matrix))
        self.assertEqual({entry["pkg"] for entry in matrix}, {"wabt"})
        self.assertEqual(
            {entry["platform"] for entry in matrix},
            {platform["platform"] for platform in check_deps.PLATFORMS},
        )

    def test_select_platforms_filters_and_rejects_unknown_names(self):
        selected = check_deps.select_platforms(["x86-64-linux"])
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["platform"], "x86-64-linux")

        with self.assertRaises(ValueError):
            check_deps.select_platforms(["not-a-platform"])

    def test_missing_package_matrix_respects_platform_subset(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            v8 = Path(temporary_directory) / "v8"
            v8.mkdir()
            (v8 / "pyproject.toml").write_text(
                '[project]\nname = "halide-v8"\nversion = "12.4.254.21"\n'
            )

            matrix = check_deps.missing_package_matrix(
                [v8],
                lambda _: [],
                platforms=check_deps.select_platforms(["x86-64-linux"]),
            )

        self.assertEqual(len(matrix), 1)
        self.assertEqual(matrix[0]["pkg"], "v8")
        self.assertEqual(matrix[0]["wheel_prefix"], "halide_v8")
        self.assertEqual(matrix[0]["platform"], "x86-64-linux")
        self.assertEqual(matrix[0]["manylinux_plat"], "manylinux_2_28_x86_64")


if __name__ == "__main__":
    unittest.main()
