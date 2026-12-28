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
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from .paths import ROOT
from .store import fold

SKILLS = ROOT / ".claude" / "skills"
JOBS = SKILLS / "tim-viec"
DEALS = SKILLS / "san-sale"
WIDE = "tim-rong"  # ô "Tìm rộng trên mạng", cùng tên với tim_viec.py
MARKS = ("saved", "applied", "hidden", "")
STAGES = {"applied": "Lịch hẹn", "test": "Bài kiểm tra", "interview": "Phỏng vấn", "offer": "Trao đổi offer", "closed": ""}
REMIND_HOURS = (1, 24)  # nhắc trước lịch hẹn bao lâu, từ gần tới xa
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
    for old, rows in ((True, [m["job"] for m in marked.values() if m["mark"] != "hidden" and not m["job"].get("tay")]), (False, latest.get("tin") or [])):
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
    with store.lock:
        kept, job = marks(store), _found(store, link, folder)
        if job is None and link not in kept:
            raise FindError("Không còn tin này.")
        if kept.get(link, {}).get("mark") == "applied":
            if mark == "applied":
                return
            raise FindError("Tin này đang ở mục Ứng tuyển. Hãy bỏ nó ở đó trước.")
        if mark:
            kept[link] = {"mark": mark, "job": job or kept[link]["job"]}
            if mark == "applied":
                today = date.today().isoformat()
                kept[link]["apply"] = {"stage": "applied", "day": today, "log": [[today, "applied"]]}
        else:
            kept.pop(link, None)
        store.set("job_marks", json.dumps(kept, ensure_ascii=False))


def _found(store, link, folder):
    """Tin đang có trong danh sách việc làm, bỏ các trường chỉ dùng để hiện."""
    job = next((j for j in jobs(store, folder)["items"] if j["link"] == link), None)
    return job and {k: v for k, v in job.items() if k not in ("cu", "dau", "noi", "trang")}


def applications(store):
    """Các tin đã nộp: có lịch hẹn sắp tới đứng đầu, rồi tới tin mới nộp; tin đã kết thúc nằm cuối."""
    items, today = [], date.today().isoformat()
    for key, kept in marks(store).items():
        if kept["mark"] != "applied":
            continue
        job, apply = kept["job"], kept.get("apply") or {}  # tin đánh dấu từ bản cũ chưa có phần apply
        items.append({"id": key, "title": job.get("tieu_de") or "", "company": job.get("cong_ty") or "",
                      "place": job.get("dia_diem") or "", "link": _link(job.get("link")), "manual": bool(job.get("tay")),
                      "stage": apply.get("stage", "applied"), "day": apply.get("day") or "", "next": apply.get("next") or "",
                      "note": apply.get("note") or "", "log": apply.get("log") or []})
    items.sort(key=lambda a: a["day"], reverse=True)
    items.sort(key=lambda a: (a["stage"] == "closed", a["next"] if a["next"] >= today else "~"))
    return {"items": items}


def _when(value, pattern, message):
    if value:
        try:
            if not re.fullmatch(pattern, value):
                raise ValueError
            datetime.fromisoformat(value)
        except ValueError:
            raise FindError(message)
    return value


def _lead(when, now):
    """Mốc nhắc gần nhất đã tới của một lịch hẹn, hoặc None nếu chưa tới mốc nào hay hẹn đã qua."""
    left = datetime.fromisoformat(when) - now if when else timedelta(0)
    return next((h for h in REMIND_HOURS if timedelta(0) < left <= timedelta(hours=h)), None)


def due_reminders(store, now=None):
    """Lời nhắc cần gửi lúc này: (mã tin, lời nhắc, có phải gửi lại qua Telegram không).

    Mỗi mốc chỉ trả về một lần, kể cả khi Aura khởi động lại, trừ khi retry_reminder báo là chưa gửi được.
    """
    now, due = now or datetime.now(), []
    with store.lock:
        kept = marks(store)
        for key, item in kept.items():
            apply = item.get("apply") or {}
            if item["mark"] != "applied" or apply.get("stage") == "closed":
                continue
            lead = _lead(apply.get("next"), now)
            new = lead is not None and lead < (apply.get("reminded") or 999)
            if lead is None or not (new or apply.get("retry")):
                continue
            apply.pop("retry", None)
            apply["reminded"] = lead
            when, job = datetime.fromisoformat(apply["next"]), item["job"]
            day = "hôm nay" if when.date() == now.date() else "ngày mai"
            name = ", ".join(x for x in (job.get("tieu_de"), job.get("cong_ty")) if x)
            due.append((key, f"{STAGES[apply.get('stage', 'applied')]} lúc {when:%H:%M} {day} ({when:%d/%m}): {name}", not new))
        if due:
            store.set("job_marks", json.dumps(kept, ensure_ascii=False))
    return due


def retry_reminder(store, key):
    with store.lock:
        kept = marks(store)
        if kept.get(key, {}).get("apply"):
            kept[key]["apply"]["retry"] = True
            store.set("job_marks", json.dumps(kept, ensure_ascii=False))


def change_application(store, body, folder=JOBS):
    """Thêm, sửa hay bỏ một tin đã nộp. Khi sửa, trường nào không gửi lên thì giữ nguyên."""
    fields = {k: body[k].strip() for k in ("title", "company", "link", "stage", "day", "next", "note") if isinstance(body.get(k), str)}
    key, action = body.get("id"), body.get("action")
    with store.lock:
        kept = marks(store)
        if action in ("save", "remove") and (not isinstance(key, str) or kept.get(key, {}).get("mark") != "applied"):
            raise FindError("Không còn tin này trong mục Ứng tuyển.")
        if action == "remove":
            kept.pop(key)
        elif action in ("add", "save"):
            if any(len(v) > (4000 if k == "note" else 1000) for k, v in fields.items()):
                raise FindError("Nội dung quá dài.")
            if fields.get("stage", "applied") not in STAGES:
                raise FindError("Trạng thái không hợp lệ.")
            _when(fields.get("day"), r"\d{4}-\d\d-\d\d", "Ngày nộp không hợp lệ.")
            _when(fields.get("next"), r"\d{4}-\d\d-\d\dT\d\d:\d\d", "Lịch hẹn không hợp lệ.")
            if fields.get("link") and not _link(fields["link"]):
                raise FindError("Link phải bắt đầu bằng http:// hoặc https://.")
            if action == "add":
                link = fields.get("link", "")
                if any(k["mark"] == "applied" and link and link in (i, k["job"].get("link")) for i, k in kept.items()):
                    raise FindError("Tin này đã có trong mục Ứng tuyển.")
                key = link or f"tay-{uuid.uuid4().hex}"
                job = _found(store, link, folder) or kept.get(key, {}).get("job") or {"tay": True, "link": link}
                kept[key] = {"mark": "applied", "job": job, "apply": {}}
            job, apply = kept[key]["job"], kept[key].setdefault("apply", {})
            if job.get("tay"):  # tin Aura tìm được thì giữ nguyên tên, công ty và link gốc
                job.update({name: fields[k] for k, name in (("title", "tieu_de"), ("company", "cong_ty"), ("link", "link")) if k in fields})
                if not job.get("tieu_de"):
                    raise FindError("Hãy ghi tên vị trí.")
            stage = fields.get("stage") or apply.get("stage", "applied")
            if action == "add" or stage != apply.get("stage", "applied"):
                apply.setdefault("log", []).append([date.today().isoformat(), stage])
            if fields.get("next", "") != apply.get("next", "") and "next" in fields:
                # Mốc đã qua lúc đặt hẹn thì coi như nhắc rồi: vừa nhập xong không cần báo lại ngay.
                apply.pop("retry", None)
                apply["reminded"] = _lead(fields["next"], datetime.now())
            apply.update({k: fields[k] for k in ("day", "next", "note") if k in fields}, stage=stage)
        else:
            raise FindError("Yêu cầu không hợp lệ.")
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
            "id": w["id"], "type": "shop" if w["loai"] == "trang" and "vexere.com/" not in str(w.get("link")) else w["loai"], "name": w.get("ten", w["id"]), "target": w.get("muc_tieu"),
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
    run_deal(argv, folder)


def run_deal(argv, folder=DEALS, timeout=30):
    """Chạy script săn giá, trả về phần nó in ra."""
    env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "LANG") if k in os.environ}
    try:
        done = subprocess.run([sys.executable, str(folder / "scripts" / "sansale.py"), *argv], cwd=str(ROOT), timeout=timeout,
                              stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                              env={**env, "PYTHONIOENCODING": "utf-8", "SANSALE_DATA": str(folder / "du-lieu")})
    except (OSError, subprocess.TimeoutExpired):
        raise FindError("Công cụ săn giá không chạy được.")
    if done.returncode:
        last = (done.stderr.strip().splitlines() or ["Không lưu được."])[-1]
        raise FindError(re.sub(r"^.*?error: (argument [^:]+: )?", "", last)[:300])
    return done.stdout
