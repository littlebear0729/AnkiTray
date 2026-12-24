"""Application controller: hidden message window, tray, popup, settings, worker."""
from __future__ import annotations

import collections
import ctypes
import logging
import os
import sys
import threading
from typing import Any

from . import logging_setup, paths
from .config import Config
from .core.messages import AppState
from .core.worker import CoreWorker
from .ui.review_popup import ReviewPopup
from .ui.settings_dialog import SettingsDialog
from .win32 import api, autostart, window
from .win32.audio import AudioPlayer
from .win32.hotkeys import HotkeyManager
from .win32.tray import TrayIcon

logger = logging.getLogger(__name__)

HIDDEN_CLASS = "AnkiTrayHidden"
MUTEX_NAME = "Local\\AnkiTray.SingleInstance"

WM_APP_TRAY = api.WM_APP + 1
WM_APP_STATE = api.WM_APP + 2
WM_APP_SHOW = api.WM_APP + 3
WM_APP_RELEASE = api.WM_APP + 4

MENU_TOGGLE = 1
MENU_SYNC = 2
MENU_SETTINGS = 3
MENU_AUTOSTART = 4
MENU_EXIT = 5

WM_QUERYENDSESSION = 0x0011


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "anki_tray", rel)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel)


class AnkiTrayApp:
    def __init__(self) -> None:
        self.already_running = False
        self._quitting = False
        self._mutex = None
        self._hidden_hwnd = 0
        self._wm_taskbar_created = 0
        self._states: collections.deque[AppState] = collections.deque()
        self._states_lock = threading.Lock()
        self._latest_state = AppState()
        self._settings: SettingsDialog | None = None
        self._popup: ReviewPopup | None = None
        self._tray: TrayIcon | None = None
        self._audio: AudioPlayer | None = None
        self._hotkeys: HotkeyManager | None = None
        self._worker: CoreWorker | None = None
        self._icon_path = resource_path(os.path.join("assets", "tray.ico"))
        self.cfg = self._load_config()

        if not self._acquire_single_instance():
            self.already_running = True
            return

        window.enable_dpi_awareness()
        self._wm_taskbar_created = int(
            api.RegisterWindowMessageW("TaskbarCreated") or 0
        )
        self._create_hidden_window()
        self._audio = AudioPlayer()
        self._popup = ReviewPopup(
            callbacks={
                "reveal": self._on_reveal,
                "answer": self._on_answer,
                "hide": self.hide_popup,
                "audio": self._on_audio,
                "open_settings": self._on_popup_open_settings,
                "full_sync": self._on_full_sync,
                "retry": self._on_retry,
                "refresh": self._on_refresh,
                "should_auto_hide": lambda: bool(self.cfg.auto_hide),
                "should_show_header": lambda: bool(self.cfg.show_header),
                "resized": lambda w, h: self.cfg.update_window_size(w, h),
            },
            preferred_position=(int(self.cfg.window_x), int(self.cfg.window_y)),
            preferred_size=(int(self.cfg.window_w), int(self.cfg.window_h)),
        )
        self._hotkeys = HotkeyManager(self._hidden_hwnd)
        if self.cfg.hotkey:
            if not self._hotkeys.apply(self.cfg.hotkey):
                logger.warning("global hotkey not available at startup: %s", self.cfg.hotkey)
        self._tray = TrayIcon(
            self._hidden_hwnd, WM_APP_TRAY, self._icon_path, "Anki 托盘复习"
        )
        self._tray.add()
        self._worker = CoreWorker(
            self.cfg, str(paths.collection_path()), self._emit_from_worker
        )
        self._worker.start()

    # ------------------------------------------------------------------ start
    def _load_config(self) -> Config:
        try:
            return Config.load()
        except Exception:
            logger.exception("config load failed; falling back to defaults")
            try:
                p = paths.config_path()
                if p.exists():
                    p.replace(p.with_suffix(".json.bad"))
            except Exception:
                pass
            cfg = Config()
            try:
                cfg.save()
            except Exception:
                logger.exception("saving default config failed")
            return cfg

    def _acquire_single_instance(self) -> bool:
        ctypes.set_last_error(0)
        handle = api.CreateMutexW(None, False, MUTEX_NAME)
        err = ctypes.get_last_error()
        if handle and err == api.ERROR_ALREADY_EXISTS:
            existing = api.FindWindowW(HIDDEN_CLASS, None)
            if existing:
                api.PostMessageW(existing, WM_APP_SHOW, 0, 0)
            if handle:
                api.CloseHandle(handle)
            return False
        self._mutex = handle
        return True

    def _create_hidden_window(self) -> None:
        window.register_class(HIDDEN_CLASS, self._hidden_wndproc)
        hwnd = api.CreateWindowExW(
            0,
            HIDDEN_CLASS,
            "AnkiTrayHidden",
            api.WS_OVERLAPPED,
            0,
            0,
            0,
            0,
            None,
            None,
            window.hinstance(),
            None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hidden_hwnd = int(hwnd)

    # ------------------------------------------------------------- hidden wnd
    def _hidden_wndproc(self, hwnd, msg, wparam, lparam):
        try:
            return self._hidden_message(int(hwnd), int(msg), int(wparam), int(lparam))
        except Exception:
            logger.exception("hidden wndproc error msg=0x%x", msg)
            return api.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _hidden_message(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_APP_TRAY:
            event = api.loword(lparam)
            if event == api.WM_LBUTTONUP:
                self._toggle_popup()
            elif event == api.WM_RBUTTONUP:
                self._show_tray_menu()
            return 0
        if msg == api.WM_HOTKEY:
            self._toggle_popup()
            return 0
        if msg == WM_APP_SHOW:
            self.show_popup()
            return 0
        if msg == WM_APP_RELEASE:
            self._release_collection()
            return 0
        if msg == WM_APP_STATE:
            self._drain_states()
            return 0
        if self._wm_taskbar_created and msg == self._wm_taskbar_created:
            if self._tray and not self._quitting:
                ok = self._tray.add()
                logger.info("TaskbarCreated received; re-added tray icon (ok=%s)", ok)
            return 0
        if msg == api.WM_CLOSE:
            self._request_quit()
            return 0
        if msg == WM_QUERYENDSESSION:
            return 1
        if msg == api.WM_DESTROY:
            return 0
        return api.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ------------------------------------------------------------------ tray
    def _show_tray_menu(self) -> None:
        items = [
            (MENU_TOGGLE, "隐藏复习" if self._popup and self._popup.is_visible() else "显示复习", False),
            (MENU_SYNC, "立即同步", False),
            (MENU_SETTINGS, "设置…", False),
            (0, "", False),
            (MENU_AUTOSTART, "开机自启", bool(self.cfg.autostart)),
            (0, "", False),
            (MENU_EXIT, "退出", False),
        ]
        cmd = self._tray.show_menu(items) if self._tray else 0
        if cmd == MENU_TOGGLE:
            self._toggle_popup()
        elif cmd == MENU_SYNC:
            self._submit("sync")
        elif cmd == MENU_SETTINGS:
            self.open_settings()
        elif cmd == MENU_AUTOSTART:
            self._toggle_autostart()
        elif cmd == MENU_EXIT:
            self._request_quit()

    def _toggle_autostart(self) -> None:
        new_value = not bool(self.cfg.autostart)
        if autostart.set_enabled(new_value):
            self.cfg.set_autostart_flag(new_value)
        else:
            logger.warning("could not update autostart setting")

    # ----------------------------------------------------------------- popup
    def _toggle_popup(self) -> None:
        if self._quitting:
            return
        if self._popup and self._popup.is_visible():
            self.hide_popup()
        elif self._popup and self._popup.seconds_since_deactivated() < 0.35:
            # Popup auto-hid because this tray click took focus; keep it hidden.
            pass
        else:
            self.show_popup()

    def show_popup(self) -> None:
        if self._quitting or not self._popup:
            return
        if self._popup.is_visible():
            self._popup.show_window()  # bring to front
            return
        self._popup.show_window()
        self._submit("show")

    def hide_popup(self) -> None:
        if not self._popup or not self._popup.is_visible():
            return
        self._popup.hide_window()
        self._save_popup_position()
        self._submit("hide")

    def _release_collection(self) -> None:
        """Close the Anki collection on request (e.g. from CLI/TUI) while staying in tray."""
        if self._quitting:
            return
        if self._popup and self._popup.is_visible():
            self._popup.hide_window()
            self._save_popup_position()
        self._submit("release_collection")

    def _save_popup_position(self) -> None:
        if not self._popup or not self._popup.hwnd:
            return
        rc = window.get_window_rect(self._popup.hwnd)
        self.cfg.update_window_position(rc.left, rc.top)
        self.cfg.update_window_size(rc.right - rc.left, rc.bottom - rc.top)

    def _on_reveal(self) -> None:
        self._submit("reveal")

    def _on_answer(self, rating: int) -> None:
        self._submit("answer", rating=rating)

    def _on_audio(self, paths_: list[str]) -> None:
        if self._audio:
            self._audio.play(paths_)

    def _on_popup_open_settings(self) -> None:
        self.hide_popup()
        self.open_settings()

    def _on_full_sync(self, upload: bool) -> None:
        self._submit("full_sync", upload=upload)

    def _on_retry(self) -> None:
        self._submit("show")

    def _on_refresh(self) -> None:
        self._submit("show")

    # -------------------------------------------------------------- settings
    def open_settings(self) -> None:
        if self._quitting:
            return
        if self._settings is None:
            self._settings = SettingsDialog(
                {
                    "save": self._on_settings_save,
                    "sync": self._on_settings_sync,
                    "closed": self._on_settings_closed,
                }
            )
        values = {
            "username": self.cfg.username,
            "has_saved_password": bool(self.cfg.password_enc),
            "has_hkey": bool(self.cfg.hkey),
            "remember_password": self.cfg.remember_password,
            "deck_name": self.cfg.deck_name,
            "hotkey": self.cfg.hotkey,
            "auto_hide": self.cfg.auto_hide,
            "show_header": bool(self.cfg.show_header),
            "sync_interval_min": self.cfg.sync_interval_min,
            "autostart": bool(self.cfg.autostart),
        }
        self._settings.show(values, self._latest_state)
        self._submit("refresh_decks")

    def _on_settings_save(self, settings: dict[str, Any], password: str) -> None:
        # Apply header visibility immediately so the popup reflects it at once.
        if "show_header" in settings:
            self.cfg.show_header = bool(settings["show_header"])
            if self._popup:
                self._popup.refresh_preferences()
        hotkey = str(settings.get("hotkey") or "")
        if self._hotkeys:
            ok = self._hotkeys.apply(hotkey)
            if not ok:
                api.MessageBoxW(
                    self._settings.hwnd if self._settings else None,
                    "全局热键注册失败：格式无效或已被其他程序占用。\n复习快捷键（空格 / 1-4）不受影响。",
                    "Anki 托盘复习",
                    api.MB_OK | api.MB_ICONWARNING,
                )
        enabled = bool(settings.get("autostart"))
        if enabled != autostart.is_enabled():
            autostart.set_enabled(enabled)
        self._submit("save_settings", settings=settings, password=password)

    def _on_settings_sync(self) -> None:
        self._submit("sync")

    def _on_settings_closed(self) -> None:
        pass

    # ------------------------------------------------------------------ core
    def _submit(self, name: str, **kwargs: Any) -> None:
        if self._worker:
            self._worker.submit(name, **kwargs)

    def _emit_from_worker(self, state: AppState) -> None:
        with self._states_lock:
            self._states.append(state)
        hwnd = self._hidden_hwnd
        if hwnd:
            api.PostMessageW(hwnd, WM_APP_STATE, 0, 0)

    def _drain_states(self) -> None:
        while True:
            with self._states_lock:
                if not self._states:
                    return
                state = self._states.popleft()
            self._apply_state(state)

    def _apply_state(self, state: AppState) -> None:
        self._latest_state = state
        if state.phase == "quit":
            self._finish_quit()
            return
        if self._popup:
            self._popup.set_state(state)
        if self._settings is not None and self._settings.hwnd:
            self._settings.on_state(state)
        self._update_tray_tip(state)

    def _update_tray_tip(self, state: AppState) -> None:
        if not self._tray:
            return
        if state.phase in ("question", "answer"):
            tip = f"Anki 复习 · 剩余 {state.remaining}"
        elif state.phase == "finished":
            tip = "Anki 复习 · 今日已完成"
        elif state.phase == "loading":
            tip = "Anki 复习 · 请稍候…"
        elif state.phase in ("login", "fullsync", "error"):
            tip = "Anki 复习 · 需要处理"
        else:
            tip = "Anki 托盘复习"
        self._tray.update_tip(tip)

    # ------------------------------------------------------------------ quit
    def _request_quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        if self._popup:
            self._popup.hide_window()
        self._submit("quit")

    def _finish_quit(self) -> None:
        self._cleanup()
        api.PostQuitMessage(0)

    def _cleanup(self) -> None:
        try:
            if self._popup:
                self._popup.destroy()
                self._popup = None
            if self._settings:
                self._settings.destroy()
                self._settings = None
            if self._tray:
                self._tray.remove()
                self._tray = None
            if self._hotkeys:
                self._hotkeys.clear()
                self._hotkeys = None
            if self._audio:
                self._audio.stop()
                self._audio = None
            if self._hidden_hwnd:
                api.DestroyWindow(self._hidden_hwnd)
                self._hidden_hwnd = 0
            if self._mutex:
                api.CloseHandle(self._mutex)
                self._mutex = None
        except Exception:
            logger.exception("cleanup failed")

    # ------------------------------------------------------------------- run
    def run(self) -> int:
        msg = api.MSG()
        while True:
            ret = api.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if (
                self._settings is not None
                and self._settings.is_visible()
                and self._settings.hwnd
                and api.IsDialogMessageW(self._settings.hwnd, ctypes.byref(msg))
            ):
                continue
            api.TranslateMessage(ctypes.byref(msg))
            api.DispatchMessageW(ctypes.byref(msg))
        self._cleanup()
        return 0


def main() -> int:
    console = os.environ.get("ANKI_TRAY_CONSOLE") == "1"
    logging_setup.setup_logging(console=console)
    try:
        app = AnkiTrayApp()
    except Exception:
        logger.exception("failed to start AnkiTray")
        return 1
    if app.already_running:
        return 0
    logger.info("AnkiTray started (pid=%s)", os.getpid())
    try:
        return app.run()
    finally:
        logger.info("AnkiTray exited")
