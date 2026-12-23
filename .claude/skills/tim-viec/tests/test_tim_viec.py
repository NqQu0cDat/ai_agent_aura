import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tim_viec as tv

NGAY = date(2026, 12, 23)
HS = {"vi_tri": ["Backend Developer"], "vi_tri_gan": ["Fullstack Developer"], "dia_diem": ["Hồ Chí Minh"],
      "chap_nhan_tu_xa": True, "luong_toi_thieu_trieu": 20, "so_nam_kinh_nghiem": 2,
      "ky_nang": ["Java", "SQL"], "tu_khoa_loai": ["intern"], "diem_toi_thieu": 0,
      "trang_web": ["topcv.vn", "itviec.com"]}


def tin(**k):
    t = {"tieu_de": "Backend Developer", "cong_ty": "A", "dia_diem": "Hồ Chí Minh", "ky_nang": ["Java", "SQL"],
         "link": "https://www.topcv.vn/viec-lam/a/1.html", "con_mo": True, "luong_min": 25, "luong_max": 30,
         "don_vi_luong": "trieu_vnd", "kinh_nghiem_min": 2, "han_nop": "2027-01-10"}
    t.update(k)
    return t


class T(unittest.TestCase):
    def bo(self, *ds):
        return [ly for _, ly in tv.xu_ly(list(ds), HS, NGAY)[1]]

    def test_diem_toi_da(self):
        self.assertEqual(tv.cham(tin(), HS)[0], 100)

    def test_bo_trung(self):
        self.assertEqual(self.bo(tin(), tin(link="https://topcv.vn/viec-lam/a/1.html?ta_source=x")), ["trùng"])
        self.assertEqual(self.bo(tin(), tin(cong_ty="B", link="https://www.topcv.vn/viec-lam/a/1.html?x=1")), ["trùng"])
        self.assertEqual(self.bo(tin(), tin(cong_ty="B", link="https://itviec.com/it-jobs/b")), [])

    def test_loai(self):
        self.assertEqual(self.bo(tin(han_nop="2026-12-22")), ["hết hạn nộp"])
        self.assertEqual(self.bo(tin(han_nop="2026-12-23")), [])
        self.assertEqual(self.bo(tin(con_mo=False)), ["đã đóng hoặc không xác nhận được còn mở"])
        self.assertEqual(self.bo(tin(han_nop=None, ngay_dang="2026-10-01")), ["tin quá cũ, không ghi hạn nộp"])
        self.assertEqual(self.bo(tin(tieu_de="Backend Intern")), ["có từ khoá loại: intern"])
        for l in ("https://topcv.vn.evil.com/a", "http://topcv.vn/a", "javascript:alert(1)", ""):
            self.assertEqual(self.bo(tin(link=l)), ["link không thuộc trang đã chọn"])

    def test_khong_khop_nham_tu(self):
        self.assertFalse(tv.co_cum("Java", "JavaScript"))
        self.assertTrue(tv.co_cum("ho chi minh", "TP. Hồ Chí Minh"))
        self.assertTrue(tv.co_noi("Hồ Chí Minh", "Quận 1, TP.HCM"))
        self.assertTrue(tv.co_cum("C++", "Kỹ sư C++/Golang"))

    def test_luong_usd_va_thieu(self):
        self.assertEqual(tv.luong_trieu(tin(luong_min=None, luong_max=1000, don_vi_luong="usd"), 26000), (None, 26))
        self.assertIn("không công khai lương", " ".join(tv.cham(tin(luong_min=None, luong_max=None), HS)[1]))

    def test_chuc_danh_viet_anh(self):
        hs = dict(HS, vi_tri=["Data Analyst Intern", "Business Analyst Intern"], vi_tri_gan=["Data Analyst"])
        for td in ("Thực Tập Sinh Phân Tích Dữ Liệu", "TTS BA", "Data Analyst (Internship)"):
            self.assertIn("Đúng vị trí", tv.cham(tin(tieu_de=td), hs)[1][0], td)
        self.assertIn("Vị trí gần", tv.cham(tin(tieu_de="Chuyên Viên Phân Tích Dữ Liệu"), hs)[1][0])

    def test_muc_chua_dien_khong_tinh(self):
        hs = dict(HS, ky_nang=[], dia_diem=[], luong_toi_thieu_trieu=None, so_nam_kinh_nghiem=0)
        diem, ly_do = tv.cham(tin(kinh_nghiem_min=1), hs)
        self.assertEqual((diem, len(ly_do)), (84, 2))

    def test_thong_bao(self):
        self.assertEqual(tv.thong_bao([dict(tin(), diem=90, moi=False)], HS), "")
        self.assertIn("topcv.vn", tv.thong_bao([dict(tin(), diem=90, moi=True)], HS))

    def test_goi_qua_loi(self):
        """Lõi giả ghi lại tham số, kiểm tra cách gọi và cách xử lý lỗi."""
        cu = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            goi = Path(d, "aura_core")
            goi.mkdir()
            try:
                os.chdir(d)
                (goi / "__main__.py").write_text(
                    "import json,sys\nopen('a.json','w').write(json.dumps([sys.argv[1:],sys.stdin.read()]))\n"
                    "print(json.dumps({'tin':[{'tieu_de':'x'}]}))\n", encoding="utf-8")
                self.assertEqual(tv.goi_claude(HS, NGAY), [{"tieu_de": "x"}])
                args, nhac = json.loads(Path("a.json").read_text())
                self.assertEqual(args[:2], ["ask", "--stdin"])
                self.assertIn("WebSearch,WebFetch(domain:topcv.vn)", args[args.index("--tools") + 1])
                self.assertIn("2026-12-23", nhac)
                (goi / "__main__.py").write_text("import sys\nsys.exit('het luot')\n", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "het luot"):
                    tv.goi_claude(HS, NGAY)
            finally:
                os.chdir(cu)


if __name__ == "__main__":
    unittest.main()
