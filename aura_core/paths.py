import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("AURA_DATA_DIR", ROOT / "data"))
CONFIG = ROOT / "config" / "aura.json"
TASKS = ROOT / "config" / "tasks.json"
CLAUDE_SETTINGS = ROOT / "config" / "claude-settings.json"
# Bí mật nằm ngoài thư mục dự án để Claude không đọc được bằng công cụ tệp.
SECRETS = Path(os.environ.get("AURA_SECRETS", Path.home() / ".config" / "aura" / "secrets.json"))


def load_config():
    return json.loads(CONFIG.read_text("utf-8"))


def load_secrets():
    try:
        return json.loads(SECRETS.read_text("utf-8"))
    except FileNotFoundError:
        return {}


def save_secrets(values):
    SECRETS.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = SECRETS.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(values, f)
    os.replace(temp, SECRETS)
