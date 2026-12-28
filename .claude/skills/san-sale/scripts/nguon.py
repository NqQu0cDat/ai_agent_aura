"""Các nguồn giá. Mỗi hàm lay_* trả về dict {gia, link, ghi_chu} hoặc ném LoiNguon.

Chỉ dùng API có cấp khóa, hoặc trang đã đọc điều khoản và nằm trong TRANG_CHO_PHEP.
Không giải CAPTCHA, không giả làm trình duyệt, không thử lại khi bị chặn.
"""
import gzip
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser

USER_AGENT = "AuraSanSale/0.1 (personal price watcher)"
TONG_GIAY = 180   # thời gian tối đa cho một lần tải
# Shop đã đọc điều khoản và robots.txt ngày 2026-12-28, không cấm công cụ tự động đọc giá cho cá nhân.
SHOP = {"fptshop.com.vn": "FPT Shop", "tiki.vn": "Tiki", "hoanghamobile.com": "Hoàng Hà Mobile",
        "dienmayxanh.com": "Điện Máy Xanh", "hasaki.vn": "Hasaki"}
TRANG_CHO_PHEP = {"vexere.com", *SHOP}
TU_CHOI = {
    "shopee.vn": "Điều khoản Shopee mục 3.1 cấm robot và công cụ tự động thu thập nội dung. "
                 "Hãy thêm bằng loại shopee (API Affiliate) hoặc thu_cong.",
    "futabus.vn": "Trang Phương Trang có cơ chế chặn công cụ. Hãy dùng loại thu_cong.",
    "google.com": "Google Flights không có API công khai. Hãy bật Track prices để nhận email.",
}
DAU_HIEU_CHAN = ("cf-challenge", "challenge-platform", "g-recaptcha", "h-captcha", "px-captcha",
                 "challenge validation")


class LoiNguon(Exception):
    """Không lấy được giá. Nội dung lỗi hiển thị cho người dùng."""


class ThieuKhoa(LoiNguon):
    """Chưa cấu hình khóa API."""


def lay_khoa(ten):
    """Đọc khóa từ biến môi trường, sau đó từ Keychain của macOS."""
    gia_tri = os.environ.get(ten)
    if gia_tri:
        return gia_tri.strip()
    if sys.platform == "darwin":
        try:
            kq = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-s", "aura-sansale", "-a", ten, "-w"],
                capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            raise LoiNguon("Keychain không trả lời (máy đang khóa?)")
        if kq.returncode == 0 and kq.stdout.strip():
            return kq.stdout.strip()
    raise ThieuKhoa("Chưa có khóa " + ten)


def _goi(url, headers=None, data=None):
    h = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    h.update(headers or {})
    yc = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(yc, timeout=30) as tl:
            than, het_gio = b"", time.monotonic() + TONG_GIAY
            while len(than) < 8_000_000:
                khuc = tl.read1(65536)
                if not khuc:
                    break
                than += khuc
                if time.monotonic() > het_gio:
                    raise LoiNguon("Nguồn trả dữ liệu quá chậm")
            if tl.headers.get("Content-Encoding") == "gzip":
                than = gzip.decompress(than)
            return tl.geturl(), than.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise LoiNguon("Nguồn từ chối truy cập (HTTP %d)" % e.code)
        if e.code == 429:
            raise LoiNguon("Nguồn báo gọi quá nhiều (HTTP 429)")
        raise LoiNguon("Nguồn trả lỗi HTTP %d" % e.code)
    except (urllib.error.URLError, http.client.HTTPException, OSError, EOFError, zlib.error) as e:
        raise LoiNguon("Không kết nối được: %s" % getattr(e, "reason", e))


def _json(chuoi):
    try:
        return json.loads(chuoi)
    except ValueError:
        raise LoiNguon("Nguồn trả dữ liệu không phải JSON")


def _so_duong(x):
    try:
        so = float(x)
    except (TypeError, ValueError):
        raise LoiNguon("Giá không đọc được: %r" % (x,))
    if not 0 < so < 1e12:
        raise LoiNguon("Giá không hợp lệ: %r" % (x,))
    return int(round(so))


# ---------- Vé máy bay: Aviasales Data API (Travelpayouts) ----------

def lay_may_bay(muc):
    token = lay_khoa("TRAVELPAYOUTS_TOKEN")
    q = {"origin": muc["di"], "destination": muc["den"], "departure_at": muc["ngay"],
         "currency": "vnd", "sorting": "price", "limit": "1", "one_way": "true"}
    if muc.get("ngay_ve"):
        q["return_at"] = muc["ngay_ve"]
        q["one_way"] = "false"
    if muc.get("bay_thang"):
        q["direct"] = "true"
    url = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates?" + urllib.parse.urlencode(q)
    _, than = _goi(url, {"X-Access-Token": token})
    d = _json(than)
    if not isinstance(d, dict) or not d.get("success"):
        raise LoiNguon("Aviasales báo lỗi: %s" % (d.get("error") if isinstance(d, dict) else "lạ"))
    if str(d.get("currency", "vnd")).lower() != "vnd":
        raise LoiNguon("Aviasales trả giá bằng %s, không phải VND" % d["currency"])
    if not d.get("data"):
        raise LoiNguon("Aviasales chưa có giá lưu sẵn cho chặng và ngày này")
    v = min(d["data"], key=lambda x: _so_duong(x.get("price")))
    link = v.get("link") or ""
    return {"gia": _so_duong(v.get("price")),
            "link": "https://www.aviasales.com" + link if link.startswith("/") else "",
            "ghi_chu": "%s%s bay %s. Giá lưu sẵn, có thể đã đổi" % (
                v.get("airline", ""), v.get("flight_number", ""), str(v.get("departure_at", ""))[:10])}


# ---------- Shopee: Affiliate Open API ----------

def tach_link_shopee(url):
    """Trả về (shop_id, item_id) từ link sản phẩm Shopee."""
    p = urllib.parse.urlsplit(url)
    if p.hostname not in ("shopee.vn", "www.shopee.vn"):
        raise LoiNguon("Cần link đầy đủ dạng https://shopee.vn/...-i.<shop>.<sản phẩm> (không dùng link rút gọn)")
    m = re.search(r"-i\.(\d+)\.(\d+)", p.path) or re.match(r"/product/(\d+)/(\d+)", p.path)
    if not m:
        raise LoiNguon("Không thấy mã shop và mã sản phẩm trong link Shopee")
    return int(m.group(1)), int(m.group(2))


def ky_shopee(app_id, bi_mat, than, luc):
    return hashlib.sha256((app_id + str(luc) + than + bi_mat).encode()).hexdigest()


def lay_shopee(muc):
    app_id, bi_mat = lay_khoa("SHOPEE_AFF_APP_ID"), lay_khoa("SHOPEE_AFF_SECRET")
    shop, item = tach_link_shopee(muc["link"])
    cau = ("{productOfferV2(shopId:%d,itemId:%d,limit:1){nodes{itemId shopId productName "
           "priceMin priceMax productLink}}}" % (shop, item))
    than = json.dumps({"query": cau}, separators=(",", ":"))
    luc = int(time.time())
    auth = "SHA256 Credential=%s, Timestamp=%d, Signature=%s" % (
        app_id, luc, ky_shopee(app_id, bi_mat, than, luc))
    _, kq = _goi("https://open-api.affiliate.shopee.vn/graphql",
                 {"Authorization": auth, "Content-Type": "application/json"}, than.encode())
    d = _json(kq)
    if d.get("errors"):
        raise LoiNguon("Shopee báo lỗi: %s" % d["errors"][0].get("message", "không rõ"))
    nodes = ((d.get("data") or {}).get("productOfferV2") or {}).get("nodes") or []
    nodes = [n for n in nodes if str(n.get("itemId")) == str(item)]
    if not nodes:
        raise LoiNguon("Sản phẩm không có trong chương trình Affiliate, hãy ghi giá thủ công")
    n = nodes[0]
    thap, cao = _so_duong(n.get("priceMin")), _so_duong(n.get("priceMax") or n.get("priceMin"))
    return {"gia": thap, "link": muc["link"],
            "ghi_chu": "Giá phân loại rẻ nhất, chưa gồm voucher và phí ship" if cao > thap
            else "Chưa gồm voucher và phí ship"}


# ---------- Trang web công bố giá có cấu trúc (schema.org) ----------

def kiem_tra_trang(url):
    """Trả về tên miền nếu trang được phép đọc tự động, nếu không thì ném LoiNguon."""
    p = urllib.parse.urlsplit(url)
    mien = (p.hostname or "").lower()
    mien = mien[4:] if mien.startswith("www.") else mien
    if p.scheme != "https" or mien not in TRANG_CHO_PHEP:
        for ten, ly_do in TU_CHOI.items():
            if mien == ten or mien.endswith("." + ten):
                raise LoiNguon(ly_do)
        raise LoiNguon("Trang %s chưa được duyệt điều khoản nên không đọc tự động" % (mien or url))
    return mien


def robots_cho_phep(robots, duong_dan):
    """Đọc nhóm User-agent: * theo RFC 9309 (có hỗ trợ * và $)."""
    nhom, luat, dang_doc_ua = [], [], False
    for dong in robots.splitlines():
        dong = dong.split("#", 1)[0].strip()
        if ":" not in dong:
            continue
        k, v = [s.strip() for s in dong.split(":", 1)]
        k = k.lower()
        if k == "user-agent":
            if not dang_doc_ua:
                nhom = []
            nhom.append(v)
            dang_doc_ua = True
        elif k in ("allow", "disallow"):
            dang_doc_ua = False
            if "*" in nhom and v:
                luat.append((k == "allow", v))
    tot = (-1, True)
    for cho, mau in luat:
        neo = mau.endswith("$")
        bt = ".*".join(re.escape(x) for x in mau.rstrip("$").split("*")) + ("$" if neo else "")
        if re.match(bt, duong_dan):
            tot = max(tot, (len(mau), cho))
    return tot[1]


class _DocLD(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.khoi, self._mo = [], False

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._mo = True
            self.khoi.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self._mo = False

    def handle_data(self, data):
        if self._mo:
            self.khoi[-1] += data


def _san_pham_ld(html):
    """Các sản phẩm có giá VND trong trang: (tên, giá thấp nhất, còn hàng). Còn hàng là None nếu trang không ghi."""
    p = _DocLD()
    p.feed(html)
    kq = []
    for khoi in p.khoi:
        try:
            d = json.loads(khoi)
        except ValueError:
            continue
        cho = d if isinstance(d, list) else [d]
        for x in cho:
            if not isinstance(x, dict):
                continue
            if isinstance(x.get("@graph"), list):
                cho.extend(x["@graph"])
            loai = x.get("@type")
            if "Product" not in (loai if isinstance(loai, list) else [loai]):
                continue
            offers = x.get("offers") or []
            offers = [o for o in (offers if isinstance(offers, list) else [offers])
                      if isinstance(o, dict) and o.get("priceCurrency") == "VND"]
            if offers:
                kho = [str(o["availability"]).rsplit("/", 1)[-1] for o in offers if o.get("availability")]
                kq.append((str(x.get("name") or "").strip()[:200],
                           min(_so_duong(o.get("lowPrice", o.get("price"))) for o in offers),
                           any(k not in ("OutOfStock", "SoldOut", "Discontinued") for k in kho) if kho else None))
    if not kq:
        raise LoiNguon("Trang không còn công bố giá theo mẫu cũ, cần xem lại")
    return kq


def doc_gia_ld(html):
    """Giá VND thấp nhất trong các khối Product của trang."""
    return min(gia for _ten, gia, _con in _san_pham_ld(html))


def lay_trang(muc):
    url = muc["link"]
    mien = kiem_tra_trang(url)
    p = urllib.parse.urlsplit(url)
    _, robots = _goi("https://%s/robots.txt" % p.hostname)
    if not robots_cho_phep(robots, p.path + ("?" + p.query if p.query else "")):
        raise LoiNguon("robots.txt của %s không cho đọc tự động link này" % mien)
    time.sleep(2)
    cuoi, html = _goi(url)
    kiem_tra_trang(cuoi)
    if any(d in html.lower() for d in DAU_HIEU_CHAN) and "application/ld+json" not in html:
        raise LoiNguon("Trang yêu cầu xác minh người dùng nên công cụ dừng lại")
    if mien in SHOP:
        # Trang shop có thể kèm sản phẩm gợi ý, nên chỉ lấy sản phẩm đầu tiên.
        ten, gia, con_hang = _san_pham_ld(html)[0]
        if gia < 1000:
            raise LoiNguon("Giá trên trang không hợp lệ: %d" % gia)
        return {"gia": gia, "link": url, "ten": ten, "con_hang": con_hang,
                "ghi_chu": "Shop đang ghi hết hàng" if con_hang is False else "Chưa gồm voucher và phí ship"}
    return {"gia": doc_gia_ld(html), "link": url,
            "ghi_chu": "Giá thấp nhất trang công bố cho cả tuyến, không theo ngày cụ thể"}


NGUON = {"may_bay": lay_may_bay, "shopee": lay_shopee, "trang": lay_trang}
