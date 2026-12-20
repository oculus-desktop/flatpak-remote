import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest
import zipfile

HERE = pathlib.Path(__file__).resolve().parent.parent / "android-images"
spec = importlib.util.spec_from_file_location("images", HERE / "make-android-images.py")
images = importlib.util.module_from_spec(spec)
spec.loader.exec_module(images)

GOOD = {"datetime": 2, "url": "https://example.org/a/system.zip", "id": "a" * 64, "size": 10}


class AndroidImagesTest(unittest.TestCase):
    def test_newest_release(self):
        older = dict(GOOD, datetime=1, id="b" * 64)
        self.assertEqual(images.newest({"response": [older, GOOD]})["sha256"], "a" * 64)

    def test_odd_releases_are_refused(self):
        for bad in ({"url": "http://example.org/x"}, {"url": "https://x/y\nname1=z"}, {"id": "xyz"}, {"size": 0}):
            with self.assertRaises(ValueError):
                images.newest({"response": [dict(GOOD, **bad)]})
        with self.assertRaises(ValueError):
            images.newest({"response": []})

    def test_apply_extra_keeps_only_the_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(pathlib.Path(tmp) / "image.zip", "w") as z:
                z.writestr("vendor.img", "disk")
                z.writestr("other", "x")
            subprocess.run(["sh", str(HERE / "apply_extra")], cwd=tmp, check=True)
            self.assertEqual([p.name for p in pathlib.Path(tmp).iterdir()], ["vendor.img"])
            self.assertEqual((pathlib.Path(tmp) / "vendor.img").stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
