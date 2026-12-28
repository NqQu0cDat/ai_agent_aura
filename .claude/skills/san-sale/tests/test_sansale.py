"""Chạy: python3 -m unittest discover -s tests (không cần mạng)."""
import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import nguon as ng
import sansale as ss

ROBOTS = "User-agent: *\nDisallow: /BusManagement\nDisallow: /*-1t*\nDisallow: /*.html?date=\n"
TUYEN = "https://vexere.com/vi-VN/ve-xe-khach-tu-sai-gon-di-da-lat-lam-dong-129t23991.html"
HTML = ('<script type="application/ld+json">{"@type":"Product","offers":{"@type":"AggregateOffer",'
        '"lowPrice":"%s","highPrice":"750000","priceCurrency":"VND"}}</script>')


class Co(unittest.TestCase):
    def setUp(self):
        self.tam = tempfile.TemporaryDirectory()
        self.addCleanup(self.tam.cleanup)
        for p in (mock.patch.object(ss, "GOC", Path(self.tam.name)), mock.patch.object(ss, "MAU", Path("/khong-co")), mock.patch.object(ng.time, "sleep"),
                  mock.patch.object(ng.sys, "platform", "linux"), mock.patch.dict(os.environ, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def chay(self, *a):
        ra, loi = io.StringIO(), io.StringIO()
        ns = ss.tao_lenh().parse_args(list(a))
        with contextlib.redirect_stdout(ra), contextlib.redirect_stderr(loi):
            ns.f(ns)
        return ra.getvalue()

    def lui(self, gio):
        db = ss.mo_db()
        db.execute("UPDATE trang_thai SET thu_luc=thu_luc-?, nhac_luc=nhac_luc-?", (gio * 3600,) * 2)
        db.execute("UPDATE gia SET luc=luc-?", (gio * 3600,))
        db.commit()


class TestDoc(unittest.TestCase):
    def test_tien(self):
        for s, n in {"199000": 199000, "199.000đ": 199000, "280k": 280000, "1tr2": 1200000, "1tr250": 1250000,
                     "1,2tr": 1200000, "1.5 triệu": 1500000, "2,350,000 VND": 2350000}.items():
            self.assertEqual(ss.doc_tien(s), n, s)
        for s in ("abc", "280", "1.2.3", "-5k"):
            with self.assertRaises(argparse.ArgumentTypeError):
                ss.doc_tien(s)

    def test_robots(self):
        ok = lambda u: ng.robots_cho_phep(ROBOTS, u)
        self.assertTrue(ok("/vi-VN/ve-xe-khach-tu-sai-gon-di-da-lat-lam-dong-129t23991.html"))
        self.assertFalse(ok("/a-129t23991.html?date=20-01-2027"))
        self.assertFalse(ok("/xe-x-1t23.html"))
        self.assertTrue(ng.robots_cho_phep("User-agent: A\nDisallow: /\n\nUser-agent: *\nDisallow: /b", "/a"))
        self.assertTrue(ng.robots_cho_phep("User-agent: *\nDisallow: /a\nAllow: /a/b", "/a/b"))

    def test_shopee(self):
        self.assertEqual(ng.tach_link_shopee("https://shopee.vn/Tai-nghe-i.12.345?x=1"), (12, 345))
        self.assertEqual(ng.tach_link_shopee("https://shopee.vn/product/12/345"), (12, 345))
        for u in ("https://s.shopee.vn/abc", "https://shopee.vn/shop", "https://evil.com/-i.1.2"):
            with self.assertRaises(ng.LoiNguon):
                ng.tach_link_shopee(u)

    def test_trang_bi_cam(self):
        for u in ("https://shopee.vn/a", "https://futabus.vn/", "https://www.google.com/travel/flights",
                  "http://vexere.com/a", "https://vexere.com.evil.com/", "https://notvexere.com/"):
            with self.assertRaises(ng.LoiNguon):
                ng.kiem_tra_trang(u)
        self.assertEqual(ng.kiem_tra_trang(TUYEN), "vexere.com")


class TestLuong(Co):
    def them_trang(self):
        self.chay("them", "trang", "x", "--ten", "Xe", "--muc-tieu", "180k", "--link", TUYEN)

    def kt(self, gia):
        def goi(url, *a):
            return url, ROBOTS if url.endswith("robots.txt") else HTML % gia
        with mock.patch.object(ng, "_goi", side_effect=goi) as g:
            return self.chay("kiem-tra"), g.call_count

    def test_bao_mot_lan_roi_bao_lai_khi_re_hon(self):
        self.them_trang()
        self.assertEqual(self.kt(199000), ("", 2))
        self.assertEqual(self.kt(150000), ("", 0))          # chưa đến hạn
        kq = []
        for g in (175000, 175000, 170000, 199000, 175000):
            self.lui(25)
            kq.append(bool(self.kt(g)[0]))
        self.assertEqual(kq, [True, False, True, False, True])

    def test_giam_phan_tram(self):
        self.them_trang()
        self.kt(300000)
        self.lui(25)
        self.assertIn("giảm 20%", self.kt(240000)[0])

    def test_loi_bao_dung_mot_lan(self):
        self.them_trang()
        ra = []
        for _ in range(5):
            with mock.patch.object(ng, "_goi", side_effect=ng.LoiNguon("HTTP 403")):
                ra.append(self.chay("kiem-tra"))
            self.lui(25)
        self.assertEqual([bool(r) for r in ra], [False, False, True, False, False])

    def test_captcha_dung(self):
        with mock.patch.object(ng, "_goi", side_effect=lambda u, *a: (
                u, "" if u.endswith("robots.txt") else '<div class="g-recaptcha">')):
            with self.assertRaisesRegex(ng.LoiNguon, "xác minh"):
                ng.lay_trang({"link": TUYEN})

    def test_trang_shop(self):
        def trang(gia, kho, dau=""):
            d = {"@graph": [{"@type": "Organization"}, {"@type": ["Product"], "name": "Tai nghe", "offers": {
                "price": gia, "priceCurrency": "VND", "availability": "https://schema.org/" + kho}},
                {"@type": "Product", "name": "Gợi ý", "offers": {"price": 5000, "priceCurrency": "VND"}}]}
            return lambda u, *a: (u, "" if u.endswith("robots.txt") else
                                  dau + '<script type="application/ld+json">%s</script>' % json.dumps(d))
        muc = {"link": "https://tiki.vn/a.html"}
        with mock.patch.object(ng, "_goi", side_effect=trang("7599000", "InStock", "challenge-platform")):
            kq = ng.lay_trang(muc)
            self.assertEqual((kq["gia"], kq["ten"], kq["con_hang"]), (7599000, "Tai nghe", True))
        with mock.patch.object(ng, "_goi", side_effect=trang(7599000, "OutOfStock")):
            self.assertIn("hết hàng", ng.lay_trang(muc)["ghi_chu"])
        with mock.patch.object(ng, "_goi", side_effect=trang("7.599", "InStock")):
            with self.assertRaises(ng.LoiNguon):
                ng.lay_trang(muc)

    def test_chuyen_huong_ra_ngoai(self):
        with mock.patch.object(ng, "_goi", side_effect=lambda u, *a: ("https://evil.com/", "")):
            with self.assertRaises(ng.LoiNguon):
                ng.lay_trang({"link": TUYEN})

    def test_may_bay(self):
        os.environ["TRAVELPAYOUTS_TOKEN"] = "t"
        self.chay("them", "may_bay", "b", "--ten", "Bay", "--muc-tieu", "900k",
                  "--di", "sgn", "--den", "HAN", "--ngay", "2099-01")
        d = {"success": True, "currency": "vnd", "data": [
            {"price": 850000, "airline": "VJ", "flight_number": "1", "departure_at": "2099-01-05T", "link": "/s"}]}
        with mock.patch.object(ng, "_goi", return_value=("", json.dumps(d))) as g:
            ra = self.chay("kiem-tra")
        self.assertIn("850.000đ", ra)
        self.assertNotIn("token", g.call_args[0][0])        # khóa không nằm trong URL
        d["currency"] = "rub"
        with mock.patch.object(ng, "_goi", return_value=("", json.dumps(d))):
            with self.assertRaisesRegex(ng.LoiNguon, "rub"):
                ng.lay_may_bay({"di": "SGN", "den": "HAN", "ngay": "2099-01"})

    def test_shopee_api(self):
        os.environ.update(SHOPEE_AFF_APP_ID="1", SHOPEE_AFF_SECRET="s")
        d = {"data": {"productOfferV2": {"nodes": [{"itemId": 345, "priceMin": "99000", "priceMax": "120000"}]}}}
        m = {"link": "https://shopee.vn/a-i.12.345"}
        with mock.patch.object(ng, "_goi", return_value=("", json.dumps(d))):
            self.assertEqual(ng.lay_shopee(m)["gia"], 99000)
        with mock.patch.object(ng, "_goi", return_value=("", '{"data":{"productOfferV2":{"nodes":[]}}}')):
            with self.assertRaisesRegex(ng.LoiNguon, "Affiliate"):
                ng.lay_shopee(m)

    def test_shopee_khong_khoa_thi_ghi_tay(self):
        self.chay("them", "shopee", "s", "--ten", "Tai nghe", "--muc-tieu", "300k",
                  "--link", "https://shopee.vn/a-i.12.345")
        self.assertIn("mã s", self.chay("kiem-tra"))
        self.assertEqual(self.chay("kiem-tra"), "")         # không nhắc lại ngay
        self.assertIn("đạt mục tiêu", self.chay("ghi", "s", "290k"))
        self.lui(73)
        self.assertIn("mã s", self.chay("kiem-tra"))

    def test_qua_ngay_thi_bo_qua(self):
        ss.ghi_ds([{"id": "c", "loai": "may_bay", "ten": "Cũ", "muc_tieu": 1, "ngay": "2020-01"}])
        with mock.patch.object(ng, "_goi") as g:
            self.assertEqual(self.chay("kiem-tra"), "")
        g.assert_not_called()

    def test_doi_xoa_lich_su(self):
        self.them_trang()
        self.chay("ghi", "x", "200k")
        self.chay("muc-tieu", "x", "210k")
        self.assertIn("đạt mục tiêu", self.chay("ghi", "x", "200k"))
        self.assertIn("2 lần ghi", self.chay("lich-su", "x"))
        self.chay("xoa", "x")
        self.assertIn("Chưa theo dõi", self.chay("ds"))


if __name__ == "__main__":
    unittest.main()
