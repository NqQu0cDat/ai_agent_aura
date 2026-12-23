"""Ảnh người dùng gửi kèm tin nhắn: kiểm tra, lưu trong data/anh và đọc lại.

Ảnh đi thẳng vào nội dung tin nhắn cho Claude, nên Claude không cần quyền đọc thư mục data/.
"""
import base64
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from .paths import DATA

FOLDER = DATA / "anh"
MAX_COUNT = 5
MAX_BYTES = 7_000_000  # Anthropic nhận tối đa 10 MB mỗi ảnh sau khi mã hóa base64
TYPES = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp"}
NAME = re.compile(r"[0-9a-f]{32}\.(jpg|png|gif|webp)")


class ImageError(Exception):
    """Lỗi có thông điệp hiển thị được cho người dùng."""


def kind(data):
    """Loại ảnh theo nội dung thật, không tin tên tệp."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save(items):
    """Lưu một loạt ảnh, hoặc không lưu ảnh nào nếu có ảnh hỏng. Trả về tên tệp."""
    if len(items) > MAX_COUNT:
        raise ImageError(f"Mỗi tin gửi tối đa {MAX_COUNT} ảnh.")
    if any(len(data) > MAX_BYTES for data in items):
        raise ImageError("Ảnh nặng quá 7 MB, hãy thu nhỏ rồi gửi lại.")
    if not all(kind(data) for data in items):
        raise ImageError("Aura chỉ đọc được ảnh JPG, PNG, GIF và WebP.")
    FOLDER.mkdir(parents=True, exist_ok=True, mode=0o700)
    names = []
    for data in items:
        names.append(f"{secrets.token_hex(16)}.{kind(data)}")
        with open(os.open(FOLDER / names[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
    return names


def decode(items):
    """Ảnh base64 từ app."""
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        raise ImageError("Ảnh không hợp lệ.")
    try:
        return [base64.b64decode(i, validate=True) for i in items]
    except ValueError:
        raise ImageError("Ảnh không hợp lệ.")


def path(name):
    return FOLDER / name if NAME.fullmatch(name) else None


def blocks(names):
    """Ảnh ở dạng khối nội dung của tin nhắn. Ảnh không còn trên máy thì bỏ qua."""
    found = []
    for name in names:
        try:
            data = path(name).read_bytes()
        except (OSError, AttributeError):
            continue
        found.append({"type": "image", "source": {"type": "base64", "media_type": TYPES[name.rsplit(".", 1)[1]],
                                                  "data": base64.b64encode(data).decode()}})
    return found


def delete(names):
    for name in names:
        if path(name) and path(name).exists():
            path(name).unlink()


def shrink(data):
    """Ảnh gửi dạng tệp trên Telegram có thể rất lớn hoặc là HEIC: nhờ `sips` có sẵn của macOS đổi sang JPG."""
    if not shutil.which("sips"):
        return data
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder, "goc"), Path(folder, "moi.jpg")
        source.write_bytes(data)
        try:
            subprocess.run(["sips", "-Z", "2000", "-s", "format", "jpeg", str(source), "--out", str(target)],
                           capture_output=True, timeout=60)
            return target.read_bytes()
        except (OSError, subprocess.TimeoutExpired):
            return data
