"""AnkiWeb synchronisation orchestration with readable outcome classification."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncOutcome:
    status: str  # ok|fullsync_required|auth|offline|error
    message: str = ""


def classify_error(exc: BaseException) -> str:
    kind = getattr(exc, "kind", None)
    if getattr(kind, "name", "") == "AUTH":
        return "auth"
    msg = str(exc).lower()
    auth_markers = (
        "auth",
        "credential",
        "invalid password",
        "wrong password",
        "unauthorized",
        "401",
        "403",
        "not logged in",
    )
    offline_markers = (
        "error sending request",
        "timed out",
        "timeout",
        "connection",
        "connect",
        "dns",
        "offline",
        "network",
        "failed to lookup",
        "temporarily unavailable",
        "no such host",
        "proxy",
        "unreachable",
    )
    if any(marker in msg for marker in auth_markers):
        return "auth"
    if any(marker in msg for marker in offline_markers):
        return "offline"
    return "error"


class SyncService:
    def __init__(self, adapter: Any) -> None:
        self.adapter = adapter

    def login(self, username: str, password: str, endpoint: str) -> tuple[str, str]:
        return self.adapter.sync_login(username, password, endpoint)

    def sync(self, auth: Any) -> SyncOutcome:
        try:
            resp = self.adapter.sync_collection(auth)
        except Exception as exc:
            return self._failure("同步", exc)
        if getattr(resp, "new_endpoint", ""):
            try:
                auth.endpoint = resp.new_endpoint
            except Exception:
                logger.debug("could not update endpoint on auth object")
        required = getattr(resp, "required", "")
        media_usn = getattr(resp, "server_media_usn", 0) or None
        if required in ("no_changes", "normal_sync"):
            return SyncOutcome("ok", "")
        if required == "full_download":
            return self._full(auth, upload=False, server_usn=media_usn)
        if required == "full_upload":
            return self._full(auth, upload=True, server_usn=media_usn)
        if required == "full_sync":
            return SyncOutcome(
                "fullsync_required", "本地与云端数据不一致，需要全量同步"
            )
        logger.warning("unexpected sync response: %r", required)
        return SyncOutcome("error", f"未知的同步状态：{required}")

    def full_sync(
        self, auth: Any, upload: bool, server_usn: int | None = None
    ) -> SyncOutcome:
        try:
            self.adapter.full_sync(auth, upload, server_usn=server_usn)
        except Exception as exc:
            return self._failure("全量同步", exc)
        return SyncOutcome("ok", "已上传本地数据" if upload else "已从云端下载数据")

    def _full(
        self, auth: Any, upload: bool, server_usn: int | None = None
    ) -> SyncOutcome:
        return self.full_sync(auth, upload, server_usn=server_usn)

    def _failure(self, what: str, exc: BaseException) -> SyncOutcome:
        kind = classify_error(exc)
        logger.warning("%s failed (%s): %s", what, kind, exc)
        if kind == "auth":
            return SyncOutcome("auth", "登录已过期或凭据无效，请重新登录")
        if kind == "offline":
            return SyncOutcome("offline", "无法连接 AnkiWeb，使用本地数据")
        return SyncOutcome("error", f"{what}失败：{exc}")
