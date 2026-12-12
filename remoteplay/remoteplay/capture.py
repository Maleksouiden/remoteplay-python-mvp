import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

import mss
import numpy as np
from aiortc import VideoStreamTrack
from aiortc.mediastreams import VIDEO_CLOCK_RATE, VIDEO_TIME_BASE, MediaStreamError
from av import VideoFrame

from remoteplay.windows import window_rect


def _even(value: int) -> int:
    return max(2, int(value) - (int(value) % 2))


class RegionCaptureTrack(VideoStreamTrack):
    """Captures a desktop rectangle or a live game window and scales it for encoding."""

    def __init__(
        self,
        left=0,
        top=0,
        width=1280,
        height=720,
        fps=30,
        hwnd=None,
        output_width=None,
        output_height=None,
    ):
        super().__init__()
        self.region = {
            "left": int(left),
            "top": int(top),
            "width": _even(width),
            "height": _even(height),
        }
        self.hwnd = int(hwnd) if hwnd else None
        self.fps = max(1, min(int(fps), 60))
        self.output_width = _even(output_width or self.region["width"])
        self.output_height = _even(output_height or self.region["height"])
        self._sct = None
        # MSS on Windows keeps GDI handles in thread-local storage, so grab()
        # must run on the same thread that created the mss instance.
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capture")

    def set_output_size(self, width: int, height: int) -> None:
        self.output_width = _even(width)
        self.output_height = _even(height)

    async def next_timestamp(self):
        if self.readyState != "live":
            raise MediaStreamError
        step = int(VIDEO_CLOCK_RATE / self.fps)
        if hasattr(self, "_timestamp"):
            self._timestamp += step
            wait = self._start + (self._timestamp / VIDEO_CLOCK_RATE) - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
        else:
            self._start = time.time()
            self._timestamp = 0
        return self._timestamp, VIDEO_TIME_BASE

    def _refresh_region(self) -> None:
        if not self.hwnd:
            return
        rect = window_rect(self.hwnd)
        if rect is None:
            return
        left, top, width, height = rect
        self.region = {
            "left": left,
            "top": top,
            "width": _even(width),
            "height": _even(height),
        }

    def _grab_bgr(self):
        if self._sct is None:
            self._sct = mss.mss()
        self._refresh_region()
        shot = self._sct.grab(self.region)
        return np.asarray(shot)[:, :, :3].copy()

    def _close_sct(self):
        if self._sct is not None:
            self._sct.close()
            self._sct = None

    async def recv(self):
        pts, time_base = await self.next_timestamp()
        loop = asyncio.get_running_loop()
        frame = await loop.run_in_executor(self._executor, self._grab_bgr)
        video = VideoFrame.from_ndarray(frame, format="bgr24")
        if video.width != self.output_width or video.height != self.output_height:
            video = video.reformat(
                width=self.output_width,
                height=self.output_height,
                format="yuv420p",
            )
        video.pts = pts
        video.time_base = time_base
        return video

    def stop(self):
        try:
            self._executor.submit(self._close_sct).result(timeout=2)
        except Exception:
            pass
        finally:
            self._executor.shutdown(wait=False)
            super().stop()
