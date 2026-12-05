import importlib.util
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rebrand_metainfo", ROOT / "scripts" / "rebrand-metainfo.py")
rebrand = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rebrand)

SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>io.elementary.mail</id>
  <name>Mail</name>
  <summary>Send and receive email</summary>
  <description>
    <p>Mail app.</p>
  </description>
  <screenshots>
    <screenshot type="default">
      <image>https://raw.githubusercontent.com/elementary/mail/8.0.0/data/screenshot.png</image>
    </screenshot>
  </screenshots>
  <url type="homepage">https://elementary.io/</url>
  <url type="bugtracker">https://github.com/elementary/mail/issues</url>
  <url type="help">https://elementary.io/docs/mail</url>
  <url type="donation">https://elementary.io/get-involved#funding</url>
  <url type="translate">https://l10n.elementary.io/engage/mail/</url>
  <developer id="org.elementaryos">
    <name>elementary, Inc.</name>
  </developer>
  <project_group>elementary</project_group>
  <update_contact>contact_at_elementary.io</update_contact>
  <releases>
    <release version="8.0.0" date="2025-01-01">
      <issues><issue url="https://github.com/elementary/mail/issues/1">Fix a thing</issue></issues>
    </release>
  </releases>
</component>
"""


class RebrandMetainfoTest(unittest.TestCase):
    def test_no_elementary_links_remain(self):
        out = rebrand.transform(SAMPLE)
        for needle in ("elementary.io", "elementaryos", "l10n.", "githubusercontent.com/elementary", "issues/1\""):
            self.assertNotIn(needle, out)
        self.assertIn("Oculus Desktop Project", out)
        self.assertIn(rebrand.TRACKER, out)
        self.assertNotIn("<screenshots>", out)
        self.assertIn("Fix a thing", out)

    def test_output_is_well_formed_with_several_screenshots(self):
        import xml.dom.minidom
        two = SAMPLE.replace("</screenshot>\n  </screenshots>", """</screenshot>
    <screenshot>
      <image>https://raw.githubusercontent.com/elementary/mail/8.0.0/data/two.png</image>
    </screenshot>
  </screenshots>""")
        out = rebrand.transform(two)
        xml.dom.minidom.parseString(out)
        self.assertNotIn("screenshot", out)

    def test_credit_added_once_and_idempotent(self):
        once = rebrand.transform(SAMPLE)
        self.assertEqual(once.count(rebrand.CREDIT), 1)
        self.assertEqual(rebrand.transform(once), once)

    def test_cli_rewrites_files(self):
        with tempfile.TemporaryDirectory() as d:
            data = pathlib.Path(d, "data")
            data.mkdir()
            f = data / "mail.metainfo.xml.in"
            f.write_text(SAMPLE)
            subprocess.run([str(ROOT / "scripts" / "rebrand-metainfo.py"), d], check=True, capture_output=True)
            self.assertNotIn("elementary.io", f.read_text())


if __name__ == "__main__":
    unittest.main()
