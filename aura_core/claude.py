"""Gọi Claude Code bằng đăng nhập gói Pro và chặn mọi đường dẫn tới tính phí API.

Các lớp chặn:
1. Tiến trình con chỉ nhận một danh sách biến môi trường cho phép, nên ANTHROPIC_API_KEY,
   ANTHROPIC_AUTH_TOKEN, CLAUDE_CODE_USE_BEDROCK... không bao giờ tới được Claude Code.
2. Trước khi chạy, `claude auth status` phải báo authMethod là "claude.ai".
3. Khi chạy, sự kiện init phải báo apiKeySource là "none", nếu không thì dừng ngay.
4. Khi hết hạn mức gói, dừng và nghỉ tới giờ đặt lại, không chuyển sang usage credits.
Không bao giờ dùng --bare: chế độ đó bỏ qua đăng nhập gói Pro và đòi API key.
"""
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime
from urllib.parse import urlparse

from . import images as image_files
from .paths import CLAUDE_SETTINGS, DATA, ROOT

ALLOWED_ENV = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
               "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE",
               "__CF_USER_TEXT_ENCODING")
AUTH_CACHE_SECONDS = 600
# Các phiên bản đang hoạt động, mới nhất trước trong mỗi dòng (kiểm tra 23/12/2026):
# https://platform.claude.com/docs/en/about-claude/model-deprecations
# Không có Fable và biến thể [1m]: với gói Pro chúng tính vào usage credits, và ở chế độ -p
# Claude Code tính tiền mà không hỏi.
MODELS = {
    "claude-opus-5-6": "Mạnh nhất, cho việc khó", "claude-opus-5-5": "", "claude-opus-5": "",
    "claude-opus-4-8": "", "claude-opus-4-7": "", "claude-opus-4-6": "",
    "claude-sonnet-5-6": "Cân bằng, hợp dùng hằng ngày", "claude-sonnet-5-5": "", "claude-sonnet-5": "",
    "claude-sonnet-4-6": "Sắp ngừng với gói Pro",
    "claude-haiku-5-5": "Nhanh nhất, nhẹ hạn mức nhất", "claude-haiku-4-5": "",
}


class ClaudeError(Exception):
    """Lỗi có thông điệp hiển thị được cho người dùng."""


class BillingGuardError(ClaudeError):
    """Claude Code không dùng đăng nhập gói thuê bao."""


class LimitError(ClaudeError):
    """Hết hạn mức của gói hoặc giới hạn riêng của Aura."""


class SessionMissing(ClaudeError):
    pass


class Cancelled(ClaudeError):
    """Người dùng bấm dừng."""


class Turn:
    """Một lượt gọi Claude: chữ đang viết dở, việc đang làm, model thật và cách dừng nó."""

    def __init__(self, conversation=None):
        self.conversation = conversation
        self.text = ""
        self.activity = "Đang chờ tới lượt"
        self.model = None
        self.cancelled = threading.Event()
        self.lock = threading.Lock()
        self.process = None

    def attach(self, process):
        with self.lock:
            self.process = process
        if self.cancelled.is_set():
            self.cancel()

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            process = self.process
        if process:
            threading.Thread(target=stop_process, args=(process,), daemon=True).start()

    def follow(self, event):
        """Cập nhật từ một sự kiện stream-json của cuộc trò chuyện chính (bỏ qua subagent)."""
        if event.get("parent_tool_use_id"):
            return
        if event.get("type") == "stream_event":
            inner = event.get("event") or {}
            delta = inner.get("delta") or {}
            if inner.get("type") == "message_start":
                self.text, self.activity = "", "Đang suy nghĩ"
            elif inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                self.text += str(delta.get("text") or "")
                self.activity = "Đang trả lời"
        elif event.get("type") == "assistant":
            for block in (event.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    self.activity = describe_tool(block.get("name"), block.get("input") or {})


def describe_tool(name, data):
    if name == "WebSearch":
        return f"Đang tìm trên web: {str(data.get('query', ''))[:100]}"
    if name == "WebFetch":
        return f"Đang đọc trang {urlparse(str(data.get('url', ''))).hostname or 'web'}"
    if name in ("Edit", "Write"):
        return "Đang ghi vào ghi chú"
    if name in ("Read", "Glob", "Grep"):
        return "Đang xem tệp"
    return "Đang dùng công cụ"


def find_claude():
    path = os.environ.get("AURA_CLAUDE_BIN") or shutil.which("claude")
    if not path:
        for candidate in ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
            candidate = os.path.expanduser(candidate)
            if os.access(candidate, os.X_OK):
                return candidate
    if not path:
        raise ClaudeError("Không tìm thấy lệnh `claude`. Hãy cài Claude Code rồi chạy lại ./aura doctor.")
    return path


def clean_env(claude_bin):
    env = {k: os.environ[k] for k in ALLOWED_ENV if k in os.environ}
    # Thư mục chứa `claude` đứng đầu: bản cài qua nvm cần `node` nằm cạnh nó.
    env["PATH"] = os.pathsep.join([os.path.dirname(claude_bin), os.path.expanduser("~/.local/bin"),
                                   "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                                   "/usr/sbin", "/sbin"])
    env.setdefault("LANG", "en_US.UTF-8")
    return env


def auth_status(claude_bin=None):
    claude_bin = claude_bin or find_claude()
    try:
        done = subprocess.run([claude_bin, "auth", "status"], env=clean_env(claude_bin), cwd=str(ROOT),
                              capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return json.loads(done.stdout)
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        raise ClaudeError(f"Không đọc được trạng thái đăng nhập của Claude Code ({type(e).__name__}).")


def check_subscription(status):
    if not status.get("loggedIn"):
        raise BillingGuardError("Claude Code chưa đăng nhập. Mở Terminal, chạy `claude auth login` "
                                "và chọn tài khoản có gói Pro.")
    if status.get("authMethod") != "claude.ai" or status.get("apiProvider") != "firstParty":
        raise BillingGuardError(
            f"Đã dừng để tránh tính phí API: Claude Code đang dùng `{status.get('authMethod')}` "
            f"({status.get('apiProvider')}), không phải đăng nhập gói Pro. Chạy `claude auth logout` "
            "rồi `claude auth login`, và xem phần Xử lý lỗi trong HUONG-DAN.md.")


def find_model(text):
    """"opus", "Opus 5.5", "opus-5-5" hay "claude-opus-5-5" thành mã model; không có thì None."""
    key = re.sub(r"[\s._-]+", "-", str(text).strip().lower())
    key = key if key.startswith("claude-") else "claude-" + key
    if key in MODELS:
        return key
    return next((m for m in MODELS if re.fullmatch(re.escape(key) + r"-\d.*", m)), None) \
        if re.fullmatch(r"claude-[a-z]+", key) else None


def check_model(model):
    if model not in ("haiku", "sonnet", "opus") \
            and not re.fullmatch(r"claude-(haiku|sonnet|opus)-[0-9-]+", str(model)):
        raise BillingGuardError(f"Model `{model}` không nằm trong hạn mức gói Pro nên Aura không dùng. "
                                f"Chọn một trong: haiku, sonnet, opus.")
    return model


def limit_fetch(tools, text):
    """Đổi quyền WebFetch chung thành chỉ những tên miền có link trong `text`.

    Claude đọc được notes/. Nếu nó mở được mọi trang thì một trang độc hại có thể dụ nó nhét ghi chú
    vào địa chỉ của trang khác. Tìm kiếm web vẫn dùng được bình thường.
    """
    hosts = []
    for url in re.findall(r"https?://[^\s<>\"'\])]+", text, re.I):
        try:
            host = urlparse(url).hostname or ""
        except ValueError:
            continue
        host = host[4:] if host.startswith("www.") else host
        if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) and host not in hosts:
            hosts.append(host)
    rules = [f"WebFetch(domain:{p}{h})" for h in hosts[-20:] for p in ("", "www.")]
    return [t for t in tools if t != "WebFetch"] + (rules if "WebFetch" in tools else [])


def build_command(claude_bin, config, tools, resume=None, model=None, max_turns=None,
                  json_schema=None, system=None, stream=False, images=False):
    # Tên công cụ không kèm phạm vi, ví dụ "Edit(./notes/**)" thành "Edit".
    names = list(dict.fromkeys([re.sub(r"\(.*", "", t) for t in tools] + ["Skill"]))
    command = [claude_bin, "-p", "--output-format", "stream-json", "--verbose",
               "--setting-sources", "project", "--settings", str(CLAUDE_SETTINGS),
               "--strict-mcp-config", "--no-chrome", "--permission-mode", "dontAsk",
               "--model", check_model(model or config["model"]),
               "--max-turns", str(max_turns or config["max_turns"]),
               "--tools", ",".join(names),
               "--allowedTools", ",".join(list(tools) + ["Skill"])]
    if resume:
        command += ["--resume", resume]
    if json_schema:
        command += ["--json-schema", json_schema]
    if system:
        command += ["--append-system-prompt", system]
    if stream:
        command.append("--include-partial-messages")
    if images:
        command += ["--input-format", "stream-json"]
    return command


def _kill(process, sig=signal.SIGTERM):
    try:
        os.killpg(process.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def stop_process(process):
    """SIGINT để Claude Code kết thúc lượt gọn gàng, rồi mạnh dần nếu nó không dừng."""
    for sig, wait in ((signal.SIGINT, 3), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        if process.poll() is not None:
            return
        _kill(process, sig)
        try:
            return process.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            continue


def _reset_text(epoch):
    return datetime.fromtimestamp(float(epoch)).strftime("%H:%M ngày %d/%m") if epoch else None


def limit_label(row):
    if row.get("kind") == "session":
        return "Phiên 5 giờ"
    if row.get("kind") == "weekly_all":
        return "Tuần"
    scope = row.get("scope") or {}
    name = (scope.get("model") or scope.get("surface") or {}).get("display_name") or row.get("kind") or "khác"
    return f"Tuần, {name}" if row.get("group") == "weekly" else str(name)


def model_name(model):
    """claude-sonnet-5-6 thành "Sonnet 5.6"; tên lạ thì giữ nguyên."""
    match = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(?:\[.*\])?", model or "")
    if not match:
        return (model or "").capitalize()
    return match[1].capitalize() + " " + ".".join(n for n in match.groups()[1:] if n)


class ClaudeRunner:
    def __init__(self, store, config):
        self.store = store
        self.config = config
        self.auth_checked = 0.0

    def fetch_usage(self, timeout=45):
        """Đọc hạn mức gói bằng lệnh cục bộ /usage: không gọi model nên không tốn hạn mức.

        Tài liệu ghi usage_report còn là thử nghiệm, nên thiếu trường nào thì bỏ qua trường đó.
        """
        claude_bin = find_claude()
        self._check_auth(claude_bin)
        command = build_command(claude_bin, self.config, []) + ["--no-session-persistence"]
        try:
            done = subprocess.run(command, input="/usage", env=clean_env(claude_bin), cwd=str(ROOT), timeout=timeout,
                                  capture_output=True, encoding="utf-8", errors="replace")
        except (subprocess.TimeoutExpired, OSError) as e:
            raise ClaudeError(f"Chưa đọc được hạn mức ({type(e).__name__}).")
        report = None
        for line in done.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                report = event.get("usage_report") or report
        rates = (report or {}).get("rate_limits") or {}
        if not isinstance(rates.get("limits"), list):
            raise ClaudeError("Claude Code không trả về hạn mức của gói.")
        limits = [{"label": limit_label(row), "percent": row["percent"], "resets_at": row.get("resets_at"),
                   "severity": row.get("severity")} for row in rates["limits"]
                  if isinstance(row, dict) and isinstance(row.get("percent"), (int, float))]
        self.store.set("usage", json.dumps({"ts": time.time(), "limits": limits}, ensure_ascii=False))
        credits = rates.get("extra_usage") or {}
        self.store.set("usage_credits_warning", "1" if credits.get("is_enabled") else None)

    def _check_auth(self, claude_bin):
        if time.time() - self.auth_checked > AUTH_CACHE_SECONDS:
            check_subscription(auth_status(claude_bin))
            self.auth_checked = time.time()

    def _check_limits(self, kind):
        paused = float(self.store.get("claude_paused_until", 0))
        if paused > time.time():
            raise LimitError(f"Gói Pro đã hết hạn mức. Aura nghỉ gọi Claude tới {_reset_text(paused)}.")
        if self.store.runs_today() >= self.config["max_claude_runs_per_day"]:
            raise LimitError("Đã đạt giới hạn số lượt gọi Claude mỗi ngày mà bạn đặt trong config/aura.json.")
        if kind == "scheduled" and \
                self.store.runs_today("scheduled") >= self.config["max_scheduled_claude_runs_per_day"]:
            raise LimitError("Đã đạt giới hạn số lượt Claude chạy theo lịch mỗi ngày trong config/aura.json.")

    def run(self, prompt, kind="chat", tools=None, resume=None, model=None, max_turns=None, timeout=None,
            json_schema=None, system=None, turn=None, images=()):
        """Trả về (câu trả lời, mã phiên).

        Có hai làn, mỗi làn một lượt gọi một lúc, kể cả giữa nhiều tiến trình: trò chuyện, và việc nền.
        Nhờ vậy một tác vụ dài không chặn trò chuyện, mà không bao giờ có quá hai lượt cùng chạy.
        """
        DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
        streaming, turn = turn is not None, turn or Turn()
        pictures = image_files.blocks(images)
        if pictures:
            content = pictures + [{"type": "text", "text": prompt}]
            prompt = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
        with open(DATA / ("chat.lock" if kind == "chat" else "claude.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if turn.cancelled.is_set():
                raise Cancelled("Đã dừng.")
            self._check_limits(kind)
            claude_bin = find_claude()
            self._check_auth(claude_bin)
            command = build_command(claude_bin, self.config,
                                    self.config["chat_tools"] if tools is None else tools,
                                    resume, model, max_turns, json_schema, system, streaming, bool(pictures))
            started, status = time.time(), "error"
            try:
                result = self._execute(command, claude_bin, prompt, timeout or self.config["timeout_seconds"], turn)
                status = "ok"
                return result
            except Cancelled:
                status = "cancelled"
                raise
            except LimitError:
                status = "limit"
                raise
            except BillingGuardError:
                status = "blocked"
                self.auth_checked = 0.0
                raise
            finally:
                self.store.log_run(kind, status, time.time() - started)

    def _execute(self, command, claude_bin, prompt, timeout, turn):
        process = subprocess.Popen(command, env=clean_env(claude_bin), cwd=str(ROOT), text=True,
                                   encoding="utf-8", errors="replace", stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        timed_out = threading.Event()

        def expire():
            timed_out.set()
            stop_process(process)

        turn.activity = "Đang khởi động"
        turn.attach(process)
        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        timer.start()
        stderr = []
        reader = threading.Thread(target=lambda: stderr.extend(process.stderr), daemon=True)
        reader.start()
        result, session, reset_at, limited, init_seen = None, None, None, False, False
        try:
            try:
                process.stdin.write(prompt)
                process.stdin.close()
            except BrokenPipeError:
                pass
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                kind = event.get("type")
                turn.follow(event)
                if kind == "system" and event.get("subtype") == "init":
                    init_seen = True
                    turn.model = event.get("model")
                    session = event.get("session_id")
                    if event.get("apiKeySource") != "none":
                        raise BillingGuardError("Đã dừng để tránh tính phí API: Claude Code báo đang dùng API key "
                                                f"({event.get('apiKeySource')}).")
                elif kind == "rate_limit_event":
                    info = event.get("rate_limit_info") or {}
                    reset_at = info.get("resetsAt") or reset_at
                    if info.get("overageEnabled"):
                        self.store.set("usage_credits_warning", "1")
                    # isUsingOverage không có trong tài liệu; dùng thêm nếu phiên bản này có gửi.
                    if info.get("status") == "rejected" or info.get("isUsingOverage"):
                        limited = True
                        break
                elif kind == "result":
                    result = event
        finally:
            if result is None:
                _kill(process)
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                _kill(process, signal.SIGKILL)
                process.wait()
            timer.cancel()
            reader.join(timeout=2)
            process.stdout.close()
            if not reader.is_alive():
                process.stderr.close()

        if turn.cancelled.is_set():
            raise Cancelled("Đã dừng.")
        if timed_out.is_set():
            raise ClaudeError(f"Claude chạy quá {timeout} giây nên đã bị dừng.")
        text = str((result or {}).get("result") or "").strip()
        detail = (text or "".join(stderr)).strip()
        failed = result is None or result.get("is_error") or process.returncode != 0
        if limited or (failed and re.search(r"hit your .{0,30}limit|usage limit reached", detail, re.I)):
            until = float(reset_at) if reset_at else time.time() + 3600
            self.store.set("claude_paused_until", until)
            raise LimitError(f"Gói Pro đã hết hạn mức. Aura nghỉ gọi Claude tới {_reset_text(until)}.")
        errors = " ".join(str(e) for e in (result or {}).get("errors") or [])
        if failed and "No conversation found" in detail + errors:
            raise SessionMissing("Không còn phiên hội thoại cũ.")
        if (result or {}).get("subtype") == "error_max_turns":
            raise ClaudeError("Claude cần nhiều bước hơn giới hạn max_turns. Hãy chia nhỏ yêu cầu.")
        if failed:
            raise ClaudeError(f"Claude Code báo lỗi: {(detail or errors)[:400] or 'không rõ nguyên nhân'}")
        if not init_seen:
            raise BillingGuardError("Không xác nhận được cách đăng nhập của lượt chạy này. Hãy chạy ./aura doctor.")
        if isinstance(result.get("structured_output"), (dict, list)):
            text = json.dumps(result["structured_output"], ensure_ascii=False)
        return text or "(Claude không trả về nội dung.)", result.get("session_id") or session
