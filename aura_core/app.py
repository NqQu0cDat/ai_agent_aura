"""Tiến trình nền: hàng đợi gọi Claude, lịch chạy, bot Telegram và app web cục bộ."""
import fcntl
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime

from . import cv, finds, products
from . import images as image_files
from . import tasks as task_module
from .claude import (MODELS, Cancelled, ClaudeError, ClaudeRunner, SessionMissing, Turn, clean_env, find_claude, find_model,
                     limit_fetch, model_name)
from .notify import Telegram, TelegramError, notify_mac, plain
from .paths import DATA, ROOT, load_config, load_secrets
from .store import Store

log = logging.getLogger("aura")
NOTHING_NEW = "KHONG_CO_GI_MOI"
MAX_TEXT = 100_000
TOO_LONG = f"Tin nhắn dài quá {MAX_TEXT:,} ký tự nên Aura chưa gửi. Hãy chia nhỏ ra.".replace(",", ".")
IN_APP = ("Câu trả lời này hiện trong app trên Mac, nơi đọc được Markdown: được dùng tiêu đề, danh sách, bảng, "
          "khối mã và link khi chúng giúp dễ đọc hơn. Vẫn trả lời ngắn gọn.")
HELP = """Cứ nhắn bình thường để trò chuyện. Các lệnh:
/moi  bắt đầu hội thoại mới (đỡ tốn hạn mức)
/huy  dừng việc Claude đang làm
/viec  xem các tác vụ theo lịch
/chay <id>  chạy ngay một tác vụ
/dung  tạm dừng mọi tác vụ theo lịch
/tieptuc  chạy lại lịch
/model  xem hoặc đổi model, ví dụ /model opus 5.5
/trangthai  xem tình trạng, model và hạn mức"""


class App:
    def __init__(self, store=None, config=None, telegram=None, runner=None):
        self.store = store or Store()
        self.config = config or load_config()
        self.runner = runner or ClaudeRunner(self.store, self.config)
        if telegram is None:
            secrets = load_secrets()
            if secrets.get("telegram_token") and secrets.get("telegram_chat_id"):
                telegram = Telegram(secrets["telegram_token"], secrets["telegram_chat_id"])
        self.telegram = telegram
        self.jobs = queue.Queue()  # trò chuyện
        self.task_jobs = queue.Queue()  # tác vụ gọi Claude, chạy ở làn riêng
        self.turns = []  # các lượt đang chờ hoặc đang chạy
        self.turns_lock = threading.Lock()
        self.running = set()
        self.product_busy = False
        self.cv_busy = set()  # các bản CV đang được phân tích
        self.running_lock = threading.Lock()
        self.pending = Counter()  # số câu đang chờ trả lời của từng hội thoại
        self.stop = threading.Event()
        self.config_error = None
        self.usage_lock = threading.Lock()
        self.usage_tried = 0.0  # lần gần nhất thử đọc hạn mức
        self.usage_stale = True  # vừa có lượt gọi Claude nên số cũ không còn đúng
        self.web_seen = 0.0

    # Gửi tin
    def send_telegram(self, text):
        """Trả về False khi mất kết nối và nên gửi lại sau; lỗi gửi lại cũng vô ích thì chỉ ghi nhật ký."""
        if not self.telegram:
            return True
        for attempt in range(3):
            try:
                self.telegram.send(text)
                return True
            except TelegramError as e:
                log.warning("%s", e)
                if e.code and e.code != 429 and e.code < 500:
                    return True
                self.stop.wait(min(e.retry_after or 5 * (attempt + 1), 60))
        return False

    def announce(self, title, text, channels):
        self.store.add_message("notice", "task", f"{title}\n{text}")
        if "mac" in channels:
            notify_mac(title, text)
        return self.send_telegram(f"{title}\n{text}") if "telegram" in channels else True

    def reply(self, source, text, conversation=None, model=None):
        self.store.add_message("assistant", source, text, conversation, model)
        if source == "telegram":
            self.send_telegram(plain(text))

    # Nhận tin
    def current_conversation(self):
        """Hội thoại đang mở, hoặc None nếu chưa có hay đã im lặng quá lâu."""
        current = self.store.conversation(self.store.get("conversation_id"))
        if current and time.time() - current["updated"] <= self.config["session_idle_hours"] * 3600:
            return current["id"]
        return None

    def handle_text(self, text, source, conversation="current", images=()):
        """conversation: "current" (Telegram), None để mở mới, hoặc id hội thoại. Trả về id đã dùng.

        images là tên các tệp đã lưu. Tin có ảnh luôn là trò chuyện, không phải lệnh.
        """
        text = text.strip()
        if not text and not images:
            return None
        if len(text) > MAX_TEXT:
            self.reply(source, TOO_LONG)
            return None
        if text.startswith("/") and not images:
            self.store.add_message("user", source, text)
            self.reply(source, self.run_command(text))
            return None
        if conversation == "current":
            conversation = self.current_conversation()
        conversation = conversation or self.store.create_conversation(text or "Hỏi về ảnh")
        self.store.set("conversation_id", conversation)
        self.store.add_message("user", source, text, conversation, images=images)
        self.pending[conversation] += 1
        model, turn = self.chat_model(), self.add_turn(conversation)

        def job():
            try:
                self.chat(text, source, conversation, model, turn, images)
            finally:
                self.end_turn(turn)
                self.pending[conversation] -= 1

        self.jobs.put(job)
        return conversation

    def delete_conversation(self, conversation):
        names = [n for m in self.store.messages_after(0, conversation, limit=-1) for n in m["images"]]
        self.store.delete_conversation(conversation)
        image_files.delete(names)

    # Lượt đang chạy
    def add_turn(self, conversation=None):
        turn = Turn(conversation)
        with self.turns_lock:
            self.turns.append(turn)
        return turn

    def end_turn(self, turn):
        with self.turns_lock:
            self.turns.remove(turn)

    def live(self, conversation):
        """Lượt đang chạy (hoặc chờ lâu nhất) của một hội thoại; None là của các tác vụ."""
        with self.turns_lock:
            turn = next((t for t in self.turns if t.conversation == conversation), None)
        return {"text": turn.text, "activity": "Đang dừng" if turn.cancelled.is_set() else turn.activity} if turn else None

    def cancel(self, match=lambda turn: True):
        with self.turns_lock:
            turns = [t for t in self.turns if match(t)]
        for turn in turns:
            turn.cancel()
        return len(turns)

    def run_command(self, text):
        name, _, argument = text.partition(" ")
        name = name.split("@")[0].lower()
        if name == "/moi":
            self.store.set("conversation_id", None)
            return "Đã bắt đầu hội thoại mới. Hội thoại cũ vẫn xem lại được trong app trên Mac."
        if name == "/huy":
            return "Đang dừng." if self.cancel() else "Không có việc nào đang chạy."
        if name == "/dung":
            self.store.set("schedule_paused", "1")
            return "Đã tạm dừng các tác vụ theo lịch. Gõ /tieptuc để chạy lại."
        if name == "/tieptuc":
            self.store.set("schedule_paused", None)
            return "Lịch đã chạy lại."
        if name == "/trangthai":
            self.refresh_usage()
            return self.status_text()
        if name == "/model":
            choice = argument.strip().lower()
            if choice and not self.set_model(choice):
                return "Không có model này. Gõ /model để xem danh sách."
            if choice:
                return f"Từ câu tiếp theo Aura dùng {model_name(self.chat_model())}."
            return "\n".join(f"{'>' if m['id'] == self.chat_model() else '-'} {m['name']}"
                             + (f" ({m['note']})" if m["note"] else "") for m in self.models()) \
                + "\nĐổi bằng cách gõ, ví dụ: /model opus 5.5"
        if name in ("/viec", "/chay"):
            try:
                tasks = task_module.load_tasks()
            except task_module.TaskConfigError as e:
                return str(e)
            if name == "/viec":
                return "\n".join(f"{t['id']}: {t.get('name', t['id'])} ({'bật' if t.get('enabled') else 'tắt'})"
                                 for t in tasks) or "Chưa có tác vụ nào."
            for task in tasks:
                if task["id"] == argument.strip():
                    if self.start_task(task, manual=True):
                        return f"Đang chạy: {task.get('name', task['id'])}"
                    return "Tác vụ này đang chạy rồi."
            return "Không có tác vụ này. Gõ /viec để xem danh sách."
        return HELP

    # Model và hạn mức
    def chat_model(self):
        """Model cho trò chuyện. Tác vụ theo lịch vẫn dùng model trong tệp cấu hình."""
        chosen = self.store.get("chat_model") or self.config["model"]
        return find_model(chosen) or chosen

    def set_model(self, choice):
        model = find_model(choice)
        if model:
            self.store.set("chat_model", model)
        return bool(model)

    def models(self):
        choices = list(MODELS)
        if self.chat_model() not in choices:
            choices.insert(0, self.chat_model())
        return [{"id": m, "name": model_name(m), "note": MODELS.get(m, "đặt trong cấu hình")} for m in choices]

    def refresh_usage(self, min_age=120):
        with self.usage_lock:
            if time.time() - self.usage_tried < min_age:
                return
            self.usage_tried = time.time()
            self.usage_stale = False
            try:
                self.runner.fetch_usage()
            except ClaudeError as e:
                log.warning("Hạn mức: %s", e)

    def usage_loop(self):
        """Chỉ đọc khi app đang mở: sau mỗi lượt gọi Claude, còn không thì 10 phút một lần."""
        while not self.stop.is_set():
            try:
                if time.time() - self.web_seen < 60:
                    self.refresh_usage(120 if self.usage_stale else 600)
            except Exception:
                log.exception("Lỗi khi đọc hạn mức")
            self.stop.wait(5)

    def usage(self):
        return {"model": self.chat_model(), "models": self.models(),
                "credits": bool(self.store.get("usage_credits_warning")),
                **json.loads(self.store.get("usage") or '{"ts": null, "limits": []}')}

    def usage_lines(self):
        usage = self.usage()
        lines = [f"Model: {m['name']}" for m in usage["models"] if m["id"] == usage["model"]]
        for limit in usage["limits"]:
            try:
                reset = datetime.fromisoformat(limit["resets_at"].replace("Z", "+00:00")).astimezone()
                when = f", đặt lại {reset:%H:%M %d/%m}"
            except (AttributeError, TypeError, ValueError):
                when = ""
            lines.append(f"{limit['label']}: đã dùng {limit['percent']:.0f}%{when}")
        if usage["ts"]:
            lines.append(f"Hạn mức cập nhật lúc {datetime.fromtimestamp(usage['ts']):%H:%M %d/%m}")
        else:
            lines.append("Hạn mức gói Pro: chưa đọc được")
        return lines

    def status_text(self):
        paused = float(self.store.get("claude_paused_until", 0))
        lines = self.usage_lines() + [
                 f"Aura gọi Claude hôm nay: {self.store.runs_today()}/{self.config['max_claude_runs_per_day']} lượt",
                 f"Lịch: {'đang tạm dừng' if self.store.get('schedule_paused') else 'đang chạy'}",
                 f"Telegram: {'đã nối' if self.telegram else 'chưa cài'}"]
        if paused > time.time():
            lines.append(f"Hết hạn mức gói Pro, nghỉ tới {datetime.fromtimestamp(paused):%H:%M %d/%m}")
        if self.store.get("usage_credits_warning"):
            lines.append("Cảnh báo: tài khoản đang bật usage credits, có thể phát sinh tiền khi hết hạn mức. "
                         "Tắt tại https://claude.ai/settings/usage")
        if self.config_error:
            lines.append(self.config_error)
        return "\n".join(lines)

    # Claude
    def chat(self, text, source, conversation, chosen, turn, images=()):
        if source == "telegram" and self.telegram:
            try:
                self.telegram.call("sendChatAction", chat_id=self.telegram.chat_id, action="typing")
            except TelegramError:
                pass
        session = (self.store.conversation(conversation) or {}).get("session_id")
        asked = "\n".join(m["text"] for m in self.store.messages_after(0, conversation) if m["role"] == "user")
        text = text or "Xem ảnh này giúp mình."
        options = {"model": chosen, "images": images, "turn": turn, "system": IN_APP if source == "mac" else None,
                   "tools": limit_fetch(self.config["chat_tools"], asked)}
        try:
            try:
                if not session:
                    raise SessionMissing
                answer, session = self.runner.run(text, resume=session, **options)
            except SessionMissing:
                answer, session = self.runner.run(self.with_history(text, conversation), **options)
            self.store.set_session(conversation, session)
            model = model_name(turn.model)
        except Cancelled:
            answer = f"{turn.text.rstrip()}\n\n(Đã dừng)".strip()
            model = model_name(turn.model) if turn.model else None
        except ClaudeError as e:
            answer, model = str(e), None
        self.reply(source, answer, conversation, model)

    def with_history(self, text, conversation, limit=8000):
        """Claude Code tự dọn phiên cũ sau một thời gian; khi đó gửi kèm phần cuối hội thoại đã lưu."""
        lines, size = [], 0
        for message in reversed(self.store.messages_after(0, conversation)[:-1]):
            line = f"{'Người dùng' if message['role'] == 'user' else 'Aura'}: {message['text'][:2000]}"
            if message["images"]:
                line += f" [kèm {len(message['images'])} ảnh]"
            size += len(line)
            if size > limit:
                break
            lines.append(line)
        if not lines:
            return text
        return ("Phần trước của hội thoại này, để bạn nắm ngữ cảnh:\n<lich_su>\n" + "\n\n".join(reversed(lines))
                + "\n</lich_su>\n\nTin nhắn mới của người dùng:\n" + text)

    def task_worker(self):
        self.worker(self.task_jobs)

    def worker(self, jobs=None):
        jobs = jobs or self.jobs
        while not self.stop.is_set():
            try:
                job = jobs.get(timeout=1)
            except queue.Empty:
                continue
            try:
                job()
            except Exception:
                log.exception("Lỗi khi xử lý một lượt gọi Claude")
            self.usage_stale = True

    def analyze_cv(self, key):
        """Nhờ Claude chọn project cho một bản CV, ở làn việc nền để không chặn trò chuyện."""
        cv.check_jd(self.store, key)
        with self.running_lock:
            if key in self.cv_busy:
                return key
            self.cv_busy.add(key)

        def job():
            try:
                answer, _ = self.runner.run(cv.prompt(self.store, key), kind="manual", tools=[], json_schema=cv.SCHEMA)
                cv.apply_advice(self.store, key, answer)
            except (ClaudeError, cv.CvError) as e:
                cv.set_error(self.store, key, str(e))
            except Exception:
                log.exception("Lỗi khi phân tích JD")
                cv.set_error(self.store, key, "Chưa phân tích được, hãy thử lại.")
            finally:
                with self.running_lock:
                    self.cv_busy.discard(key)

        self.task_jobs.put(job)
        return key

    def search_products(self, body):
        """Tìm sản phẩm ở làn việc nền; mỗi lúc một lần tìm."""
        with self.running_lock:
            if self.product_busy:
                raise finds.FindError("Aura đang tìm món trước, bạn đợi một chút.")
            products.start(self.store, body)
            self.product_busy = True

        def job():
            try:
                answer, _ = self.runner.run(products.prompt(self.store), kind="manual", tools=["WebSearch"], json_schema=products.SCHEMA)
                products.finish(self.store, answer)
            except (ClaudeError, finds.FindError) as e:
                products.set_error(self.store, str(e))
            except Exception:
                log.exception("Lỗi khi tìm sản phẩm")
                products.set_error(self.store, "Chưa tìm được, hãy thử lại.")
            finally:
                with self.running_lock:
                    self.product_busy = False

        self.task_jobs.put(job)

    # Tác vụ
    def start_task(self, task, manual=False):
        with self.running_lock:
            if task["id"] in self.running:
                return False
            self.running.add(task["id"])

        def job():
            try:
                self.run_task(task, manual)
            except Exception:
                log.exception("Tác vụ %s lỗi", task["id"])
            finally:
                self.usage_stale = True  # script cũng có thể gọi Claude
                with self.running_lock:
                    self.running.discard(task["id"])

        if task["type"] == "claude":
            self.task_jobs.put(job)
        else:
            threading.Thread(target=job, daemon=True).start()
        return True

    def run_task(self, task, manual=False):
        title, channels = task.get("name", task["id"]), task.get("notify", ["mac"])
        turn = self.add_turn() if task["type"] == "claude" else None
        try:
            if task["type"] == "claude":
                text, _ = self.runner.run((ROOT / task["prompt_file"]).read_text("utf-8"),
                                          kind="manual" if manual else "scheduled",
                                          tools=task.get("tools", ["Read"]), model=task.get("model"),
                                          max_turns=task.get("max_turns"), timeout=task.get("timeout_seconds"),
                                          turn=turn)
                if text.strip() == NOTHING_NEW:
                    text = ""
            else:
                text = run_local_command(task)
        except Cancelled:
            return self.store.add_message("notice", "task", f"{title}\nĐã dừng theo yêu cầu.")
        except ClaudeError as e:
            log.warning("Tác vụ %s: %s", task["id"], e)
            title, text = f"{title} (lỗi)", str(e)
        finally:
            if turn:
                self.end_turn(turn)
        if text:
            self.announce(title, text, channels)
        elif manual:
            self.store.add_message("notice", "task", f"{title}\nĐã chạy xong, không có gì mới.")

    def tick(self, now=None):
        now = now or datetime.now()
        try:
            tasks = task_module.load_tasks()
            self.config_error = None
        except task_module.TaskConfigError as e:
            if str(e) != self.config_error:
                self.config_error = str(e)
                self.announce("Aura: lỗi cấu hình", str(e), ["mac", "telegram"])
            return
        for task in tasks:
            if not task.get("enabled") or self.store.get("schedule_paused"):
                # Xóa mốc để khi bật lại không chạy bù những lần đã bỏ qua.
                self.store.set(f"slot:{task['id']}", None)
                continue
            key = f"slot:{task['id']}"
            seen = self.store.get(key)
            if seen is None:
                self.store.set(key, now.isoformat())
                continue
            slot = task_module.is_due(task, datetime.fromisoformat(seen), now)
            if slot and self.start_task(task):
                self.store.set(key, slot.isoformat())

    def remind(self, now=None):
        """Nhắc lịch hẹn ở mục Ứng tuyển. Không gọi Claude, và vẫn nhắc khi lịch tác vụ đang tạm dừng."""
        title = "Nhắc lịch hẹn"
        for key, text, again in finds.due_reminders(self.store, now):
            sent = self.send_telegram(f"{title}\n{text}") if again else self.announce(title, text, ["mac", "telegram"])
            if not sent:
                finds.retry_reminder(self.store, key)  # mất mạng: gửi lại qua Telegram cho tới giờ hẹn

    def scheduler(self):
        while not self.stop.is_set():
            for step in (self.remind, self.tick):
                try:
                    step()
                except Exception:
                    log.exception("Lỗi bộ lịch")
            self.stop.wait(20)

    # Telegram
    def handle_update(self, update):
        message = update.get("message") or {}
        chat, sender = message.get("chat") or {}, message.get("from") or {}
        # Chỉ nhận tin riêng từ đúng chủ nhân; mọi người khác bị bỏ qua trong im lặng.
        if chat.get("type") != "private" or chat.get("id") != self.telegram.chat_id \
                or sender.get("id") != self.telegram.chat_id:
            return
        if message.get("text"):
            self.handle_text(message["text"], "telegram")
        else:
            self.handle_photos([message, *(u["message"] for u in update.get("album", []))])

    def handle_photos(self, messages):
        found, text = [], "\n".join(m["caption"] for m in messages if m.get("caption"))
        try:
            for message in messages:
                document = message.get("document") or {}
                if message.get("photo"):  # nhiều cỡ của cùng một ảnh, lớn nhất ở cuối
                    found.append(self.telegram.download(message["photo"][-1]["file_id"], image_files.MAX_BYTES))
                elif str(document.get("mime_type")).startswith("image/"):
                    found.append(image_files.shrink(self.telegram.download(document["file_id"], 20_000_000)))
            if not found:
                return self.reply("telegram", "Hiện Aura chỉ đọc được tin nhắn chữ và ảnh.")
            names = image_files.save(found)
        except image_files.ImageError as e:
            return self.reply("telegram", str(e))
        except TelegramError as e:
            log.warning("%s", e)
            return self.reply("telegram", "Aura chưa tải được ảnh này, bạn gửi lại giúp mình.")
        self.handle_text(text, "telegram", images=names)

    def telegram_loop(self):
        while not self.stop.is_set():
            try:
                offset = int(self.store.get("telegram_offset", 0))
                updates = self.telegram.call("getUpdates", http_timeout=65, timeout=50, offset=offset,
                                             allowed_updates=["message"])
                for update in join_albums(updates):
                    offset = max([offset] + [u["update_id"] + 1 for u in [update, *update.get("album", [])]])
                    self.store.set("telegram_offset", offset)
                    self.handle_update(update)
            except TelegramError as e:
                log.warning("%s", e)
                self.stop.wait(e.retry_after or 15)
            except Exception:
                log.exception("Lỗi vòng lặp Telegram")
                self.stop.wait(15)


def join_albums(updates):
    """Telegram gửi mỗi ảnh của một album thành một tin riêng: gom lại để chỉ tốn một lượt Claude."""
    joined, albums = [], {}
    for update in updates:
        message = update.get("message") or {}
        key = ((message.get("chat") or {}).get("id"), message.get("media_group_id"))
        if key[1] and key in albums:
            albums[key].append(update)
            continue
        if key[1]:
            update = {**update, "album": albums.setdefault(key, [])}
        joined.append(update)
    return joined


def run_local_command(task):
    argv = [sys.executable if part == "{python}" else part for part in task["command"]]
    try:
        env = clean_env(find_claude())
    except ClaudeError:
        env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR") if k in os.environ}
    # Python trong tiến trình con phải in tiếng Việt được dù launchd không đặt locale.
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        done = subprocess.run(argv, cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=task.get("timeout_seconds", 300))
    except subprocess.TimeoutExpired:
        raise ClaudeError("Script chạy quá thời gian cho phép.")
    except OSError as e:
        raise ClaudeError(f"Không chạy được script: {e}")
    if done.returncode:
        raise ClaudeError(f"Script kết thúc với mã {done.returncode}: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


def serve():
    from .web import make_server
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(DATA / "daemon.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Aura đang chạy rồi.")
    app = App()
    server = make_server(app, app.config["web_port"])
    loops = [app.worker, app.task_worker, app.scheduler, app.usage_loop] + ([app.telegram_loop] if app.telegram else [])
    for loop in loops:
        threading.Thread(target=loop, daemon=True, name=loop.__name__).start()
    log.info("Aura đang chạy tại http://127.0.0.1:%s", server.server_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop.set()
        app.cancel()
        lock.close()
