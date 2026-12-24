"""Command-line interface for anki-tray (TUI review, login, sync, decks, status)."""
from __future__ import annotations

import argparse
import logging
import queue
import sys
import time
from typing import Callable, Sequence

from . import logging_setup, paths
from .config import Config
from .core.anki_adapter import AnkiAdapter
from .core.messages import AppState
from .core.worker import CoreWorker
from .tui.app import (
    load_config_safe,
    prompt_login_credentials,
    request_tray_release,
    run_review,
)
from .tui.terminal import ensure_utf8_stdio

logger = logging.getLogger(__name__)


def _add_review_options(
    parser: argparse.ArgumentParser, *, suppress_defaults: bool = False
) -> None:
    d_none = argparse.SUPPRESS if suppress_defaults else None
    d_false = argparse.SUPPRESS if suppress_defaults else False
    parser.add_argument(
        "-d",
        "--deck",
        default=d_none,
        help="指定本次复习使用的牌组名称（不修改默认牌组配置）",
    )
    parser.add_argument(
        "-M",
        "--no-audio",
        action="store_true",
        default=d_false,
        help="静音模式启动（不播放卡片音频）",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        default=d_false,
        help="离线模式（启动、完成和退出时不自动同步 AnkiWeb）",
    )
    parser.add_argument(
        "--plain",
        action="store_true",
        default=d_false,
        help="使用纯命令行逐行交互模式（而非全屏 TUI）",
    )


def build_parser(prog: str = "anki-tray") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Anki 终端背单词（与托盘版共享 AnkiWeb 登录、配置与本地词库）",
    )
    _add_review_options(parser)
    sub = parser.add_subparsers(dest="command")

    p_tui = sub.add_parser("tui", aliases=["review", "cli"], help="启动终端 TUI 背单词（默认）")
    _add_review_options(p_tui, suppress_defaults=True)

    p_login = sub.add_parser("login", help="登录 AnkiWeb 账号并立即同步")
    p_login.add_argument("-u", "--username", default="", help="AnkiWeb 邮箱")
    p_login.add_argument(
        "--no-remember",
        action="store_true",
        help="不记住密码（仅保存 hkey 令牌）",
    )

    p_sync = sub.add_parser("sync", help="手动同步 AnkiWeb 集合与媒体")
    p_sync.add_argument(
        "--wait-media",
        action="store_true",
        help="等待后台媒体同步完成再退出",
    )

    p_decks = sub.add_parser("decks", help="列出或切换牌组")
    p_decks.add_argument(
        "-s",
        "--select",
        default=None,
        help="切换并保存默认牌组名称",
    )

    sub.add_parser("status", help="查看当前账号、牌组、待复习数量与数据路径")
    sub.add_parser("gui", help="启动 Windows 系统托盘界面")
    return parser


def _wait_worker_settled(
    states_q: queue.Queue[AppState],
    print_fn: Callable[..., None],
    timeout: float = 180.0,
) -> AppState:
    """Wait until CoreWorker leaves the 'loading' phase."""
    deadline = time.monotonic() + timeout
    last = AppState(phase="loading")
    last_msg = ""
    while time.monotonic() < deadline:
        try:
            st = states_q.get(timeout=0.2)
        except queue.Empty:
            continue
        last = st
        if st.phase == "loading":
            if st.message and st.message != last_msg:
                print_fn(f"  … {st.message}")
                last_msg = st.message
            continue
        return st
    return last


def _handle_fullsync_cli(
    worker: CoreWorker,
    states_q: queue.Queue[AppState],
    state: AppState,
    input_fn: Callable[[str], str],
    print_fn: Callable[..., None],
) -> AppState:
    print_fn(f"\n需要全量同步：{state.message}")
    print_fn("  [d] 从 AnkiWeb 云端下载（覆盖本地）")
    print_fn("  [u] 上传本地数据到 AnkiWeb（覆盖云端）")
    print_fn("  [q] 取消")
    while True:
        try:
            ans = input_fn("请选择 [d/u/q]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return state
        if ans == "d":
            worker.submit("full_sync", upload=False)
            return _wait_worker_settled(states_q, print_fn)
        if ans == "u":
            worker.submit("full_sync", upload=True)
            return _wait_worker_settled(states_q, print_fn)
        if ans in ("q", ""):
            print_fn("已取消全量同步。")
            return state


def cmd_login(
    args: argparse.Namespace,
    *,
    cfg: Config | None = None,
    collection_path: str | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[..., None] = print,
    login_prompter=prompt_login_credentials,
) -> int:
    ensure_utf8_stdio()
    cfg = cfg if cfg is not None else load_config_safe()
    col_path = collection_path or str(paths.collection_path())

    default_user = (getattr(args, "username", "") or "").strip() or cfg.username
    default_remember = not bool(getattr(args, "no_remember", False))
    creds = login_prompter(
        default_username=default_user,
        default_remember=default_remember,
    )
    if creds is None:
        return 1
    username, password, remember = creds
    if getattr(args, "no_remember", False):
        remember = False

    states_q: queue.Queue[AppState] = queue.Queue()
    worker = CoreWorker(
        cfg, col_path, states_q.put, request_tray_release=request_tray_release
    )
    worker.start()
    try:
        worker.submit("login", username=username, password=password, remember=remember)
        st = _wait_worker_settled(states_q, print_fn)
        if st.phase == "fullsync":
            st = _handle_fullsync_cli(worker, states_q, st, input_fn, print_fn)
        if st.phase == "login":
            print_fn(f"登录失败：{st.message}")
            return 1
        if st.phase == "error":
            print_fn(f"出错：{st.message}")
            return 1
        print_fn(f"登录成功：{cfg.username}")
        if st.status_line:
            print_fn(f"同步状态：{st.status_line}")
        if st.decks:
            print_fn(f"已加载 {len(st.decks)} 个牌组。")
        return 0
    finally:
        worker.submit("quit")
        worker.join(timeout=8.0)


def cmd_sync(
    args: argparse.Namespace,
    *,
    cfg: Config | None = None,
    collection_path: str | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[..., None] = print,
) -> int:
    ensure_utf8_stdio()
    cfg = cfg if cfg is not None else load_config_safe()
    col_path = collection_path or str(paths.collection_path())

    states_q: queue.Queue[AppState] = queue.Queue()
    worker = CoreWorker(
        cfg, col_path, states_q.put, request_tray_release=request_tray_release
    )
    worker.start()
    try:
        worker.submit("sync")
        st = _wait_worker_settled(states_q, print_fn)
        if st.phase == "fullsync":
            st = _handle_fullsync_cli(worker, states_q, st, input_fn, print_fn)
        if st.phase == "login":
            print_fn(f"需要登录：{st.message}")
            print_fn("请先运行: python cli.py login")
            return 1
        if st.phase == "error":
            print_fn(f"同步失败：{st.message}")
            return 1

        print_fn(f"状态：{st.status_line or '同步完成'}")
        if getattr(args, "wait_media", False) and st.status_line.startswith("正在同步媒体"):
            print_fn("等待后台媒体同步完成（按 Ctrl+C 可中断，下次自动断点续传）…")
            last_line = st.status_line
            try:
                while worker._media_active:
                    time.sleep(0.5)
                    cur = worker._sync_status
                    if cur != last_line:
                        print_fn(f"  … {cur}")
                        last_line = cur
            except KeyboardInterrupt:
                print_fn("\n已中断媒体同步（进度已保存，下次自动续传）。")
        return 0
    finally:
        worker.submit("quit")
        worker.join(timeout=8.0)


def _open_adapter_for_cli(col_path: str) -> AnkiAdapter:
    adapter = AnkiAdapter(col_path)
    try:
        adapter.open()
        return adapter
    except Exception as exc:
        if not CoreWorker._is_db_locked_error(exc) or not request_tray_release():
            raise
        last_exc: BaseException = exc
        for _ in range(30):
            time.sleep(0.15)
            try:
                adapter.open()
                return adapter
            except Exception as retry_exc:
                last_exc = retry_exc
                if not CoreWorker._is_db_locked_error(retry_exc):
                    raise
        raise last_exc


def cmd_decks(
    args: argparse.Namespace,
    *,
    cfg: Config | None = None,
    collection_path: str | None = None,
    print_fn: Callable[..., None] = print,
) -> int:
    ensure_utf8_stdio()
    cfg = cfg if cfg is not None else load_config_safe()
    col_path = collection_path or str(paths.collection_path())

    try:
        adapter = _open_adapter_for_cli(col_path)
    except Exception as exc:
        print_fn(f"无法打开词库：{exc}")
        return 1
    try:
        decks = adapter.deck_names()
        target = getattr(args, "select", None)
        if target:
            target = target.strip()
            if not adapter.select_deck(target):
                print_fn(f"未找到牌组：{target}")
                if decks:
                    print_fn("可用牌组：")
                    for d in decks:
                        print_fn(f"  - {d}")
                return 1
            cfg.deck_name = target
            cfg.save()
            print_fn(f"已切换默认牌组为：{target}")
            return 0

        if cfg.deck_name:
            adapter.select_deck(cfg.deck_name)
        active = adapter.current_deck_name() or cfg.deck_name
        if not decks:
            print_fn("本地词库暂无牌组。")
            return 0
        print_fn(f"牌组列表（共 {len(decks)} 个）：")
        for i, name in enumerate(decks, 1):
            mark = " * (当前)" if name == active else ""
            print_fn(f"  {i:>2}. {name}{mark}")
        return 0
    finally:
        adapter.close()


def cmd_status(
    *,
    cfg: Config | None = None,
    collection_path: str | None = None,
    print_fn: Callable[..., None] = print,
) -> int:
    ensure_utf8_stdio()
    cfg = cfg if cfg is not None else load_config_safe()
    col_path = collection_path or str(paths.collection_path())

    print_fn("=== AnkiTray 状态 ===")
    acct = cfg.username or "（未设置）"
    auth_str = "已登录" if cfg.has_auth else "未登录"
    rem_str = "是 (DPAPI)" if cfg.remember_password and cfg.password_enc else "否"
    print_fn(f"账号:       {acct} [{auth_str}]")
    print_fn(f"记住密码:   {rem_str}")
    print_fn(f"同步服务器: {cfg.resolved_endpoint()}")
    print_fn(f"配置牌组:   {cfg.deck_name or '（集合默认）'}")
    print_fn(f"配置文件:   {paths.config_path()}")
    print_fn(f"本地词库:   {col_path}")

    try:
        adapter = _open_adapter_for_cli(col_path)
    except Exception as exc:
        print_fn(f"词库状态:   无法打开（{exc}）")
        return 0
    try:
        if cfg.deck_name:
            adapter.select_deck(cfg.deck_name)
        active = adapter.current_deck_name()
        total = adapter.card_count()
        fetch = adapter.fetch_next()
        c = fetch.counts
        rem = c.new + c.learning + c.review
        print_fn(f"当前牌组:   {active or '（默认）'}")
        print_fn(f"词库总卡数: {total}")
        print_fn(f"今日待复习: {rem}（新 {c.new} / 学 {c.learning} / 复 {c.review}）")
    finally:
        adapter.close()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ensure_utf8_stdio()
    logging_setup.setup_logging(console=False)
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    cmd = args.command

    if cmd == "gui":
        from .app import main as gui_main

        return gui_main()
    if cmd == "login":
        return cmd_login(args)
    if cmd == "sync":
        return cmd_sync(args)
    if cmd == "decks":
        return cmd_decks(args)
    if cmd == "status":
        return cmd_status()
    # Default: None, "tui", "review", "cli"
    return run_review(
        deck=args.deck,
        muted=bool(args.no_audio),
        auto_sync=not bool(args.no_sync),
        plain=bool(args.plain),
    )


if __name__ == "__main__":
    sys.exit(main())
