"""Hardware H.264 encoding through NVIDIA NVENC, with a software fallback."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import av
from aiortc.codecs.h264 import H264Encoder

from remoteplay.capture import _even

_ACTIVE = {
    "prefer_nvenc": True,
    "bitrate": 4_000_000,
    "fps": 30,
    "name": "software",
}


def find_ffmpeg() -> str | None:
    candidates = []
    env = os.environ.get("REMOTEPLAY_FFMPEG")
    if env:
        candidates.append(Path(env))
    here = Path(getattr(__import__("sys"), "_MEIPASS", Path(__file__).resolve().parent))
    exe_dir = Path(__import__("sys").executable).resolve().parent
    candidates.extend(
        [
            exe_dir / "ffmpeg.exe",
            exe_dir / "ffmpeg" / "ffmpeg.exe",
            here / "ffmpeg.exe",
            Path(r"C:\Users\CC\ffmpeg\bin\ffmpeg.exe"),
        ]
    )
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(Path(which))
    for path in candidates:
        if path and path.exists():
            return str(path)
    return None


def nvenc_available() -> bool:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "h264_nvenc" in (result.stdout + result.stderr)


def configure_encoder(prefer_nvenc: bool, bitrate: int, fps: int) -> str:
    _ACTIVE["prefer_nvenc"] = bool(prefer_nvenc)
    _ACTIVE["bitrate"] = max(500_000, min(int(bitrate), 20_000_000))
    _ACTIVE["fps"] = max(1, min(int(fps), 60))
    if _ACTIVE["prefer_nvenc"] and nvenc_available():
        _ACTIVE["name"] = "nvenc"
    else:
        _ACTIVE["name"] = "software"
    return _ACTIVE["name"]


def active_encoder_name() -> str:
    return _ACTIVE["name"]


class NvencH264Encoder(H264Encoder):
    """Encode frames with ffmpeg/h264_nvenc and packetize them for WebRTC."""

    def __init__(self) -> None:
        super().__init__()
        self.__target_bitrate = _ACTIVE["bitrate"]
        self.fps = _ACTIVE["fps"]
        self.ffmpeg = find_ffmpeg()
        self.proc: subprocess.Popen | None = None
        self.reader: threading.Thread | None = None
        self.buffer = bytearray()
        self.lock = threading.Lock()
        self.width = 0
        self.height = 0

    @property
    def target_bitrate(self) -> int:
        return self.__target_bitrate

    @target_bitrate.setter
    def target_bitrate(self, bitrate: int) -> None:
        self.__target_bitrate = max(500_000, min(int(bitrate), 20_000_000))

    def _stop_process(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.kill()
        except OSError:
            pass
        self.proc = None

    def _start_process(self, width: int, height: int) -> None:
        self._stop_process()
        if not self.ffmpeg:
            raise RuntimeError("ffmpeg.exe was not found for NVENC encoding")
        command = [
            self.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            f"{width}x{height}",
            "-r",
            str(self.fps),
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p1",
            "-tune",
            "ull",
            "-profile:v",
            "baseline",
            "-rc",
            "cbr",
            "-b:v",
            str(self.target_bitrate),
            "-maxrate",
            str(self.target_bitrate),
            "-bufsize",
            str(max(self.target_bitrate // 2, 500_000)),
            "-g",
            str(self.fps),
            "-bf",
            "0",
            "-delay",
            "0",
            "-zerolatency",
            "1",
            "-rc-lookahead",
            "0",
            "-forced-idr",
            "1",
            "-flush_packets",
            "1",
            "-f",
            "h264",
            "pipe:1",
        ]
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.width = width
        self.height = height
        self.buffer = bytearray()

        def read_stdout():
            assert self.proc and self.proc.stdout
            while True:
                chunk = self.proc.stdout.read(4096)
                if not chunk:
                    break
                with self.lock:
                    self.buffer.extend(chunk)

        self.reader = threading.Thread(target=read_stdout, daemon=True)
        self.reader.start()

        def drain_stderr():
            assert self.proc and self.proc.stderr
            while self.proc.stderr.read(1024):
                pass

        threading.Thread(target=drain_stderr, daemon=True).start()

    def _encode_frame(self, frame: av.VideoFrame, force_keyframe: bool):
        width = _even(frame.width)
        height = _even(frame.height)
        if frame.format.name != "yuv420p" or frame.width != width or frame.height != height:
            frame = frame.reformat(width=width, height=height, format="yuv420p")
        if (
            self.proc is None
            or self.proc.poll() is not None
            or width != self.width
            or height != self.height
        ):
            self._start_process(width, height)
        assert self.proc and self.proc.stdin
        payload = bytes(frame.to_ndarray(format="yuv420p"))
        try:
            self.proc.stdin.write(payload)
            self.proc.stdin.flush()
        except OSError as exc:
            self._stop_process()
            raise RuntimeError(f"NVENC encoder stopped: {exc}") from exc

        deadline = time.time() + 0.2
        data = b""
        while time.time() < deadline:
            with self.lock:
                if self.buffer:
                    data = bytes(self.buffer)
                    self.buffer.clear()
                    break
            time.sleep(0.002)
        if not data:
            return
        pending = getattr(self, "_pending", b"") + data
        starts = []
        index = 0
        while True:
            found = pending.find(b"\x00\x00\x01", index)
            if found == -1:
                break
            starts.append(found)
            index = found + 3
        if len(starts) < 2:
            self._pending = pending
            return
        complete = pending[: starts[-1]]
        self._pending = pending[starts[-1] :]
        if complete:
            yield from self._split_bitstream(complete)

    def __del__(self):
        self._stop_process()


class FlexibleSoftwareEncoder(H264Encoder):
    """Software H.264 encoder that honors the user bitrate above aiortc's 3 Mbps cap."""

    def __init__(self) -> None:
        super().__init__()
        self.__target_bitrate = _ACTIVE["bitrate"]

    @property
    def target_bitrate(self) -> int:
        return self.__target_bitrate

    @target_bitrate.setter
    def target_bitrate(self, bitrate: int) -> None:
        self.__target_bitrate = max(500_000, min(int(bitrate), 20_000_000))


def install_encoder_hook() -> None:
    import aiortc.codecs as codecs
    import aiortc.rtcrtpsender as sender

    original = codecs.get_encoder

    def hooked(codec):
        if codec.mimeType.lower() == "video/h264":
            if _ACTIVE["name"] == "nvenc":
                return NvencH264Encoder()
            return FlexibleSoftwareEncoder()
        return original(codec)

    codecs.get_encoder = hooked
    sender.get_encoder = hooked
