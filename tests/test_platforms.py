import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import platforms


class PlatformsTest(unittest.TestCase):
    def test_llvm_platforms_pin_windows_2022_and_set_toolchains(self):
        llvm_entries = platforms.select_platforms(llvm=True)
        self.assertEqual(len(llvm_entries), len(platforms.PLATFORMS))
        for entry in llvm_entries:
            self.assertEqual(entry["toolchain"], f"{entry['platform']}.cmake")
            if str(entry["platform"]).endswith("-windows"):
                self.assertEqual(entry["runner"], "windows-2022")

    def test_x86_32_linux_is_pinned_to_ubuntu_24_04(self):
        entry = platforms.platform("x86-32-linux")
        self.assertEqual(entry["runner"], "ubuntu-24.04")
        self.assertTrue(entry["pin_gcc12"])

    def test_platform_value_queries_local_build_properties(self):
        self.assertEqual(
            platforms.platform_value("x86-64-linux", "image"),
            "quay.io/pypa/manylinux_2_28_x86_64",
        )
        self.assertEqual(
            platforms.platform_value("x86-32-linux", "manylinux_plat"),
            "manylinux_2_28_i686",
        )
        self.assertEqual(
            platforms.platform_value("x86-32-linux", "needs_gcc12"), "true"
        )
        self.assertEqual(
            platforms.platform_value("arm-64-macos", "needs_gcc12"), "false"
        )
        with self.assertRaises(ValueError):
            platforms.platform_value("arm-64-macos", "image")
        with self.assertRaises(ValueError):
            platforms.platform("arm-32-linux")


if __name__ == "__main__":
    unittest.main()
