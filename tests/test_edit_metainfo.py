"""scripts/edit-metainfo.py: overlay rules that rewrite blocks of an upstream AppStream description."""
import importlib.util
import pathlib
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("edit_metainfo", ROOT / "scripts" / "edit-metainfo.py")
em = importlib.util.module_from_spec(spec)
spec.loader.exec_module(em)

SAMPLE = """<component>
  <name>X</name>
  <description>
    <p>Intro.</p>
    <p>Uses the Freedesktop SDK.</p>
    <ul>
      <li>Host command: <code>flatpak override</code></li>
    </ul>
    <p>Tail.</p>
  </description>
  <url>u</url>
</component>
"""


class EditDescriptionTest(unittest.TestCase):
    def test_replaces_the_block_that_contains_the_match(self):
        out = em.edit_description(SAMPLE, [{"match": "Freedesktop SDK", "with": "<p>Oculus runtime.</p>"}])
        self.assertIn("    <p>Oculus runtime.</p>\n", out)
        self.assertNotIn("Freedesktop", out)
        self.assertIn("<p>Intro.</p>", out)
        self.assertIn("<url>u</url>", out)

    def test_an_empty_with_deletes_a_whole_list(self):
        out = em.edit_description(SAMPLE, [{"match": "Host command:", "with": ""}])
        self.assertNotIn("<ul>", out)
        self.assertNotIn("<li>", out)
        self.assertIn("<p>Tail.</p>\n  </description>", out)

    def test_several_blocks_can_replace_one(self):
        out = em.edit_description(SAMPLE, [{"match": "Intro", "with": "<p>A</p>\n<ul>\n  <li>b</li>\n</ul>"}])
        self.assertIn("    <p>A</p>\n    <ul>\n      <li>b</li>\n    </ul>\n", out)

    def test_a_rule_that_matches_nothing_fails(self):
        with self.assertRaises(ValueError):
            em.edit_description(SAMPLE, [{"match": "no such text", "with": ""}])

    def test_a_rule_that_matches_two_blocks_fails(self):
        with self.assertRaises(ValueError):
            em.edit_description(SAMPLE, [{"match": ".", "with": ""}])

    def test_the_result_is_well_formed_xml(self):
        import xml.dom.minidom
        out = em.edit_description(SAMPLE, [{"match": "Freedesktop SDK", "with": "<p>a</p>"}, {"match": "Host command:", "with": ""}])
        xml.dom.minidom.parseString(out)


class OverlayRulesTest(unittest.TestCase):
    def rules(self, app):
        return yaml.safe_load((ROOT / "apps" / "overlays" / f"{app}.yml").read_text())["metainfo"]["description"]

    def test_the_apps_overlays_carry_rules_and_they_parse(self):
        for app in ("com.google.AntigravityIDE", "com.anthropic.ClaudeDesktop"):
            rules = self.rules(app)
            self.assertTrue(rules, app)
            for rule in rules:
                self.assertIn("match", rule)

    def test_the_main_script_does_nothing_for_an_app_without_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(em.main(["edit-metainfo.py", tmp, "com.example.NoOverlay"]), 0)


if __name__ == "__main__":
    unittest.main()
