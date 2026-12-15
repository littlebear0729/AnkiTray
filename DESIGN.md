# Anki 托盘背单词（anki-tray）设计文档

## 1. 目标与范围

一个常驻 Windows 系统托盘的轻量 Anki 复习客户端：

- 托盘常驻，平时不占屏幕、不占任务栏；需要时弹出一个小窗完成复习。
- 使用 AnkiWeb 账号登录，与 AnkiWeb 双向同步（集合 + 媒体）。
- 调度完全复用 Anki 官方后端（v3 调度器 / FSRS），与 Anki 桌面行为一致。
- 支持卡片音频自动播放与重播。
- 键盘即可完成复习：`空格` 显示答案/翻面，`1/2/3/4` 作答（重来/困难/良好/简单），
  `R` 重播音频，`Esc` 隐藏，方向键/PageUp/PageDown/滚轮滚动长内容。
- **所有复习快捷键只在弹窗拥有焦点时生效**，不注册系统级 1–4/空格，避免抢占其它软件输入。
  另有一个可配置的全局热键（默认 `Ctrl+Alt+Space`，可留空禁用）用于唤起/隐藏弹窗。
- 资源占用尽量小：空闲时只有托盘与消息循环；集合按需打开，隐藏空闲后自动关闭。

不在 v1 范围内：图片/视频渲染、TTS 朗读、卡片编辑、浏览器、导出、统计图表、多显示器记忆位置（仅保证可见性）。

## 2. 技术选型

| 层 | 选型 | 理由 |
|---|---|---|
| 语言 | Python 3.12（Windows x64） | 官方 `anki` 包可在同版本 Python 上直接运行 |
| Anki 核心 | `anki==26.11`（官方 Python 包，内含 Rust 后端 `_rsbridge.pyd`） | 登录、同步协议、全量同步、媒体同步、v3 调度器、FSRS、模板渲染全部官方实现，正确性最高 |
| 托盘 / 窗口 / 文本绘制 | `ctypes` 直接调用 Win32 API（user32/gdi32/shell32） | 零 GUI 框架依赖，内存开销最小（相比 Tkinter 节省约 15–20 MB，相比 Qt/Electron 更低） |
| 全局热键 | `RegisterHotKey`（`MOD_NOREPEAT`） | 仅用于唤出/隐藏，不拦截字符输入 |
| 音频 | `winmm` MCI（`mciSendStringW`） | 零额外依赖，支持 mp3 / wav，独立音频线程顺序播放 |
| 凭据保护 | Windows DPAPI（`CryptProtectData` / `CryptUnprotectData`） | 密码仅当前 Windows 用户可解密 |
| 开机自启 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` | 无需管理员权限 |
| 配置 | `%APPDATA%\AnkiTray\config.json`（原子写入） | 简单透明 |
| 打包 | PyInstaller onedir（`build.py`） | 启动快、避免 onefile 每次解压 |

未采用方案：Go/Rust 自研同步协议（协议复杂，易损坏集合/触发全量同步冲突）；AnkiConnect（需要 Anki 桌面常驻，内存占用高）；Electron/Tauri/Qt（体积与内存不达目标）。

## 3. 总体架构

```
┌────────────────  UI 线程：Win32 消息循环  ─────────────────┐
│ 隐藏窗口 AnkiTrayHidden                                     │
│   - 托盘图标回调(Shell_NotifyIcon)  - 全局热键(WM_HOTKEY)   │
│   - 单实例唤起(WM_APP_SHOW)         - 来自 Core 的状态通知  │
│ 复习弹窗 AnkiTrayPopup（GDI 双缓冲自绘，无任务栏按钮，置顶） │
│ 设置窗口 AnkiTraySettings（标准 EDIT/BUTTON/COMBOBOX 控件） │
│ 音频线程 AudioPlayer（MCI：open/play wait/stop/close）      │
└───────▲──────────────────────────────────────┬─────────────┘
   AppState 队列（deque + PostMessage WM_APP_STATE）
                                       命令（queue.Queue）
┌───────┴──────────────────────────────────────▼─────────────┐
│ Core 工作线程 CoreWorker（唯一持有 Collection 的线程）      │
│   AnkiAdapter  Session  SyncService  Config  Logger         │
│   空闲计时：隐藏 10 分钟后关闭 Collection                   │
└───────────────────────────┬────────────────────────────────┘
                            ▼
      %LOCALAPPDATA%\AnkiTray\collection\collection.anki2(.media)
                      AnkiWeb（官方 Rust 后端）
```

设计要点：

1. **单线程所有权**：对 `Collection` 的所有调用（打开、取卡、渲染、作答、同步、关闭）都在 Core 线程串行执行，杜绝后端并发问题。UI 线程只负责绘制与转发输入，界面不会因网络同步卡顿。
2. **命令/状态模型**：UI → Core 使用简单命令（`show/answer/reveal/sync/login/full_sync/save_settings/hide/quit/refresh_decks`）；Core → UI 使用不可变 `AppState` 快照队列，UI 按顺序应用。`AppState.audio` 携带本次状态转换需要播放的音频文件名。
3. **按需打开**：启动不打开集合，只驻留托盘；首次唤起时打开；隐藏后若发生同步则更新，隐藏超过 `idle_close_sec`（默认 600 秒）关闭集合并释放内存。

## 4. 核心模块

### 4.1 `core/html_text.py` — 卡片文本化

- `render_styled_lines(html)`：HTMLParser 构建轻量 DOM，输出去空行的 `StyledLine(text, role, segments)` 行列表；去除 `<style>/<script>/注释>` 与 `[anki:play:...]`；`<ruby>漢字<rt>かんじ</rt></ruby>`（Anki `{{furigana:...}}` 滤镜输出，支持 `<rb>/<rp>`）解析为 `Segment(text="漢字", reading="かんじ")` 片段（`text` 保留 `漢字（かんじ）` 纯文本降级）；按 CSS 类/内联大字号识别 `word`（`word`、`VocabKanji`、`VocabFurigana`、`section_main`、`font-size≥28px`）与 `aux`（`word-list`、`eudic`、`Level`、`Top`、`border`、`VocabPitch`、`Tags`），丢弃 `Search`/`Feedback` 装饰文字。`strip_for_display()` 由行文本拼接得到纯文本。
- `split_answer(html)`：在 `<hr id=answer>` 处切分渲染后的背面 HTML，得到答案部分文本；无分隔符时回退为整段文本。
- 音频：由 `card.question_av_tags()/answer_av_tags()` 提供，取带 `filename` 的 `SoundOrVideoTag`（渲染后原 `[sound:...]` 已变成 `[anki:play:...]` 占位符，故不靠正则）。

### 4.2 `core/anki_adapter.py` — 官方后端薄封装

`AnkiAdapter` 是唯一直接依赖 `anki` 包的模块：

- `open()/close()`：`Collection(path)` 打开/关闭；记录 `col.media.dir()`。
- `deck_names()` / `select_deck(name)`：牌组列表与切换（`col.decks.select`）。
- `fetch_next() -> FetchResult`：`col.sched.get_queued_cards(fetch_limit=1)`；保存 `(card, states)`；`card.start_timer()`；`question = strip_for_display(card.question())`；按钮间隔文字 `col._backend.describe_next_states(states)` 并去除 Unicode 方向隔离符（`\u2068/\u2069`）。
- `reveal() -> RevealResult`：`card.answer()` 取答案文本 + 背面音频。
- `answer(rating)`：`build_answer(card, states, rating)` → `answer_card`（rating: 1 Again / 2 Hard / 3 Good / 4 Easy）。未先 reveal 时由 `Session` 拒绝。
- `sync_login/sync_collection/sync_status/full_upload_or_download/sync_media` 由 SyncService 调用。
- `card_count()`：`select count(*) from cards`，用于判断本地是否已有数据（决定空集合时提示登录还是“今日完成”）。

### 4.3 `core/session.py` — 复习状态机

状态：`idle → loading → question → answer → question … → finished`，异常进入 `error`/`login`/`fullsync`。

- `check_next()`：取下一张；无卡时 `phase=finished`（仍带 counts）。
- `reveal()`：仅 `question` 有效，进入 `answer` 并带背面音频。
- `answer(rating)`：仅 `answer` 且 rating∈{1,2,3,4} 有效（重复按键/未翻面按键被忽略），作答后立即 `check_next()`。
- counts 为 `(new, learning, review)`，来自 `QueuedCards`（表示剩余待学数量）。

### 4.4 `core/worker.py` — Core 线程与同步编排

`CoreWorker` 线程循环：`queue.get(timeout=0.5)`，空闲时执行 `_on_tick()`。

命令处理：

| 命令 | 行为 |
|---|---|
| `show` | 标记可见；若集合已打开且当前在 `question/answer` 中则重发当前状态；否则打开集合（loading 状态）→ 需要时先同步（登录状态下：首次本会话/有 dirty/超过同步间隔）→ 应用配置牌组 → 取下一张 → 发状态。 |
| `reveal` / `answer` | 调用 `Session`；作答后 `dirty=True`；取下一张；`finished` 时若 dirty 且已登录则立即同步一次并刷新状态。 |
| `hide` | 标记不可见并记录 `hidden_at`；若有 dirty 且已登录则静默同步（失败保持 dirty）。 |
| `sync` | 手动同步：确保集合打开→同步→刷新状态/状态行（若处于 finished 则重新检查是否有新到期卡）。 |
| `login` | 见 4.5。 |
| `full_sync(upload)` | 用户对 FULL_SYNC 冲突做出选择后执行全量同步。 |
| `save_settings` | 更新配置并保存；用户名变化则清空 hkey；若牌组变化且集合打开则切换；若提供了密码或需要重新登录则执行登录。 |
| `refresh_decks` | 确保集合打开（必要时）→ 读取牌组列表→发状态（供设置窗口下拉框）。 |
| `quit` | 有 dirty 且已登录则尽力短超时同步→关闭集合→发 `phase="quit"` 状态。 |

`_on_tick()`（仅当集合打开且弹窗隐藏）：

- 有 dirty、已登录、距上次尝试 ≥ `sync_interval_min` 分钟 → 静默同步；
- 距隐藏超过 `idle_close_sec` → `adapter.close()`，清空会话并置空牌组缓存（释放内存）。

### 4.5 同步策略（`core/sync_service.py`）

- **登录**：`col.sync_login(username, password, endpoint or "https://sync.ankiweb.net/")` → `SyncAuth(hkey, endpoint)`。保存 `hkey` 与 `endpoint`；仅当用户勾选“记住密码”时用 DPAPI 加密保存密码（`password_enc`，Base64）。勾选取消时删除密文。用户名改变时清空 `hkey`。
- **增量同步**：`resp = col.sync_collection(auth=auth, sync_media=True)`（同时启动集合与后台媒体同步）。若 `resp.new_endpoint` 非空则更新端点和 `auth`。
  - `required ∈ {NO_CHANGES, NORMAL_SYNC}`：成功；清 dirty；状态行先显示“已同步 HH:MM”，若媒体仍在后台下载则显示“正在同步媒体… 进度”。
  - `required == FULL_DOWNLOAD`（本地无卡，仅能下载）：自动全量下载。
  - `required == FULL_UPLOAD`（云端无卡，仅能上传）：自动全量上传。
  - `required == FULL_SYNC`（双方都有数据且不一致）：返回 `fullsync_required`，弹窗显示两个选项：`D` 从云端下载覆盖本地 / `U` 上传本地覆盖云端；用户选择后执行。
- **后台媒体同步（关键）**：`sync_collection(sync_media=True)` 与 `full_upload_or_download(server_usn=resp.server_media_usn)` 触发的媒体下载在 Rust 后端后台线程中异步执行，调用会立即返回。Core 线程在 `_on_tick` 每 0.5 秒轮询 `col.media_sync_status()`：活动时状态行显示“正在同步媒体… 已下载 N”（解析后端进度字符串并去除 bidi 控制符），完成后变“已同步 HH:MM”；期间不关闭集合、不重复发起同步、状态刷新不重播音频。若在媒体下载中途退出/崩溃，媒体库 `lastUsn` 记录已完成批次，下次同步会从断点续传（实测 6001 → 31919 续传）。
- **全量同步**：
  ```python
  col.close_for_full_sync()
  try:
      col.full_upload_or_download(auth=auth, server_usn=resp.server_media_usn, upload=upload)
  finally:
      col.reopen(after_full_sync=True)   # 失败时回退为 close()+open()
  ```
  传入 `server_media_usn` 让后端随后台任务同步媒体；若该值未知（`None`）则显式调用 `col.sync_media(auth)` 补上。完成后重新应用配置牌组。
- **hkey 过期自动恢复**：AnkiWeb 对失效 hkey 的同步请求返回 HTTP 400，后端错误文本为“Please use the Check Database...”。若配置了“记住密码”（DPAPI 密文可用），同步失败时自动调用 `sync_login` 换取新 hkey 并重试一次；没有保存密码时才提示用户重新登录。
- **错误分类**：`SyncError(kind=AUTH)` 或消息含 auth/credentials/401 → `auth`（提示重新登录）；连接类错误 → `offline`（提示离线，继续用本地数据复习）；其余 → `error`。所有异常写日志（不含密码/hkey）。
- 同步触发：首次登录后、`show` 时若距上次同步超过间隔、`hide` 且有 dirty、`finished` 且有 dirty、每 `sync_interval_min` 分钟（隐藏时）、手动“立即同步”/托盘菜单、退出前短超时尽力同步。

### 4.6 配置与路径（`config.py`）

- `%APPDATA%\AnkiTray\config.json`：`username, hkey, endpoint, remember_password, password_enc, deck_name, hotkey, auto_hide, show_header, autostart, sync_interval_min, idle_close_sec, window_x, window_y, window_w, window_h`（后四项为窗口位置与尺寸物理像素，-1 表示使用默认/右下角）。
- `%LOCALAPPDATA%\AnkiTray\collection\`：独立 Anki 集合（不触碰 Anki 桌面的 `%APPDATA%\Anki2`）。
- `%LOCALAPPDATA%\AnkiTray\logs\app.log`：RotatingFileHandler（1 MB × 2），不记录密码、hkey、卡片内容。
- 环境变量 `ANKI_TRAY_HOME` 可将配置/数据/日志重定向到指定目录（测试用）。
- 配置读写带 `threading.RLock`，保存采用临时文件 + `os.replace` 原子替换。
- DPAPI：`CryptProtectData(..., CRYPTPROTECT_UI_FORBIDDEN, ...)`，仅当前用户可解密。

## 5. 界面（Win32 ctypes）

### 5.1 `win32/api.py` 与 `win32/window.py`

- 统一声明 ctypes 原型（HWND/HANDLE 为指针宽度；`WNDPROC = WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)`）。
- WndProc 引用保存在窗口对象上防止 GC；消息循环 + 窗口注册辅助函数。

### 5.2 托盘与全局热键（`win32/tray.py`, `win32/hotkeys.py`, `win32/autostart.py`）

- 隐藏顶层窗口类 `AnkiTrayHidden`：接收托盘回调、`WM_HOTKEY`、`WM_APP_SHOW`（第二实例唤起）、`WM_APP_STATE`。
- 托盘：`Shell_NotifyIconW`（NIF_MESSAGE|NIF_ICON|NIF_TIP）。左键单击切换弹窗；右键菜单：显示复习/隐藏、立即同步、设置…、开机自启（勾选切换）、退出。菜单用 `TrackPopupMenuEx(TPM_RETURNCMD|TPM_RIGHTBUTTON)`，之后 `PostMessage(hwnd, WM_NULL)` 规避菜单残留问题。
- 全局唤出热键：解析字符串（如 `Ctrl+Alt+Space`），`RegisterHotKey(..., MOD_NOREPEAT)`；注册失败写日志；可在设置中留空禁用。
- 自启：注册表 Run 项 `AnkiTray`，开发模式为 `pythonw.exe run.pyw`，打包后为 exe 路径。
- 单实例：命名互斥锁 `Local\AnkiTray.SingleInstance`；第二实例 `FindWindowW` 找到隐藏窗口后 `PostMessage(WM_APP_SHOW)` 并退出。

### 5.3 复习弹窗（`ui/review_popup.py`）

- 窗口：`WS_POPUP | WS_THICKFRAME` + `WS_EX_TOOLWINDOW | WS_EX_TOPMOST`，类样式 `CS_DROPSHADOW`；不占任务栏；Per-Monitor V2 DPI 感知（`GetDpiForWindow` 缩放）。默认 450×390 DIP，可手动拖动任意边缘/四角调整（`WM_NCHITTEST` 返回 `HTLEFT/HTRIGHT/HTTOP/HTBOTTOM/HT*角`，`WM_NCCALCSIZE` 返回 0 去掉系统边框保持无边框外观，`WM_GETMINMAXINFO` 限制最小 340×300 DIP，`WM_EXITSIZEMOVE` 后保存 `window_w/window_h` 并随宽度自适应布局；`WM_NCLBUTTONDBLCLK` 返回 0 禁止双击最大化）。打开时由 `bottom_anchored_position()` 定位到当前显示器工作区右下角：`x = work.right - w`、`y = work.bottom - h`，右边紧贴屏幕右侧、底边紧贴下方任务栏；只保存窗口尺寸，不保存位置偏移。
- 位置：默认停靠主屏工作区右下角（距任务栏 12 DIP）；可拖动标题栏（`WM_NCHITTEST` 返回 `HTCAPTION`）并记住位置；显示时 `MonitorFromPoint`+`GetMonitorInfoW` 保证窗口至少部分在可见工作区内。
- 绘制：`WM_PAINT` 中内存 DC 双缓冲，GDI 字体（Microsoft YaHei UI，`CLEARTYPE_QUALITY`）+ `DrawTextW` 自动换行。内容超长时支持滚动（滚轮 / ↑↓ / PgUp PgDn）。带 ruby 的行由 `_layout_ruby_line()` 按字符/词原子折行：汉字基准字号绘制、读音以约 0.62 倍字号（最小 8 DIP）居中绘制在基准正上方（`DT_CENTER|DT_SINGLELINE`），折行后每行高度自动加上读音行高。
- 样式化文本：`html_text.render_styled_lines()` 用轻量 DOM 解析把行标记为 `word` / `aux` / `normal`；弹窗按角色绘制——单词本体 22 DIP 粗体、`word-list`/`eudic`/`VocabLevel`/`border` 等元信息 10 DIP 灰色、普通内容 14–15 DIP；答案页顶部的正面回顾中 `word` 行保留 15 DIP 粗体灰色。无 `<hr id=answer>` 的模板不重复显示正面。
- 语义分块：`classify_line_block()` 将行分类为 `aux` / `word` / `phonetic` / `meaning` / `english` / `chinese` / `japanese` / `memory`，相邻类别切换时插入 `BLOCK_GAP_DIP=6` DIP 的额外间距；若内容超出正文区则依次回退到 3 DIP、0 DIP 重新测量，保证较长卡片仍能一屏显示（实测托福、JLPT、みんなの日本語 正背面 `max_scroll=0`）。
- 结构：
  - 顶栏（可拖动，可隐藏）：牌组名 + 当前卡片类型标记（新/学/复，彩色下划线）；右侧“新 N · 学 N · 复 N”；最右 `×` 隐藏。当前卡片类型来自 `QueuedCards.QueuedCard.queue`（0=新，1=学，2=复）。配置项 `show_header`（设置窗口“显示顶栏”复选框，默认开启）为 false 时整条顶栏不绘制，正文区上移获得更多空间；此时任意非按钮区域可拖动窗口，Esc/托盘/热键隐藏弹窗；保存设置时通过 `ReviewPopup.refresh_preferences()` 立即生效。
  - 主体：`question` 阶段显示正面；`answer` 阶段显示灰色正面 + 分隔线 + 答案；`finished/loading/login/error/fullsync` 显示居中的提示与操作按钮。
  - 底部操作区：`question` 显示“显示答案    空格”按钮（可点击）；`answer` 显示四个扁平的彩色单行按钮（左侧 `1 重来`/`2 困难`/`3 良好`/`4 简单`，右侧小字为 `describe_next_states` 给出的间隔），高度 32 DIP；`fullsync` 显示“从云端下载 (D)”“上传本地覆盖云端 (U)”；`login` 显示“打开设置”；`error` 显示“重试 (Enter)”。
  - 最底行：左侧同步状态（如“已同步 14:02”“离线，使用本地数据”“同步中…”），右侧快捷键提示（答案阶段为“空格/3 良好 · 1-4 作答 · R 重播 · Esc 隐藏”）。
- 键盘（仅窗口聚焦、忽略长按重复）：`空格` 翻面，答案阶段再按 `空格` 默认按 3（良好）作答（可连续敲空格复习）；`1–4`/小键盘 `1–4` 作答（仅答案阶段）；`R` 重播当前面音频；`Esc` 隐藏；`Enter` 在 finished/error/login 下触发刷新/重试/打开设置；`D`/`U` 处理全量同步选择；方向键/PageUp/PageDown 滚动。
- 鼠标：按钮与 `×` 命中测试、悬停高亮；滚轮滚动。
- 失焦自动隐藏（配置项，默认开启）：`WM_ACTIVATE(WA_INACTIVE)` 时隐藏；若刚刚因点击托盘导致失焦，则托盘单击在 350 ms 内不再重新唤起，避免“点击托盘想隐藏却立即又弹出”。
- 音频：应用状态携带 `audio`（文件名列表）时，若窗口可见则调用 `AudioPlayer.play`（媒体目录拼接路径）。`R` 重播当前面音频。

### 5.4 设置窗口（`ui/settings_dialog.py`）

- 顶层标准窗口 `AnkiTraySettings`，子控件为原生 `STATIC/EDIT/BUTTON/COMBOBOX`，使用 `IsDialogMessageW` 支持 Tab 导航与 Enter/Esc。
- 字段：AnkiWeb 邮箱、密码（密码框；留空表示保持现有登录/已保存密码）、记住密码（DPAPI）、牌组下拉（“（使用集合当前牌组）”+ 列表）、全局唤出热键、失焦自动隐藏、同步间隔（分钟）、开机自启、显示顶栏。
- 按钮：`保存并登录`（IDOK）、`立即同步`、`关闭`（IDCANCEL）。底部状态文本随 Core 状态更新（登录结果/同步状态/错误信息）。
- 保存时校验：邮箱非空且（输入了密码或已有 hkey/已保存密码）；热键可解析或为空；同步间隔为 1–1440 的整数。校验失败用 `MessageBoxW` 提示。
- 密码仅在内存中短暂存在，传给 Core 后不落盘（除用户勾选记住密码的 DPAPI 密文）。

### 5.5 音频（`win32/audio.py`）

- 独立音频线程 + 条件变量；`play(paths)` 生成新序号并替换待播队列，若有正在播放的别名先 `stop` 打断阻塞中的 `play wait`。
- MCI 命令：`open "<path>" type mpegvideo|waveaudio alias <name>` → `play <name> wait` → `close <name>`。仅播放存在的文件；失败记录 debug 日志不抛异常。
- 队列中多个音频按顺序播放；若期间来了新请求则中止旧请求。

## 6. 资源占用策略与实测结果

| 场景 | 措施 | 实测（Windows 10 x64，200% 缩放） |
|---|---|---|
| 空闲常驻（未打开集合） | 仅隐藏窗口 + 消息循环 + 托盘图标；无轮询 | 开发模式 RSS 24.6 MB（私有 14.5）；打包 exe RSS 42.2 MB（私有 29.7），CPU ≈ 0% |
| 复习中 | 仅一个 `Collection` 打开，UI 无框架依赖 | 开发模式 RSS 58.3 MB（私有 37.6）；打包 exe RSS 73.1 MB（私有 49.5） |
| 隐藏空闲超时 | `Collection.close()` 释放后端 + `EmptyWorkingSet` 回收工作集 | RSS 降至 1.2–4.0 MB；私有提交约 35–45 MB（Python/Rust 堆不归还 OS，由系统按需换页；再次打开约 0.3–0.8 s） |
| 磁盘 | 安装目录（Python 运行时 + 官方后端 26 MB pyd） | onedir 约 99 MB |
| 启动 | 不打开集合 | 到托盘 < 1.5 s |

> 内存主要来自官方 Rust 后端（`_rsbridge.pyd` 约 26 MB）与 Python 运行时，换来同步与调度的完全正确性。

## 7. 打包与分发

- `requirements.txt` 锁定 `anki==26.11`。
- `build.py` 调用 PyInstaller：`--windowed --name AnkiTray --icon anki_tray/assets/tray.ico --add-data "anki_tray/assets;anki_tray/assets" --collect-all anki --hidden-import anki._rsbridge`（确保 `_rsbridge.pyd`、proto 生成模块、`_vendor` 等被收集），onedir 输出 `dist/AnkiTray/AnkiTray.exe`（约 99 MB）。
- 图标：`tools/make_icon.py` 生成多尺寸 ICO（16/24/32/48/64/256）；托盘按 `SM_CXSMICON/SM_CYSMICON` 加载。
- 自启命令在冻结模式下为 `"<exe 路径>"`；开发模式为 `"<pythonw.exe>" "<项目>/run.pyw"`。

## 8. 测试与验证

- 自动化测试（68 项，离线，临时真实集合）：`tests/test_html_text.py`（含 ruby 注音、word/aux 样式角色、日文牌组、内联大字号）、`test_config.py`、`test_session.py`、`test_worker.py`（含媒体轮询、牌组切换、hkey 过期自动重登）、`test_sync_service.py`（含 `server_media_usn` 传递）、`test_hotkeys.py`。`tests/conftest.py` 用 `ANKI_TRAY_HOME` 隔离测试，绝不写真实用户配置。
- 界面验证：`tests/smoke_gui.py` 在隔离目录启动真实应用，用 `PostMessage` 投递 `空格`/`3`/`4`/`Esc`/`WM_CLOSE`，`PrintWindow` 捕获弹窗各状态截图；验证 `revlog` 增加、正常退出、空闲关闭与内存。设置窗口另行截图验证渲染与保存回调。
- 打包验证：同一个冒烟测试对 `dist/AnkiTray/AnkiTray.exe` 运行通过（3 条 revlog，退出码 0）。
- 音频：MCI 播放 WAV、真实 mp3（`casual_1556532380136.mp3`）与日文文件名（`そうです。.mp3`）验证成功；媒体同步实测从 `lastUsn=6001` 断点续传至 `31919`，媒体库 31918 个文件；16980 个卡片音频引用中 16961 个存在（19 个引用在 AnkiWeb 媒体库中本身缺失，Anki 桌面同样无音频）。
- 真实数据验证：使用真实账号完成登录、首次全量下载（14 MB 集合/25277 卡/26257 revlog）、二次增量同步（`no_changes`）、媒体续传（31,918 个文件）；打包 exe 在真实账号上打开弹窗、显示“托福绿宝书”卡片并翻面（截图确认，状态“已同步”）；日文 `{{furigana}}` 卡片转换（`私（わたし）`）。
- 真实 AnkiWeb 登录/增量/全量/媒体同步需测试账号人工验证（自动化测试不访问网络；同步分支用伪造适配器覆盖）。

## 9. 已知限制与后续

- v1 仅显示文本，不渲染图片/视频；`{{tts}}` 不朗读；MCI 仅支持 mp3/wav（ogg/opus/flac 会静默跳过并记日志）。
- 媒体同步与 Anki 桌面共用账号：两端同时修改牌组结构可能触发 `FULL_SYNC` 选择对话框，按提示处理即可。
- 位置仅按主屏工作区默认停靠；多显示器拖动后位置会做可见性校正。
- 后续可扩展：图片渲染（WIC/GDI+）、TTS（SAPI）、按牌组过滤/自定义学习、深色主题、安装器。

## 10. 目录结构

```
anki-tray/
  DESIGN.md
  README.md
  requirements.txt
  build.py                  PyInstaller 打包脚本
  run.pyw                   开发模式入口（pythonw）
  tools/make_icon.py        生成托盘图标
  anki_tray/
    __init__.py  __main__.py  app.py  config.py  paths.py  logging_setup.py
    assets/tray.ico
    core/
      __init__.py  messages.py  html_text.py  anki_adapter.py
      session.py  sync_service.py  worker.py
    win32/
      __init__.py  api.py  window.py  tray.py  hotkeys.py
      audio.py  autostart.py
    ui/
      __init__.py  review_popup.py  settings_dialog.py
  tests/
    test_html_text.py  test_config.py  test_session.py
    test_sync_service.py  smoke_gui.py
```
