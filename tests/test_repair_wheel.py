import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPAIR_SCRIPT = Path(__file__).parents[1] / "scripts" / "repair-wheel.sh"


def write_executable(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class RepairWheelScriptTest(unittest.TestCase):
    def _run_repair(
        self,
        args: list[str],
        *,
        auditwheel_script: str,
        wheel_script: str = "#!/usr/bin/env bash\nexit 0\n",
        wheels: list[str],
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            dist_dir = root / "dist"
            bin_dir.mkdir()
            dist_dir.mkdir()

            write_executable(bin_dir / "auditwheel", auditwheel_script)
            write_executable(bin_dir / "pip", "#!/usr/bin/env bash\nexit 0\n")
            write_executable(bin_dir / "wheel", wheel_script)

            for wheel_name in wheels:
                (dist_dir / wheel_name).write_bytes(b"fake-wheel")

            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}:{env['PATH']}"

            resolved_args = [
                str(dist_dir) if arg == "{DIST}" else arg for arg in args
            ]
            result = subprocess.run(
                ["bash", str(REPAIR_SCRIPT), *resolved_args],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            remaining = sorted(p.name for p in dist_dir.glob("*.whl"))
            return result, remaining

    def test_repairs_elf_wheel_and_removes_unrepaired_linux_wheel(self):
        auditwheel = """#!/usr/bin/env bash
set -euo pipefail
plat=""
out=""
while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --plat) plat="$2"; shift 2 ;;
    -w) out="$2"; shift 2 ;;
    repair) shift ;;
    *) wheel="$1"; shift ;;
  esac
done
base="$(basename "$wheel")"
repaired="${base/-linux_x86_64.whl/-${plat}.whl}"
cp "$wheel" "$out/$repaired"
"""
        result, remaining = self._run_repair(
            ["manylinux_2_28_x86_64", "{DIST}", "halide_llvm"],
            auditwheel_script=auditwheel,
            wheels=["halide_llvm-23.1.0-py3-none-linux_x86_64.whl"],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            remaining, ["halide_llvm-23.1.0-py3-none-manylinux_2_28_x86_64.whl"]
        )

    def test_rejects_pure_wheel_without_allow_pure_retag(self):
        auditwheel = """#!/usr/bin/env bash
echo "ValueError: This does not look like a platform wheel" >&2
exit 1
"""
        result, _ = self._run_repair(
            ["manylinux_2_28_x86_64", "{DIST}", "halide_llvm"],
            auditwheel_script=auditwheel,
            wheels=["halide_llvm-23.1.0-py3-none-linux_x86_64.whl"],
        )
        self.assertNotEqual(result.returncode, 0)

    def test_retags_static_wheel_when_allow_pure_retag_is_set(self):
        auditwheel = """#!/usr/bin/env bash
echo "ValueError: This does not look like a platform wheel" >&2
exit 1
"""
        wheel_cmd = """#!/usr/bin/env bash
set -euo pipefail
plat=""
while [[ "$#" -gt 0 ]]; do
  case "$1" in
    tags|--remove) shift ;;
    --platform-tag) plat="$2"; shift 2 ;;
    *) wheel="$1"; shift ;;
  esac
done
dir="$(dirname "$wheel")"
base="$(basename "$wheel")"
retagged="${base/-linux_x86_64.whl/-${plat}.whl}"
mv "$wheel" "$dir/$retagged"
"""
        result, remaining = self._run_repair(
            ["--allow-pure-retag", "manylinux_2_28_x86_64", "{DIST}", "halide_zlib"],
            auditwheel_script=auditwheel,
            wheel_script=wheel_cmd,
            wheels=["halide_zlib-1.3.2-py3-none-linux_x86_64.whl"],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            remaining, ["halide_zlib-1.3.2-py3-none-manylinux_2_28_x86_64.whl"]
        )

    def test_fails_on_real_auditwheel_error_even_with_allow_pure_retag(self):
        auditwheel = """#!/usr/bin/env bash
echo "auditwheel: cannot repair because of unsupported glibc symbol" >&2
exit 1
"""
        result, _ = self._run_repair(
            ["--allow-pure-retag", "manylinux_2_28_x86_64", "{DIST}", "halide_zlib"],
            auditwheel_script=auditwheel,
            wheels=["halide_zlib-1.3.2-py3-none-linux_x86_64.whl"],
        )
        self.assertNotEqual(result.returncode, 0)

    def test_rejects_multiple_or_mismatched_wheels_before_repair(self):
        auditwheel = "#!/usr/bin/env bash\nexit 0\n"
        result_multi, _ = self._run_repair(
            ["--allow-pure-retag", "manylinux_2_28_x86_64", "{DIST}", "halide_llvm"],
            auditwheel_script=auditwheel,
            wheels=[
                "halide_llvm-23.1.0-py3-none-linux_x86_64.whl",
                "halide_zlib-1.3.2-py3-none-manylinux_2_28_x86_64.whl",
            ],
        )
        self.assertNotEqual(result_multi.returncode, 0)
        self.assertIn("Expected exactly one wheel", result_multi.stderr)

        result_wrong, _ = self._run_repair(
            ["--allow-pure-retag", "manylinux_2_28_x86_64", "{DIST}", "halide_llvm"],
            auditwheel_script=auditwheel,
            wheels=["halide_zlib-1.3.2-py3-none-linux_x86_64.whl"],
        )
        self.assertNotEqual(result_wrong.returncode, 0)
        self.assertIn("halide_llvm-*.whl", result_wrong.stderr)


if __name__ == "__main__":
    unittest.main()
