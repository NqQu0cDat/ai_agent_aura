"""Gửi thông báo tới macOS và Telegram."""
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("aura")
MAC_SCRIPT = ("on run argv\n"
              "display notification (item 2 of argv) with title (item 1 of argv)\n"
              "end run")


def notify_mac(title, text):
    """Nội dung đi qua tham số, không ghép vào mã AppleScript."""
    if not shutil.which("osascript"):
        log.info("Không có osascript, bỏ qua thông báo macOS: %s", title)
        return False
    try:
        done = subprocess.run(["osascript", "-e", MAC_SCRIPT, title, text[:230]],
                              capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        log.warning("Thông báo macOS quá thời gian chờ")
        return False
    if done.returncode:
        log.warning("Thông báo macOS lỗi: %s", done.stderr.strip())
    return done.returncode == 0


def ssl_context():
    context = ssl.create_default_context()
    # Python tải từ python.org có thể chưa có chứng chỉ gốc; macOS có sẵn tệp này.
    if not context.cert_store_stats().get("x509_ca") and os.path.exists("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


class TelegramError(Exception):
    def __init__(self, text, code=None, retry_after=None):
        super().__init__(text)
        self.code = code
        self.retry_after = retry_after


class Telegram:
    def __init__(self, token, chat_id=None, base="https://api.telegram.org"):
        self.token, self.chat_id, self.base = token, chat_id, base
        self.context = ssl_context()

    def call(self, method, http_timeout=30, **params):
        request = urllib.request.Request(
            f"{self.base}/bot{self.token}/{method}", data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"})
        # URL chứa token nên không đưa ngoại lệ gốc vào nhật ký.
        try:
            with urllib.request.urlopen(request, timeout=http_timeout, context=self.context) as response:
                return json.load(response)["result"]
        except urllib.error.HTTPError as e:
            try:
                body = json.load(e)
            except ValueError:
                body = {}
            raise TelegramError(f"Telegram HTTP {e.code}: {body.get('description', '')}", e.code,
                                (body.get("parameters") or {}).get("retry_after")) from None
        except (OSError, ValueError, KeyError) as e:
            raise TelegramError(f"Không kết nối được Telegram ({type(e).__name__})") from None

    def download(self, file_id, limit):
        """Tải một tệp người dùng gửi cho bot. Địa chỉ tải cũng chứa token nên không đưa vào lỗi."""
        path = self.call("getFile", file_id=file_id).get("file_path") or ""
        try:
            with urllib.request.urlopen(f"{self.base}/file/bot{self.token}/{urllib.parse.quote(path)}", timeout=60,
                                        context=self.context) as response:
                data = response.read(limit + 1)
        except (OSError, ValueError) as e:
            raise TelegramError(f"Không tải được tệp từ Telegram ({type(e).__name__})") from None
        if len(data) > limit:
            raise TelegramError("Tệp quá lớn")
        return data

    def send(self, text):
        for part in split_text(text):
            self.call("sendMessage", chat_id=self.chat_id, text=part, disable_web_page_preview=True)


def plain(text):
    """Bỏ các dấu Markdown hay gặp vì Telegram hiện chúng nguyên văn. Giữ nguyên khối mã và link."""
    parts = re.split(r"(```.*?(?:```|\Z))", text, flags=re.S)
    for i in range(0, len(parts), 2):
        part = re.sub(r"^#{1,6} +", "", parts[i], flags=re.M)
        part = re.sub(r"\*\*(\S(?:[^\n]*?\S)?)\*\*", r"\1", part)
        parts[i] = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r"\1: \2", part)
    return "".join(parts)


def split_text(text, limit=2000):
    """Telegram giới hạn 4096 đơn vị UTF-16; 2000 ký tự luôn nằm trong giới hạn."""
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", limit // 2, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts + [text] if text else parts
