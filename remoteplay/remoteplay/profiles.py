"""Keyboard profiles for the host player and the remote guest."""
from __future__ import annotations

PROFILES = {
    "fireboy": {
        "label": "Fireboy — arrow keys",
        "keys": ("up", "down", "left", "right", "space", "enter"),
        "hint": "Arrow keys to move, Space and Enter for menus.",
    },
    "watergirl": {
        "label": "Watergirl — WASD",
        "keys": ("w", "a", "s", "d", "space", "enter"),
        "hint": "WASD to move, Space and Enter for menus.",
    },
    "both": {
        "label": "All game keys",
        "keys": ("w", "a", "s", "d", "up", "down", "left", "right", "space", "enter"),
        "hint": "WASD, arrows, Space and Enter.",
    },
}

# Qt key codes used by the guest window.
QT_KEY_NAMES = {
    0x57: "w",
    0x41: "a",
    0x53: "s",
    0x44: "d",
    0x01000013: "up",
    0x01000015: "down",
    0x01000012: "left",
    0x01000014: "right",
    0x20: "space",
    0x01000004: "enter",
    0x01000005: "enter",
}


def profile_keys(name: str) -> tuple[str, ...]:
    return PROFILES.get(name, PROFILES["both"])["keys"]


def profile_label(name: str) -> str:
    return PROFILES.get(name, PROFILES["both"])["label"]
