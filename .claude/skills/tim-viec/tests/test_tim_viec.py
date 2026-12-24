import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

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

    def test_chua_xac_minh(self):
        self.assertEqual(self.bo(tin(con_mo=None, xac_minh=False)), [])
        self.assertEqual(self.bo(tin(con_mo=False, xac_minh=False)), ["đã đóng hoặc không xác nhận được còn mở"])
        self.assertEqual(self.bo(tin(con_mo=None)), ["đã đóng hoặc không xác nhận được còn mở"])
        t = dict(tin(con_mo=None, xac_minh=False), diem=90, moi=True, ly_do=[])
        self.assertIn("Chưa xác minh", tv.thong_bao([t], HS))
        self.assertIn("chưa xác minh", tv.bao_cao([t], [], HS, NGAY))

    def test_tuoi_tin(self):
        cu = dict(xac_minh=False, con_mo=None, han_nop=None)
        qua_cu = ["tin quá cũ, không ghi hạn nộp"]
        self.assertEqual(self.bo(tin(**cu, tuoi_ngay=454)), qua_cu)
        self.assertEqual(self.bo(tin(**cu, bang_chung_con_mo="dấu hiệu mâu thuẫn: 1 ngày và 145 ngày")), qua_cu)
        self.assertEqual(self.bo(tin(**cu, tuoi_ngay=5)), [])
        self.assertEqual(self.bo(tin(**cu, tuoi_ngay=None)), [])
        giu = tv.xu_ly([tin(**cu, tuoi_ngay=5, cong_ty="B", link="https://itviec.com/b"), tin()], HS, NGAY)[0]
        self.assertEqual([t.get("xac_minh") for t in giu], [None, False])

    def tim(self, ra, ngay, *ds, bi_chan=()):
        ho_so = Path(ra, "hs.json")
        ho_so.write_text(json.dumps(HS), encoding="utf-8")
        ra_chu = io.StringIO()
        with mock.patch.object(tv, "goi_claude", return_value={"tin": list(ds), "bi_chan": list(bi_chan)}), \
                contextlib.redirect_stdout(ra_chu):
            self.assertEqual(tv.main(["tim", "--thong-bao", "--ho-so", str(ho_so), "--ra", ra, "--ngay", ngay]), 0)
        return json.loads(Path(ra, "moi-nhat.json").read_text(encoding="utf-8")), ra_chu.getvalue()

    def test_giu_tin_lan_truoc(self):
        b = tin(tieu_de="Java Backend Developer", link="https://itviec.com/it-jobs/b")
        with tempfile.TemporaryDirectory() as ra:
            self.tim(ra, "2026-12-23", tin(), b)
            kq, bao = self.tim(ra, "2026-12-24", bi_chan=["topcv.vn"])
            self.assertEqual(([t["moi"] for t in kq["tin"]], kq["bi_chan"]), ([False, False], ["topcv.vn"]))
            self.assertIn("không cho Aura đọc: topcv.vn", bao)
            kq, bao = self.tim(ra, "2026-12-25", tin(con_mo=False))
            self.assertEqual([t["link"] for t in kq["tin"]], [b["link"]])
            self.assertEqual(bao, "")
            self.assertEqual(self.tim(ra, "2027-01-07")[0]["tin"], [])

    def test_chon_trang(self):
        with tempfile.TemporaryDirectory() as ra:
            b = tin(link="https://itviec.com/it-jobs/b", tieu_de="Java Backend Developer", xac_minh=True)
            self.tim(ra, "2026-12-23", tin(xac_minh=False), b, bi_chan=["www.topcv.vn", "https://topcv.vn/", "lạ.vn"])
            tt = tv.doc_json(Path(ra, "tinh-trang.json"), None)
            self.assertEqual({d: v["doc_duoc"] for d, v in tt.items()}, {"topcv.vn": False, "itviec.com": True})
            self.assertEqual(tv.trang_da_chon(HS, Path(ra)), (HS["trang_web"], False))
            Path(ra, "chon-trang.json").write_text('["itviec.com", "evil.com"]')
            with mock.patch.object(tv, "goi_claude", return_value={"tin": [], "bi_chan": []}) as goi:
                tv.main(["tim", "--thong-bao", "--ho-so", str(Path(ra, "hs.json")), "--ra", ra, "--ngay", "2026-12-24"])
            self.assertEqual(goi.call_args[0][0]["trang_web"], ["itviec.com"])
            kq = tv.doc_json(Path(ra, "moi-nhat.json"), None)
            self.assertEqual(len(kq["tin"]), 2)  # bỏ tích một trang không làm mất tin cũ của trang đó
            self.assertEqual(tv.doc_json(Path(ra, "tinh-trang.json"), None), tt)
            Path(ra, "chon-trang.json").write_text("hỏng")
            self.assertEqual(tv.trang_da_chon(dict(HS, trang_tich_san=["itviec.com"]), Path(ra)), (["itviec.com"], False))
            self.assertEqual(tv.trang_da_chon(HS, Path(ra)), (HS["trang_web"], False))

    def test_tim_rong(self):
        r = tin(link="https://tuyendung.congty.vn/job?id=12&utm_source=x#a", tieu_de="Java Backend Developer", xac_minh=True)
        self.assertEqual(self.bo(r), ["link không thuộc trang đã chọn"])
        for xau in ("http://a.vn/1", "https://1.2.3.4/x", "https://a.vn:99/x", "https://u@a.vn/x", "javascript:alert(1)", "https://a", ""):
            self.assertEqual(tv.link_rong(xau), "", xau)
        with tempfile.TemporaryDirectory() as ra:
            Path(ra, "chon-trang.json").write_text('["itviec.com", "tim-rong"]')
            kq, bao = self.tim(ra, "2026-12-23", r, tin(xac_minh=True), tin(link="https://b.vn/2", cong_ty="B", con_mo=False))
            (t,) = kq["tin"]  # topcv.vn không được tích, b.vn đã đóng
            self.assertEqual((t["link"], t["xac_minh"], t["con_mo"], t["rong"]),
                             ("https://tuyendung.congty.vn/job?id=12", False, None, True))
            self.assertIn("Chưa xác minh", bao)
            Path(ra, "chon-trang.json").write_text('["itviec.com"]')
            self.assertEqual(len(self.tim(ra, "2026-12-24")[0]["tin"]), 1)
            Path(ra, "chon-trang.json").write_text('["tim-rong"]')
            self.assertEqual(tv.trang_da_chon(HS, Path(ra)), ([], True))
        nhac = tv.cau_lenh(dict(HS, tim_rong=True), NGAY)
        self.assertIn("topcv.vn, itviec.com", nhac)
        self.assertIn("tìm rộng", nhac)
        self.assertNotIn("tìm rộng", tv.cau_lenh(HS, NGAY))
        self.assertIn("Không mở trang nào", tv.cau_lenh(dict(HS, trang_web=[], tim_rong=True), NGAY))

    def test_so_do_trang(self):
        hs = dict(HS, vi_tri=["Data Analyst Intern", "Junior Data Analyst"], vi_tri_gan=["Business Analyst"],
                  tu_khoa_loai=["senior", "trưởng phòng"], trang_web=["joywork.vn", "topcv.vn"])
        def u(ten, ngay="2026-12-22", mien="joywork.vn"):
            return f"<url><loc>https://{mien}/jobs/{ten}--c1</loc><lastmod>{ngay}T08:13:07.026Z</lastmod></url>"
        xml = "<urlset>" + "".join([
            u("business-analyst-ai"), u("data-analyst-(junior)"), u("thuc-tap-sinh-phan-tich-du-lieu", "2026-12-23"),
            u("ke-toan"), u("senior-business-analyst"), u("truong-phong-business-analyst"),
            u("junior-data-analyst", "2026-10-01"), u("junior-data-analyst", mien="evil.com")]) + "</urlset>"
        with mock.patch.object(tv, "tai_so_do", return_value=xml) as tai:
            link = tv.link_tu_so_do(hs, NGAY)
            self.assertEqual([x.split("/")[-1] for x in link],
                             ["thuc-tap-sinh-phan-tich-du-lieu--c1", "data-analyst-(junior)--c1", "business-analyst-ai--c1"])
            self.assertEqual(tai.call_count, 1)
            self.assertEqual(len(tv.link_tu_so_do(hs, NGAY, toi_da=2)), 2)
        self.assertIn("  " + link[1], tv.cau_lenh(hs, NGAY, link))
        self.assertNotIn("Các tin sau", tv.cau_lenh(hs, NGAY))
        with mock.patch.object(tv, "tai_so_do", side_effect=OSError), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tv.link_tu_so_do(hs, NGAY), [])
        giu = tv.xu_ly([tin(link=link[1])], dict(hs, trang_web=["joywork.vn"]), NGAY)[0]
        self.assertEqual(giu[0]["link"], link[1])

    def test_ho_so_that(self):
        hs = tv.doc_ho_so(tv.GOC / "ho-so.json")
        self.assertLessEqual(set(hs["trang_tich_san"] + hs["trang_hay_chan"]), set(hs["trang_web"]))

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
                self.assertEqual(tv.goi_claude(HS, NGAY)["tin"], [{"tieu_de": "x"}])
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
