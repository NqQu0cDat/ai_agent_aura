#!/usr/bin/env python3
"""Săn sale: theo dõi giá, lưu lịch sử, báo khi giá giảm. Không mua, không thanh toán.

Lệnh kiem-tra dành cho lịch chạy định kỳ: stdout là nội dung thông báo,
stdout rỗng nghĩa là không có gì để báo, mã thoát khác 0 là lỗi.
"""
import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nguon as ng  # noqa: E402

GOC = Path(os.environ.get("SANSALE_DATA") or Path(__file__).resolve().parent.parent / "du-lieu")
MAU = Path(__file__).resolve().parent.parent / "mau" / "theo-doi.json"
CHU_KY_MAC_DINH = {"may_bay": 6, "shopee": 6, "trang": 24}   # giờ
CHU_KY_TOI_THIEU = {"may_bay": 1, "shopee": 1, "trang": 12}
GIAM_MAC_DINH = 10    # %
NHAC_MAC_DINH = 3     # ngày
LOI_LIEN_TIEP = 3


def tien(n):
    return "{:,}đ".format(n).replace(",", ".")


def doc_tien(s):
    """Hiểu 199000, 199.000đ, 280k, 1tr2, 1,2tr, 1.5 triệu."""
    t = s.strip().lower().replace(" ", "").replace("vnd", "").replace("đồng", "").rstrip("đd")
    m = re.fullmatch(r"(\d+)(?:tr|triệu)(\d{1,3})", t)
    if m:
        return int(m.group(1)) * 1000000 + int(m.group(2).ljust(3, "0")) * 1000
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)(k|nghìn|ngàn|tr|triệu)", t)
    if m:
        gia = round(float(m.group(1).replace(",", ".")) * (1000 if m.group(2)[0] in "kn" else 1000000))
    elif re.fullmatch(r"\d+|\d{1,3}(?:[.,]\d{3})+", t):
        gia = int(re.sub(r"[.,]", "", t))
    else:
        raise argparse.ArgumentTypeError("Không hiểu số tiền: " + s)
    if gia < 1000:
        raise argparse.ArgumentTypeError("%s quá nhỏ, có phải ý bạn là %sk?" % (s, s))
    return gia


def doc_ngay(s):
    if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", s):
        raise argparse.ArgumentTypeError("Ngày cần dạng 2027-01 hoặc 2027-01-20")
    try:
        datetime.strptime(s, "%Y-%m-%d" if len(s) == 10 else "%Y-%m")
    except ValueError:
        raise argparse.ArgumentTypeError("Ngày không tồn tại: " + s)
    return s


def doc_san_bay(s):
    if not re.fullmatch(r"[A-Za-z]{3}", s):
        raise argparse.ArgumentTypeError("Mã sân bay gồm 3 chữ, ví dụ SGN, HAN, DAD")
    return s.upper()


# ---------- Lưu trữ ----------

def doc_ds():
    f = GOC / "theo-doi.json"
    if not f.exists():   # lần đầu dùng: lấy danh sách mẫu
        f = MAU
    if not f.exists():
        return []
    try:
        ds = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(ds, list) and all(isinstance(m, dict) and "id" in m and "loai" in m for m in ds)
    except (ValueError, AssertionError):
        raise SystemExit("Tệp %s bị hỏng, hãy sửa lại cú pháp JSON" % f)
    return ds


def ghi_ds(ds):
    GOC.mkdir(parents=True, exist_ok=True)
    fd, tam = tempfile.mkstemp(dir=str(GOC))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(ds, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tam, str(GOC / "theo-doi.json"))


def mo_db():
    GOC.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(GOC / "lich-su.db"), timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS gia(id TEXT, luc REAL, gia INTEGER, nguon TEXT, ghi_chu TEXT);
        CREATE INDEX IF NOT EXISTS gia_id ON gia(id, luc);
        CREATE TABLE IF NOT EXISTS trang_thai(id TEXT PRIMARY KEY, thu_luc REAL DEFAULT 0,
            loi INTEGER DEFAULT 0, loi_cuoi TEXT, da_bao INTEGER, nhac_luc REAL DEFAULT 0);
    """)
    db.row_factory = sqlite3.Row
    return db


def trang_thai(db, id_):
    db.execute("INSERT OR IGNORE INTO trang_thai(id) VALUES(?)", (id_,))
    db.commit()   # không giữ khóa ghi trong lúc gọi mạng
    return db.execute("SELECT * FROM trang_thai WHERE id=?", (id_,)).fetchone()


def tim(ds, id_):
    for m in ds:
        if m["id"] == id_:
            return m
    raise SystemExit("Không có mục '%s'. Xem danh sách bằng lệnh ds." % id_)


# ---------- Quy tắc báo ----------

def ly_do_bao(muc, gia, cu):
    """Lý do đáng báo, hoặc chuỗi rỗng. cu là các giá 30 ngày trước lần này."""
    ld = []
    if muc.get("muc_tieu") and gia <= muc["muc_tieu"]:
        ld.append("đạt mục tiêu %s" % tien(muc["muc_tieu"]))
    if cu:
        giua = statistics.median(cu)
        pt = (giua - gia) * 100 / giua
        if pt >= muc.get("giam_pt", GIAM_MAC_DINH):
            ld.append("giảm %d%% so với giá thường thấy %s" % (pt, tien(int(giua))))
    return " và ".join(ld)


def them_gia(db, muc, gia, nguon, ghi_chu="", link=""):
    """Lưu một giá mới, trả về nội dung báo hoặc chuỗi rỗng."""
    luc = time.time()
    tt = trang_thai(db, muc["id"])
    cu = [r[0] for r in db.execute("SELECT gia FROM gia WHERE id=? AND luc>?", (muc["id"], luc - 30 * 86400))]
    db.execute("INSERT INTO gia VALUES(?,?,?,?,?)", (muc["id"], luc, gia, nguon, ghi_chu))
    ld = ly_do_bao(muc, gia, cu)
    # Không báo lại cùng một đợt giảm, trừ khi giá xuống thấp hơn lần đã báo.
    bao = bool(ld) and (tt["da_bao"] is None or gia < tt["da_bao"])
    db.execute("UPDATE trang_thai SET da_bao=? WHERE id=?",
               (gia if bao else (tt["da_bao"] if ld else None), muc["id"]))
    if not bao:
        return ""
    dong = ["🔥 %s%s: %s" % ("[MẪU] " if muc.get("mau") else "", muc["ten"], tien(gia)), "Lý do: %s." % ld]
    if ghi_chu:
        dong.append(ghi_chu + ".")
    if link or muc.get("link"):
        dong.append(link or muc["link"])
    return "\n".join(dong)


def het_han(muc):
    """Chuyến đã qua ngày đi. Ngày dạng tháng thì hết hạn khi sang tháng sau."""
    n = muc.get("ngay")
    return bool(n) and n < date.today().isoformat()[:len(n)]


def can_ghi_tay(muc):
    if muc["loai"] == "thu_cong":
        return True
    if muc["loai"] != "shopee":
        return False
    try:
        ng.lay_khoa("SHOPEE_AFF_APP_ID")
        ng.lay_khoa("SHOPEE_AFF_SECRET")
        return False
    except ng.ThieuKhoa:
        return True
    except ng.LoiNguon:
        return False


# ---------- Lệnh ----------

def lenh_kiem_tra(a):
    ds = [m for m in doc_ds() if not m.get("tat") and not het_han(m)]
    if a.id:
        ds = [tim(ds, a.id)]
    db, tin, nhac = mo_db(), [], []
    for m in ds:
        tt, luc = trang_thai(db, m["id"]), time.time()
        if can_ghi_tay(m):
            cuoi = db.execute("SELECT max(luc) FROM gia WHERE id=?", (m["id"],)).fetchone()[0] or 0
            cho = m.get("nhac_ngay", NHAC_MAC_DINH) * 86400
            if cho and not m.get("mau") and luc - max(cuoi, tt["nhac_luc"]) >= cho:
                nhac.append("- %s%s (mã %s) %s" % (
                    "[MẪU] " if m.get("mau") else "", m["ten"], m["id"], m.get("link", "")))
                db.execute("UPDATE trang_thai SET nhac_luc=? WHERE id=?", (luc, m["id"]))
                db.commit()
            continue
        loai = m["loai"]
        if loai not in ng.NGUON:
            raise SystemExit("Mục %s có loại lạ: %s" % (m["id"], loai))
        gio = max(CHU_KY_TOI_THIEU[loai], 0 if a.ngay else m.get("chu_ky_gio", CHU_KY_MAC_DINH[loai]))
        if a.ngay and loai != "trang":
            gio = 0
        if luc - tt["thu_luc"] < gio * 3600 - 300:   # chừa 5 phút lệch lịch
            continue
        db.execute("UPDATE trang_thai SET thu_luc=? WHERE id=?", (luc, m["id"]))
        db.commit()
        try:
            kq = ng.NGUON[loai](m)
        except ng.LoiNguon as e:
            lan = tt["loi"] + 1
            db.execute("UPDATE trang_thai SET loi=?, loi_cuoi=? WHERE id=?", (lan, str(e), m["id"]))
            print("%s: %s" % (m["id"], e), file=sys.stderr)
            if lan == LOI_LIEN_TIEP and not m.get("mau"):   # mục mẫu không làm phiền bằng lời nhắc hay lỗi
                tin.append("⚠️ %s: chưa lấy được giá %d lần liền. %s." % (m["ten"], lan, e))
        else:
            db.execute("UPDATE trang_thai SET loi=0, loi_cuoi=NULL WHERE id=?", (m["id"],))
            b = them_gia(db, m, kq["gia"], loai, kq["ghi_chu"], kq["link"])
            if b:
                tin.append(b)
        db.commit()
    if nhac:
        tin.append("📝 Đến lúc xem giá các mục cần ghi tay:\n%s\nXem xong, nhắn mã và giá để lưu." % "\n".join(nhac))
    if tin:
        print("\n\n".join(tin))


def lenh_them(a):
    ds = doc_ds()
    if any(m["id"] == a.id for m in ds):
        raise SystemExit("Mã '%s' đã có" % a.id)
    m = {"id": a.id, "loai": a.loai, "ten": a.ten, "muc_tieu": a.muc_tieu}
    if a.loai == "may_bay":
        if not (a.di and a.den and a.ngay):
            raise SystemExit("Vé máy bay cần --di, --den và --ngay")
        if a.ngay_ve and (len(a.ngay_ve) != len(a.ngay) or a.ngay_ve < a.ngay):
            raise SystemExit("--ngay-ve phải cùng dạng với --ngay và không sớm hơn")
        m.update(di=a.di, den=a.den)
    elif a.loai != "thu_cong" and not a.link:
        raise SystemExit("Loại %s cần --link" % a.loai)
    try:
        if a.loai == "shopee":
            ng.tach_link_shopee(a.link)
        elif a.loai == "trang":
            ng.kiem_tra_trang(a.link)
    except ng.LoiNguon as e:
        raise SystemExit(str(e))
    for k in ("ngay", "ngay_ve", "link", "giam_pt", "chu_ky_gio", "nhac_ngay"):
        if getattr(a, k) is not None:
            m[k] = getattr(a, k)
    if a.bay_thang:
        m["bay_thang"] = True
    if het_han(m):
        raise SystemExit("Ngày đi đã qua")
    ds.append(m)
    ghi_ds(ds)
    print("Đã thêm %s, báo khi giá từ %s trở xuống." % (m["ten"], tien(a.muc_tieu)))
    if can_ghi_tay(m):
        print("Mục này cần ghi giá bằng tay: sansale.py ghi %s <giá>" % a.id)


def lenh_ghi(a):
    m = tim(doc_ds(), a.id)
    db = mo_db()
    b = them_gia(db, m, a.gia, "thu_cong", a.ghi_chu or "")
    db.commit()
    print("Đã lưu %s: %s." % (m["ten"], tien(a.gia)))
    if b:
        print(b)


def lenh_muc_tieu(a):
    ds = doc_ds()
    m = tim(ds, a.id)
    m["muc_tieu"] = a.gia
    ghi_ds(ds)
    db = mo_db()
    trang_thai(db, a.id)
    db.execute("UPDATE trang_thai SET da_bao=NULL WHERE id=?", (a.id,))
    db.commit()
    print("Mục tiêu mới của %s: %s." % (m["ten"], tien(a.gia)))


def lenh_xoa(a):
    ds = doc_ds()
    m = tim(ds, a.id)
    ds.remove(m)
    ghi_ds(ds)
    print("Đã bỏ theo dõi %s. Lịch sử giá vẫn được giữ." % m["ten"])


def lenh_ds(a):
    ds, db = doc_ds(), mo_db()
    if not ds:
        print("Chưa theo dõi mục nào.")
    for m in ds:
        r = db.execute("SELECT gia, luc FROM gia WHERE id=? ORDER BY luc DESC LIMIT 1", (m["id"],)).fetchone()
        tt = trang_thai(db, m["id"])
        gia = "%s lúc %s" % (tien(r["gia"]), gio_vn(r["luc"])) if r else "chưa có giá"
        phu = [s for s in ("mẫu" if m.get("mau") else "", "đã tắt" if m.get("tat") else "",
                           "đã qua ngày đi" if het_han(m) else "", "ghi tay" if can_ghi_tay(m) else "",
                           "lỗi: " + tt["loi_cuoi"] if tt["loi_cuoi"] else "") if s]
        print("%s | %s | %s | mục tiêu %s%s" % (
            m["id"], m["ten"], gia, tien(m["muc_tieu"]), " | " + ", ".join(phu) if phu else ""))


def gio_vn(luc):
    return datetime.fromtimestamp(luc).strftime("%H:%M %d/%m/%Y")


def lenh_lich_su(a):
    db = mo_db()
    rs = db.execute("SELECT * FROM gia WHERE id=? ORDER BY luc DESC LIMIT ?", (a.id, a.so_dong)).fetchall()
    if not rs:
        raise SystemExit("Mục '%s' chưa có lịch sử giá" % a.id)
    tk = db.execute("SELECT min(gia), max(gia), count(*) FROM gia WHERE id=?", (a.id,)).fetchone()
    print("%d lần ghi, thấp nhất %s, cao nhất %s" % (tk[2], tien(tk[0]), tien(tk[1])))
    for r in rs:
        print("%s  %s  (%s)" % (gio_vn(r["luc"]), tien(r["gia"]), r["nguon"]))


def lenh_xem(a):
    """Đọc giá ngay ở vài trang cho phép, không lưu gì. In JSON theo đúng thứ tự link."""
    kq = []
    for link in a.link:
        try:
            kq.append(ng.lay_trang({"link": link}))
        except ng.LoiNguon as e:
            kq.append({"loi": str(e)})
    print(json.dumps(kq, ensure_ascii=False))


def lenh_xem_bay(a):
    """Giá lưu sẵn của một chặng bay, không lưu gì. In JSON; chưa có khóa thì in {"thieu_khoa": true}."""
    try:
        print(json.dumps(ng.lay_may_bay({"di": a.di, "den": a.den, "ngay": a.ngay}), ensure_ascii=False))
    except ng.ThieuKhoa:
        print('{"thieu_khoa": true}')
    except ng.LoiNguon as e:
        print(json.dumps({"loi": str(e)}, ensure_ascii=False))


def lenh_nguon(a):
    for ten, khoa in (("Vé máy bay (Aviasales)", ["TRAVELPAYOUTS_TOKEN"]),
                      ("Shopee (Affiliate API)", ["SHOPEE_AFF_APP_ID", "SHOPEE_AFF_SECRET"])):
        try:
            for k in khoa:
                ng.lay_khoa(k)
            print(ten + ": đã có khóa")
        except ng.LoiNguon as e:
            print("%s: %s" % (ten, e))
    print("Trang đọc tự động: " + ", ".join(sorted(ng.TRANG_CHO_PHEP)) + ", không cần khóa")


def tao_lenh():
    p = argparse.ArgumentParser(description="Săn sale vé xe, vé máy bay, Shopee. Chỉ báo giá, không mua.")
    s = p.add_subparsers(dest="lenh", required=True)
    c = s.add_parser("kiem-tra", help="lấy giá các mục đến hạn (dùng cho lịch chạy)")
    c.add_argument("--id")
    c.add_argument("--ngay", action="store_true", help="không chờ đến hạn (trang web vẫn cách ít nhất 12 giờ)")
    c.set_defaults(f=lenh_kiem_tra)
    c = s.add_parser("them", help="thêm mục theo dõi")
    c.add_argument("loai", choices=["may_bay", "shopee", "trang", "thu_cong"])
    c.add_argument("id", help="mã ngắn, ví dụ sgn-han-tet")
    c.add_argument("--ten", required=True)
    c.add_argument("--muc-tieu", required=True, type=doc_tien)
    c.add_argument("--link")
    c.add_argument("--di", type=doc_san_bay)
    c.add_argument("--den", type=doc_san_bay)
    c.add_argument("--ngay", type=doc_ngay)
    c.add_argument("--ngay-ve", type=doc_ngay)
    c.add_argument("--bay-thang", action="store_true")
    c.add_argument("--giam-pt", type=int, help="báo khi giảm từng này %%, mặc định 10")
    c.add_argument("--chu-ky-gio", type=int)
    c.add_argument("--nhac-ngay", type=int, help="nhắc xem giá mục ghi tay mỗi N ngày, 0 là không nhắc")
    c.set_defaults(f=lenh_them)
    c = s.add_parser("ghi", help="lưu giá xem bằng mắt")
    c.add_argument("id")
    c.add_argument("gia", type=doc_tien)
    c.add_argument("--ghi-chu")
    c.set_defaults(f=lenh_ghi)
    c = s.add_parser("muc-tieu", help="đổi giá mục tiêu")
    c.add_argument("id")
    c.add_argument("gia", type=doc_tien)
    c.set_defaults(f=lenh_muc_tieu)
    c = s.add_parser("xoa", help="bỏ theo dõi")
    c.add_argument("id")
    c.set_defaults(f=lenh_xoa)
    c = s.add_parser("xem", help="đọc giá ngay ở trang cho phép, không lưu")
    c.add_argument("link", nargs="+")
    c.set_defaults(f=lenh_xem)
    c = s.add_parser("xem-bay", help="xem giá lưu sẵn của một chặng bay, không lưu")
    c.add_argument("di", type=doc_san_bay)
    c.add_argument("den", type=doc_san_bay)
    c.add_argument("ngay", type=doc_ngay)
    c.set_defaults(f=lenh_xem_bay)
    c = s.add_parser("tien", help="đọc một số tiền, ví dụ 1tr2, in ra số đồng")
    c.add_argument("gia", type=doc_tien)
    c.set_defaults(f=lambda a: print(a.gia))
    s.add_parser("ds", help="xem danh sách").set_defaults(f=lenh_ds)
    c = s.add_parser("lich-su", help="xem lịch sử giá")
    c.add_argument("id")
    c.add_argument("--so-dong", type=int, default=20)
    c.set_defaults(f=lenh_lich_su)
    s.add_parser("nguon", help="xem khóa API nào đã có").set_defaults(f=lenh_nguon)
    return p


if __name__ == "__main__":
    a = tao_lenh().parse_args()
    a.f(a)
