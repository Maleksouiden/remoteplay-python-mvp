"""Room codes and QR invitation payloads."""
from __future__ import annotations

import io
import secrets
import string

import qrcode
from PIL.ImageQt import ImageQt
from PySide6.QtGui import QPixmap

PREFIX = "RP1"


def make_room() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))


def encode_invite(room: str, signaling: str) -> str:
    return f"{PREFIX}|{room.strip().upper()}|{signaling.strip()}"


def parse_invite(text: str) -> tuple[str, str | None]:
    value = (text or "").strip()
    if value.upper().startswith(PREFIX + "|"):
        parts = value.split("|", 2)
        if len(parts) == 3 and parts[1]:
            return parts[1].strip().upper(), parts[2].strip() or None
    return value.upper(), None


def invite_pixmap(payload: str, box_size: int = 8) -> QPixmap:
    image = qrcode.make(payload, border=2, box_size=box_size)
    return QPixmap.fromImage(ImageQt(image.convert("RGB")))


def invite_png_bytes(payload: str) -> bytes:
    image = qrcode.make(payload, border=2, box_size=8)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
