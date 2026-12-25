"""Filesystem paths, default configuration, and atomic JSON helpers."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PLUGIN_ROOT / "assets"
DEFAULT_MASCOT_PATH = ASSETS_DIR / "gemini-cat.png"
PIXEL_MASCOT_GIF = ASSETS_DIR / "pixel-hakimi.gif"
PIXEL_MASCOT_PNG = ASSETS_DIR / "pixel-hakimi.png"
PIXEL_STATES_DIR = ASSETS_DIR / "pixel-hakimi"
LOGO_PATH = ASSETS_DIR / "logo.png"
SOUNDS_DIR = ASSETS_DIR / "sounds"

HOME = Path.home()
DATA_DIR = HOME / ".gemini" / "antigravity" / "agy-gemini-widget"
CONFIG_PATH = DATA_DIR / "config.json"
LEDGER_PATH = DATA_DIR / "ledger.json"
LEDGER_LOCK_PATH = DATA_DIR / ".ledger.lock"
CURSORS_PATH = DATA_DIR / "cursors.json"
CUSTOM_QUOTES_PATH = DATA_DIR / "custom_quotes.json"
CUSTOM_ASSETS_DIR = DATA_DIR / "custom_assets"

BRAIN_ROOTS = [
    HOME / ".gemini" / "antigravity" / "brain",
    HOME / ".gemini" / "antigravity-cli" / "brain",
    HOME / ".gemini" / "antigravity-ide" / "brain",
]

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 19487
SERVER_BASE_URL = f"http://{SERVER_HOST}:{SERVER_PORT}"

ALL_QUOTE_CATEGORIES = [
    "rich_girl",
    "hakimi",
    "flattery",
    "glitch_cat",
    "twins",
    "care",
]

DEFAULT_CONFIG: dict[str, Any] = {
    "scale": 1.0,
    "follow_mode": "antigravity",  # "antigravity" | "desktop"
    "snap_h": "right",  # "left" | "right" | "none"
    "snap_v": "bottom",  # "top" | "bottom" | "none"
    "offset_x": 24,
    "offset_y": 32,
    "bubble_enabled": True,
    "turn_bubble_enabled": True,
    "turn_bubble_close_sec": 6,  # 0 = manual close
    "breath_enabled": True,
    "sound_enabled": True,
    "sound_set": "meow",  # "meow" | "star" | "pop" | "custom"
    "custom_press_wav": "",
    "custom_release_wav": "",
    "volume": 0.6,
    "quote_categories": list(ALL_QUOTE_CATEGORIES),
    "mascot_preset": "default",  # "default" | "pixel_mini" | "custom"
    "custom_mascot_path": "",
    "patrol_enabled": False,
    "music_react_enabled": True,
    "agy_quota_enabled": True,
    "hotkey_enabled": True,
    "currency": "CNY",  # "CNY" | "USD"
    "usd_cny_rate": 7.25,
    "api_provider": {
        "type": "none",  # "none" | "deepseek" | "openrouter" | "moonshot" | "custom"
        "api_key": "",
        "url": "",
        "auth_header": "Authorization",
        "auth_prefix": "Bearer ",
        "json_path": "",
        "currency": "CNY",
    },
}


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CUSTOM_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def read_json(path: Path, default: Any) -> Any:
    try:
        if not path.exists():
            return default
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(4):
            try:
                os.replace(tmp_name, path)
                break
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.015)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_config() -> dict[str, Any]:
    ensure_data_dir()
    raw = read_json(CONFIG_PATH, {})
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k == "api_provider" and isinstance(v, dict):
                cfg["api_provider"].update(v)
            else:
                cfg[k] = v
        if "mascot_preset" not in raw and str(raw.get("custom_mascot_path") or "").strip():
            cfg["mascot_preset"] = "custom"
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_data_dir()
    write_json_atomic(CONFIG_PATH, cfg)
