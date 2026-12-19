import unittest
from unittest import mock

from test_pipeline import ROOT, check, gen_index


def entry(app_id, appdata=None):
    labels = {"org.flatpak.ref": f"app/{app_id}/x86_64/stable"}
    if appdata:
        labels["org.freedesktop.appstream.appdata"] = appdata
    return {"Name": app_id, "Images": [{"Architecture": "amd64", "Labels": labels}]}


EOLR = "org.flatpak.commit-metadata.ostree.endoflife-rebase"


class SupersededTest(unittest.TestCase):
    def test_old_entry_rebases_to_the_new_ref(self):
        results = [entry("org.x.Old"), entry("org.x.New")]
        gen_index.mark_superseded(results, {"org.x.Old": "org.x.New"})
        label = results[0]["Images"][0]["Labels"][EOLR]
        self.assertEqual(label, gen_index.variant_label("app/org.x.New/x86_64/stable"))
        self.assertNotIn(EOLR, results[1]["Images"][0]["Labels"])

    def test_a_rename_can_leave_the_data_behind(self):
        results = [entry("org.x.Old"), entry("org.x.New")]
        gen_index.mark_superseded(results, {"org.x.Old": {"to": "org.x.New", "data": False}})
        labels = results[0]["Images"][0]["Labels"]
        self.assertEqual(labels[EOLR], gen_index.variant_label("app/org.x.New/x86_64/stable"))
        message = f"org.x.Old has been renamed to org.x.New {gen_index.KEEP_DATA_MARK}"
        self.assertEqual(labels["org.flatpak.commit-metadata.ostree.endoflife"], gen_index.variant_label(message))

    def test_software_looks_for_the_same_mark(self):
        source = ROOT.parent / "oculus-appcenter" / "src" / "Core" / "FlatpakBackend.vala"
        if not source.is_file():
            self.skipTest("oculus-appcenter is not checked out here")
        self.assertIn(f'"{gen_index.KEEP_DATA_MARK}"', source.read_text())

    def test_label_is_a_serialized_variant(self):
        try:
            from gi.repository import GLib
        except ImportError:
            self.skipTest("no PyGObject")
        data = GLib.Variant("v", GLib.Variant("s", "a/b")).get_data_as_bytes().get_data()
        self.assertEqual(gen_index.base64.b64decode(gen_index.variant_label("a/b")), data)

    def test_unpublished_replacement_leaves_the_old_app_alone(self):
        results = [entry("org.x.Old")]
        gen_index.mark_superseded(results, {"org.x.Old": "org.x.New"})
        self.assertNotIn(EOLR, results[0]["Images"][0]["Labels"])

    def test_unlisted_appstream_claim_is_reported_and_not_acted_on(self):
        claim = "<component><replaces><id>org.x.Old</id></replaces></component>"
        results = [entry("org.x.Old"), entry("org.x.New", claim)]
        self.assertEqual(gen_index.unlisted_replacements(results, {}), [("org.x.New", "org.x.Old")])
        self.assertEqual(gen_index.unlisted_replacements(results, {"org.x.Old": "org.x.New"}), [])
        gen_index.mark_superseded(results, {})
        self.assertNotIn(EOLR, results[0]["Images"][0]["Labels"])

    def test_superseded_apps_are_not_built(self):
        old = {"id": "io.github.ellie_commons.jorts"}
        new = {"id": "page.codeberg.elly_code.jorts"}
        with mock.patch.object(check, "reviewed_apps", return_value=[old, new]):
            ids = {a["id"] for a in check.load_apps()}
        self.assertIn(new["id"], ids)
        self.assertNotIn(old["id"], ids)
        # Without the replacement the old app is all there is, so it is still built
        with mock.patch.object(check, "reviewed_apps", return_value=[old]):
            self.assertIn(old["id"], {a["id"] for a in check.load_apps()})


if __name__ == "__main__":
    unittest.main()
