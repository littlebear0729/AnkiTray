"""Interactive TUI and plain CLI review applications backed by CoreWorker."""
from __future__ import annotations

import getpass
import logging
import os
import queue
import sys
import time
from typing import Any, Callable

from .. import paths
from ..config import Config
from ..core.messages import AppState
from ..core.worker import CoreWorker
from .renderer import render_frame
from .terminal import Terminal, ensure_utf8_stdio

logger = logging.getLogger(__name__)


def load_config_safe() -> Config:
    """Load shared AnkiTray config (same file and DPAPI storage as GUI)."""
    try:
        return Config.load()
    except Exception:
        logger.exception("config load failed; falling back to defaults")
        return Config()


def create_audio_player() -> Any | None:
    """Create the Win32 MCI AudioPlayer on Windows; None elsewhere."""
    if os.name != "nt":
        return None
    try:
        from ..win32.audio import AudioPlayer

        return AudioPlayer()
    except Exception:
        logger.debug("audio player unavailable", exc_info=True)
        return None


def request_tray_release() -> bool:
    """Ask a running AnkiTray GUI instance to release the SQLite collection lock."""
    if os.name != "nt":
        return False
    try:
        from ..app import HIDDEN_CLASS, WM_APP_RELEASE
        from ..win32 import api

        hwnd = api.FindWindowW(HIDDEN_CLASS, None)
        if not hwnd:
            return False
        api.PostMessageW(hwnd, WM_APP_RELEASE, 0, 0)
        return True
    except Exception:
        logger.debug("request_tray_release failed", exc_info=True)
        return False


def prompt_login_credentials(
    default_username: str = "",
    default_remember: bool = True,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
) -> tuple[str, str, bool] | None:
    """Prompt for AnkiWeb email, password, and DPAPI remember flag in terminal.

    Returns ``(username, password, remember)`` or ``None`` if cancelled.
    """
    ensure_utf8_stdio()
    print("\n=== 登录 AnkiWeb（与托盘版共享账号与本地词库） ===")
    print("（直接按 Ctrl+C 可取消）\n")
    try:
        hint = f" [{default_username}]" if default_username else ""
        raw_user = input_fn(f"AnkiWeb 邮箱{hint}: ").strip()
        username = raw_user or default_username
        if not username:
            print("未输入邮箱，已取消。")
            return None

        password = getpass_fn("密码（输入时不显示）: ")
        if not password:
            print("未输入密码，已取消。")
            return None

        if os.name == "nt":
            rem_hint = "Y/n" if default_remember else "y/N"
            raw_rem = input_fn(
                f"记住密码（Windows DPAPI 加密，仅当前用户可解密）? [{rem_hint}]: "
            ).strip().lower()
            if not raw_rem:
                remember = default_remember
            else:
                remember = raw_rem in ("y", "yes", "1", "true")
        else:
            remember = False
        return username, password, remember
    except (EOFError, KeyboardInterrupt):
        print("\n已取消登录。")
        return None


class TuiReviewApp:
    """Full-screen ANSI terminal reviewer driven by CoreWorker."""

    def __init__(
        self,
        *,
        cfg: Config | None = None,
        collection_path: str | None = None,
        deck_override: str | None = None,
        muted: bool = False,
        auto_sync: bool = True,
        terminal: Terminal | None = None,
        audio_player: Any = None,
        login_prompter: Callable[..., tuple[str, str, bool] | None] = prompt_login_credentials,
        worker_factory: Callable[..., CoreWorker] | None = None,
    ) -> None:
        self.cfg = cfg if cfg is not None else load_config_safe()
        self.collection_path = collection_path or str(paths.collection_path())
        self.deck_override = (deck_override or "").strip() or None
        self.muted = bool(muted)
        self.auto_sync = bool(auto_sync)
        self.term = terminal or Terminal()
        self._audio = audio_player if audio_player is not None else (
            None if muted else create_audio_player()
        )
        self._login_prompter = login_prompter
        self._worker_factory = worker_factory

        self._states: queue.Queue[AppState] = queue.Queue()
        self.state = AppState(phase="loading", message="正在启动…")
        self._worker: CoreWorker | None = None

        self._scroll = 0
        self._max_scroll = 0
        self._content_key: tuple[Any, ...] | None = None
        self._current_audio: list[str] = []
        self._overlay: str | None = None  # None | "decks" | "help"
        self._deck_idx = 0
        self._spinner_idx = 0
        self._last_spinner_at = 0.0
        self._toast = ""
        self._toast_until = 0.0
        self._last_size: tuple[int, int] = (0, 0)
        self._dirty_render = True
        self._quitting = False
        self._quit_done = False

    # ------------------------------------------------------------------ audio
    def _ensure_audio(self) -> Any | None:
        if self._audio is None and not self.muted:
            self._audio = create_audio_player()
        return self._audio

    def _play_audio(self, files: list[str]) -> None:
        if self.muted or not files:
            return
        player = self._ensure_audio()
        if player is not None:
            try:
                player.play(files)
            except Exception:
                logger.debug("audio playback error", exc_info=True)

    def _stop_audio(self) -> None:
        if self._audio is not None:
            try:
                self._audio.stop()
            except Exception:
                pass

    # ------------------------------------------------------------------ toast
    def _set_toast(self, message: str, duration: float = 2.0) -> None:
        self._toast = message
        self._toast_until = time.monotonic() + duration
        self._dirty_render = True

    def _active_toast(self) -> str:
        if self._toast and time.monotonic() < self._toast_until:
            return self._toast
        if self._toast:
            self._toast = ""
            self._dirty_render = True
        return ""

    # ------------------------------------------------------------------ state
    def _emit_from_worker(self, state: AppState) -> None:
        self._states.put(state)

    def _drain_states(self) -> bool:
        got = False
        while True:
            try:
                state = self._states.get_nowait()
            except queue.Empty:
                break
            got = True
            self._apply_state(state)
        return got

    def _apply_state(self, state: AppState) -> None:
        self.state = state
        self._dirty_render = True
        if state.phase == "quit":
            self._quit_done = True
            return

        key = (state.phase, state.question, state.answer)
        content_changed = key != self._content_key
        if content_changed:
            self._content_key = key
            self._scroll = 0
            self._max_scroll = 0

        if state.audio:
            self._current_audio = [
                os.path.join(state.media_dir, fn) for fn in state.audio
            ]
            self._play_audio(list(self._current_audio))
        elif content_changed and (
            state.phase == "question" or state.phase not in ("question", "answer")
        ):
            self._current_audio = []

        if self._overlay == "decks" and state.decks:
            self._sync_deck_cursor()

    def _sync_deck_cursor(self) -> None:
        decks = self.state.decks
        if not decks:
            self._deck_idx = 0
            return
        if self.state.deck_name in decks:
            self._deck_idx = decks.index(self.state.deck_name)
        else:
            self._deck_idx = max(0, min(self._deck_idx, len(decks) - 1))

    # ----------------------------------------------------------------- worker
    def _start_worker(self) -> None:
        if self._worker_factory is not None:
            self._worker = self._worker_factory(
                self.cfg,
                self.collection_path,
                self._emit_from_worker,
                auto_sync=self.auto_sync,
                deck_override=self.deck_override,
            )
        else:
            self._worker = CoreWorker(
                self.cfg,
                self.collection_path,
                self._emit_from_worker,
                auto_sync=self.auto_sync,
                deck_override=self.deck_override,
                request_tray_release=request_tray_release,
            )
        self._worker.start()
        self._worker.submit("show")

    def _submit(self, name: str, **kwargs: Any) -> None:
        if self._worker is not None:
            self._worker.submit(name, **kwargs)

    # ------------------------------------------------------------------ input
    def _handle_key(self, key: str) -> None:
        if self._quitting:
            return

        if key == "ctrl_c":
            self._request_quit()
            return

        # Overlays take priority
        if self._overlay == "help":
            if key in ("esc", "q", "Q", "h", "H", "?", "space", "enter"):
                self._overlay = None
                self._scroll = 0
                self._dirty_render = True
            elif key in ("up", "k"):
                self._scroll = max(0, self._scroll - 1)
                self._dirty_render = True
            elif key in ("down", "j"):
                self._scroll = min(self._max_scroll, self._scroll + 1)
                self._dirty_render = True
            return

        if self._overlay == "decks":
            decks = self.state.decks
            if key in ("esc", "q", "Q", "d", "D"):
                self._overlay = None
                self._dirty_render = True
            elif key in ("up", "k") and decks:
                self._deck_idx = (self._deck_idx - 1) % len(decks)
                self._dirty_render = True
            elif key in ("down", "j") and decks:
                self._deck_idx = (self._deck_idx + 1) % len(decks)
                self._dirty_render = True
            elif key == "pgup" and decks:
                self._deck_idx = max(0, self._deck_idx - 8)
                self._dirty_render = True
            elif key == "pgdn" and decks:
                self._deck_idx = min(len(decks) - 1, self._deck_idx + 8)
                self._dirty_render = True
            elif key in ("enter", "space") and decks:
                chosen = decks[max(0, min(self._deck_idx, len(decks) - 1))]
                self._overlay = None
                self._dirty_render = True
                self._set_toast(f"已切换到牌组：{chosen}")
                self._submit("select_deck", deck_name=chosen, persist=True)
            return

        phase = self.state.phase
        low = key.lower() if len(key) == 1 else key

        # Global quit
        if low in ("q", "esc"):
            self._request_quit()
            return

        # Help
        if low in ("h", "?"):
            self._overlay = "help"
            self._scroll = 0
            self._dirty_render = True
            return

        # Mute toggle
        if low == "m":
            self.muted = not self.muted
            if self.muted:
                self._stop_audio()
                self._set_toast("已静音")
            else:
                self._set_toast("已开启音频")
            return

        # Scrolling
        if key in ("up", "k"):
            if self._scroll > 0:
                self._scroll -= 1
                self._dirty_render = True
            return
        if key in ("down", "j"):
            if self._scroll < self._max_scroll:
                self._scroll += 1
                self._dirty_render = True
            return
        if key == "pgup":
            step = max(3, self.term.size()[1] // 2)
            self._scroll = max(0, self._scroll - step)
            self._dirty_render = True
            return
        if key == "pgdn":
            step = max(3, self.term.size()[1] // 2)
            self._scroll = min(self._max_scroll, self._scroll + step)
            self._dirty_render = True
            return
        if key == "home":
            self._scroll = 0
            self._dirty_render = True
            return
        if key == "end":
            self._scroll = self._max_scroll
            self._dirty_render = True
            return

        # Phase-specific actions
        if phase == "loading":
            return

        if phase == "fullsync":
            if low == "d":
                self._submit("full_sync", upload=False)
            elif low == "u":
                self._submit("full_sync", upload=True)
            return

        if phase == "login":
            if low in ("l", "enter", "space"):
                self._interactive_login()
            return

        if phase == "error":
            if low in ("enter", "space"):
                self._submit("show")
            elif low == "l":
                self._interactive_login()
            elif low == "d":
                self._open_deck_picker()
            return

        if phase == "question":
            if key in ("space", "enter"):
                self._submit("reveal")
                return
            if low == "r":
                if self._current_audio:
                    self._play_audio(list(self._current_audio))
                    self._set_toast("正在重播音频…", 1.2)
                else:
                    self._set_toast("当前卡片没有音频", 1.5)
                return

        if phase == "answer":
            if key == "space":
                self._submit("answer", rating=3)
                return
            if key in ("1", "2", "3", "4"):
                self._submit("answer", rating=int(key))
                return
            if low == "r":
                if self._current_audio:
                    self._play_audio(list(self._current_audio))
                    self._set_toast("正在重播音频…", 1.2)
                else:
                    self._set_toast("当前卡片没有音频", 1.5)
                return

        if phase == "finished":
            if key in ("space", "enter"):
                self._submit("show")
                return

        # Common commands available in question/answer/finished
        if low == "d":
            self._open_deck_picker()
            return
        if low == "s":
            self._set_toast("开始同步 AnkiWeb…", 2.0)
            self._submit("sync")
            return
        if low == "l":
            self._interactive_login()
            return

    def _open_deck_picker(self) -> None:
        self._overlay = "decks"
        self._sync_deck_cursor()
        self._dirty_render = True
        self._submit("refresh_decks")

    def _interactive_login(self) -> None:
        self._stop_audio()
        with self.term.suspend():
            creds = self._login_prompter(
                default_username=self.cfg.username,
                default_remember=bool(self.cfg.remember_password or True),
            )
        self._dirty_render = True
        if creds is None:
            self._set_toast("已取消登录")
            return
        username, password, remember = creds
        self._submit("login", username=username, password=password, remember=remember)

    def _request_quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._overlay = None
        self._stop_audio()
        self.state = AppState(
            phase="loading",
            message="正在保存进度并同步…",
            deck_name=self.state.deck_name,
            counts=self.state.counts,
            status_line=self.state.status_line,
            logged_in=self.state.logged_in,
        )
        self._render()
        self._submit("quit")

    # ----------------------------------------------------------------- render
    def _render(self) -> None:
        cols, rows = self.term.size()
        self._last_size = (cols, rows)
        frame, max_scroll = render_frame(
            self.state,
            cols,
            rows,
            scroll=self._scroll,
            muted=self.muted,
            username=self.cfg.username,
            overlay=self._overlay,
            deck_idx=self._deck_idx,
            decks=self.state.decks,
            spinner_idx=self._spinner_idx,
            toast=self._active_toast(),
        )
        self._max_scroll = max_scroll
        if self._scroll > self._max_scroll:
            self._scroll = self._max_scroll
        self.term.write(frame)
        self._dirty_render = False

    # -------------------------------------------------------------------- run
    def run(self) -> int:
        self._start_worker()
        try:
            with self.term:
                self._render()
                quit_deadline: float | None = None
                while not self._quit_done:
                    if self._drain_states():
                        if self._quit_done:
                            break
                        self._dirty_render = True

                    now = time.monotonic()
                    if self.state.phase == "loading" and (now - self._last_spinner_at) >= 0.12:
                        self._spinner_idx = (self._spinner_idx + 1) % 10
                        self._last_spinner_at = now
                        self._dirty_render = True

                    if self._toast and now >= self._toast_until:
                        self._toast = ""
                        self._dirty_render = True

                    if self.term.size() != self._last_size:
                        self._dirty_render = True

                    if self._dirty_render:
                        self._render()

                    if self._quitting:
                        if quit_deadline is None:
                            quit_deadline = now + 8.0
                        if now >= quit_deadline:
                            logger.warning("timed out waiting for worker quit")
                            break
                        time.sleep(0.05)
                        continue

                    key = self.term.read_key(timeout=0.05)
                    if key is not None:
                        self._handle_key(key)
        except KeyboardInterrupt:
            self._request_quit()
        finally:
            self._stop_audio()
            if self._worker is not None and self._worker.is_alive():
                if not self._quitting:
                    self._submit("quit")
                self._worker.join(timeout=5.0)
        return 0


class PlainReviewApp:
    """Line-oriented plain CLI reviewer (for ``--plain`` or non-TTY terminals)."""

    def __init__(
        self,
        *,
        cfg: Config | None = None,
        collection_path: str | None = None,
        deck_override: str | None = None,
        muted: bool = False,
        auto_sync: bool = True,
        input_fn: Callable[[str], str] = input,
        print_fn: Callable[..., None] = print,
        audio_player: Any = None,
        login_prompter: Callable[..., tuple[str, str, bool] | None] = prompt_login_credentials,
    ) -> None:
        self.cfg = cfg if cfg is not None else load_config_safe()
        self.collection_path = collection_path or str(paths.collection_path())
        self.deck_override = (deck_override or "").strip() or None
        self.muted = bool(muted)
        self.auto_sync = bool(auto_sync)
        self._input = input_fn
        self._print = print_fn
        self._audio = audio_player if audio_player is not None else (
            None if muted else create_audio_player()
        )
        self._login_prompter = login_prompter
        self._states: queue.Queue[AppState] = queue.Queue()
        self._current_audio: list[str] = []

    def _wait_ready(self, timeout: float = 120.0) -> AppState:
        deadline = time.monotonic() + timeout
        last = AppState(phase="loading")
        while time.monotonic() < deadline:
            try:
                st = self._states.get(timeout=0.2)
            except queue.Empty:
                continue
            last = st
            if st.phase == "loading":
                if st.message:
                    self._print(f"  … {st.message}")
                continue
            return st
        return last

    def _play(self, state: AppState) -> None:
        if state.audio:
            self._current_audio = [
                os.path.join(state.media_dir, fn) for fn in state.audio
            ]
            if not self.muted and self._audio is not None:
                try:
                    self._audio.play(list(self._current_audio))
                except Exception:
                    pass
        elif state.phase == "question" or state.phase not in ("question", "answer"):
            self._current_audio = []

    def run(self) -> int:
        ensure_utf8_stdio()
        worker = CoreWorker(
            self.cfg,
            self.collection_path,
            self._states.put,
            auto_sync=self.auto_sync,
            deck_override=self.deck_override,
            request_tray_release=request_tray_release,
        )
        worker.start()
        worker.submit("show")
        try:
            while True:
                state = self._wait_ready()
                if state.phase == "quit":
                    break
                self._play(state)

                if state.phase == "question":
                    c = state.counts
                    kind = f"[{state.kind}] " if state.kind else ""
                    self._print(
                        f"\n================ {kind}{state.deck_name} "
                        f"(新:{c[0]} 学:{c[1]} 复:{c[2]}) ================"
                    )
                    self._print(state.question)
                    cmd = self._ask("[Enter 显示答案 | r 重播 | d 牌组 | s 同步 | q 退出]> ")
                    if cmd is None or cmd == "q":
                        break
                    if cmd == "r":
                        if self._current_audio and not self.muted and self._audio:
                            self._audio.play(list(self._current_audio))
                        self._states.put(
                            AppState(
                                phase=state.phase,
                                question=state.question,
                                answer=state.answer,
                                counts=state.counts,
                                labels=state.labels,
                                kind=state.kind,
                                question_lines=state.question_lines,
                                answer_lines=state.answer_lines,
                                audio=(),
                                media_dir=state.media_dir,
                                deck_name=state.deck_name,
                                message=state.message,
                                status_line=state.status_line,
                                sync_busy=state.sync_busy,
                                logged_in=state.logged_in,
                                decks=state.decks,
                            )
                        )
                    elif cmd == "s":
                        worker.submit("sync")
                    elif cmd == "d":
                        self._choose_deck(worker, state)
                    else:
                        worker.submit("reveal")

                elif state.phase == "answer":
                    self._print("----------------------------------------")
                    self._print(state.answer)
                    labels = state.labels
                    opts = []
                    for i, name in enumerate(("重来", "困难", "良好", "简单"), 1):
                        iv = f"({labels[i - 1]})" if i - 1 < len(labels) else ""
                        opts.append(f"{i}:{name}{iv}")
                    self._print("  " + "  ".join(opts))
                    cmd = self._ask("[1-4 作答 | Enter=良好(3) | r 重播 | q 退出]> ")
                    if cmd is None or cmd == "q":
                        break
                    if cmd == "r":
                        if self._current_audio and not self.muted and self._audio:
                            self._audio.play(list(self._current_audio))
                        # Re-prompt without changing worker state
                        self._states.put(state)
                    elif cmd in ("", "3"):
                        worker.submit("answer", rating=3)
                    elif cmd in ("1", "2", "4"):
                        worker.submit("answer", rating=int(cmd))
                    else:
                        self._print("无效输入，请输入 1-4 或直接回车。")
                        self._states.put(state)

                elif state.phase == "finished":
                    self._print(f"\n今日复习已完成！（牌组：{state.deck_name or '默认'}）")
                    if state.status_line:
                        self._print(f"状态：{state.status_line}")
                    cmd = self._ask("[Enter 重新检查 | d 切换牌组 | s 同步 | q 退出]> ")
                    if cmd is None or cmd in ("q", ""):
                        if cmd == "":
                            worker.submit("show")
                            continue
                        break
                    if cmd == "d":
                        self._choose_deck(worker, state)
                    elif cmd == "s":
                        worker.submit("sync")
                    else:
                        break

                elif state.phase == "login":
                    self._print(f"\n需要登录：{state.message}")
                    creds = self._login_prompter(
                        default_username=self.cfg.username,
                        default_remember=True,
                    )
                    if creds is None:
                        break
                    u, p, rem = creds
                    worker.submit("login", username=u, password=p, remember=rem)

                elif state.phase == "fullsync":
                    self._print(f"\n需要全量同步：{state.message}")
                    cmd = self._ask("[d 从云端下载覆盖本地 | u 上传本地覆盖云端 | q 退出]> ")
                    if cmd == "d":
                        worker.submit("full_sync", upload=False)
                    elif cmd == "u":
                        worker.submit("full_sync", upload=True)
                    else:
                        break

                elif state.phase == "error":
                    self._print(f"\n错误：{state.message}")
                    cmd = self._ask("[Enter 重试 | q 退出]> ")
                    if cmd is None or cmd == "q":
                        break
                    worker.submit("show")
                else:
                    break
        finally:
            if self._audio is not None:
                try:
                    self._audio.stop()
                except Exception:
                    pass
            worker.submit("quit")
            worker.join(timeout=6.0)
        return 0

    def _ask(self, prompt: str) -> str | None:
        try:
            return self._input(prompt).strip().lower()
        except (EOFError, KeyboardInterrupt):
            self._print("")
            return None

    def _choose_deck(self, worker: CoreWorker, state: AppState) -> None:
        decks = state.decks
        if not decks:
            worker.submit("refresh_decks")
            st = self._wait_ready()
            decks = st.decks
        if not decks:
            self._print("暂无可用牌组。")
            worker.submit("show")
            return
        self._print("\n可用牌组：")
        for i, name in enumerate(decks, 1):
            mark = " *" if name == state.deck_name else ""
            self._print(f"  {i}. {name}{mark}")
        choice = self._ask("输入编号（回车取消）> ")
        if choice and choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(decks):
                worker.submit("select_deck", deck_name=decks[idx], persist=True)
                return
        worker.submit("show")


def run_review(
    *,
    deck: str | None = None,
    muted: bool = False,
    auto_sync: bool = True,
    plain: bool = False,
) -> int:
    """Launch TUI review (or Plain CLI review if ``plain`` or not a TTY)."""
    term = Terminal()
    if plain or not term.is_tty():
        return PlainReviewApp(
            deck_override=deck,
            muted=muted,
            auto_sync=auto_sync,
        ).run()
    return TuiReviewApp(
        deck_override=deck,
        muted=muted,
        auto_sync=auto_sync,
        terminal=term,
    ).run()
