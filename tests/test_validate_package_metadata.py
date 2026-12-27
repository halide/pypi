import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import package_metadata
import validate_package_metadata


class ValidatePackageMetadataTest(unittest.TestCase):
    def test_requires_name_and_version(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "pyproject.toml"
            path.write_text('[project]\nname = "example"\n')
            with self.assertRaises(ValueError):
                validate_package_metadata.validate(path)

            path.write_text('[project]\nname = "example"\nversion = "1.0"\n')
            validate_package_metadata.validate(path)
            self.assertEqual(
                package_metadata.project_identity(path), ("example", "1.0")
            )

    def test_normalizes_project_names_and_wheel_prefixes(self):
        self.assertEqual(
            package_metadata.normalize_project_name("Halide_LLVM.Test"),
            "halide-llvm-test",
        )
        self.assertEqual(
            package_metadata.wheel_prefix("Halide-Flatbuffers"),
            "halide_flatbuffers",
        )


if __name__ == "__main__":
    unittest.main()
