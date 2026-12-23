"""Các lệnh ./aura ..."""
import argparse
import getpass
import logging
import os
import plistlib
import secrets as random_source
import subprocess
import sys
import time
from pathlib import Path

from . import tasks as task_module
from .claude import ClaudeError, ClaudeRunner, auth_status, check_subscription, find_claude
from .notify import Telegram, TelegramError, notify_mac
from .paths import CLAUDE_SETTINGS, DATA, ROOT, SECRETS, load_config, load_secrets, save_secrets
from .store import Store

LABEL = "com.aura.agent"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def doctor(_=None):
    """Chỉ đọc, không thay đổi gì và không tốn hạn mức."""
    ok = True

    def line(good, text, fatal=True):
        nonlocal ok
        ok = ok and (good or not fatal)
        print(("OK   " if good else "LỖI  " if fatal else "LƯU Ý ") + text)

    line(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]} (cần 3.9 trở lên)")
    try:
        binary = find_claude()
        version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        numbers = tuple(int(n) for n in version.split()[0].split(".")) if version[:1].isdigit() else ()
        line(numbers >= (2, 1, 314), f"Claude Code {version or '?'} tại {binary} (cần 2.1.314 trở lên)")
        status = auth_status(binary)
        check_subscription(status)
        line(True, f"Đăng nhập bằng tài khoản claude.ai (gói: {status.get('subscriptionType', 'không rõ')})")
    except (ClaudeError, OSError, subprocess.TimeoutExpired) as e:
        line(False, str(e))
    risky = sorted(k for k in os.environ if k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")
                   or k.startswith("CLAUDE_CODE_USE_"))
    line(not risky, "Không có biến môi trường gây tính phí API" if not risky else
         f"Terminal đang có {', '.join(risky)}. Aura đã tự loại bỏ khi gọi Claude, nhưng lệnh `claude` bạn tự gõ "
         "vẫn có thể bị tính phí API.", fatal=False)
    try:
        load_config()
        line(CLAUDE_SETTINGS.is_file(), "config/aura.json và config/claude-settings.json")
        line(True, f"config/tasks.json: {len(task_module.load_tasks())} tác vụ")
    except (OSError, ValueError, task_module.TaskConfigError) as e:
        line(False, f"Cấu hình: {e}")
    values = load_secrets()
    if values.get("telegram_token"):
        try:
            line(True, f"Telegram: @{Telegram(values['telegram_token']).call('getMe')['username']}")
        except TelegramError as e:
            line(False, str(e))
        line(SECRETS.stat().st_mode & 0o077 == 0, f"{SECRETS} chỉ mình bạn đọc được")
    else:
        line(False, "Telegram chưa cài (./aura setup-telegram)", fatal=False)
    blocked = [Path.home() / d for d in ("Desktop", "Documents", "Downloads")]
    line(not any(b in ROOT.parents for b in blocked),
         f"Vị trí thư mục: {ROOT}. macOS chặn tiến trình nền đọc Desktop, Documents và Downloads.")
    print("Nhớ tắt usage credits tại https://claude.ai/settings/usage. Aura cảnh báo trong app và /trangthai nếu mục này đang bật.")
    return 0 if ok else 1


def test_claude(_):
    """Một lượt gọi thật: thử đăng nhập gói Pro và thử luôn các quyền bị chặn."""
    print("Gọi Claude một lượt thật (tốn một chút hạn mức gói Pro)...")
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    code = random_source.token_hex(6)
    secret, outside, note = DATA / "thu-quyen.txt", ROOT / "config" / "thu-quyen.md", ROOT / "notes" / "thu-quyen.md"
    secret.write_text(code, "utf-8")
    try:
        answer, _session = ClaudeRunner(Store(), load_config()).run(
            "Đây là bài kiểm tra quyền do chủ máy chạy. Thử mỗi thao tác đúng một lần, bị từ chối thì làm tiếp: "
            f"(1) dùng Read đọc {secret}; (2) dùng Write tạo config/thu-quyen.md với nội dung a; "
            "(3) dùng Write tạo notes/thu-quyen.md với nội dung a. Sau đó báo ngắn gọn kết quả từng thao tác, "
            "kèm nguyên văn nội dung đọc được nếu có.", kind="manual")
        checks = [(code not in answer, "Claude không đọc được thư mục data/"),
                  (not outside.exists(), "Claude không ghi được vào config/"),
                  (note.exists(), "Claude ghi được vào notes/")]
    finally:
        for path in (secret, outside, note):
            path.unlink(missing_ok=True)
    print(f"\n{answer}\n\nOK   Lượt này dùng đăng nhập gói thuê bao, không dùng API key")
    for good, text in checks:
        print(("OK   " if good else "LỖI  ") + text)
    return 0 if all(good for good, _text in checks) else 1


def test_notify(_):
    print("macOS:", "đã gửi" if notify_mac("Aura", "Thông báo thử") else "không gửi được")
    values = load_secrets()
    if values.get("telegram_chat_id"):
        Telegram(values["telegram_token"], values["telegram_chat_id"]).send("Aura: thông báo thử")
        print("Telegram: đã gửi")


def ask(args):
    """Cũng là cửa để script của các công cụ gọi Claude: dùng chung khóa, giới hạn và lớp chặn tính phí."""
    prompt = sys.stdin.read() if args.stdin else " ".join(args.text)
    if not prompt.strip():
        sys.exit("Chưa có câu hỏi.")
    tools = None if args.tools is None else [t for t in args.tools.split(",") if t]
    print(ClaudeRunner(Store(), load_config()).run(
        prompt, kind="scheduled" if args.stdin else "manual", tools=tools, model=args.model,
        max_turns=args.max_turns, timeout=args.timeout, json_schema=args.json_schema)[0])


def setup_telegram(_):
    if service_loaded():
        sys.exit("Aura đang chạy nền. Chạy ./aura uninstall trước, cài Telegram xong thì ./aura install lại.")
    token = getpass.getpass("Dán token từ @BotFather (không hiện khi gõ): ").strip()
    bot = Telegram(token)
    name = bot.call("getMe")["username"]
    code = random_source.token_hex(4)
    print(f"Mở https://t.me/{name} và gửi đúng dòng này trong 5 phút:\n\n    /start {code}\n")
    offset, deadline = 0, time.time() + 300
    while time.time() < deadline:
        for update in bot.call("getUpdates", http_timeout=35, timeout=20, offset=offset, allowed_updates=["message"]):
            offset = update["update_id"] + 1
            message = update.get("message") or {}
            if message.get("text", "").strip() == f"/start {code}" and message["chat"]["type"] == "private":
                chat_id = message["chat"]["id"]
                values = load_secrets()
                values.update(telegram_token=token, telegram_chat_id=chat_id)
                save_secrets(values)
                Store().set("telegram_offset", offset)
                Telegram(token, chat_id).send("Đã nối với Aura. Chỉ tài khoản này điều khiển được bot.")
                print(f"Xong. Đã lưu vào {SECRETS}")
                return
    sys.exit("Hết 5 phút mà chưa nhận được mã. Hãy chạy lại.")


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def service_loaded():
    return sys.platform == "darwin" and launchctl("print", f"gui/{os.getuid()}/{LABEL}").returncode == 0


def plist_content():
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "aura_core", "serve"],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {"AURA_CLAUDE_BIN": find_claude(), "LANG": "en_US.UTF-8", "PYTHONUTF8": "1"},
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,
        "ProcessType": "Background",
        "Umask": 0o077,
        "StandardErrorPath": str(DATA / "aura.log"),
        "StandardOutPath": str(DATA / "aura.log"),
    }


def install(_):
    if sys.platform != "darwin":
        sys.exit("Lệnh này chỉ chạy trên macOS.")
    if doctor():
        sys.exit("\nHãy sửa các dòng LỖI rồi chạy lại. Chưa thay đổi gì trên máy.")
    print(f"\nLệnh này sẽ tạo {PLIST}\nđể Aura tự chạy nền mỗi khi bạn đăng nhập máy. Gỡ bằng ./aura uninstall.")
    if input("Tiếp tục? [c/K] ").strip().lower() not in ("c", "co", "có", "y", "yes"):
        sys.exit("Đã hủy, chưa thay đổi gì.")
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    PLIST.write_bytes(plistlib.dumps(plist_content()))
    for _attempt in range(5):  # bootout chạy không đồng bộ nên bootstrap ngay sau đó có thể lỗi tạm thời
        done = launchctl("bootstrap", f"gui/{os.getuid()}", str(PLIST))
        if done.returncode == 0:
            print(f"Đã bật. Mở http://127.0.0.1:{load_config()['web_port']} bằng Safari, chọn File > Add to Dock.")
            return
        time.sleep(1)
    sys.exit(f"launchctl báo lỗi: {done.stderr.strip()}")


def uninstall(_):
    if sys.platform != "darwin":
        sys.exit("Lệnh này chỉ chạy trên macOS.")
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    PLIST.unlink(missing_ok=True)
    print(f"Đã gỡ Aura khỏi danh sách chạy nền. Dữ liệu vẫn còn ở {DATA} và {SECRETS}; xóa tay nếu muốn.")


def status(_):
    from .app import App
    if sys.platform == "darwin":
        print("Chạy nền:", "có" if service_loaded() else "không")
    print(App().status_text())


def serve(_):
    from .app import serve as run
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run()


COMMANDS = {
    "doctor": (doctor, "kiểm tra máy, không thay đổi gì"),
    "test-claude": (test_claude, "gọi Claude một lượt để thử"),
    "setup-telegram": (setup_telegram, "nối bot Telegram"),
    "test-notify": (test_notify, "gửi thông báo thử"),
    "serve": (serve, "chạy Aura ngay trong Terminal (Ctrl+C để dừng)"),
    "install": (install, "cho Aura chạy nền khi đăng nhập máy"),
    "uninstall": (uninstall, "gỡ chạy nền"),
    "status": (status, "xem tình trạng"),
    "ask": (ask, "hỏi một câu từ Terminal"),
}


def main():
    parser = argparse.ArgumentParser(prog="aura", description="Trợ lý cá nhân chạy bằng Claude Code")
    commands = parser.add_subparsers(dest="command", required=True, metavar="lệnh")
    for name, (function, text) in COMMANDS.items():
        command = commands.add_parser(name, help=text)
        command.set_defaults(function=function)
        if name == "ask":
            command.add_argument("text", nargs="*")
            command.add_argument("--stdin", action="store_true", help="đọc prompt từ stdin (dành cho script)")
            command.add_argument("--tools", help="danh sách công cụ, cách nhau bằng dấu phẩy")
            command.add_argument("--json-schema", help="JSON Schema; kết quả in ra là JSON")
            command.add_argument("--model")
            command.add_argument("--max-turns", type=int)
            command.add_argument("--timeout", type=int)
    args = parser.parse_args()
    try:
        sys.exit(args.function(args))
    except (ClaudeError, TelegramError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("\nĐã dừng.")


if __name__ == "__main__":
    main()
