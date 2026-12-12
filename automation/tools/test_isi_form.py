#!/usr/bin/env python3
"""Unit tests untuk flow "opsi dropdown berubah" di tools/isi_form.py.

Bug app yang ditangani: daftar opsi dropdown berubah (mis. Aspirasi Biaya
tidak lagi punya "201,000-210,000"). Flow harus mencatat bukti, menutup
popup, dan lanjut tanpa menggagalkan lead.
"""
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import isi_form  # noqa: E402


def layar_opsi(teks: list[str], label: str = "Aspirasi Biaya") -> list[dict]:
    """Tiruan hasil OCR: label field + opsi popup menjorok ke kanan."""
    items = [{"text": label, "x": 60, "y": 300, "w": 400, "h": 40}]
    for i, t in enumerate(teks):
        items.append({"text": t, "x": 140, "y": 450 + i * 70, "w": 300, "h": 50})
    return items


class TestOpsiDropdownHilang(unittest.TestCase):
    def _jalankan(self, targets, wajib, label="Aspirasi Biaya"):
        items = layar_opsi(["141,000-150,000", "51,000-100,000", "< 50,000"], label)
        lab = items[0]
        with mock.patch.object(isi_form, "scroll_down_to", return_value=(items, lab)), \
             mock.patch.object(isi_form, "keyboard_shown", return_value=False), \
             mock.patch.object(isi_form, "refresh_label", return_value=(items, lab)), \
             mock.patch.object(isi_form, "tap_box"), \
             mock.patch.object(isi_form, "screen", return_value=items), \
             mock.patch.object(isi_form, "field_value", return_value=""), \
             mock.patch.object(isi_form, "ak") as ak, \
             mock.patch.object(isi_form, "catat_bug_opsi") as catat, \
             mock.patch.object(isi_form.time, "sleep"):
            ak.adb.return_value = b""
            try:
                hasil = isi_form.fill_dropdown(
                    "emulator-5554", ("aspirasi biaya",), targets,
                    wajib=wajib,
                )
            except SystemExit as e:
                return "exit", str(e.code if hasattr(e, "code") else e), catat, ak
            return hasil, None, catat, ak

    def test_opsi_hilang_tidak_menggagalkan_lead(self):
        hasil, _, catat, ak = self._jalankan(["201,000-210,000"], wajib=False)
        self.assertEqual(hasil, "tidak ada")
        catat.assert_called_once()
        self.assertEqual(catat.call_args.args[0], "aspirasi biaya")
        self.assertEqual(catat.call_args.args[3], "kosong")
        # bukti (screenshot + OCR) disimpan
        ak.simpan_bukti.assert_called_once()
        # popup tidak pernah terbuka -> jangan tekan BACK (bisa keluar form)
        self.assertFalse([c for c in ak.adb.call_args_list
                          if "keyevent" in c.args and c.args[-1] == "4"])

    def test_popup_terbuka_tanpa_target_ditutup_dengan_back(self):
        items = layar_opsi(["141,000-150,000", "Lainnya"])
        items_sebelum = layar_opsi(["141,000-150,000"])
        lab = items[0]
        with mock.patch.object(isi_form, "scroll_down_to", return_value=(items_sebelum, lab)), \
             mock.patch.object(isi_form, "keyboard_shown", return_value=False), \
             mock.patch.object(isi_form, "refresh_label", return_value=(items_sebelum, lab)), \
             mock.patch.object(isi_form, "screen", return_value=items), \
             mock.patch.object(isi_form, "field_value", return_value=""), \
             mock.patch.object(isi_form, "ak") as ak, \
             mock.patch.object(isi_form, "catat_bug_opsi"), \
             mock.patch.object(isi_form.time, "sleep"):
            ak.adb.return_value = b""
            hasil = isi_form.fill_dropdown(
                "emulator-5554", ("aspirasi biaya",), ["201,000-210,000"],
                wajib=False,
            )

        self.assertEqual(hasil, "tidak ada")
        ak.adb.assert_any_call("emulator-5554", "shell", "input", "keyevent", "4")

    def test_opsi_wajib_masih_digagalkan(self):
        hasil, pesan, catat, _ = self._jalankan(["201,000-210,000"], wajib=True)
        self.assertEqual(hasil, "exit")
        self.assertIn("tidak ditemukan", pesan)
        catat.assert_not_called()

    def test_opsi_cadangan_dipakai_dan_dicatat(self):
        target_utama = "201,000-210,000"
        cadangan = "< 50,000"
        items_awal = layar_opsi(["141,000-150,000", "51,000-100,000", cadangan])
        items_pilih = layar_opsi(["141,000-150,000", "51,000-100,000", cadangan])
        lab = items_awal[0]
        with mock.patch.object(isi_form, "scroll_down_to", return_value=(items_awal, lab)), \
             mock.patch.object(isi_form, "keyboard_shown", return_value=False), \
             mock.patch.object(isi_form, "refresh_label", return_value=(items_pilih, lab)), \
             mock.patch.object(isi_form, "tap_box"), \
             mock.patch.object(isi_form, "screen", return_value=items_awal), \
             mock.patch.object(isi_form, "guard_tap"), \
             mock.patch.object(isi_form, "tap"), \
             mock.patch.object(isi_form, "field_value", side_effect=["", cadangan]), \
             mock.patch.object(isi_form, "ak") as ak, \
             mock.patch.object(isi_form, "catat_bug_opsi") as catat, \
             mock.patch.object(isi_form.time, "sleep"):
            ak.adb.return_value = b""
            hasil = isi_form.fill_dropdown(
                "emulator-5554", ("aspirasi biaya",), [target_utama, cadangan],
                wajib=False,
            )

        self.assertEqual(hasil, "diisi")
        catat.assert_called_once()
        self.assertEqual(catat.call_args.args[3], f"cadangan:{cadangan}")


    def test_field_wajib_yang_tidak_bisa_dibuka_gagal_cepat(self):
        hasil, kode, catat, ak = self._jalankan(
            ["No"], wajib=False, label="Apakah Pernah Berlangganan XL HOME *")
        self.assertEqual(hasil, "exit")
        self.assertEqual(str(kode), "20")  # BUG_FORM
        ak.simpan_bukti.assert_called_once()
        catat.assert_called_once()


class TestNilaiFieldAwalan(unittest.TestCase):
    def _jalankan(self, xml: str):
        with mock.patch.object(isi_form.ak, "dump_ui",
                               return_value=ET.fromstring(xml)):
            return isi_form.nilai_field_awalan("emulator-5554", "aspirasi biaya")

    def test_nilai_ditemukan(self):
        xml = ('<h><node text="Aspirasi Biaya Berlangganan Internet FTTH"/>'
               '<node text="&lt; 50,000"/>'
               '<node text="Result"/></h>')
        self.assertEqual(self._jalankan(xml), "< 50,000")

    def test_field_ada_tapi_kosong(self):
        xml = ('<h><node text="Aspirasi Biaya Berlangganan Internet FTTH"/>'
               '<node text=""/></h>')
        self.assertEqual(self._jalankan(xml), "")

    def test_field_tidak_ada(self):
        xml = '<h><node text="Nama Depan"/><node text="Beni"/></h>'
        self.assertIsNone(self._jalankan(xml))

    def test_default_cadangan_dipakai(self):
        self.assertIn("< 50,000", isi_form.ASPIRASI_CADANGAN)


if __name__ == "__main__":
    unittest.main()


class TestAliasYaTidak(unittest.TestCase):
    def test_alias_no_mencakup_tidak_dan_belum_pernah(self):
        hasil = [isi_form.norm(x) for x in isi_form.dengan_alias(["No"])]
        self.assertIn("no", hasil)
        self.assertIn("tidak", hasil)
        self.assertIn("belum pernah", hasil)

    def test_dropdown_tidak_dipakai_saat_no_tidak_ada(self):
        items = layar_opsi(["Ya", "Tidak"], label="Apakah Pernah Berlangganan XL HOME")
        lab = items[0]
        with mock.patch.object(isi_form, "scroll_down_to", return_value=(items, lab)), \
             mock.patch.object(isi_form, "keyboard_shown", return_value=False), \
             mock.patch.object(isi_form, "refresh_label", return_value=(items, lab)), \
             mock.patch.object(isi_form, "screen", return_value=items), \
             mock.patch.object(isi_form, "guard_tap"), \
             mock.patch.object(isi_form, "tap") as m_tap, \
             mock.patch.object(isi_form, "field_value", side_effect=["", "Tidak"]), \
             mock.patch.object(isi_form, "ak") as ak, \
             mock.patch.object(isi_form, "catat_bug_opsi") as catat, \
             mock.patch.object(isi_form.time, "sleep"):
            ak.adb.return_value = b""
            hasil = isi_form.fill_dropdown(
                "emulator-5554", ("apakah pernah berlangganan",), ["No"])

        self.assertEqual(hasil, "diisi")
        catat.assert_called_once()
        self.assertIn("cadangan:Tidak", catat.call_args.args[3])
        self.assertTrue(m_tap.called)


if __name__ == "__main__":
    unittest.main()
