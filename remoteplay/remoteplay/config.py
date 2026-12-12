"""Persistent RemotePlay settings."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path

DEFAULTS = {
    "signaling": "ws://127.0.0.1:8765",
    "stun": "stun:stun.l.google.com:19302",
    "turn_url": "",
    "turn_username": "",
    "turn_password": "",
    "width": 1280,
    "height": 720,
    "fps": 30,
    "bitrate_kbps": 4000,
    "prefer_nvenc": True,
    "host_profile": "fireboy",
    "guest_profile": "watergirl",
    "auto_detect": True,
}


def config_dir() -> Path:
    root = Path(os.environ.get("APPDATA") or Path.home())
    path = root / "RemotePlay"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> dict:
    data = deepcopy(DEFAULTS)
    path = config_path()
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                data.update({key: saved[key] for key in DEFAULTS if key in saved})
        except (OSError, json.JSONDecodeError):
            pass
    return data


def save_config(data: dict) -> None:
    merged = deepcopy(DEFAULTS)
    merged.update({key: data[key] for key in DEFAULTS if key in data})
    config_path().write_text(json.dumps(merged, indent=2), encoding="utf-8")
