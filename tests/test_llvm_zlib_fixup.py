import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

LLVM_CMAKELISTS = (
    Path(__file__).parents[1] / "packages" / "halide-llvm" / "CMakeLists.txt"
)


class LlvmZlibFixupTest(unittest.TestCase):
    def _extract_replacement_snippet(self) -> str:
        text = LLVM_CMAKELISTS.read_text(encoding="utf-8")
        match = re.search(r"set\(replacement \[=\[(.*?)\]=\]\)", text, re.DOTALL)
        self.assertIsNotNone(match, "Could not find LLVMConfig.cmake ZLIB_ROOT fixup")
        return match.group(1)

    def test_resolves_sibling_halide_zlib_through_symlinked_prefix(self):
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

            symlink_dir = root / "opt"
            symlink_dir.mkdir()
            llvm_symlink = symlink_dir / "llvm"
            llvm_symlink.symlink_to(llvm_data)

            script = root / "check.cmake"
            script.write_text(
                f'set(LLVM_INSTALL_PREFIX "{llvm_symlink.as_posix()}")\n'
                f"{snippet}\n"
                'message(STATUS "ZLIB_ROOT=${ZLIB_ROOT}")\n',
                encoding="utf-8",
            )
            result = subprocess.run(
                ["cmake", "-P", str(script)],
                capture_output=True,
                text=True,
                check=True,
            )
            expected = zlib_dir.resolve().as_posix()
            self.assertIn(f"ZLIB_ROOT={expected}", result.stdout)

            # Respect caller-supplied ZLIB_ROOT without overwriting it.
            override_script = root / "check_override.cmake"
            override_script.write_text(
                f'set(LLVM_INSTALL_PREFIX "{llvm_symlink.as_posix()}")\n'
                'set(ZLIB_ROOT "/custom/zlib")\n'
                f"{snippet}\n"
                'message(STATUS "ZLIB_ROOT=${ZLIB_ROOT}")\n',
                encoding="utf-8",
            )
            override_result = subprocess.run(
                ["cmake", "-P", str(override_script)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("ZLIB_ROOT=/custom/zlib", override_result.stdout)


if __name__ == "__main__":
    unittest.main()
