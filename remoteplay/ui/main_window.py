"""PySide6 interface for hosting or joining a RemotePlay session."""
from __future__ import annotations

import socket
from urllib.parse import urlparse

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from remoteplay.config import load_config, save_config
from remoteplay.encoder import active_encoder_name, configure_encoder, nvenc_available
from remoteplay.invite import encode_invite, invite_pixmap, make_room, parse_invite
from remoteplay.profiles import PROFILES, QT_KEY_NAMES, profile_keys, profile_label
from remoteplay.session import ClientSession, HostSession, SignalingServerThread
from remoteplay.windows import detect_game_window, list_windows, window_rect

STYLE = """
QMainWindow, QWidget { background: #10141c; color: #e8eef7; font-size: 14px; }
QLabel#title { font-size: 28px; font-weight: 700; }
QLabel#muted { color: #93a0b5; }
QLabel#room { font-size: 32px; font-weight: 700; letter-spacing: 4px; color: #7ee0c3; }
QFrame#card { background: #18202c; border: 1px solid #2a3648; border-radius: 16px; }
QPushButton {
    background: #2d6cdf; color: white; border: none; border-radius: 10px;
    padding: 10px 16px; font-weight: 600;
}
QPushButton:hover { background: #3b7af0; }
QPushButton#secondary { background: #243044; }
QPushButton#danger { background: #b44545; }
QLineEdit, QComboBox, QSpinBox {
    background: #0f1520; border: 1px solid #314056; border-radius: 8px; padding: 8px;
}
QSlider::groove:horizontal { height: 6px; background: #314056; border-radius: 3px; }
QSlider::handle:horizontal { width: 16px; background: #7ee0c3; margin: -6px 0; border-radius: 8px; }
"""


def card() -> QFrame:
    frame = QFrame()
    frame.setObjectName("card")
    return frame


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connection settings")
        self.setMinimumWidth(560)
        self.settings = dict(settings)
        layout = QFormLayout(self)
        self.signaling = QLineEdit(settings["signaling"])
        self.stun = QLineEdit(settings["stun"])
        self.turn_url = QLineEdit(settings["turn_url"])
        self.turn_user = QLineEdit(settings["turn_username"])
        self.turn_pass = QLineEdit(settings["turn_password"])
        self.turn_pass.setEchoMode(QLineEdit.Password)
        layout.addRow("Signaling URL", self.signaling)
        layout.addRow("STUN server", self.stun)
        layout.addRow("TURN URL", self.turn_url)
        layout.addRow("TURN username", self.turn_user)
        layout.addRow("TURN password", self.turn_pass)
        hint = QLabel("TURN is used when a direct connection cannot cross the router.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self) -> dict:
        self.settings.update(
            {
                "signaling": self.signaling.text().strip(),
                "stun": self.stun.text().strip(),
                "turn_url": self.turn_url.text().strip(),
                "turn_username": self.turn_user.text().strip(),
                "turn_password": self.turn_pass.text(),
            }
        )
        return self.settings


class VideoView(QLabel):
    def __init__(self):
        super().__init__("Waiting for video...")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(960, 540)
        self.setStyleSheet("background:#0b0f16; border-radius:12px; color:#93a0b5;")
        self.setFocusPolicy(Qt.StrongFocus)
        self._session: ClientSession | None = None
        self._profile = "watergirl"

    def bind(self, session: ClientSession, profile: str) -> None:
        self._session = session
        self._profile = profile
        self.setFocus()

    def show_frame(self, frame: np.ndarray) -> None:
        height, width, _ = frame.shape
        image = QImage(frame.data, width, height, width * 3, QImage.Format_RGB888).copy()
        self.setPixmap(
            QPixmap.fromImage(image).scaled(
                self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        )

    def _send(self, event, down: bool) -> None:
        if self._session is None:
            return
        key = QT_KEY_NAMES.get(event.key())
        if key and key in profile_keys(self._profile):
            self._session.send_key_event(key, down)
            event.accept()

    def keyPressEvent(self, event):
        if event.isAutoRepeat():
            return
        self._send(event, True)

    def keyReleaseEvent(self, event):
        if event.isAutoRepeat():
            return
        self._send(event, False)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RemotePlay")
        self.resize(1180, 760)
        self.settings = load_config()
        self.host_session: HostSession | None = None
        self.client_session: ClientSession | None = None
        self.signaling_thread: SignalingServerThread | None = None
        self.selected_hwnd = None
        self.room = ""

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 24, 24, 24)

        header = QHBoxLayout()
        title = QLabel("RemotePlay")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch()
        settings_btn = QPushButton("Settings")
        settings_btn.setObjectName("secondary")
        settings_btn.clicked.connect(self.open_settings)
        header.addWidget(settings_btn)
        layout.addLayout(header)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._home_page())
        self.stack.addWidget(self._host_page())
        self.stack.addWidget(self._join_page())
        self.stack.addWidget(self._play_page())
        layout.addWidget(self.stack)

        self.status = QLabel("Ready.")
        self.status.setObjectName("muted")
        layout.addWidget(self.status)

        self.window_timer = QTimer(self)
        self.window_timer.timeout.connect(self.refresh_windows)
        self.setStyleSheet(STYLE)

    def _home_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        subtitle = QLabel("Host a browser game on this PC, or join a friend over the Internet.")
        subtitle.setObjectName("muted")
        layout.addWidget(subtitle)
        row = QHBoxLayout()
        host_card = card()
        host_layout = QVBoxLayout(host_card)
        host_layout.addWidget(QLabel("Host a game"))
        host_text = QLabel("Detect the game window, create a room, and invite a friend with a QR code.")
        host_text.setWordWrap(True)
        host_text.setObjectName("muted")
        host_layout.addWidget(host_text)
        host_btn = QPushButton("Start hosting")
        host_btn.clicked.connect(self.open_host)
        host_layout.addWidget(host_btn)
        join_card = card()
        join_layout = QVBoxLayout(join_card)
        join_layout.addWidget(QLabel("Join a friend"))
        join_text = QLabel("Enter a room code or paste the invitation from the host.")
        join_text.setWordWrap(True)
        join_text.setObjectName("muted")
        join_layout.addWidget(join_text)
        join_btn = QPushButton("Join session")
        join_btn.clicked.connect(lambda: self.stack.setCurrentIndex(2))
        join_layout.addWidget(join_btn)
        row.addWidget(host_card)
        row.addWidget(join_card)
        layout.addLayout(row)
        layout.addStretch()
        return page

    def _host_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)

        left = card()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Game window"))
        self.window_box = QComboBox()
        self.window_box.currentIndexChanged.connect(self._show_selected_window)
        left_layout.addWidget(self.window_box)
        detect = QPushButton("Detect game window")
        detect.clicked.connect(self.detect_window)
        left_layout.addWidget(detect)
        refresh = QPushButton("Refresh windows")
        refresh.setObjectName("secondary")
        refresh.clicked.connect(self.refresh_windows)
        left_layout.addWidget(refresh)
        self.window_info = QLabel("No window selected.")
        self.window_info.setObjectName("muted")
        self.window_info.setWordWrap(True)
        left_layout.addWidget(self.window_info)

        left_layout.addWidget(QLabel("Stream"))
        form = QFormLayout()
        self.resolution = QComboBox()
        self.resolution.addItems(["854x480", "1280x720", "1920x1080"])
        self.fps = QComboBox()
        self.fps.addItems(["15", "24", "30", "60"])
        self.bitrate = QSlider(Qt.Horizontal)
        self.bitrate.setRange(1000, 12000)
        self.bitrate.setSingleStep(500)
        self.bitrate_label = QLabel()
        self.bitrate.valueChanged.connect(self._update_bitrate_label)
        self.nvenc = QCheckBox("Use RTX hardware encoding when available")
        form.addRow("Resolution", self.resolution)
        form.addRow("FPS", self.fps)
        form.addRow("Bitrate", self.bitrate)
        form.addRow("", self.bitrate_label)
        left_layout.addLayout(form)
        left_layout.addWidget(self.nvenc)

        left_layout.addWidget(QLabel("Keyboard profiles"))
        self.host_profile = QComboBox()
        self.guest_profile = QComboBox()
        for key, profile in PROFILES.items():
            self.host_profile.addItem(profile["label"], key)
            self.guest_profile.addItem(profile["label"], key)
        left_layout.addWidget(QLabel("Host player"))
        left_layout.addWidget(self.host_profile)
        left_layout.addWidget(QLabel("Guest player"))
        left_layout.addWidget(self.guest_profile)
        self.profile_hint = QLabel()
        self.profile_hint.setObjectName("muted")
        self.profile_hint.setWordWrap(True)
        left_layout.addWidget(self.profile_hint)
        self.host_profile.currentIndexChanged.connect(self._update_profile_hint)
        self.guest_profile.currentIndexChanged.connect(self._update_profile_hint)

        self.start_host_btn = QPushButton("Create room")
        self.start_host_btn.clicked.connect(self.start_host)
        left_layout.addWidget(self.start_host_btn)
        back = QPushButton("Back")
        back.setObjectName("secondary")
        back.clicked.connect(self.go_home)
        left_layout.addWidget(back)
        left_layout.addStretch()

        right = card()
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(QLabel("Invitation"))
        self.room_label = QLabel("--------")
        self.room_label.setObjectName("room")
        self.room_label.setAlignment(Qt.AlignCenter)
        right_layout.addWidget(self.room_label)
        self.qr_label = QLabel("Create a room to show the QR invitation.")
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setMinimumSize(280, 280)
        right_layout.addWidget(self.qr_label)
        self.invite_label = QLabel("")
        self.invite_label.setObjectName("muted")
        self.invite_label.setWordWrap(True)
        right_layout.addWidget(self.invite_label)
        copy_btn = QPushButton("Copy invitation")
        copy_btn.setObjectName("secondary")
        copy_btn.clicked.connect(self.copy_invite)
        right_layout.addWidget(copy_btn)
        self.host_status = QLabel("Room not created yet.")
        self.host_status.setWordWrap(True)
        right_layout.addWidget(self.host_status)
        right_layout.addStretch()

        layout.addWidget(left, 3)
        layout.addWidget(right, 2)
        return page

    def _join_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        box = card()
        box_layout = QVBoxLayout(box)
        box_layout.addWidget(QLabel("Join a session"))
        self.join_input = QLineEdit()
        self.join_input.setPlaceholderText("Room code or RP1 invitation")
        box_layout.addWidget(self.join_input)
        self.join_profile = QComboBox()
        for key, profile in PROFILES.items():
            self.join_profile.addItem(profile["label"], key)
        box_layout.addWidget(QLabel("Your keyboard profile"))
        box_layout.addWidget(self.join_profile)
        connect = QPushButton("Connect")
        connect.clicked.connect(self.start_join)
        box_layout.addWidget(connect)
        back = QPushButton("Back")
        back.setObjectName("secondary")
        back.clicked.connect(self.go_home)
        box_layout.addWidget(back)
        layout.addWidget(box)
        layout.addStretch()
        return page

    def _play_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.video = VideoView()
        layout.addWidget(self.video, 1)
        leave = QPushButton("Leave session")
        leave.setObjectName("danger")
        leave.clicked.connect(self.leave_session)
        layout.addWidget(leave)
        return page

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == QDialog.Accepted:
            self.settings = dialog.values()
            save_config(self.settings)
            self.status.setText("Settings saved.")

    def open_host(self) -> None:
        self._apply_settings_to_host_form()
        self.refresh_windows()
        self.detect_window()
        self.window_timer.start(1500)
        self.stack.setCurrentIndex(1)

    def go_home(self) -> None:
        self.leave_session()
        self.window_timer.stop()
        self.stack.setCurrentIndex(0)

    def _apply_settings_to_host_form(self) -> None:
        wanted = f"{self.settings['width']}x{self.settings['height']}"
        index = self.resolution.findText(wanted)
        self.resolution.setCurrentIndex(index if index >= 0 else 1)
        self.fps.setCurrentText(str(self.settings["fps"]))
        self.bitrate.setValue(int(self.settings["bitrate_kbps"]))
        self.nvenc.setChecked(bool(self.settings["prefer_nvenc"]))
        self._set_combo(self.host_profile, self.settings["host_profile"])
        self._set_combo(self.guest_profile, self.settings["guest_profile"])
        self._set_combo(self.join_profile, self.settings["guest_profile"])
        self._update_bitrate_label()
        self._update_profile_hint()

    def _set_combo(self, combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _update_bitrate_label(self) -> None:
        self.bitrate_label.setText(f"{self.bitrate.value()} kbps")

    def _update_profile_hint(self) -> None:
        host = self.host_profile.currentData()
        guest = self.guest_profile.currentData()
        self.profile_hint.setText(
            f"Host: {PROFILES[host]['hint']}  Guest: {PROFILES[guest]['hint']}"
        )

    def refresh_windows(self) -> None:
        current = self.window_box.currentData()
        self.window_box.blockSignals(True)
        self.window_box.clear()
        for window in list_windows():
            self.window_box.addItem(window.label, window.hwnd)
        self.window_box.blockSignals(False)
        if current:
            index = self.window_box.findData(current)
            if index >= 0:
                self.window_box.setCurrentIndex(index)
        self._show_selected_window()

    def detect_window(self) -> None:
        window = detect_game_window()
        if window is None:
            self.status.setText("No visible window was found.")
            return
        self.refresh_windows()
        index = self.window_box.findData(window.hwnd)
        if index >= 0:
            self.window_box.setCurrentIndex(index)
        self._show_selected_window()
        self.status.setText(f"Detected: {window.title}")

    def _show_selected_window(self) -> None:
        hwnd = self.window_box.currentData()
        self.selected_hwnd = hwnd
        rect = window_rect(hwnd) if hwnd else None
        if rect is None:
            self.window_info.setText("Select a visible game window.")
            return
        left, top, width, height = rect
        self.window_info.setText(f"Capture area: {width}×{height} at ({left}, {top})")

    def _collect_host_settings(self) -> None:
        width, height = self.resolution.currentText().split("x")
        self.settings.update(
            {
                "width": int(width),
                "height": int(height),
                "fps": int(self.fps.currentText()),
                "bitrate_kbps": int(self.bitrate.value()),
                "prefer_nvenc": self.nvenc.isChecked(),
                "host_profile": self.host_profile.currentData(),
                "guest_profile": self.guest_profile.currentData(),
            }
        )
        save_config(self.settings)

    def _ensure_local_signaling(self) -> None:
        parsed = urlparse(self.settings["signaling"])
        if parsed.hostname not in {"127.0.0.1", "localhost"}:
            return
        port = parsed.port or 8765
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        self.signaling_thread = SignalingServerThread(port=port)
        self.signaling_thread.start()

    def start_host(self) -> None:
        self._collect_host_settings()
        self._show_selected_window()
        rect = window_rect(self.selected_hwnd) if self.selected_hwnd else None
        if rect is None:
            QMessageBox.warning(self, "RemotePlay", "Select a visible game window first.")
            return
        self._ensure_local_signaling()
        self.room = make_room()
        invite = encode_invite(self.room, self.settings["signaling"])
        self.room_label.setText(self.room)
        self.qr_label.setPixmap(invite_pixmap(invite))
        self.invite_label.setText(invite)
        encoder = configure_encoder(
            self.settings["prefer_nvenc"],
            self.settings["bitrate_kbps"] * 1000,
            self.settings["fps"],
        )
        gpu = "RTX NVENC ready" if nvenc_available() else "NVENC not available"
        self.host_status.setText(f"Creating room with {encoder} encoding. {gpu}.")
        left, top, width, height = rect
        self.host_session = HostSession(
            self.settings,
            self.room,
            {"hwnd": self.selected_hwnd, "left": left, "top": top, "width": width, "height": height},
        )
        self.host_session.status.connect(self._set_host_status)
        self.host_session.approval_needed.connect(self._approve_guest)
        self.host_session.failed.connect(self._session_failed)
        self.host_session.start()
        self.start_host_btn.setEnabled(False)
        self.status.setText(f"Room {self.room} created.")

    def copy_invite(self) -> None:
        if not self.room:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(encode_invite(self.room, self.settings["signaling"]))
        self.status.setText("Invitation copied.")

    def _set_host_status(self, text: str) -> None:
        self.host_status.setText(text)
        self.status.setText(text)

    def _approve_guest(self) -> None:
        answer = QMessageBox.question(
            self,
            "RemotePlay",
            "A friend wants to join and control the guest keys. Allow this connection?",
        )
        if self.host_session:
            self.host_session.approve(answer == QMessageBox.Yes)

    def start_join(self) -> None:
        room, signaling = parse_invite(self.join_input.text())
        if not room:
            QMessageBox.warning(self, "RemotePlay", "Enter a room code or invitation.")
            return
        if signaling:
            self.settings["signaling"] = signaling
            save_config(self.settings)
        self.settings["guest_profile"] = self.join_profile.currentData()
        save_config(self.settings)
        self.client_session = ClientSession(self.settings, room)
        self.client_session.status.connect(self.status.setText)
        self.client_session.frame.connect(self.video.show_frame)
        self.client_session.failed.connect(self._session_failed)
        self.client_session.disconnected.connect(lambda: self.status.setText("Host disconnected."))
        self.video.bind(self.client_session, self.settings["guest_profile"])
        self.client_session.start()
        self.stack.setCurrentIndex(3)
        self.status.setText("Connecting...")

    def leave_session(self) -> None:
        if self.host_session:
            try:
                self.host_session.stop()
                self.host_session.wait(1500)
            except RuntimeError:
                pass
            self.host_session = None
            self.start_host_btn.setEnabled(True)
        if self.client_session:
            try:
                self.client_session.stop()
                self.client_session.wait(1500)
            except RuntimeError:
                pass
            self.client_session = None
        if self.stack.currentIndex() == 3:
            self.stack.setCurrentIndex(2)

    def _session_failed(self, message: str) -> None:
        self.status.setText(message)
        QMessageBox.warning(self, "RemotePlay", message)

    def closeEvent(self, event) -> None:
        self.leave_session()
        if self.signaling_thread:
            self.signaling_thread.stop()
            self.signaling_thread.wait(1500)
        save_config(self.settings)
        super().closeEvent(event)
