"""Đọc config/tasks.json và tính lúc nào một tác vụ tới hạn."""
import json
import re
from datetime import datetime, timedelta

from .paths import ROOT, TASKS

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class TaskConfigError(Exception):
    pass


def _minutes(text):
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(text))
    if not match:
        raise TaskConfigError(f'Giờ "{text}" không đúng dạng "HH:MM"')
    return int(match[1]) * 60 + int(match[2])


def validate(task):
    name = task.get("id")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        raise TaskConfigError(f'id "{name}" chỉ được gồm chữ thường không dấu, số và dấu gạch ngang')
    try:
        if task.get("type") == "claude":
            path = (ROOT / task["prompt_file"]).resolve()
            if ROOT not in path.parents or not path.is_file():
                raise TaskConfigError(f"không có tệp {task['prompt_file']}")
        elif task.get("type") == "command":
            command = task["command"]
            if not isinstance(command, list) or not command or not all(isinstance(c, str) for c in command):
                raise TaskConfigError('"command" phải là danh sách chuỗi')
        else:
            raise TaskConfigError('"type" phải là "claude" hoặc "command"')
        schedule = task["schedule"]
        if ("times" in schedule) == ("every_minutes" in schedule):
            raise TaskConfigError('"schedule" cần đúng một trong "times" và "every_minutes"')
        if "times" in schedule:
            if not isinstance(schedule["times"], list) or not schedule["times"]:
                raise TaskConfigError('"times" phải là danh sách giờ')
            for value in schedule["times"]:
                _minutes(value)
        else:
            every = schedule["every_minutes"]
            if not isinstance(every, int) or not 1 <= every <= 1440:
                raise TaskConfigError('"every_minutes" phải từ 1 đến 1440')
            start, end = schedule.get("between", ["00:00", "23:59"])
            if _minutes(start) >= _minutes(end):
                raise TaskConfigError('"between" phải có giờ đầu nhỏ hơn giờ cuối')
        if not set(schedule.get("days", DAYS)) <= set(DAYS) or not schedule.get("days", DAYS):
            raise TaskConfigError(f'"days" chỉ nhận {", ".join(DAYS)}')
        if not set(task.get("notify", [])) <= {"mac", "telegram"}:
            raise TaskConfigError('"notify" chỉ nhận mac, telegram')
        float(task.get("catch_up_hours", 3))
    except TaskConfigError as e:
        raise TaskConfigError(f"Tác vụ {name}: {e}") from None
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise TaskConfigError(f"Tác vụ {name}: thiếu hoặc sai trường {e}") from None
    return task


def load_tasks(path=TASKS):
    try:
        tasks = [validate(t) for t in json.loads(path.read_text("utf-8"))["tasks"]]
    except TaskConfigError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise TaskConfigError(f"Không đọc được config/tasks.json: {e}")
    if len({t["id"] for t in tasks}) != len(tasks):
        raise TaskConfigError("Có hai tác vụ trùng id")
    return tasks


def latest_slot(schedule, now):
    """Mốc chạy gần nhất không muộn hơn `now`, trong 8 ngày qua."""
    if "times" in schedule:
        minutes = sorted(_minutes(t) for t in schedule["times"])
    else:
        start, end = (_minutes(t) for t in schedule.get("between", ["00:00", "23:59"]))
        minutes = list(range(start, end + 1, schedule["every_minutes"]))
    days = schedule.get("days", DAYS)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for back in range(8):
        day = midnight - timedelta(days=back)
        if DAYS[day.weekday()] not in days:
            continue
        for value in reversed(minutes):
            slot = day + timedelta(minutes=value)
            if slot <= now:
                return slot
    return None


def is_due(task, last_seen, now):
    """Trả về mốc cần chạy hoặc None. Máy ngủ lỡ nhiều mốc thì chỉ chạy bù mốc mới nhất."""
    slot = latest_slot(task["schedule"], now)
    if slot is None or slot <= last_seen:
        return None
    if now - slot > timedelta(hours=float(task.get("catch_up_hours", 3))):
        return None
    return slot
