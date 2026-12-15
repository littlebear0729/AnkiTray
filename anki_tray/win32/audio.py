"""Audio playback via Windows MCI (winmm): MP3/WAV, sequential queue, interruptible."""
from __future__ import annotations

import ctypes
import logging
import os
import threading

from . import api

logger = logging.getLogger(__name__)


class AudioPlayer:
    def __init__(self) -> None:
        self._cv = threading.Condition()
        self._job: tuple[int, list[str]] | None = None
        self._gen = 0
        self._active_alias: str | None = None
        self._alias_counter = 0
        self._thread = threading.Thread(target=self._run, name="AnkiAudio", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ API
    def play(self, paths: list[str] | tuple[str, ...] | None) -> None:
        """Play the given files; replaces any queued/playing sequence."""
        files = [str(p) for p in (paths or []) if p]
        with self._cv:
            self._gen += 1
            gen = self._gen
            self._job = (gen, files)
            alias = self._active_alias
            self._cv.notify()
        if alias:
            self._send(f"stop {alias}")

    def stop(self) -> None:
        self.play([])

    # ------------------------------------------------------------- internal
    def _send(self, command: str) -> int:
        try:
            return int(api.mciSendStringW(command, None, 0, None))
        except Exception:
            logger.debug("mci command failed", exc_info=True)
            return 1

    @staticmethod
    def _error_text(code: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        try:
            api.mciGetErrorStringW(code, buf, 256)
        except Exception:
            pass
        return buf.value or f"error {code}"

    def _run(self) -> None:
        while True:
            with self._cv:
                while self._job is None:
                    self._cv.wait()
                gen, paths = self._job
                self._job = None
            for path in paths:
                with self._cv:
                    if gen != self._gen:
                        break
                if not os.path.isfile(path):
                    logger.debug("audio file missing: %s", path)
                    continue
                self._play_one(gen, path)

    def _play_one(self, gen: int, path: str) -> None:
        ext = os.path.splitext(path)[1].lower()
        mci_type = "waveaudio" if ext == ".wav" else "mpegvideo"
        with self._cv:
            self._alias_counter += 1
            alias = f"AnkiTrayAudio{self._alias_counter}"
            self._active_alias = alias
        code = self._send(f'open "{path}" type {mci_type} alias {alias}')
        if code != 0:
            logger.debug("cannot open audio %s: %s", path, self._error_text(code))
            self._clear_alias(alias)
            return
        try:
            with self._cv:
                cancelled = gen != self._gen
            if cancelled:
                return
            self._send(f"setaudio {alias} volume to 1000")
            code = self._send(f"play {alias} wait")
            if code != 0:
                logger.debug("play audio failed %s: %s", path, self._error_text(code))
        finally:
            self._send(f"close {alias}")
            self._clear_alias(alias)

    def _clear_alias(self, alias: str) -> None:
        with self._cv:
            if self._active_alias == alias:
                self._active_alias = None
