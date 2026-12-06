import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rename_ids", ROOT / "scripts" / "rename-ids.py")
rename = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rename)

GSCHEMA = """<schemalist>
  <enum id="io.elementary.code.window-states"/>
  <schema path="/io/elementary/code/saved-state/" id="io.elementary.code.saved-state"/>
  <schema path="/io/elementary/code/settings/" id="io.elementary.code.settings"/>
  <schema path="/io/elementary/code/plugins/spell/" id="io.elementary.code.plugins.spell"/>
</schemalist>"""


class DerivedSchemaIdsTest(unittest.TestCase):
    def setUp(self):
        self.ids = rename.schema_ids_of([GSCHEMA])
        self.protect = rename.protected_schema_re(self.ids)

    def run_rename(self, text):
        text = rename.restore_derived_schema_ids(text, "io.elementary.code", self.ids)
        return rename.rename_text(text, self.protect)

    def test_schema_ids_built_from_the_project_name_stay_upstream(self):
        # elementary/code builds its schema ids as Constants.PROJECT_NAME + ".saved-state"
        for suffix in (".saved-state", ".settings", ".plugins.spell"):
            out = self.run_rename('new GLib.Settings (Constants.PROJECT_NAME + "%s");' % suffix)
            self.assertEqual(out, 'new GLib.Settings ("io.elementary.code%s");' % suffix)

    def test_the_app_id_and_icon_still_follow_the_project_name(self):
        text = "application_id = Constants.PROJECT_NAME;\nicon_name: Constants.PROJECT_NAME,"
        self.assertEqual(self.run_rename(text), text)  # PROJECT_NAME itself comes from the renamed meson project

    def test_meson_file_names_are_not_schema_ids(self):
        text = "install_data(meson.project_name() + '.gschema.xml')"
        self.assertEqual(self.run_rename(text), text)

    def test_literal_schema_ids_with_a_suffix_are_protected(self):
        self.assertEqual(self.run_rename("x = io.elementary.code.settings"), "x = io.elementary.code.settings")

    def test_file_names_that_start_with_a_schema_id_follow_the_app(self):
        # meson.build installs the schema by file name, and the file is renamed with the app
        text = "install_data('io.elementary.code.plugins.spell.gschema.xml')"
        self.assertEqual(self.run_rename(text), "install_data('com.oculusdesktop.code.plugins.spell.gschema.xml')")

    def test_longer_file_names_that_begin_with_a_schema_id_follow_the_app(self):
        ids = {"io.elementary.photos", "io.elementary.photos.plugins"}
        protect = rename.protected_schema_re(ids)
        text = "'plugins/x/io.elementary.photos.plugins.transitions.gresource.xml'"
        self.assertEqual(rename.rename_text(text, protect),
                         "'plugins/x/com.oculusdesktop.photos.plugins.transitions.gresource.xml'")

    def test_the_app_id_is_still_renamed(self):
        self.assertEqual(self.run_rename("io.elementary.code.desktop"), "com.oculusdesktop.code.desktop")
        self.assertEqual(self.run_rename("io.elementary.code"), "com.oculusdesktop.code")


if __name__ == "__main__":
    unittest.main()
