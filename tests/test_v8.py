import contextlib
import io
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).parents[1]
V8_PACKAGE_DIR = REPO_ROOT / "packages" / "v8"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(V8_PACKAGE_DIR))
sys.path.insert(0, str(V8_PACKAGE_DIR / "src"))

import build_v8
import check_deps
import halide_v8
import publish_releases
import validate_package_metadata


def make_v8_wheel(
    directory: Path,
    version: str = "12.4.254.21",
    *,
    include_license: bool = True,
    empty_archive: bool = False,
    omit_member: str | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    wheel = directory / f"halide_v8-{version}-py3-none-manylinux_2_28_x86_64.whl"
    members: dict[str, bytes] = {
        f"halide_v8-{version}.dist-info/METADATA": (
            f"Metadata-Version: 2.1\nName: halide-v8\nVersion: {version}\n"
        ).encode(),
        f"halide_v8-{version}.dist-info/entry_points.txt": (
            b"[console_scripts]\nhalide-v8 = halide_v8:main\n"
        ),
        "halide_v8/__init__.py": b"# stub\n",
        "halide_v8/__main__.py": b"from halide_v8 import main\nmain()\n",
        "halide_v8/data/lib/libv8_monolith.a": b"" if empty_archive else b"!<arch>\n",
        "halide_v8/data/lib/cmake/V8/V8Config.cmake": b"# config\n",
        "halide_v8/data/lib/cmake/V8/V8ConfigVersion.cmake": b"# version\n",
        "halide_v8/data/include/v8.h": b"// v8.h\n",
        "halide_v8/data/include/v8-version.h": b"// v8-version.h\n",
        "halide_v8/data/include/v8config.h": b"// v8config.h\n",
        "halide_v8/data/include/libplatform/libplatform.h": b"// libplatform.h\n",
        "halide_v8/data/include/cppgc/common.h": b"// common.h\n",
    }
    if include_license:
        members["halide_v8/data/share/doc/v8/LICENSE"] = b"BSD-3-Clause\n"
        members["halide_v8/data/share/doc/v8/LICENSE.v8"] = b"V8 License\n"
    if omit_member is not None:
        members.pop(omit_member, None)

    with zipfile.ZipFile(wheel, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return wheel


class HalideV8PackageTest(unittest.TestCase):
    def test_pyproject_metadata_and_pinned_sources(self):
        pyproject = V8_PACKAGE_DIR / "pyproject.toml"
        validate_package_metadata.validate(pyproject)

        config = build_v8.load_config(pyproject)
        self.assertEqual(config.name, "halide-v8")
        self.assertEqual(config.version, "12.4.254.21")
        self.assertEqual(config.expected_v8_version(), "12.4.254.21")
        self.assertEqual(config.node_version, "22.18.0")
        self.assertRegex(config.gn_commit, r"^[0-9a-f]{40}$")
        self.assertRegex(config.chromium_build_commit, r"^[0-9a-f]{40}$")

        # Post-release suffix should strip cleanly to the base V8 version.
        post_config = build_v8.V8BuildConfig(
            name=config.name,
            version="12.4.254.21.post1",
            node_version=config.node_version,
            node_tarball_url=config.node_tarball_url,
            gn_repo=config.gn_repo,
            gn_commit=config.gn_commit,
            chromium_build_repo=config.chromium_build_repo,
            chromium_build_commit=config.chromium_build_commit,
        )
        self.assertEqual(post_config.expected_v8_version(), "12.4.254.21")

    def test_parse_v8_version_header(self):
        real_header = (
            "// Copyright 2015 the V8 project authors.\n"
            "#define V8_MAJOR_VERSION 12\n"
            "#define V8_MINOR_VERSION 4\n"
            "#define V8_BUILD_NUMBER 254\n"
            "#define V8_PATCH_LEVEL 21\n"
            "#define V8_IS_CANDIDATE_VERSION 0\n"
        )
        self.assertEqual(build_v8.parse_v8_version(real_header), "12.4.254.21")

        with self.assertRaises(ValueError):
            build_v8.parse_v8_version("#define V8_MAJOR_VERSION 12\n")

    def test_gn_args_required_flags_and_shared_library_flag_detection(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            v8_dir = Path(temporary_directory)
            (v8_dir / "gni").mkdir()
            (v8_dir / "gni" / "v8.gni").write_text("v8_monolithic = false\n")
            (v8_dir / "BUILD.gn").write_text("v8_enable_gdbjit = false\n")

            args = dict(build_v8.gn_args_for_source(v8_dir))
            self.assertEqual(args["v8_monolithic"], "true")
            self.assertEqual(args["v8_static_library"], "true")
            self.assertEqual(args["v8_enable_gdbjit"], "false")
            self.assertEqual(args["v8_enable_pointer_compression"], "false")
            self.assertEqual(args["v8_enable_sandbox"], "false")
            self.assertEqual(args["use_custom_libcxx"], "false")
            self.assertEqual(args["use_sysroot"], "false")
            self.assertEqual(args["is_clang"], "false")
            self.assertEqual(args["is_debug"], "false")
            self.assertEqual(args["is_component_build"], "false")
            self.assertEqual(args["is_official_build"], "false")
            self.assertEqual(args["is_asan"], "false")
            self.assertEqual(args["use_gold"], "false")
            self.assertEqual(args["treat_warnings_as_errors"], "false")
            self.assertEqual(args["clang_use_chrome_plugins"], "false")
            self.assertEqual(args["v8_enable_i18n_support"], "false")
            self.assertEqual(args["v8_use_external_startup_data"], "false")
            self.assertEqual(args["symbol_level"], "0")
            self.assertNotIn("v8_monolithic_for_shared_library", args)

            # Newer V8 trees declaring v8_monolithic_for_shared_library enable it automatically.
            (v8_dir / "gni" / "v8.gni").write_text(
                "v8_monolithic = false\nv8_monolithic_for_shared_library = false\n"
            )
            upgraded_args = build_v8.gn_args_for_source(v8_dir)
            self.assertIn(("v8_monolithic_for_shared_library", "true"), upgraded_args)
            formatted = build_v8.format_gn_args(upgraded_args)
            self.assertIn("v8_monolithic_for_shared_library = true\n", formatted)

    def test_elf_symbol_and_relocation_checkers(self):
        clean_nm = (
            "libv8_monolith.a:api.o: 0000000000000000 T _ZN2v82V810InitializeEv\n"
            "libv8_monolith.a:flags.o: 0000000000000000 r flag_gdbjit_name\n"
        )
        self.assertEqual(build_v8.find_forbidden_gdbjit_symbols(clean_nm), [])

        bad_nm = (
            "libv8_monolith.a:gdb-jit.o: 0000000000000000 D __jit_debug_descriptor\n"
            "libv8_monolith.a:gdb-jit.o: 0000000000000010 T __jit_debug_register_code\n"
            "libv8_monolith.a:gdb-jit.o: 0000000000000020 T _ZN2v88internal15GDBJITInterface7AddCodeEv\n"
        )
        self.assertEqual(len(build_v8.find_forbidden_gdbjit_symbols(bad_nm)), 3)

        clean_relocs = (
            "0000000000000010  0000001200000013 R_X86_64_TLSGD         0000000000000000 g_current_isolate_ - 4\n"
            "0000000000000018  0000001300000004 R_X86_64_PLT32         0000000000000000 __tls_get_addr - 4\n"
        )
        self.assertEqual(build_v8.find_forbidden_tls_relocations(clean_relocs), [])

        bad_relocs = "0000000000000010  0000001200000017 R_X86_64_TPOFF32       0000000000000000 g_current_isolate_ + 0\n"
        self.assertEqual(len(build_v8.find_forbidden_tls_relocations(bad_relocs)), 1)

    def test_stage_v8_outputs_copies_headers_archive_and_licenses(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            v8_dir = root / "v8"
            (v8_dir / "include" / "libplatform").mkdir(parents=True)
            (v8_dir / "include" / "cppgc" / "internal").mkdir(parents=True)
            for rel in (
                "include/v8.h",
                "include/v8-version.h",
                "include/v8config.h",
                "include/libplatform/libplatform.h",
                "include/cppgc/common.h",
                "include/cppgc/internal/api-constants.h",
            ):
                (v8_dir / rel).write_text(f"// {rel}\n")
            (v8_dir / "LICENSE").write_text("BSD-3-Clause\n")
            (v8_dir / "LICENSE.v8").write_text("V8 license\n")

            archive = root / "libv8_monolith.a"
            archive.write_bytes(b"!<arch>\n")

            stage_dir = root / "stage"
            build_v8.stage_v8_outputs(v8_dir, archive, stage_dir)

            self.assertTrue((stage_dir / "lib" / "libv8_monolith.a").is_file())
            self.assertTrue(
                (
                    stage_dir / "include" / "cppgc" / "internal" / "api-constants.h"
                ).is_file()
            )
            self.assertTrue((stage_dir / "share" / "doc" / "v8" / "LICENSE").is_file())
            self.assertTrue(
                (stage_dir / "share" / "doc" / "v8" / "LICENSE.v8").is_file()
            )

            # Missing LICENSE fails staging.
            (v8_dir / "LICENSE").unlink()
            (v8_dir / "LICENSE.v8").unlink()
            with self.assertRaises(RuntimeError):
                build_v8.stage_v8_outputs(v8_dir, archive, stage_dir)

    def test_verify_wheel_archive_and_release_grouping(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            tmp = Path(temporary_directory)
            good = make_v8_wheel(tmp)
            build_v8.verify_wheel_archive(good, expected_version="12.4.254.21")

            grouped = publish_releases.wheels_by_release([good])
            self.assertEqual(grouped, {"halide-v8@12.4.254.21": [good]})

            no_license = make_v8_wheel(tmp / "nolic", include_license=False)
            with self.assertRaises(RuntimeError):
                build_v8.verify_wheel_archive(no_license)

            empty_lib = make_v8_wheel(tmp / "empty", empty_archive=True)
            with self.assertRaises(RuntimeError):
                build_v8.verify_wheel_archive(empty_lib)

            missing_header = make_v8_wheel(
                tmp / "nohdr", omit_member="halide_v8/data/include/v8.h"
            )
            with self.assertRaises(RuntimeError):
                build_v8.verify_wheel_archive(missing_header)

    def test_halide_v8_cli_and_path_helpers(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            pkg_root = Path(temporary_directory) / "halide_v8"
            data_dir = pkg_root / "data"
            data_dir.mkdir(parents=True)

            with mock.patch.object(halide_v8, "files", return_value=pkg_root):
                self.assertEqual(halide_v8.get_root_dir(), data_dir)
                self.assertEqual(halide_v8.get_include_dir(), data_dir / "include")
                self.assertEqual(halide_v8.get_lib_dir(), data_dir / "lib")
                self.assertEqual(
                    halide_v8.get_library_path(), data_dir / "lib" / "libv8_monolith.a"
                )
                self.assertEqual(
                    halide_v8.get_cmake_dir(), data_dir / "lib" / "cmake" / "V8"
                )

                for argv, expected in (
                    ([], str(data_dir)),
                    (["--prefix"], str(data_dir)),
                    (["--includedir"], str(data_dir / "include")),
                    (["--libdir"], str(data_dir / "lib")),
                    (["--library"], str(data_dir / "lib" / "libv8_monolith.a")),
                    (["--cmakedir"], str(data_dir / "lib" / "cmake" / "V8")),
                ):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        halide_v8.main(argv)
                    self.assertEqual(buf.getvalue().strip(), expected)

    def test_check_deps_with_real_v8_package_and_cmake_version_parse(self):
        matrix = check_deps.missing_package_matrix(
            [V8_PACKAGE_DIR],
            lambda _: False,
            platforms=check_deps.select_platforms(["x86-64-linux"]),
        )
        self.assertEqual(len(matrix), 1)
        self.assertEqual(matrix[0]["pkg"], "v8")
        self.assertEqual(matrix[0]["platform"], "x86-64-linux")

        # Verify CMakeLists.txt version regex matches [project].version, not node_version.
        pyproject_text = (V8_PACKAGE_DIR / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(
            r"(?:^|\n)version[ \t]*=[ \t]*\"([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)",
            pyproject_text,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "12.4.254.21")

    def test_verify_shared_library_smoke_splits_cxx_flags(self):
        commands: list[list[str]] = []

        def fake_run(command, **kwargs):
            commands.append(list(command))

        with (
            tempfile.TemporaryDirectory() as temporary_directory,
            mock.patch.dict("os.environ", {"CXX": "g++ -pthread"}),
            mock.patch.object(build_v8, "_run", side_effect=fake_run),
        ):
            build_v8.verify_shared_library_smoke(Path(temporary_directory))

        self.assertEqual(len(commands), 3)
        self.assertEqual(commands[0][:3], ["g++", "-pthread", "-std=c++17"])
        self.assertEqual(commands[1][:3], ["g++", "-pthread", "-std=c++17"])


if __name__ == "__main__":
    unittest.main()
