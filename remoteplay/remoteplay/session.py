"""Host and guest WebRTC sessions used by the desktop interface."""
from __future__ import annotations

import asyncio
import json
from typing import Callable

from aiohttp import ClientSession as HttpClientSession
from aiohttp import WSMsgType
from aiortc import RTCPeerConnection, RTCRtpSender, RTCSessionDescription
from PySide6.QtCore import QThread, Signal

from remoteplay.capture import RegionCaptureTrack
from remoteplay.encoder import configure_encoder, install_encoder_hook
from remoteplay.ice import ice_configuration
from remoteplay.input_win import release_all, send_key
from remoteplay.profiles import profile_keys

install_encoder_hook()


def prefer_h264(pc: RTCPeerConnection) -> None:
    capabilities = RTCRtpSender.getCapabilities("video")
    h264 = [codec for codec in capabilities.codecs if codec.mimeType.lower() == "video/h264"]
    if not h264:
        return
    for transceiver in pc.getTransceivers():
        if transceiver.kind == "video":
            transceiver.setCodecPreferences(h264)


class HostSession(QThread):
    status = Signal(str)
    approval_needed = Signal()
    connected = Signal()
    disconnected = Signal()
    failed = Signal(str)

    def __init__(self, settings: dict, room: str, capture: dict, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.room = room
        self.capture = capture
        self._approval = asyncio.Event()
        self._approved = False
        self._stop = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pressed: set[str] = set()
        self._ws = None

    def _loop_ready(self) -> bool:
        return self._loop is not None and not self._loop.is_closed()

    def approve(self, allowed: bool) -> None:
        self._approved = allowed
        if self._loop_ready():
            try:
                self._loop.call_soon_threadsafe(self._approval.set)
            except RuntimeError:
                return

    def stop(self) -> None:
        self._stop = True
        if not self._loop_ready():
            return
        try:
            self._loop.call_soon_threadsafe(self._approval.set)
            if self._ws is not None:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
        except RuntimeError:
            return

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._run())
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            release_all(self._pressed)
            self._loop.close()

    async def _run(self) -> None:
        encoder = configure_encoder(
            self.settings.get("prefer_nvenc", True),
            int(self.settings.get("bitrate_kbps", 4000)) * 1000,
            int(self.settings.get("fps", 30)),
        )
        self.status.emit(
            "Using NVIDIA NVENC hardware encoding."
            if encoder == "nvenc"
            else "Using software H.264 encoding."
        )
        allowed = set(profile_keys(self.settings.get("guest_profile", "watergirl")))
        pc = RTCPeerConnection(ice_configuration(self.settings))
        track = RegionCaptureTrack(
            left=self.capture["left"],
            top=self.capture["top"],
            width=self.capture["width"],
            height=self.capture["height"],
            fps=int(self.settings.get("fps", 30)),
            hwnd=self.capture.get("hwnd"),
            output_width=int(self.settings.get("width", 1280)),
            output_height=int(self.settings.get("height", 720)),
        )
        pc.addTrack(track)
        prefer_h264(pc)
        channel = pc.createDataChannel("input")

        @channel.on("message")
        def on_message(message):
            try:
                data = json.loads(message)
                if data.get("type") != "key":
                    return
                key, down = data.get("key"), data.get("down")
                if key not in allowed or not isinstance(down, bool):
                    return
                if down:
                    if key not in self._pressed and send_key(key, True):
                        self._pressed.add(key)
                elif key in self._pressed:
                    send_key(key, False)
                    self._pressed.discard(key)
            except Exception:
                return

        signaling = self.settings["signaling"].rstrip("/")
        async with HttpClientSession() as session:
            async with session.ws_connect(f"{signaling}/ws/{self.room}?role=host") as ws:
                self._ws = ws
                self.status.emit("Room is open. Waiting for your friend...")
                try:
                    async for msg in ws:
                        if self._stop:
                            break
                        if msg.type != WSMsgType.TEXT:
                            continue
                        data = json.loads(msg.data)
                        kind = data.get("type")
                        if kind == "peer_joined":
                            self.status.emit("A friend wants to join.")
                            self._approval = asyncio.Event()
                            self._approved = False
                            self.approval_needed.emit()
                            await self._approval.wait()
                            if not self._approved:
                                await ws.send_json({"type": "rejected"})
                                self.status.emit("Join request rejected.")
                                continue
                            offer = await pc.createOffer()
                            await pc.setLocalDescription(offer)
                            await ws.send_json(
                                {
                                    "type": "offer",
                                    "sdp": pc.localDescription.sdp,
                                    "description_type": pc.localDescription.type,
                                }
                            )
                        elif kind == "answer":
                            await pc.setRemoteDescription(
                                RTCSessionDescription(
                                    sdp=data["sdp"], type=data["description_type"]
                                )
                            )
                            self.connected.emit()
                            self.status.emit("Friend connected. Streaming the game.")
                        elif kind == "peer_left":
                            release_all(self._pressed)
                            self.disconnected.emit()
                            self.status.emit("Friend disconnected.")
                finally:
                    release_all(self._pressed)
                    await pc.close()


class ClientSession(QThread):
    status = Signal(str)
    frame = Signal(object)
    connected = Signal()
    disconnected = Signal()
    failed = Signal(str)

    def __init__(self, settings: dict, room: str, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.room = room
        self._stop = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._channel = None
        self._pressed: set[str] = set()
        self._ws = None

    def stop(self) -> None:
        self._stop = True
        if self._loop is None or self._loop.is_closed() or self._ws is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
        except RuntimeError:
            return

    def send_key_event(self, key: str, down: bool) -> None:
        channel = self._channel
        if channel is None or channel.readyState != "open":
            return
        payload = json.dumps({"type": "key", "key": key, "down": down})
        if self._loop:
            self._loop.call_soon_threadsafe(channel.send, payload)
        if down:
            self._pressed.add(key)
        else:
            self._pressed.discard(key)

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._run())
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self._loop.close()

    async def _run(self) -> None:
        pc = RTCPeerConnection(ice_configuration(self.settings))

        @pc.on("track")
        def on_track(track):
            async def receive():
                while not self._stop:
                    frame = await track.recv()
                    self.frame.emit(frame.to_ndarray(format="rgb24"))

            asyncio.create_task(receive())

        @pc.on("datachannel")
        def on_datachannel(channel):
            self._channel = channel

            def mark_open():
                self.connected.emit()
                self.status.emit("Connected. Click the video and use your keyboard profile.")

            @channel.on("open")
            def on_open():
                mark_open()

            if channel.readyState == "open":
                mark_open()

        signaling = self.settings["signaling"].rstrip("/")
        async with HttpClientSession() as session:
            async with session.ws_connect(f"{signaling}/ws/{self.room}?role=client") as ws:
                self._ws = ws
                self.status.emit("Waiting for the host to approve...")
                async for msg in ws:
                    if self._stop:
                        break
                    if msg.type != WSMsgType.TEXT:
                        continue
                    data = json.loads(msg.data)
                    if data.get("type") == "offer":
                        await pc.setRemoteDescription(
                            RTCSessionDescription(
                                sdp=data["sdp"], type=data["description_type"]
                            )
                        )
                        answer = await pc.createAnswer()
                        await pc.setLocalDescription(answer)
                        await ws.send_json(
                            {
                                "type": "answer",
                                "sdp": pc.localDescription.sdp,
                                "description_type": pc.localDescription.type,
                            }
                        )
                    elif data.get("type") == "rejected":
                        raise RuntimeError("The host rejected the connection.")
                    elif data.get("type") == "peer_left":
                        self.disconnected.emit()
                        break
                if self._channel and self._channel.readyState == "open":
                    for key in list(self._pressed):
                        self._channel.send(json.dumps({"type": "key", "key": key, "down": False}))
                await pc.close()


class SignalingServerThread(QThread):
    started_ok = Signal()
    failed = Signal(str)

    def __init__(self, host: str = "0.0.0.0", port: int = 8765, parent=None):
        super().__init__(parent)
        self.host = host
        self.port = port
        self._loop: asyncio.AbstractEventLoop | None = None
        self._runner = None

    def stop(self) -> None:
        if self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)

    def run(self) -> None:
        from aiohttp import web
        from signaling_server import app

        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        async def start():
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, self.host, self.port)
            await site.start()
            self._runner = runner
            self.started_ok.emit()

        try:
            self._loop.run_until_complete(start())
            self._loop.run_forever()
        except OSError as exc:
            self.failed.emit(str(exc))
        finally:
            if self._runner is not None:
                self._loop.run_until_complete(self._runner.cleanup())
            self._loop.close()
