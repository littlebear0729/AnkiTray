"""Core worker thread: owns the Anki collection and orchestrates review + sync."""
from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import datetime
from typing import Any, Callable

from ..config import Config, DEFAULT_ENDPOINT
from .anki_adapter import AnkiAdapter
from .messages import AppState
from .session import Session
from .sync_service import SyncOutcome, SyncService, classify_error

logger = logging.getLogger(__name__)


class CoreWorker(threading.Thread):
    """Single-threaded owner of the Anki collection.

    The UI communicates via :meth:`submit` (commands) and receives
    :class:`AppState` snapshots through the ``emit`` callback (which must be
    thread-safe, e.g. enqueue + PostMessage).
    """

    def __init__(
        self,
        config: Config,
        collection_path: str,
        emit: Callable[[AppState], None],
        clock: Callable[[], float] = time.monotonic,
        auto_sync: bool = True,
        deck_override: str | None = None,
        request_tray_release: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(name="AnkiCore", daemon=True)
        self.cfg = config
        self.adapter = AnkiAdapter(collection_path)
        self.session = Session(self.adapter)
        self.sync = SyncService(self.adapter)
        self._emit_cb = emit
        self._clock = clock
        self._auto_sync = bool(auto_sync)
        self._request_tray_release = request_tray_release
        self._q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()

        self._visible = False
        self._dirty = False
        self._auth_failed = False
        self._hidden_at: float | None = None
        self._last_sync: float | None = None
        self._last_sync_attempt: float | None = None
        self._sync_busy = False
        self._sync_status = "未同步" if self._auto_sync else "离线模式（未开启自动同步）"
        self._decks: tuple[str, ...] = ()
        self._media_active = False
        self._media_progress = ""
        self._deck_override: str | None = (deck_override or "").strip() or None

        # UI phase override (loading/login/fullsync/error); None = session phase
        self._ui_phase: str | None = None
        self._ui_message = ""

    # ------------------------------------------------------------------ API
    def submit(self, name: str, **kwargs: Any) -> None:
        self._q.put((name, kwargs))

    # ------------------------------------------------------------- emission
    def _set_ui(self, phase: str, message: str = "") -> None:
        self._ui_phase = phase
        self._ui_message = message

    def _clear_ui(self) -> None:
        self._ui_phase = None
        self._ui_message = ""

    def _status_line(self) -> str:
        if self._sync_busy:
            return "同步中…"
        return self._sync_status

    def _default_message(self) -> str:
        return self._ui_message if self._ui_phase else ""

    def _emit(self, include_audio: bool = True) -> None:
        s = self.session.state
        phase = self._ui_phase or s.phase
        card_phase = phase in ("question", "answer") and self._ui_phase is None
        state = AppState(
            phase=phase,
            question=s.question if card_phase else "",
            answer=s.answer if phase == "answer" and card_phase else "",
            counts=(s.counts.new, s.counts.learning, s.counts.review),
            labels=s.labels if card_phase else (),
            kind=(s.kind if card_phase else ""),
            question_lines=s.question_lines if card_phase else (),
            answer_lines=(
                s.answer_lines if (phase == "answer" and card_phase) else ()
            ),
            audio=(
                s.audio
                if (card_phase and self._visible and include_audio)
                else ()
            ),
            media_dir=self.adapter.media_dir,
            deck_name=(s.deck_name or self.adapter.current_deck_name() or self.cfg.deck_name),
            message=self._default_message(),
            status_line=self._status_line(),
            sync_busy=self._sync_busy,
            logged_in=bool(self.cfg.hkey) and not self._auth_failed,
            decks=self._decks,
        )
        self._emit_cb(state)

    # ------------------------------------------------------------- auth/sync
    def _has_auth(self) -> bool:
        return bool(self.cfg.hkey)

    def _make_auth(self, io_timeout: int | None = None) -> Any:
        return self.adapter.make_auth(
            self.cfg.hkey, self.cfg.resolved_endpoint(), io_timeout
        )

    def _sync_due(self) -> bool:
        if not self._auto_sync:
            return False
        if self._media_active:
            return False
        can_auto_login = bool(self.cfg.username and self.cfg.get_password())
        now = self._clock()
        if self._auth_failed:
            if not can_auto_login:
                return False
            return self._last_sync_attempt is None or (now - self._last_sync_attempt) >= 60
        if not self._has_auth() and not can_auto_login:
            return False
        if self._dirty:
            return True
        if self._last_sync is None:
            # Never synced this session: try once, but do not retry a recent failure
            # on every popup open (avoids slow offline stalls).
            if self._last_sync_attempt is None:
                return True
            return (now - self._last_sync_attempt) >= 60
        interval = max(1, int(self.cfg.sync_interval_min)) * 60
        return (now - self._last_sync) >= interval

    def _refresh_decks(self) -> None:
        if not self.adapter.is_open:
            self._decks = ()
            return
        try:
            self._decks = tuple(self.adapter.deck_names())
        except Exception:
            logger.exception("listing decks failed")

    def _refresh_media_status(self) -> bool:
        """Poll background media sync and update the status line.

        Media sync downloads asynchronously inside the Rust backend, so after a
        sync returns we must keep polling until it reports inactive; otherwise
        files are still missing and playback is silent.
        """
        if not self.adapter.is_open:
            self._media_active = False
            self._media_progress = ""
            return False
        try:
            active, progress = self.adapter.media_sync_status()
        except Exception as exc:
            kind = classify_error(exc)
            logger.warning("media sync failed (%s): %s", kind, exc)
            was_active = self._media_active
            self._media_active = False
            self._media_progress = ""
            if kind == "auth":
                self._auth_failed = True
                self._sync_status = "登录已过期，请重新登录"
            elif kind == "offline":
                self._sync_status = "媒体同步中断（离线），稍后自动重试"
            else:
                self._sync_status = "媒体同步失败"
            return was_active or True
        changed = active != self._media_active or progress != self._media_progress
        self._media_active = active
        self._media_progress = progress
        if active:
            suffix = f" {progress}" if progress else ""
            self._sync_status = f"正在同步媒体…{suffix}"
        elif self._sync_status.startswith("正在同步媒体"):
            self._sync_status = f"已同步 {datetime.now().strftime('%H:%M')}"
            changed = True
        return changed

    def _relogin_with_saved_password(self) -> tuple[bool, str]:
        """Re-login using the DPAPI-stored password when the hkey has expired."""
        if not self.cfg.username:
            return False, ("auth" if (self._has_auth() or self._auth_failed) else "needs_login")
        password = self.cfg.get_password()
        if not password:
            return False, ("auth" if (self._has_auth() or self._auth_failed) else "needs_login")
        try:
            hkey, endpoint = self.sync.login(
                self.cfg.username, password, self.cfg.resolved_endpoint()
            )
        except Exception as exc:
            kind = classify_error(exc)
            logger.warning("auto re-login failed (%s): %s", kind, exc)
            if kind == "offline":
                return False, "offline"
            if kind == "auth":
                return False, "auth"
            return False, "error"
        self.cfg.hkey = hkey
        if endpoint:
            self.cfg.endpoint = endpoint
        self.cfg.save()
        self._auth_failed = False
        logger.info("auto re-login succeeded")
        return True, "ok"

    def _do_sync(self, interactive: bool, io_timeout: int | None = None) -> str:
        """Run one sync pass; returns ok|fullsync_required|auth|offline|error|needs_login."""
        if not self.adapter.is_open:
            return "error"
        if not self._has_auth() or self._auth_failed:
            ok, status = self._relogin_with_saved_password()
            if not ok:
                if status == "offline":
                    self._sync_status = "离线，使用本地数据"
                return status

        auth = self._make_auth(io_timeout)
        self._last_sync_attempt = self._clock()
        self._sync_busy = True
        try:
            outcome = self.sync.sync(auth)
            # AnkiWeb responds with HTTP 400 ("Check Database ...") for an expired
            # hkey as well; if a password is stored, re-login once and retry.
            looks_like_auth = outcome.status == "auth" or (
                outcome.status == "error"
                and "check database" in (outcome.message or "").lower()
            )
            if looks_like_auth:
                ok, status = self._relogin_with_saved_password()
                if ok:
                    auth = self._make_auth(io_timeout)
                    outcome = self.sync.sync(auth)
                elif status == "offline":
                    outcome = SyncOutcome("offline", "无法连接 AnkiWeb，使用本地数据")
                elif outcome.status == "error":
                    # AnkiWeb answers HTTP 400 for an expired hkey; treat as auth
                    # so the UI asks the user to log in again.
                    outcome = SyncOutcome("auth", "登录已过期，请重新登录")
        finally:
            self._sync_busy = False

        now_str = datetime.now().strftime("%H:%M")
        if outcome.status == "ok":
            new_endpoint = str(getattr(auth, "endpoint", "") or "")
            if new_endpoint and new_endpoint != self.cfg.endpoint:
                if new_endpoint != self.cfg.resolved_endpoint():
                    self.cfg.endpoint = new_endpoint
                    self.cfg.save()
            self._dirty = False
            self._last_sync = self._clock()
            self._auth_failed = False
            self._sync_status = f"已同步 {now_str}"
            self._refresh_decks()
            self._refresh_media_status()
            if outcome.message:
                logger.info("sync: %s", outcome.message)
            return "ok"

        if outcome.status == "fullsync_required":
            msg = outcome.message or "本地与云端数据不一致，需要全量同步"
            if interactive:
                self._set_ui("fullsync", msg)
                self._emit()
            else:
                self._sync_status = "需要全量同步（打开弹窗处理）"
            return "fullsync_required"

        if outcome.status == "auth":
            self._auth_failed = True
            self._sync_status = "登录已过期，请重新登录"
            return "auth"

        if outcome.status == "offline":
            self._sync_status = "离线，使用本地数据"
            return "offline"

        self._sync_status = "同步失败"
        logger.warning("sync error: %s", outcome.message)
        return "error"

    def _sync_quiet(self) -> None:
        if not self._has_auth() or not self.adapter.is_open or self._auth_failed:
            return
        self._do_sync(interactive=False, io_timeout=10)

    def _desired_deck_name(self) -> str:
        if self._deck_override is not None:
            return self._deck_override
        return self.cfg.deck_name

    @staticmethod
    def _is_db_locked_error(exc: BaseException) -> bool:
        err_lower = str(exc).lower()
        return (
            "already open" in err_lower
            or "database is locked" in err_lower
            or "db locked" in err_lower
        )

    def _open_adapter_with_retry(self) -> None:
        try:
            self.adapter.open()
            return
        except Exception as exc:
            if not (self._is_db_locked_error(exc) and self._request_tray_release):
                raise
            if not self._request_tray_release():
                raise
            # Tray app received release request; wait briefly for SQLite lock to clear.
            last_exc: BaseException = exc
            for _ in range(30):
                time.sleep(0.15)
                try:
                    self.adapter.open()
                    return
                except Exception as retry_exc:
                    last_exc = retry_exc
                    if not self._is_db_locked_error(retry_exc):
                        raise
            raise last_exc

    # ------------------------------------------------------------- collection
    def _ensure_open(self, loading_message: str = "正在打开词库…") -> bool:
        if self.adapter.is_open:
            return True
        self._set_ui("loading", loading_message)
        self._emit()
        try:
            self._open_adapter_with_retry()
        except Exception as exc:
            logger.exception("opening collection failed")
            if self._is_db_locked_error(exc):
                msg = (
                    "无法打开词库：词库已被占用（可能是托盘版 AnkiTray 或其他终端实例正在使用）。\n"
                    "请先关闭另一实例或等待托盘程序空闲释放后重试。"
                )
            else:
                msg = f"无法打开词库：{exc}"
            self._set_ui("error", msg)
            self._emit()
            return False
        try:
            self._refresh_decks()
            target_deck = self._desired_deck_name()
            if target_deck:
                if not self.adapter.select_deck(target_deck):
                    logger.info("configured deck not found, using collection default")
            if not self._visible and self._hidden_at is None:
                self._hidden_at = self._clock()
        except Exception:
            logger.exception("post-open setup failed")
        return True

    def _after_next_or_finish(self) -> None:
        self._clear_ui()
        try:
            st = self.session.check_next()
        except Exception as exc:
            logger.exception("fetching next card failed")
            self._set_ui("error", f"读取卡片失败：{exc}")
            self._emit()
            return

        if st.phase == "finished":
            if self.adapter.card_count() == 0 and (
                not self._has_auth() or self._auth_failed
            ):
                message = (
                    "登录已过期，请在设置中重新登录 AnkiWeb。"
                    if self._auth_failed
                    else "尚未登录 AnkiWeb。请在设置中填写账号并登录。"
                )
                self.session.reset()
                self._set_ui("login", message)
                self._emit()
                return
            self._emit()
            if (
                self._auto_sync
                and self._dirty
                and self._has_auth()
                and not self._auth_failed
                and not self._media_active
            ):
                self._sync_quiet()
                self._emit()
        else:
            self._emit()

    # ------------------------------------------------------------- commands
    def _cmd_show(self) -> None:
        self._visible = True
        self._hidden_at = None
        if not self.adapter.is_open:
            if not self._ensure_open():
                return
        elif not self._decks:
            self._refresh_decks()

        if (
            self.session.state.phase in ("question", "answer")
            and self.adapter.has_active_card
        ):
            self._clear_ui()
            self._emit()
            return

        if self._sync_due():
            self._set_ui("loading", "正在同步 AnkiWeb…")
            self._emit()
            outcome = self._do_sync(interactive=True, io_timeout=8)
            if outcome == "fullsync_required":
                return
            if outcome in ("auth", "needs_login") and self.adapter.card_count() == 0:
                message = (
                    "登录已过期，请在设置中重新登录 AnkiWeb。"
                    if outcome == "auth"
                    else "尚未登录 AnkiWeb。请在设置中填写账号并登录。"
                )
                self.session.reset()
                self._set_ui("login", message)
                self._emit()
                return
            if outcome == "auth":
                self._auth_failed = True
                self._sync_status = "登录已过期，请重新登录"
            if self.adapter.is_open and self._desired_deck_name():
                self.adapter.select_deck(self._desired_deck_name())

        self._after_next_or_finish()

    def _cmd_hide(self) -> None:
        self._visible = False
        self._hidden_at = self._clock()
        if (
            self._auto_sync
            and self.adapter.is_open
            and self._dirty
            and not self._auth_failed
            and not self._media_active
        ):
            self._sync_quiet()

    def _cmd_release_collection(self) -> None:
        """Close the collection immediately (e.g. requested by CLI/TUI)."""
        self._visible = False
        self._hidden_at = self._clock()
        if not self.adapter.is_open:
            return
        logger.info("releasing collection on external request")
        try:
            if self._media_active:
                self.adapter.abort_media_sync()
                self._media_active = False
                self._media_progress = ""
            elif (
                self._auto_sync
                and self._dirty
                and self._has_auth()
                and not self._auth_failed
            ):
                self._do_sync(interactive=False, io_timeout=5)
            self.adapter.close()
        except Exception:
            logger.exception("release_collection failed")
        self.session.reset()
        self._decks = ()
        self._clear_ui()
        self._emit(include_audio=False)

    def _cmd_reveal(self) -> None:
        if self._ui_phase is not None:
            return
        try:
            state = self.session.reveal()
        except Exception as exc:
            logger.exception("reveal failed")
            self._set_ui("error", f"显示答案失败：{exc}")
            self._emit()
            return
        if state is not None:
            self._emit()

    def _cmd_answer(self, rating: int) -> None:
        if self._ui_phase is not None:
            return
        try:
            rating_int = int(rating)
        except (TypeError, ValueError):
            return
        try:
            state = self.session.answer(rating_int)
        except Exception as exc:
            logger.exception("answer failed")
            self._set_ui("error", f"作答失败：{exc}")
            self._emit()
            return
        if state is None:
            return
        self._dirty = True
        if state.phase == "finished":
            self._emit()
            if (
                self._auto_sync
                and self._has_auth()
                and not self._auth_failed
                and not self._media_active
            ):
                self._sync_quiet()
                self._emit()
        else:
            self._emit()

    def _cmd_sync(self) -> None:
        if not self.adapter.is_open:
            if not self._ensure_open():
                return
        if not self._has_auth() and not self.cfg.username:
            self._show_login_message("请先在设置中登录 AnkiWeb 账号")
            return
        if not self._has_auth():
            # username present but no hkey: try saved password, otherwise prompt
            password = self.cfg.get_password()
            if password and self.cfg.username:
                self._cmd_login(username=self.cfg.username, password=password)
                return
            self._show_login_message("请先在设置中登录 AnkiWeb 账号")
            return
        if self._media_active:
            # A background media download is already running; just refresh status.
            self._refresh_media_status()
            self._clear_ui()
            self._emit(include_audio=False)
            return
        self._set_ui("loading", "正在同步 AnkiWeb…")
        self._emit()
        outcome = self._do_sync(interactive=True)
        if outcome == "fullsync_required":
            return
        if outcome == "auth":
            self._auth_failed = True
            self._sync_status = "登录已过期，请重新登录"
            if self.adapter.card_count() == 0:
                self._show_login_message("登录已过期，请在设置中重新登录 AnkiWeb。")
                return
        self._clear_ui()
        mid_card = (
            self.session.state.phase in ("question", "answer")
            and self.adapter.has_active_card
        )
        if self._visible and outcome == "ok" and not mid_card:
            self.session.reset()
            self._after_next_or_finish()
            return
        self._emit(include_audio=False)

    def _cmd_full_sync(self, upload: bool) -> None:
        if not self._has_auth():
            self._show_login_message("请先在设置中登录 AnkiWeb 账号")
            return
        if not self.adapter.is_open:
            if not self._ensure_open():
                return
        self._set_ui("loading", "正在全量同步，请稍候…")
        self._emit()
        outcome = self.sync.full_sync(self._make_auth(), upload=bool(upload))
        if outcome.status == "ok":
            self._dirty = False
            self._last_sync = self._clock()
            self._auth_failed = False
            self._sync_status = f"已同步 {datetime.now().strftime('%H:%M')}"
            self._refresh_decks()
            if self._desired_deck_name():
                self.adapter.select_deck(self._desired_deck_name())
            self.session.reset()
            self._refresh_media_status()
            if self._visible:
                self._after_next_or_finish()
            else:
                self._clear_ui()
                self._emit(include_audio=False)
            return
        if outcome.status == "auth":
            self._auth_failed = True
            self._sync_status = "登录已过期，请重新登录"
        elif outcome.status == "offline":
            self._sync_status = "离线，使用本地数据"
        else:
            self._sync_status = "同步失败"
        if outcome.status in ("auth", "offline") and self._visible:
            self.session.reset()
            self._after_next_or_finish()
            return
        self._set_ui("error", outcome.message or "全量同步失败")
        self._emit()

    def _show_login_message(self, message: str) -> None:
        self._set_ui("login", message)
        self.session.reset()
        self._emit()

    def _cmd_login(
        self,
        username: str = "",
        password: str = "",
        remember: bool | None = None,
    ) -> None:
        username = (username or self.cfg.username or "").strip()
        if not username:
            self._show_login_message("请输入 AnkiWeb 邮箱")
            return
        pwd = password or self.cfg.get_password()
        if not pwd:
            self._show_login_message("请输入密码")
            return
        endpoint = (self.cfg.endpoint or "").strip() or DEFAULT_ENDPOINT

        self._set_ui("loading", "正在登录 AnkiWeb…")
        self._emit()
        if not self.adapter.is_open:
            if not self._ensure_open():
                return
        try:
            hkey, ep = self.sync.login(username, pwd, endpoint)
        except Exception as exc:
            kind = classify_error(exc)
            logger.warning("login failed (%s): %s", kind, exc)
            if kind == "offline":
                message = "无法连接 AnkiWeb，请检查网络后重试"
            elif kind == "auth":
                message = "登录失败：邮箱或密码错误"
            else:
                message = f"登录失败：{exc}"
            self._show_login_message(message)
            return

        self.cfg.username = username
        self.cfg.hkey = hkey
        self.cfg.endpoint = ep or endpoint
        self._auth_failed = False
        if remember is True:
            self.cfg.set_password(pwd)
            self.cfg.remember_password = True
        elif remember is False:
            self.cfg.set_password(None)
            self.cfg.remember_password = False
        elif password and self.cfg.remember_password:
            self.cfg.set_password(pwd)
        self.cfg.save()
        logger.info("login succeeded")

        outcome = self._do_sync(interactive=True)
        if outcome == "fullsync_required":
            return
        if outcome == "ok":
            if self._desired_deck_name():
                self.adapter.select_deck(self._desired_deck_name())
            self._refresh_decks()
        self.session.reset()
        if self._visible:
            self._after_next_or_finish()
        else:
            self._clear_ui()
            self._emit()

    def _cmd_save_settings(
        self, settings: dict[str, Any] | None = None, password: str = ""
    ) -> None:
        s = settings or {}
        password = password or ""
        old_username = self.cfg.username
        if "username" in s:
            self.cfg.username = (s.get("username") or "").strip()
        username_changed = self.cfg.username != old_username

        remember = bool(s.get("remember_password", self.cfg.remember_password))
        self.cfg.remember_password = remember
        if password:
            if remember:
                self.cfg.set_password(password)
                self.cfg.remember_password = True
            else:
                self.cfg.set_password(None)
                self.cfg.remember_password = False
        elif not remember:
            self.cfg.set_password(None)

        if "hotkey" in s:
            self.cfg.hotkey = (s.get("hotkey") or "").strip()
        if "auto_hide" in s:
            self.cfg.auto_hide = bool(s["auto_hide"])
        if "show_header" in s:
            self.cfg.show_header = bool(s["show_header"])
        if "autostart" in s:
            self.cfg.autostart = bool(s["autostart"])
        if "sync_interval_min" in s:
            try:
                self.cfg.sync_interval_min = max(1, min(1440, int(s["sync_interval_min"])))
            except (TypeError, ValueError):
                pass

        deck_changed = False
        if "deck_name" in s:
            new_deck = (s.get("deck_name") or "").strip()
            if new_deck != self.cfg.deck_name:
                self.cfg.deck_name = new_deck
                deck_changed = True

        if username_changed:
            self.cfg.hkey = ""
            self.cfg.endpoint = ""
            self._auth_failed = False
            self._sync_status = "未同步"

        self.cfg.save()
        logger.info(
            "settings saved (username_changed=%s deck_changed=%s)",
            username_changed,
            deck_changed,
        )

        needs_login = bool(
            self.cfg.username
            and (
                password
                or username_changed
                or (not self.cfg.hkey and not self._auth_failed)
            )
        )
        pwd_available = bool(password or self.cfg.get_password())
        if needs_login and pwd_available:
            self._cmd_login(
                username=self.cfg.username, password=password, remember=remember
            )
            return

        if deck_changed:
            # Apply the new deck immediately: drop the current card and reload
            # the queue so switching decks works even mid-review.
            self.session.reset()
            if self.adapter.is_open:
                if self.cfg.deck_name:
                    if not self.adapter.select_deck(self.cfg.deck_name):
                        logger.warning(
                            "configured deck not found: %s", self.cfg.deck_name
                        )
                if self._visible:
                    self._after_next_or_finish()
                    return
                self._clear_ui()
            self._emit(include_audio=False)
            return
        self._emit(include_audio=False)

    def _cmd_refresh_decks(self) -> None:
        if not self.adapter.is_open:
            if not self._ensure_open():
                return
        self._refresh_decks()
        self._emit(include_audio=False)

    def _cmd_select_deck(self, deck_name: str = "", persist: bool = True) -> None:
        name = (deck_name or "").strip()
        if not name:
            return
        if persist:
            self._deck_override = None
            if name != self.cfg.deck_name:
                self.cfg.deck_name = name
                self.cfg.save()
        else:
            self._deck_override = name
        self.session.reset()
        if not self.adapter.is_open:
            if not self._ensure_open():
                return
        self._refresh_decks()
        if not self.adapter.select_deck(name):
            logger.warning("requested deck not found: %s", name)
            self._set_ui("error", f"未找到牌组：{name}")
            self._emit(include_audio=False)
            return
        if self._visible:
            self._after_next_or_finish()
        else:
            self._clear_ui()
            self._emit(include_audio=False)

    # ------------------------------------------------------------- loop
    def _on_tick(self) -> None:
        if not self.adapter.is_open:
            return
        now = self._clock()
        if self._media_active:
            if self._refresh_media_status() and self._visible:
                self._emit(include_audio=False)
        if self._hidden_at is None or self._visible:
            return
        if (
            self._auto_sync
            and self._dirty
            and self._has_auth()
            and not self._auth_failed
            and not self._sync_busy
            and not self._media_active
        ):
            interval = max(1, int(self.cfg.sync_interval_min)) * 60
            last = self._last_sync_attempt
            if last is None or (now - last) >= min(interval, 30):
                self._sync_quiet()
        idle_after = max(30, int(self.cfg.idle_close_sec))
        if (
            (now - self._hidden_at) >= idle_after
            and not self._sync_busy
            and not self._media_active
        ):
            logger.info("idle timeout: closing collection to release memory")
            try:
                self.adapter.close()
            except Exception:
                logger.exception("idle close failed")
            self.session.reset()
            self._decks = ()
            self._clear_ui()
            try:
                from ..win32.memory import trim_working_set

                trim_working_set()
            except Exception:
                logger.debug("working set trim unavailable", exc_info=True)

    def _handle_quit(self) -> None:
        try:
            if self.adapter.is_open:
                if self._media_active:
                    logger.info(
                        "media sync still active on quit; aborting (resumes next launch)"
                    )
                    self.adapter.abort_media_sync()
                elif (
                    self._auto_sync
                    and self._dirty
                    and self._has_auth()
                    and not self._auth_failed
                ):
                    self._do_sync(interactive=False, io_timeout=5)
                self.adapter.close()
        except Exception:
            logger.exception("cleanup during quit failed")
        self._emit_cb(AppState(phase="quit"))

    def run(self) -> None:  # noqa: D401
        logger.info("core worker started")
        while True:
            try:
                name, kwargs = self._q.get(timeout=0.5)
            except queue.Empty:
                try:
                    self._on_tick()
                except Exception:
                    logger.exception("tick failed")
                continue
            if name == "quit":
                self._handle_quit()
                break
            handler = getattr(self, f"_cmd_{name}", None)
            if handler is None:
                logger.warning("unknown command: %s", name)
                continue
            try:
                handler(**kwargs)
            except Exception as exc:
                logger.exception("command %s failed", name)
                self._set_ui("error", f"内部错误（{name}）：{exc}")
                self._emit()
        logger.info("core worker stopped")
