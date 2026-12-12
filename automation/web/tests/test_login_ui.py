from __future__ import annotations

import importlib.util
import unittest
import xml.etree.ElementTree as ET
from unittest import mock
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[2] / "tools" / "login.py"


def load_login():
    spec = importlib.util.spec_from_file_location("rmp_login_ui", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


XML = """<hierarchy>
  <node class="android.widget.EditText" bounds="[10,20][300,80]" hint="Email" />
  <node class="android.widget.EditText" bounds="[10,100][300,160]" hint="Password" password="true" />
  <node class="android.widget.Button" clickable="true" bounds="[10,200][300,260]">
    <node class="android.widget.TextView" text="Login" />
  </node>
</hierarchy>"""


class LoginUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.login = load_login()

    def test_parse_bounds_dan_editables(self):
        root = ET.fromstring(XML)
        eds = self.login.editables(root)
        self.assertEqual(len(eds), 2)
        self.assertEqual(self.login.parse_bounds("[1,2][3,4]"), (1, 2, 3, 4))
        email = self.login.find_editable(eds, ["email"], prefer_index=0)
        self.assertIsNotNone(email)
        self.assertIn("Email", email["text"])

    def test_password_field_dari_atribut(self):
        root = ET.fromstring(XML)
        eds = self.login.editables(root)
        pw = self.login.find_password_field(eds, self.login.DEFAULT_UI)
        self.assertIsNotNone(pw)
        self.assertIn("Password", pw["text"])

    def test_pastikan_xl_home_lewat_menu_add(self):
        home_tanpa = ET.fromstring(
            '<hierarchy><node text="My tools" bounds="[0,0][400,60]"/>'
            '<node text="Add" bounds="[10,10][60,60]" clickable="true"/>'
            '</hierarchy>')
        edit_tools = ET.fromstring(
            '<hierarchy><node text="Edit My tools" bounds="[0,0][400,60]"/>'
            '<node text="XL Home" bounds="[10,100][200,160]"/>'
            '<node text="Save" bounds="[300,10][380,60]" clickable="true"/>'
            '</hierarchy>')
        home_dengan = ET.fromstring(
            '<hierarchy><node text="My tools" bounds="[0,0][400,60]"/>'
            '<node text="XL Home" bounds="[10,100][200,160]"/>'
            '</hierarchy>')
        with mock.patch.object(self.login, "current_activity",
                               return_value="topResumedActivity=com.huawei.matelinex.mobile/.MainActivity"), \
             mock.patch.object(self.login, "home_activity", return_value=True), \
             mock.patch.object(self.login, "dump_ui",
                               side_effect=[home_tanpa, edit_tools, edit_tools,
                                            home_dengan]), \
             mock.patch.object(self.login, "adb") as m_adb, \
             mock.patch.object(self.login.time, "sleep"):
            ok = self.login.pastikan_xl_home("emulator-5554", self.login.DEFAULT_UI)
        self.assertTrue(ok)
        self.assertGreaterEqual(m_adb.call_count, 3)

    def test_ensure_xl_home_tidak_mengganggu_layar_login(self):
        with mock.patch.object(self.login, "current_activity",
                               return_value="topResumedActivity=com.huawei.matelinex.mobile/.LoginIndexActivity"), \
             mock.patch.object(self.login, "dump_ui") as m_dump:
            ok = self.login.pastikan_xl_home("emulator-5554", self.login.DEFAULT_UI)
        self.assertFalse(ok)
        m_dump.assert_not_called()

    def test_clickable_memakai_teks_anak(self):
        root = ET.fromstring(XML)
        cks = self.login.clickables(root)
        tombol = self.login.find_by_labels(cks, ["login"])
        self.assertIsNotNone(tombol)
        self.assertIn("Login", tombol["text"])


if __name__ == "__main__":
    unittest.main()
