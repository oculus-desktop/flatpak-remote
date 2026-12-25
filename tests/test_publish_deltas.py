import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("publish_deltas", ROOT / "scripts" / "publish-deltas.py")
publish_deltas = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish_deltas)


class DeltaDocumentsTest(unittest.TestCase):
    """What Flatpak reads (common/flatpak-oci-registry.c): the annotations that lead it from an image to its deltas."""

    def test_index_leads_to_the_manifest_for_the_new_image(self):
        index = publish_deltas.delta_index("sha256:new", "sha256:manifest", 10)
        self.assertEqual(index["manifests"][0]["digest"], "sha256:manifest")
        self.assertEqual(index["manifests"][0]["annotations"]["io.github.containers.delta.target"], "sha256:new")

    def test_each_delta_names_the_layer_it_comes_from_and_gives(self):
        manifest = publish_deltas.delta_manifest("sha256:new", ("sha256:config", 2),
                                                 [("sha256:a", 1, "sha256:oldtop", "sha256:layer0"),
                                                  ("sha256:b", 2, "sha256:oldtop", "sha256:layer1")])
        self.assertEqual(manifest["annotations"]["io.github.containers.delta.target"], "sha256:new")
        self.assertEqual([(l["annotations"]["io.github.containers.delta.from"],
                           l["annotations"]["io.github.containers.delta.to"]) for l in manifest["layers"]],
                         [("sha256:oldtop", "sha256:layer0"), ("sha256:oldtop", "sha256:layer1")])

    def test_empty_files_are_not_used_as_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = pathlib.Path(tmp, "files")
            files.mkdir()
            (files / "cache").write_bytes(b"")
            (files / "library").write_bytes(b"x")
            (files / "link").symlink_to("missing")
            self.assertEqual(publish_deltas.empty_files(tmp), ["files/cache"])


if __name__ == "__main__":
    unittest.main()
