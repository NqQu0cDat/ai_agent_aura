"""Việc làm và mục săn giá để hiện trong app: đọc kết quả của hai skill, và ghi dấu của người dùng.

Chỉ đọc tệp kết quả nên mở xem không tốn hạn mức. Nội dung tin là dữ liệu từ web: app chỉ hiện dạng chữ.
"""
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import time
import uuid
from contextlib import closing
from datetime import date
from urllib.parse import urlparse

from .paths import ROOT
from .store import fold

SKILLS = ROOT / ".claude" / "skills"
JOBS = SKILLS / "tim-viec"
DEALS = SKILLS / "san-sale"
WIDE = "tim-rong"  # ô "Tìm rộng trên mạng", cùng tên với tim_viec.py
MARKS = ("saved", "applied", "hidden", "")
DAY = 86400


class FindError(Exception):
    """Lỗi có thông điệp hiển thị được cho người dùng."""


def _load(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def _link(url):
    try:
        parts = urlparse(str(url or ""))
        return str(url) if parts.scheme in ("http", "https") and parts.hostname else ""
    except ValueError:
        return ""


CITIES = {"Hồ Chí Minh": r"ho chi minh|hcm|sai gon", "Hà Nội": r"ha noi|hanoi", "Đà Nẵng": r"da nang|danang"}


def cities(place):
    """Tên thành phố để lọc: "TP.HCM (Tân Bình)" và "Hồ Chí Minh" là một nơi; một tin có thể ở nhiều nơi."""
    text = fold(place)
    return [name for name, pattern in CITIES.items() if re.search(pattern, text)] or ([place] if place else [])


def marks(store):
    return json.loads(store.get("job_marks") or "{}")


def jobs(store, folder=JOBS):
    """Tin của lần tìm gần nhất, cộng các tin đã lưu hay đã nộp từ những lần trước."""
    latest = _load(folder / "ket-qua" / "moi-nhat.json", {})
    profile = _load(folder / "ho-so.json", {})
    marked, found = marks(store), {}
    for old, rows in ((True, [m["job"] for m in marked.values() if m["mark"] != "hidden"]), (False, latest.get("tin") or [])):
        for job in rows:
            if isinstance(job, dict) and _link(job.get("link")):
                found[job["link"]] = {**job, "cu": old, "dau": marked.get(job["link"], {}).get("mark", ""),
                                      "noi": cities(job.get("dia_diem")),
                                      "trang": urlparse(job["link"]).hostname.replace("www.", "")}
    return {"date": latest.get("ngay"), "sites": sites(folder), "wide": wide_search(folder), "wanted": profile.get("vi_tri") or [], "blocked": [str(b) for b in latest.get("bi_chan") or []], "missing": profile.get("con_thieu") or [],
            "items": sorted(found.values(), key=lambda j: (j["cu"], -(j.get("diem") or 0)))}


def sites(folder=JOBS):
    """Các trang tuyển dụng được phép, trang nào đang được chọn và lần gần nhất có đọc được không."""
    profile = _load(folder / "ho-so.json", {})
    allowed = profile.get("trang_web") or []
    saved = _load(folder / "ket-qua" / "chon-trang.json", [])
    chosen = [s for s in allowed if s in saved]
    if not chosen and WIDE not in saved:
        chosen = profile.get("trang_tich_san") or allowed
    known = _load(folder / "ket-qua" / "tinh-trang.json", {})
    blocked = profile.get("trang_hay_chan") or []  # dùng khi chưa có ghi nhận nào trên máy này
    return [{"name": s, "on": s in chosen, "readable": known[s]["doc_duoc"] if s in known else False if s in blocked else None,
             "date": known.get(s, {}).get("ngay")} for s in allowed]


def wide_search(folder=JOBS):
    return WIDE in _load(folder / "ket-qua" / "chon-trang.json", [])


def choose_sites(names, folder=JOBS):
    allowed = [s["name"] for s in sites(folder)] + [WIDE]
    if not isinstance(names, list) or not names or any(n not in allowed for n in names):
        raise FindError("Hãy chọn ít nhất một trang trong danh sách.")
    target = folder / "ket-qua" / "chon-trang.json"
    target.parent.mkdir(exist_ok=True)
    draft = target.with_suffix(".tam")
    draft.write_text(json.dumps([s for s in allowed if s in names]), "utf-8")
    os.replace(draft, target)


def mark_job(store, link, mark, folder=JOBS):
    if mark not in MARKS:
        raise FindError("Dấu không hợp lệ.")
    job = next((j for j in jobs(store, folder)["items"] if j["link"] == link), None)
    kept = marks(store)
    if job is None and link not in kept:
        raise FindError("Không còn tin này.")
    if mark:
        kept[link] = {"mark": mark, "job": {k: v for k, v in (job or kept[link]["job"]).items() if k not in ("cu", "dau", "noi", "trang")}}
    else:
        kept.pop(link, None)
    store.set("job_marks", json.dumps(kept, ensure_ascii=False))


def deals(folder=DEALS):
    data = folder / "du-lieu"
    watched = _load(data / "theo-doi.json", None)
    if watched is None:
        watched = _load(folder / "mau" / "theo-doi.json", [])
    prices, errors = {}, {}
    if (data / "lich-su.db").exists():
        try:
            with closing(sqlite3.connect(f"{(data / 'lich-su.db').as_uri()}?mode=ro", uri=True, timeout=5)) as db:
                for key, ts, price, note in db.execute("SELECT id, luc, gia, ghi_chu FROM gia WHERE luc>? ORDER BY luc",
                                                       (time.time() - 90 * DAY,)):
                    prices.setdefault(key, []).append((ts, price, note))
                errors = dict(db.execute("SELECT id, loi_cuoi FROM trang_thai WHERE loi_cuoi IS NOT NULL"))
        except sqlite3.Error:
            pass  # công cụ đang tạo tệp; lần đọc sau sẽ có
    items = []
    for w in watched:
        rows = prices.get(w["id"], [])
        price = rows[-1][1] if rows else None
        before = [p for ts, p, _note in rows[:-1] if ts > time.time() - 30 * DAY]
        usual = int(statistics.median(before)) if before else None
        day = w.get("ngay")
        items.append({
            "id": w["id"], "type": w["loai"], "name": w.get("ten", w["id"]), "target": w.get("muc_tieu"),
            "link": _link(w.get("link")), "sample": bool(w.get("mau")), "off": bool(w.get("tat")), "day": day,
            "expired": bool(day) and day < date.today().isoformat()[:len(day)],
            "price": price, "at": rows[-1][0] if rows else None, "note": rows[-1][2] if rows else "",
            "usual": usual, "low": min(p for _t, p, _n in rows) if rows else None,
            "drop": round((usual - price) * 100 / usual) if usual and price < usual else 0,
            "hit": bool(price and w.get("muc_tieu") and price <= w["muc_tieu"]),
            "history": [[ts, p] for ts, p, _note in rows[-40:]], "error": errors.get(w["id"])})
    items.sort(key=lambda d: (d["expired"], not d["hit"], -d["drop"], d["price"] is None))
    return {"items": items}


def change_deal(body, folder=DEALS):
    """Thêm, bỏ hay ghi giá bằng chính script của skill, nên dùng chung mọi kiểm tra của nó."""
    def text(key):
        value = body.get(key)
        return value.strip()[:500] if isinstance(value, str) else ""

    action, key = body.get("action"), text("id")
    if action == "add":
        # Người dùng chỉ thấy tên; mã do Aura đặt.
        argv = ["them", text("type"), f"m{uuid.uuid4().hex[:8]}", f"--ten={text('name')}", f"--muc-tieu={text('price')}"]
        if not text("name"):
            raise FindError("Hãy đặt tên cho mục này.")
        argv += [f"--{flag}={text(name)}" for flag, name in (("link", "link"), ("di", "from"), ("den", "to"), ("ngay", "day"))
                 if text(name)]
    elif action in ("price", "remove") and re.fullmatch(r"[A-Za-z0-9_][\w-]*", key):
        argv = ["ghi", key, text("price") or "0"] if action == "price" else ["xoa", key]
        if argv[-1].startswith("-"):
            raise FindError("Giá không hợp lệ.")
    else:
        raise FindError("Yêu cầu không hợp lệ.")
    env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "LANG") if k in os.environ}
    try:
        done = subprocess.run([sys.executable, str(folder / "scripts" / "sansale.py"), *argv], cwd=str(ROOT), timeout=30,
                              stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                              env={**env, "PYTHONIOENCODING": "utf-8", "SANSALE_DATA": str(folder / "du-lieu")})
    except (OSError, subprocess.TimeoutExpired):
        raise FindError("Công cụ săn giá không chạy được.")
    if done.returncode:
        last = (done.stderr.strip().splitlines() or ["Không lưu được."])[-1]
        raise FindError(re.sub(r"^.*?error: (argument [^:]+: )?", "", last)[:300])
