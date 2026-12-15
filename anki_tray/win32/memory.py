"""Trim the process working set after releasing big resources (idle close)."""
from __future__ import annotations

import ctypes
import logging

logger = logging.getLogger(__name__)


def trim_working_set() -> bool:
    try:
        psapi = ctypes.WinDLL("psapi")
        kernel32 = ctypes.WinDLL("kernel32")
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet.restype = ctypes.c_int
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        return bool(psapi.EmptyWorkingSet(kernel32.GetCurrentProcess()))
    except Exception:
        logger.debug("trim_working_set failed", exc_info=True)
        return False
