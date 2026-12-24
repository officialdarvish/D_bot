"""Standard-library-only structural guard regression tests; not an Android install."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

SPEC = importlib.util.spec_from_file_location(
    "apk_guard", Path(__file__).resolve().parents[1] / "verify-universal-apk.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class UniversalAPKTests(unittest.TestCase):
    def make_apk(self, files):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "fixture.apk"
        with ZipFile(path, "w") as archive:
            for name, body in files.items():
                archive.writestr(name, body)
        return path

    def files(self):
        return {
            "AndroidManifest.xml": b"fixture",
            "resources.arsc": b"fixture",
            "classes.dex": b"dex\n035\x00fixture",
            "assets/index.html": b"<html></html>",
        }

    def test_java_dex_only_passes(self):
        MODULE.verify_apk(self.make_apk(self.files()))

    def test_multidex_passes(self):
        files = self.files()
        files["classes2.dex"] = b"dex\n038\x00fixture"
        MODULE.verify_apk(self.make_apk(files))

    def test_panel_review_no_input_dependencies(self):
        MODULE.verify_apk(self.make_apk(self.files()), review=True)
        for marker in (b"NotificationListenerService", b"RECEIVE_SMS", b"BankSmsReceiver;",
                       b"AccessibilityService", b"android/telephony/", b"UploadJob;", b"/signals"):
            with self.subTest(marker=marker):
                files = self.files()
                files["classes2.dex"] = b"dex\n038\x00" + marker
                with self.assertRaisesRegex(ValueError, "Reviewer DEX"):
                    MODULE.verify_apk(self.make_apk(files), review=True)

    def test_abi_specific_lib_rejected(self):
        for abi in ("armeabi-v7a", "arm64-v8a", "x86", "x86_64"):
            with self.subTest(abi=abi):
                files = self.files()
                files[f"lib/{abi}/libfixture.so"] = b"fixture"
                with self.assertRaisesRegex(ValueError, "Native/ABI"):
                    MODULE.verify_apk(self.make_apk(files))

    def test_native_assets_rejected(self):
        for name, contents in (("assets/fixture.so", b"fixture"), ("assets/tool", b"\x7fELFfixture")):
            with self.subTest(name=name):
                files = self.files()
                files[name] = contents
                with self.assertRaisesRegex(ValueError, "Native"):
                    MODULE.verify_apk(self.make_apk(files))

    def test_missing_or_invalid_dex_rejected(self):
        files = self.files()
        del files["classes.dex"]
        with self.assertRaisesRegex(ValueError, "no primary DEX"):
            MODULE.verify_apk(self.make_apk(files))
        files["classes.dex"] = b"not DEX"
        with self.assertRaisesRegex(ValueError, "Invalid DEX"):
            MODULE.verify_apk(self.make_apk(files))


if __name__ == "__main__":
    unittest.main()
