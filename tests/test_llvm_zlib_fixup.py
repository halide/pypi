import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).parents[1]
LLVM_CMAKELISTS = REPO_ROOT / "packages" / "halide-llvm" / "CMakeLists.txt"
ZLIB_DIR = REPO_ROOT / "packages" / "zlib"


class LlvmZlibFixupTest(unittest.TestCase):
    def _extract_replacement_snippet(self) -> str:
        text = LLVM_CMAKELISTS.read_text(encoding="utf-8")
        match = re.search(r"set\(replacement \[=\[(.*?)\]=\]\)", text, re.DOTALL)
        self.assertIsNotNone(match, "Could not find LLVMConfig.cmake ZLIB_ROOT fixup")
        return match.group(1)

    def _build_and_install_zlib(self, build_dir: Path, install_dir: Path) -> None:
        subprocess.run(
            [
                "cmake",
                "-S",
                str(ZLIB_DIR),
                "-B",
                str(build_dir),
                "-DCMAKE_BUILD_TYPE=Release",
                f"-DCMAKE_INSTALL_PREFIX={install_dir}",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        subprocess.run(
            ["cmake", "--build", str(build_dir), "--parallel"],
            capture_output=True,
            text=True,
            check=True,
        )
        subprocess.run(
            ["cmake", "--install", str(build_dir)],
            capture_output=True,
            text=True,
            check=True,
        )

    def test_resolves_sibling_halide_zlib_and_bypasses_vcpkg_wrapper(self):
        if shutil.which("cmake") is None:
            self.skipTest("cmake is not installed")
        if not (ZLIB_DIR / "repo" / "CMakeLists.txt").exists():
            self.skipTest("packages/zlib/repo submodule is not initialized")

        snippet = self._extract_replacement_snippet()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_packages = root / ".venv" / "lib" / "python3.12" / "site-packages"
            llvm_data = site_packages / "halide_llvm" / "data"
            zlib_dir = site_packages / "halide-zlib"
            llvm_data.mkdir(parents=True)

            self._build_and_install_zlib(root / "zlib-build", zlib_dir)

            symlink_dir = root / "opt"
            symlink_dir.mkdir()
            llvm_symlink = symlink_dir / "llvm"
            llvm_symlink.symlink_to(llvm_data)

            # Fake vcpkg zlib that mimics vcpkg's share/zlib/vcpkg-cmake-wrapper.cmake,
            # which unconditionally hijacks find_package(ZLIB) and ignores ZLIB_ROOT.
            fake_vcpkg = root / "fake-vcpkg"
            (fake_vcpkg / "include").mkdir(parents=True)
            (fake_vcpkg / "lib").mkdir(parents=True)
            (fake_vcpkg / "include" / "zlib.h").write_text(
                '#define ZLIB_VERSION "1.3.1"\n', encoding="utf-8"
            )
            (fake_vcpkg / "lib" / "libz.a").write_bytes(b"fake-vcpkg-zlib")

            consumer_src = root / "consumer"
            consumer_src.mkdir()
            (consumer_src / "CMakeLists.txt").write_text(
                "cmake_minimum_required(VERSION 3.28)\n"
                "project(consumer LANGUAGES C)\n"
                "set(VCPKG_ZLIB_WRAPPER_CALLED 0)\n"
                "macro(find_package pkg)\n"
                '  if("${pkg}" STREQUAL "ZLIB")\n'
                "    math(EXPR VCPKG_ZLIB_WRAPPER_CALLED"
                ' "${VCPKG_ZLIB_WRAPPER_CALLED} + 1")\n'
                f'    find_path(ZLIB_INCLUDE_DIR NAMES zlib.h PATHS "{fake_vcpkg.as_posix()}/include" NO_DEFAULT_PATH)\n'
                f'    find_library(ZLIB_LIBRARY_RELEASE NAMES z PATHS "{fake_vcpkg.as_posix()}/lib" NO_DEFAULT_PATH)\n'
                "  endif()\n"
                '  _find_package("${pkg}" ${ARGN})\n'
                "endmacro()\n"
                f'set(LLVM_INSTALL_PREFIX "{llvm_symlink.as_posix()}")\n'
                f"{snippet}\n"
                'message(STATUS "AFTER_LLVM_WRAPPER_CALLS=${VCPKG_ZLIB_WRAPPER_CALLED}")\n'
                "find_package(ZLIB REQUIRED)\n"
                "get_target_property(zlib_loc ZLIB::ZLIB IMPORTED_LOCATION_RELEASE)\n"
                "get_target_property(zlib_defs ZLIB::ZLIB INTERFACE_COMPILE_DEFINITIONS)\n"
                'message(STATUS "ZLIB_ROOT=${ZLIB_ROOT}")\n'
                'message(STATUS "ZLIB_TARGET_LOC=${zlib_loc}")\n'
                'message(STATUS "ZLIB_TARGET_DEFS=${zlib_defs}")\n',
                encoding="utf-8",
            )

            consumer_build = root / "consumer-build"
            expected_root = zlib_dir.resolve().as_posix()
            expected_lib = (zlib_dir.resolve() / "lib" / "libz.a").as_posix()
            if os.name == "nt":
                expected_lib = (
                    zlib_dir.resolve() / "lib" / "zlibstatic.lib"
                ).as_posix()

            # Verify both initial configure and reconfigure (with cached vcpkg vars).
            for _ in range(2):
                result = subprocess.run(
                    ["cmake", "-S", str(consumer_src), "-B", str(consumer_build)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertIn("AFTER_LLVM_WRAPPER_CALLS=0", result.stdout)
                self.assertIn(f"ZLIB_ROOT={expected_root}", result.stdout)
                self.assertIn(f"ZLIB_TARGET_LOC={expected_lib}", result.stdout)
                self.assertIn("ZLIB_TARGET_DEFS=zlib_defs-NOTFOUND", result.stdout)

    def test_respects_caller_zlib_root_and_env(self):
        if shutil.which("cmake") is None:
            self.skipTest("cmake is not installed")

        snippet = self._extract_replacement_snippet()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_packages = root / ".venv" / "lib" / "python3.12" / "site-packages"
            llvm_data = site_packages / "halide_llvm" / "data"
            zlib_dir = site_packages / "halide-zlib"
            llvm_data.mkdir(parents=True)
            zlib_dir.mkdir(parents=True)

            # Respect caller-supplied CMake variable ZLIB_ROOT.
            override_src = root / "override"
            override_src.mkdir()
            (override_src / "CMakeLists.txt").write_text(
                "cmake_minimum_required(VERSION 3.28)\n"
                "project(override LANGUAGES NONE)\n"
                f'set(LLVM_INSTALL_PREFIX "{llvm_data.as_posix()}")\n'
                'set(ZLIB_ROOT "/custom/zlib")\n'
                "macro(find_package pkg)\n"
                '  if("${pkg}" STREQUAL "ZLIB")\n'
                "    add_library(ZLIB::ZLIB INTERFACE IMPORTED)\n"
                "  else()\n"
                '    _find_package("${pkg}" ${ARGN})\n'
                "  endif()\n"
                "endmacro()\n"
                f"{snippet}\n"
                'message(STATUS "ZLIB_ROOT=${ZLIB_ROOT}")\n',
                encoding="utf-8",
            )
            override_result = subprocess.run(
                ["cmake", "-S", str(override_src), "-B", str(root / "override-build")],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("ZLIB_ROOT=/custom/zlib", override_result.stdout)

            # Respect caller-supplied ZLIB_ROOT environment variable.
            env_src = root / "env_override"
            env_src.mkdir()
            (env_src / "CMakeLists.txt").write_text(
                "cmake_minimum_required(VERSION 3.28)\n"
                "project(env_override LANGUAGES NONE)\n"
                f'set(LLVM_INSTALL_PREFIX "{llvm_data.as_posix()}")\n'
                "macro(find_package pkg)\n"
                '  if("${pkg}" STREQUAL "ZLIB")\n'
                "    add_library(ZLIB::ZLIB INTERFACE IMPORTED)\n"
                "  else()\n"
                '    _find_package("${pkg}" ${ARGN})\n'
                "  endif()\n"
                "endmacro()\n"
                f"{snippet}\n"
                'message(STATUS "ZLIB_ROOT=${ZLIB_ROOT}")\n',
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["ZLIB_ROOT"] = "/env/zlib"
            env_result = subprocess.run(
                ["cmake", "-S", str(env_src), "-B", str(root / "env-build")],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("ZLIB_ROOT=\n", env_result.stdout)

            # Respect pre-existing ZLIB::ZLIB target without touching ZLIB_ROOT.
            existing_src = root / "existing"
            existing_src.mkdir()
            (existing_src / "CMakeLists.txt").write_text(
                "cmake_minimum_required(VERSION 3.28)\n"
                "project(existing LANGUAGES NONE)\n"
                "add_library(ZLIB::ZLIB INTERFACE IMPORTED)\n"
                f'set(LLVM_INSTALL_PREFIX "{llvm_data.as_posix()}")\n'
                f"{snippet}\n"
                'message(STATUS "ZLIB_ROOT=${ZLIB_ROOT}")\n',
                encoding="utf-8",
            )
            existing_result = subprocess.run(
                [
                    "cmake",
                    "-S",
                    str(existing_src),
                    "-B",
                    str(root / "existing-build"),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("ZLIB_ROOT=\n", existing_result.stdout)


if __name__ == "__main__":
    unittest.main()
