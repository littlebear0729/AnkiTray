"""Pure-function ANSI frame renderer for the Anki terminal UI."""
from __future__ import annotations

from ..core.html_text import StyledLine
from ..core.messages import AppState
from .terminal import (
    BLUE,
    BOLD,
    BRIGHT_BLUE,
    BRIGHT_CYAN,
    BRIGHT_GREEN,
    BRIGHT_RED,
    BRIGHT_YELLOW,
    CYAN,
    DIM,
    GRAY,
    GREEN,
    RED,
    RESET,
    REVERSE,
    UNDERLINE,
    YELLOW,
    classify_line_block,
    display_width,
    pad_right,
    truncate_display,
    wrap_plain,
    wrap_styled_line,
)

MAX_BOX_WIDTH = 92
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

KIND_STYLE = {
    "新": BOLD + BRIGHT_BLUE,
    "学": BOLD + BRIGHT_YELLOW,
    "复": BOLD + BRIGHT_GREEN,
}

RATING_META = (
    ("1", "重来", BRIGHT_RED),
    ("2", "困难", BRIGHT_YELLOW),
    ("3", "良好", BOLD + BRIGHT_GREEN),
    ("4", "简单", BRIGHT_BLUE),
)


def _build_styled_block(
    lines: tuple[StyledLine, ...],
    fallback_text: str,
    inner_width: int,
    use_gaps: bool = True,
) -> list[str]:
    """Render a sequence of StyledLines into wrapped terminal lines."""
    if not lines:
        if not fallback_text:
            return []
        return wrap_plain(fallback_text, inner_width)

    out: list[str] = []
    prev_block: str | None = None
    for sline in lines:
        block = classify_line_block(sline.role, sline.text)
        if use_gaps and prev_block is not None and block != prev_block:
            out.append("")
        out.extend(wrap_styled_line(sline, inner_width))
        prev_block = block
    return out


def _compose_card_body(
    state: AppState, inner_width: int, body_height: int
) -> list[str]:
    """Build wrapped content lines for question or answer phase.

    Uses semantic blank lines between blocks when the card fits comfortably,
    and collapses them on longer cards (just like the GUI popup).
    """
    for use_gaps in (True, False):
        lines: list[str] = []
        if state.question_lines or state.question:
            lines.extend(
                _build_styled_block(
                    state.question_lines, state.question, inner_width, use_gaps
                )
            )
        if state.phase == "answer":
            if lines:
                if use_gaps:
                    lines.append("")
                divider_w = max(8, min(inner_width, 40))
                lines.append(f"{DIM}{GRAY}{'─' * divider_w}{RESET}")
                if use_gaps:
                    lines.append("")
            lines.extend(
                _build_styled_block(
                    state.answer_lines, state.answer, inner_width, use_gaps
                )
            )
        if len(lines) <= body_height or not use_gaps:
            return lines
    return []


def _centered_message(
    title: str,
    title_style: str,
    body: str,
    inner_width: int,
    body_height: int,
    extra_lines: list[str] | None = None,
) -> list[str]:
    lines: list[str] = []
    if title:
        for part in wrap_plain(title, inner_width):
            lines.append(f"{title_style}{part}{RESET}")
    if body:
        if lines:
            lines.append("")
        for part in wrap_plain(body, inner_width):
            lines.append(part)
    if extra_lines:
        if lines:
            lines.append("")
        lines.extend(extra_lines)
    if len(lines) < body_height:
        top_pad = max(0, (body_height - len(lines)) // 3)
        return ([""] * top_pad) + lines
    return lines


def _render_deck_overlay(
    decks: tuple[str, ...],
    current_deck: str,
    deck_idx: int,
    inner_width: int,
    body_height: int,
) -> tuple[list[str], int]:
    lines: list[str] = [
        f"{BOLD}{BRIGHT_CYAN}选择牌组{RESET}  {DIM}(共 {len(decks)} 个，Enter 确认 / Esc 取消){RESET}",
        "",
    ]
    if not decks:
        lines.append(f"{DIM}暂无可用牌组（请先同步或检查词库）{RESET}")
        return lines, 0

    idx = max(0, min(deck_idx, len(decks) - 1))
    list_height = max(1, body_height - 2)
    start = 0
    if idx >= list_height:
        start = idx - list_height + 1
    end = min(len(decks), start + list_height)

    for i in range(start, end):
        name = decks[i]
        is_selected = i == idx
        is_current = name == current_deck
        suffix = " (当前)" if is_current else ""
        prefix = "▸ " if is_selected else "  "
        avail = max(4, inner_width - display_width(prefix) - display_width(suffix))
        label = truncate_display(name, avail)
        if is_selected:
            raw = pad_right(f"{prefix}{label}{suffix}", inner_width)
            lines.append(f"{REVERSE}{BOLD}{raw}{RESET}")
        elif is_current:
            lines.append(f"{GREEN}{prefix}{label}{DIM}{suffix}{RESET}")
        else:
            lines.append(f"{prefix}{label}")
    return lines, 0


def _render_help_overlay(inner_width: int) -> list[str]:
    rows = [
        ("Space", "显示答案（翻面）；显示答案后再按 = 良好 (3)；完成后重新检查"),
        ("1 / 2 / 3 / 4", "重来 / 困难 / 良好 / 简单（显示答案后有效）"),
        ("R", "重播当前卡片音频"),
        ("M", "静音 / 取消静音"),
        ("↑ ↓ / j k", "向上 / 向下滚动长卡片"),
        ("PgUp / PgDn", "翻页滚动长卡片"),
        ("D", "切换牌组（全量同步冲突时：从云端下载覆盖本地）"),
        ("U", "全量同步冲突时：上传本地覆盖云端"),
        ("S", "立即同步 AnkiWeb"),
        ("L", "登录 / 切换 AnkiWeb 账号"),
        ("H / ?", "显示或关闭快捷键帮助"),
        ("Q / Esc", "退出终端复习（退出前自动保存并同步）"),
    ]
    lines: list[str] = [f"{BOLD}{BRIGHT_CYAN}快捷键说明{RESET}", ""]
    key_col = 15
    desc_w = max(12, inner_width - key_col - 2)
    for key, desc in rows:
        wrapped = wrap_plain(desc, desc_w)
        k_pad = pad_right(f"{BOLD}{YELLOW}{key}{RESET}", key_col)
        lines.append(f"{k_pad}  {wrapped[0]}")
        for cont in wrapped[1:]:
            lines.append(f"{' ' * (key_col + 2)}{cont}")
    return lines


def _box_row(content: str, inner_width: int, border_color: str = GRAY) -> str:
    padded = pad_right(content, inner_width)
    # Trim if content somehow exceeded inner_width (defensive)
    return f"{border_color}│{RESET} {padded} {border_color}│{RESET}"


def _box_rule(
    left_ch: str,
    right_ch: str,
    inner_width: int,
    label: str = "",
    border_color: str = GRAY,
) -> str:
    total = inner_width + 2
    if not label:
        return f"{border_color}{left_ch}{'─' * total}{right_ch}{RESET}"
    lbl_w = display_width(label)
    if lbl_w + 4 >= total:
        return f"{border_color}{left_ch}{'─' * total}{right_ch}{RESET}"
    left_dash = 2
    right_dash = total - left_dash - lbl_w
    return (
        f"{border_color}{left_ch}{'─' * left_dash}{RESET}"
        f"{label}"
        f"{border_color}{'─' * right_dash}{right_ch}{RESET}"
    )


def _format_header(state: AppState, inner_width: int, muted: bool) -> str:
    # Right side: counts + mute tag
    c_new, c_lrn, c_rev = state.counts
    right_parts: list[str] = []
    if state.phase in ("question", "answer", "finished"):
        right_parts.append(
            f"{BRIGHT_BLUE}新 {c_new}{RESET} "
            f"{BRIGHT_YELLOW}学 {c_lrn}{RESET} "
            f"{BRIGHT_GREEN}复 {c_rev}{RESET}"
        )
    if muted:
        right_parts.append(f"{DIM}{YELLOW}[静音]{RESET}")
    right = "  ".join(right_parts)
    right_w = display_width(right)

    # Left side: card kind badge + deck name
    kind_part = ""
    if state.phase in ("question", "answer") and state.kind:
        kstyle = KIND_STYLE.get(state.kind, BOLD)
        kind_part = f"{kstyle}[{state.kind}]{RESET} "
    deck_raw = state.deck_name or "Anki 终端复习"
    max_deck_w = max(8, inner_width - right_w - display_width(kind_part) - 2)
    deck_disp = truncate_display(deck_raw, max_deck_w)
    left = f"{kind_part}{BOLD}{deck_disp}{RESET}"
    left_w = display_width(left)

    gap = max(1, inner_width - left_w - right_w)
    if left_w + right_w + 1 > inner_width:
        return left
    return f"{left}{' ' * gap}{right}"


def _format_actions(
    state: AppState, inner_width: int, overlay: str | None
) -> list[str]:
    if overlay == "decks":
        return [
            f"{BOLD}[↑/↓/j/k]{RESET} 移动   "
            f"{BOLD}{GREEN}[Enter]{RESET} 切换牌组   "
            f"{BOLD}[Esc]{RESET} 取消"
        ]
    if overlay == "help":
        return [f"{BOLD}[Esc / ? / Space]{RESET} 返回复习"]

    phase = state.phase
    if phase == "question":
        line = (
            f"{BOLD}{BRIGHT_CYAN}[Space]{RESET} 显示答案   "
            f"{DIM}[R]{RESET} 重播  "
            f"{DIM}[D]{RESET} 牌组  "
            f"{DIM}[S]{RESET} 同步  "
            f"{DIM}[M]{RESET} 静音  "
            f"{DIM}[?]{RESET} 帮助  "
            f"{DIM}[Q]{RESET} 退出"
        )
        if display_width(line) > inner_width:
            line = (
                f"{BOLD}{BRIGHT_CYAN}[Space]{RESET} 显示答案  "
                f"{DIM}[R]重播 [D]牌组 [S]同步 [?]帮助 [Q]退出{RESET}"
            )
        return [line]

    if phase == "answer":
        labels = state.labels
        btns: list[str] = []
        for idx, (key, name, style) in enumerate(RATING_META):
            interval = labels[idx] if idx < len(labels) else ""
            iv_part = f"({interval})" if interval else ""
            if key == "3":
                btns.append(f"{style}{UNDERLINE}[{key}] {name}{RESET}{DIM}{iv_part}{RESET}")
            else:
                btns.append(f"{style}[{key}] {name}{RESET}{DIM}{iv_part}{RESET}")
        row1 = "  ".join(btns)
        if display_width(row1) > inner_width:
            compact_btns = []
            for idx, (key, name, style) in enumerate(RATING_META):
                interval = labels[idx] if idx < len(labels) else ""
                iv_part = f" {interval}" if interval else ""
                compact_btns.append(f"{style}[{key}]{name}{RESET}{DIM}{iv_part}{RESET}")
            row1 = " ".join(compact_btns)
        row2 = f"{DIM}Space = 良好 · R 重播 · D 牌组 · S 同步 · M 静音 · ? 帮助 · Q 退出{RESET}"
        if display_width(row2) > inner_width:
            row2 = f"{DIM}Space=良好 · R重播 · D牌组 · S同步 · ?帮助 · Q退出{RESET}"
        return [row1, row2]

    if phase == "finished":
        return [
            f"{BOLD}{BRIGHT_GREEN}[Space]{RESET} 重新检查   "
            f"{BOLD}[D]{RESET} 切换牌组   "
            f"{BOLD}[S]{RESET} 同步   "
            f"{BOLD}[L]{RESET} 登录   "
            f"{BOLD}[Q]{RESET} 退出"
        ]

    if phase == "login":
        return [
            f"{BOLD}{BRIGHT_CYAN}[L / Enter]{RESET} 登录 AnkiWeb   "
            f"{BOLD}[Q]{RESET} 退出"
        ]

    if phase == "fullsync":
        return [
            f"{BOLD}{BRIGHT_CYAN}[D]{RESET} 从云端下载覆盖本地   "
            f"{BOLD}{BRIGHT_YELLOW}[U]{RESET} 上传本地覆盖云端   "
            f"{BOLD}[Q]{RESET} 退出"
        ]

    if phase == "loading":
        return [f"{DIM}正在处理，请稍候…   [Q] 退出{RESET}"]

    if phase == "error":
        return [
            f"{BOLD}{BRIGHT_CYAN}[Enter]{RESET} 重试   "
            f"{BOLD}[L]{RESET} 登录   "
            f"{BOLD}[D]{RESET} 牌组   "
            f"{BOLD}[Q]{RESET} 退出"
        ]

    return [f"{DIM}[Q] 退出{RESET}"]


def _format_status_bar(
    state: AppState,
    box_width: int,
    username: str,
    muted: bool,
    toast: str = "",
) -> str:
    left_raw = toast or state.status_line or "就绪"
    if state.sync_busy:
        left = f"{BRIGHT_YELLOW}{left_raw}{RESET}"
    elif "失败" in left_raw or "过期" in left_raw:
        left = f"{RED}{left_raw}{RESET}"
    elif "已同步" in left_raw:
        left = f"{GREEN}{left_raw}{RESET}"
    else:
        left = f"{DIM}{left_raw}{RESET}"

    acct = username if state.logged_in and username else (
        f"{username} (未登录)" if username else "未登录"
    )
    audio_str = "音频:静音" if muted else "音频:开"
    right_plain = f"{acct} · {audio_str}"
    right = f"{DIM}{right_plain}{RESET}"

    avail_left = max(10, box_width - display_width(right) - 2)
    if display_width(left) > avail_left:
        left = f"{DIM}{truncate_display(left_raw, avail_left)}{RESET}"
    gap = max(1, box_width - display_width(left) - display_width(right))
    return f"{left}{' ' * gap}{right}"


def render_frame(
    state: AppState,
    width: int,
    height: int,
    *,
    scroll: int = 0,
    muted: bool = False,
    username: str = "",
    overlay: str | None = None,
    deck_idx: int = 0,
    decks: tuple[str, ...] = (),
    spinner_idx: int = 0,
    toast: str = "",
) -> tuple[str, int]:
    """Render one full TUI frame and return ``(ansi_output, max_scroll)``."""
    width = max(36, int(width))
    height = max(12, int(height))

    box_width = min(width, MAX_BOX_WIDTH)
    left_margin = " " * max(0, (width - box_width) // 2)
    inner_width = max(20, box_width - 4)  # "│ " + inner + " │"

    action_lines = _format_actions(state, inner_width, overlay)
    # Fixed rows: top border (1) + header (1) + sep (1) + sep (1) + actions (len) + bottom (1) + status (1)
    chrome_rows = 6 + len(action_lines)
    body_height = max(3, height - chrome_rows)

    # Build body lines
    max_scroll = 0
    if overlay == "decks":
        body_all, _ = _render_deck_overlay(
            decks or state.decks,
            state.deck_name,
            deck_idx,
            inner_width,
            body_height,
        )
        visible_body = body_all[:body_height]
    elif overlay == "help":
        body_all = _render_help_overlay(inner_width)
        max_scroll = max(0, len(body_all) - body_height)
        clamped = max(0, min(scroll, max_scroll))
        visible_body = body_all[clamped : clamped + body_height]
    elif state.phase in ("question", "answer"):
        body_all = _compose_card_body(state, inner_width, body_height)
        max_scroll = max(0, len(body_all) - body_height)
        clamped = max(0, min(scroll, max_scroll))
        visible_body = body_all[clamped : clamped + body_height]
    elif state.phase == "finished":
        deck_label = state.deck_name or "当前牌组"
        visible_body = _centered_message(
            "今日复习已完成！",
            BOLD + BRIGHT_GREEN,
            f"牌组「{deck_label}」目前没有到期卡片。",
            inner_width,
            body_height,
            extra_lines=[
                f"{DIM}按 Space 重新检查，按 D 切换其他牌组，按 S 手动同步。{RESET}"
            ],
        )
    elif state.phase == "login":
        msg = state.message or "尚未登录 AnkiWeb。请按 L 或 Enter 登录账号。"
        visible_body = _centered_message(
            "需要登录 AnkiWeb",
            BOLD + BRIGHT_CYAN,
            msg,
            inner_width,
            body_height,
            extra_lines=[
                f"{DIM}使用与托盘版相同的配置与本地词库，支持 DPAPI 加密记住密码。{RESET}"
            ],
        )
    elif state.phase == "fullsync":
        msg = state.message or "本地与云端数据不一致，需要执行全量同步。"
        visible_body = _centered_message(
            "需要全量同步",
            BOLD + BRIGHT_YELLOW,
            msg,
            inner_width,
            body_height,
            extra_lines=[
                f"{BRIGHT_CYAN}D{RESET} — 从 AnkiWeb 云端下载（覆盖本地）",
                f"{BRIGHT_YELLOW}U{RESET} — 上传本地数据到 AnkiWeb（覆盖云端）",
            ],
        )
    elif state.phase == "loading":
        spin = SPINNER_FRAMES[spinner_idx % len(SPINNER_FRAMES)]
        msg = state.message or "正在加载…"
        visible_body = _centered_message(
            f"{spin} {msg}",
            BOLD + BRIGHT_CYAN,
            "",
            inner_width,
            body_height,
        )
    elif state.phase == "error":
        msg = state.message or "发生未知错误"
        visible_body = _centered_message(
            "出错了",
            BOLD + BRIGHT_RED,
            msg,
            inner_width,
            body_height,
        )
    else:
        visible_body = _centered_message(
            "Anki 终端复习",
            BOLD + BRIGHT_CYAN,
            "正在初始化…",
            inner_width,
            body_height,
        )

    # Pad body to exact body_height
    while len(visible_body) < body_height:
        visible_body.append("")

    # Build scroll label for bottom separator when content overflows
    sep_label = ""
    if max_scroll > 0:
        clamped = max(0, min(scroll, max_scroll))
        up = "▲" if clamped > 0 else " "
        dn = "▼" if clamped < max_scroll else " "
        sep_label = f"{DIM} {up}{dn} {clamped + 1}-{min(clamped + body_height, len(body_all))}/{len(body_all)} (↑↓滚动) {RESET}"

    # Assemble all rows
    out_rows: list[str] = []
    out_rows.append(left_margin + _box_rule("╭", "╮", inner_width))
    out_rows.append(left_margin + _box_row(_format_header(state, inner_width, muted), inner_width))
    out_rows.append(left_margin + _box_rule("├", "┤", inner_width))
    for bline in visible_body:
        out_rows.append(left_margin + _box_row(bline, inner_width))
    out_rows.append(left_margin + _box_rule("├", "┤", inner_width, label=sep_label))
    for aline in action_lines:
        out_rows.append(left_margin + _box_row(aline, inner_width))
    out_rows.append(left_margin + _box_rule("╰", "╯", inner_width))
    out_rows.append(
        left_margin + _format_status_bar(state, box_width, username, muted, toast)
    )

    # Emit cursor-home + per-line clear-to-EOL + clear-to-EOS for flicker-free redraw
    frame = "\x1b[H" + "\r\n".join(f"{row}\x1b[K" for row in out_rows) + "\x1b[J"
    return frame, max_scroll
