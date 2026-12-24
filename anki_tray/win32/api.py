"""ctypes declarations for the Win32 APIs used by the tray app (no GUI framework)."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t

UINT = wt.UINT
DWORD = wt.DWORD
BOOL = wt.BOOL
HWND = wt.HWND
HINSTANCE = wt.HINSTANCE
HICON = wt.HICON
HCURSOR = wt.HANDLE
HBRUSH = wt.HBRUSH
HFONT = wt.HFONT
HMENU = wt.HMENU
HDC = wt.HDC
HBITMAP = wt.HBITMAP
HGDIOBJ = wt.HGDIOBJ
HPEN = wt.HPEN
HANDLE = wt.HANDLE
HMODULE = wt.HMODULE
HRGN = wt.HRGN
HMONITOR = wt.HMONITOR
LPCWSTR = wt.LPCWSTR
LPVOID = wt.LPVOID
ATOM = wt.ATOM
COLORREF = DWORD

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

# Load Windows DLLs
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm", use_last_error=True)
comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

# ---------------------------------------------------------------- constants
WM_NULL = 0x0000
WM_CREATE = 0x0001
WM_DESTROY = 0x0002
WM_MOVE = 0x0003
WM_SIZE = 0x0005
WM_ACTIVATE = 0x0006
WM_KILLFOCUS = 0x0008
WM_PAINT = 0x000F
WM_CLOSE = 0x0010
WM_QUIT = 0x0012
WM_ERASEBKGND = 0x0014
WM_SETCURSOR = 0x0020
WM_GETMINMAXINFO = 0x0024
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONDBLCLK = 0x00A3
WM_ENTERSIZEMOVE = 0x0231
WM_EXITSIZEMOVE = 0x0232
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEWHEEL = 0x020A
WM_DPICHANGED = 0x02E0
WM_MOUSELEAVE = 0x02A3
WM_HOTKEY = 0x0312
WM_APP = 0x8000
WM_CTLCOLORSTATIC = 0x0138
WM_CTLCOLOREDIT = 0x0133
WM_SETFONT = 0x0030
WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E

WA_INACTIVE = 0
WA_ACTIVE = 1
WA_CLICKACTIVE = 2

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOW = 5
SW_SHOWNOACTIVATE = 4

HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

WS_OVERLAPPED = 0x00000000
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_DISABLED = 0x08000000
WS_CLIPSIBLINGS = 0x04000000
WS_CLIPCHILDREN = 0x02000000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000
WS_VSCROLL = 0x00200000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_TABSTOP = 0x00010000
WS_GROUP = 0x00020000

WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_CONTROLPARENT = 0x00010000
WS_EX_CLIENTEDGE = 0x00000200

CS_DROPSHADOW = 0x00020000
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001

ES_LEFT = 0x0000
ES_AUTOHSCROLL = 0x0080
ES_PASSWORD = 0x0020
ES_NUMBER = 0x2000
ES_AUTOVSCROLL = 0x0040

BS_PUSHBUTTON = 0x0000
BS_DEFPUSHBUTTON = 0x0001
BS_CHECKBOX = 0x0002
BS_AUTOCHECKBOX = 0x0003

CBS_DROPDOWNLIST = 0x0003

IDOK = 1
IDCANCEL = 2

SW_HIDE_ = 0

# messages for child controls
EM_SETCUEBANNER = 0x1501
CB_ADDSTRING = 0x0143
CB_SETCURSEL = 0x014E
CB_GETCURSEL = 0x0147
CB_GETLBTEXT = 0x0148
CB_GETLBTEXTLEN = 0x0149
CB_RESETCONTENT = 0x014B

# GetMessage / keys / hotkeys
PM_REMOVE = 0x0001
VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_0 = 0x30
VK_1 = 0x31
VK_4 = 0x34
VK_A = 0x41
VK_R = 0x52
VK_D = 0x44
VK_U = 0x55
VK_NUMPAD0 = 0x60
VK_NUMPAD1 = 0x61
VK_NUMPAD4 = 0x64
VK_F1 = 0x70
VK_F12 = 0x7B

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# tray
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

# menus
MF_STRING = 0x00000000
MF_CHECKED = 0x00000008
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_LEFTALIGN = 0x0000
TPM_RETURNCMD = 0x0100

# cursor / icon / load
IDC_ARROW = 32512
IDC_HAND = 32649
IDC_IBEAM = 32513
IDC_SIZENWSE = 32642
IDC_SIZENESW = 32643
IDC_SIZEWE = 32644
IDC_SIZENS = 32645
IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
LR_DEFAULTCOLOR = 0x00000000

# GDI
TRANSPARENT = 1
OPAQUE = 2
SRCCOPY = 0x00CC0020
PS_SOLID = 0
CLEARTYPE_QUALITY = 5
ANTIALIASED_QUALITY = 4
DEFAULT_CHARSET = 1
FW_NORMAL = 400
FW_SEMIBOLD = 600
FW_BOLD = 700
DT_LEFT = 0x0000
DT_CENTER = 0x0001
DT_RIGHT = 0x0002
DT_VCENTER = 0x0004
DT_WORDBREAK = 0x0010
DT_SINGLELINE = 0x0020
DT_EXPANDTABS = 0x0040
DT_NOPREFIX = 0x0800
DT_CALCRECT = 0x0400
DT_END_ELLIPSIS = 0x8000
DT_EDITCONTROL = 0x2000

# DPI / SPI
SPI_GETWORKAREA = 0x0030
MONITOR_DEFAULTTONEAREST = 2
MONITOR_DEFAULTTOPRIMARY = 1
MONITORINFOF_PRIMARY = 1

# dialog / controls
SS_NOPREFIX = 0x0080
SS_ETCHEDHORZ = 0x0010
SS_CENTER = 0x0001
BM_GETCHECK = 0x00F0
BM_SETCHECK = 0x00F1
BST_CHECKED = 1
BN_CLICKED = 0
MB_OK = 0x00000000
MB_ICONWARNING = 0x00000030
MB_ICONINFORMATION = 0x00000040

# misc
ERROR_ALREADY_EXISTS = 183
GWLP_USERDATA = -21
SC_KEYMENU = 0xF100
HTCAPTION = 2
HTCLIENT = 1
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
TME_LEAVE = 0x00000002


# ---------------------------------------------------------------- structures
class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", POINT),
        ("ptMaxSize", POINT),
        ("ptMaxPosition", POINT),
        ("ptMinTrackSize", POINT),
        ("ptMaxTrackSize", POINT),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", UINT),
        ("style", UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", HINSTANCE),
        ("hIcon", HICON),
        ("hCursor", HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName", LPCWSTR),
        ("lpszClassName", LPCWSTR),
        ("hIconSm", HICON),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", HWND),
        ("message", UINT),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", DWORD),
        ("pt", POINT),
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", HDC),
        ("fErase", BOOL),
        ("rcPaint", RECT),
        ("fRestore", BOOL),
        ("fIncUpdate", BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", DWORD),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", DWORD),
        ("hWnd", HWND),
        ("uID", UINT),
        ("uFlags", UINT),
        ("uCallbackMessage", UINT),
        ("hIcon", HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", DWORD),
        ("dwStateMask", DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uVersion", UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", HICON),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", DWORD),
        ("dwFlags", DWORD),
        ("hwndTrack", HWND),
        ("dwHoverTime", DWORD),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", DWORD),
    ]


# ---------------------------------------------------------------- prototypes
def _proto(dll, name, restype, argtypes):
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = argtypes
    return fn


# user32
RegisterClassExW = _proto(user32, "RegisterClassExW", ATOM, [ctypes.POINTER(WNDCLASSEXW)])
UnregisterClassW = _proto(user32, "UnregisterClassW", BOOL, [LPCWSTR, HINSTANCE])
CreateWindowExW = _proto(
    user32,
    "CreateWindowExW",
    HWND,
    [
        DWORD, LPCWSTR, LPCWSTR, DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, HWND, HMENU, HINSTANCE, LPVOID,
    ],
)
DefWindowProcW = _proto(user32, "DefWindowProcW", LRESULT, [HWND, UINT, WPARAM, LPARAM])
GetMessageW = _proto(user32, "GetMessageW", ctypes.c_int, [ctypes.POINTER(MSG), HWND, UINT, UINT])
TranslateMessage = _proto(user32, "TranslateMessage", BOOL, [ctypes.POINTER(MSG)])
DispatchMessageW = _proto(user32, "DispatchMessageW", LRESULT, [ctypes.POINTER(MSG)])
IsDialogMessageW = _proto(user32, "IsDialogMessageW", BOOL, [HWND, ctypes.POINTER(MSG)])
PostMessageW = _proto(user32, "PostMessageW", BOOL, [HWND, UINT, WPARAM, LPARAM])
PostQuitMessage = _proto(user32, "PostQuitMessage", None, [ctypes.c_int])
DestroyWindow = _proto(user32, "DestroyWindow", BOOL, [HWND])
ShowWindow = _proto(user32, "ShowWindow", BOOL, [HWND, ctypes.c_int])
UpdateWindow = _proto(user32, "UpdateWindow", BOOL, [HWND])
SetForegroundWindow = _proto(user32, "SetForegroundWindow", BOOL, [HWND])
GetForegroundWindow = _proto(user32, "GetForegroundWindow", HWND, [])
SetFocus = _proto(user32, "SetFocus", HWND, [HWND])
SetActiveWindow = _proto(user32, "SetActiveWindow", HWND, [HWND])
SetWindowPos = _proto(
    user32, "SetWindowPos", BOOL,
    [HWND, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, UINT],
)
MoveWindow = _proto(
    user32, "MoveWindow", BOOL,
    [HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, BOOL],
)
GetWindowRect = _proto(user32, "GetWindowRect", BOOL, [HWND, ctypes.POINTER(RECT)])
GetClientRect = _proto(user32, "GetClientRect", BOOL, [HWND, ctypes.POINTER(RECT)])
ScreenToClient = _proto(user32, "ScreenToClient", BOOL, [HWND, ctypes.POINTER(POINT)])
ClientToScreen = _proto(user32, "ClientToScreen", BOOL, [HWND, ctypes.POINTER(POINT)])
SetWindowTextW = _proto(user32, "SetWindowTextW", BOOL, [HWND, LPCWSTR])
GetWindowTextW = _proto(user32, "GetWindowTextW", ctypes.c_int, [HWND, ctypes.c_wchar_p, ctypes.c_int])
GetWindowTextLengthW = _proto(user32, "GetWindowTextLengthW", ctypes.c_int, [HWND])
SendMessageW = _proto(user32, "SendMessageW", LRESULT, [HWND, UINT, WPARAM, LPARAM])
InvalidateRect = _proto(user32, "InvalidateRect", BOOL, [HWND, ctypes.POINTER(RECT), BOOL])
BeginPaint = _proto(user32, "BeginPaint", HDC, [HWND, ctypes.POINTER(PAINTSTRUCT)])
EndPaint = _proto(user32, "EndPaint", BOOL, [HWND, ctypes.POINTER(PAINTSTRUCT)])
GetDpiForWindow = _proto(user32, "GetDpiForWindow", UINT, [HWND])
GetDpiForSystem = _proto(user32, "GetDpiForSystem", UINT, [])
SystemParametersInfoW = _proto(
    user32, "SystemParametersInfoW", BOOL, [UINT, UINT, LPVOID, UINT]
)
MonitorFromPoint = _proto(user32, "MonitorFromPoint", HMONITOR, [POINT, DWORD])
MonitorFromRect = _proto(user32, "MonitorFromRect", HMONITOR, [ctypes.POINTER(RECT), DWORD])
GetMonitorInfoW = _proto(user32, "GetMonitorInfoW", BOOL, [HMONITOR, ctypes.POINTER(MONITORINFO)])
RegisterHotKey = _proto(user32, "RegisterHotKey", BOOL, [HWND, ctypes.c_int, UINT, UINT])
UnregisterHotKey = _proto(user32, "UnregisterHotKey", BOOL, [HWND, ctypes.c_int])
SetTimer = _proto(user32, "SetTimer", ctypes.c_size_t, [HWND, ctypes.c_size_t, UINT, LPVOID])
KillTimer = _proto(user32, "KillTimer", BOOL, [HWND, ctypes.c_size_t])
CreatePopupMenu = _proto(user32, "CreatePopupMenu", HMENU, [])
AppendMenuW = _proto(user32, "AppendMenuW", BOOL, [HMENU, UINT, ctypes.c_size_t, LPCWSTR])
TrackPopupMenuEx = _proto(
    user32, "TrackPopupMenuEx", ctypes.c_int,
    [HMENU, UINT, ctypes.c_int, ctypes.c_int, HWND, LPVOID],
)
DestroyMenu = _proto(user32, "DestroyMenu", BOOL, [HMENU])
GetCursorPos = _proto(user32, "GetCursorPos", BOOL, [ctypes.POINTER(POINT)])
LoadCursorW = _proto(user32, "LoadCursorW", HCURSOR, [HINSTANCE, ctypes.c_void_p])
LoadIconW = _proto(user32, "LoadIconW", HICON, [HINSTANCE, ctypes.c_void_p])
LoadImageW = _proto(
    user32, "LoadImageW", HANDLE, [HINSTANCE, LPCWSTR, UINT, ctypes.c_int, ctypes.c_int, UINT]
)
DestroyIcon = _proto(user32, "DestroyIcon", BOOL, [HICON])
GetSystemMetrics = _proto(user32, "GetSystemMetrics", ctypes.c_int, [ctypes.c_int])
MessageBoxW = _proto(user32, "MessageBoxW", ctypes.c_int, [HWND, LPCWSTR, LPCWSTR, UINT])
SetCursor = _proto(user32, "SetCursor", HCURSOR, [HCURSOR])
ReleaseCapture = _proto(user32, "ReleaseCapture", BOOL, [])
TrackMouseEvent = _proto(user32, "TrackMouseEvent", BOOL, [ctypes.POINTER(TRACKMOUSEEVENT)])
FindWindowW = _proto(user32, "FindWindowW", HWND, [LPCWSTR, LPCWSTR])
RegisterWindowMessageW = _proto(user32, "RegisterWindowMessageW", UINT, [LPCWSTR])
IsWindowVisible = _proto(user32, "IsWindowVisible", BOOL, [HWND])
SetProcessDPIAware = _proto(user32, "SetProcessDPIAware", BOOL, [])
GetWindowLongPtrW = _proto(user32, "GetWindowLongPtrW", ctypes.c_ssize_t, [HWND, ctypes.c_int])
SetWindowLongPtrW = _proto(
    user32, "SetWindowLongPtrW", ctypes.c_ssize_t, [HWND, ctypes.c_int, ctypes.c_ssize_t]
)
PeekMessageW = _proto(
    user32, "PeekMessageW", BOOL, [ctypes.POINTER(MSG), HWND, UINT, UINT, UINT]
)
AdjustWindowRectEx = _proto(
    user32, "AdjustWindowRectEx", BOOL, [ctypes.POINTER(RECT), DWORD, BOOL, DWORD]
)
BringWindowToTop = _proto(user32, "BringWindowToTop", BOOL, [HWND])

# gdi32
CreateCompatibleDC = _proto(gdi32, "CreateCompatibleDC", HDC, [HDC])
CreateCompatibleBitmap = _proto(gdi32, "CreateCompatibleBitmap", HBITMAP, [HDC, ctypes.c_int, ctypes.c_int])
SelectObject = _proto(gdi32, "SelectObject", HGDIOBJ, [HDC, HGDIOBJ])
DeleteObject = _proto(gdi32, "DeleteObject", BOOL, [HGDIOBJ])
DeleteDC = _proto(gdi32, "DeleteDC", BOOL, [HDC])
BitBlt = _proto(
    gdi32, "BitBlt", BOOL,
    [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, HDC, ctypes.c_int, ctypes.c_int, DWORD],
)
CreateSolidBrush = _proto(gdi32, "CreateSolidBrush", HBRUSH, [COLORREF])
CreatePen = _proto(gdi32, "CreatePen", HPEN, [ctypes.c_int, ctypes.c_int, COLORREF])
CreateFontW = _proto(
    gdi32, "CreateFontW", HFONT,
    [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, LPCWSTR,
    ],
)
SetBkMode = _proto(gdi32, "SetBkMode", ctypes.c_int, [HDC, ctypes.c_int])
SetTextColor = _proto(gdi32, "SetTextColor", DWORD, [HDC, COLORREF])
SetBkColor = _proto(gdi32, "SetBkColor", DWORD, [HDC, COLORREF])
DrawTextW = _proto(
    user32, "DrawTextW", ctypes.c_int, [HDC, LPCWSTR, ctypes.c_int, ctypes.POINTER(RECT), UINT]
)
FillRect = _proto(user32, "FillRect", ctypes.c_int, [HDC, ctypes.POINTER(RECT), HBRUSH])
RoundRect = _proto(
    gdi32, "RoundRect", BOOL,
    [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
)
SaveDC = _proto(gdi32, "SaveDC", ctypes.c_int, [HDC])
RestoreDC = _proto(gdi32, "RestoreDC", BOOL, [HDC, ctypes.c_int])
IntersectClipRect = _proto(
    gdi32, "IntersectClipRect", ctypes.c_int,
    [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
)
GetTextExtentPoint32W = _proto(
    gdi32, "GetTextExtentPoint32W", BOOL, [HDC, LPCWSTR, ctypes.c_int, ctypes.POINTER(SIZE)]
)
CreateRoundRectRgn = _proto(
    gdi32, "CreateRoundRectRgn", HRGN,
    [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
)
GetStockObject = _proto(gdi32, "GetStockObject", HGDIOBJ, [ctypes.c_int])

# shell32
Shell_NotifyIconW = _proto(shell32, "Shell_NotifyIconW", BOOL, [DWORD, ctypes.POINTER(NOTIFYICONDATAW)])

# kernel32
GetModuleHandleW = _proto(kernel32, "GetModuleHandleW", HMODULE, [LPCWSTR])
GetCurrentProcess = _proto(kernel32, "GetCurrentProcess", HANDLE, [])
CreateMutexW = _proto(kernel32, "CreateMutexW", HANDLE, [LPVOID, BOOL, LPCWSTR])
CloseHandle = _proto(kernel32, "CloseHandle", BOOL, [HANDLE])

# winmm
mciSendStringW = _proto(winmm, "mciSendStringW", DWORD, [LPCWSTR, ctypes.c_wchar_p, UINT, HANDLE])
mciGetErrorStringW = _proto(winmm, "mciGetErrorStringW", BOOL, [DWORD, ctypes.c_wchar_p, UINT])


def rgb(r: int, g: int, b: int) -> COLORREF:
    return (r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16)


def loword(value: int) -> int:
    return value & 0xFFFF


def hiword(value: int) -> int:
    return (value >> 16) & 0xFFFF


def signed16(value: int) -> int:
    return ctypes.c_short(value & 0xFFFF).value


def make_lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)
