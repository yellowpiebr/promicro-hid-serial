"""USB HID access through the native Windows API (ctypes): setupapi, hid, kernel32.

No external dependencies (no hidapi). Only attribute reads and Feature Reports;
nothing here writes firmware.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes as W
from dataclasses import dataclass
from typing import Optional

AVAILABLE = sys.platform == "win32"
GENERIC_RW = 0xC0000000
_INVALID = ctypes.c_void_p(-1).value


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class _IFDATA(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("Guid", _GUID), ("Flags", W.DWORD),
                ("Reserved", ctypes.c_size_t)]


class _ATTR(ctypes.Structure):
    _fields_ = [("Size", W.ULONG), ("VendorID", W.USHORT), ("ProductID", W.USHORT),
                ("VersionNumber", W.USHORT)]


class _CAPS(ctypes.Structure):
    _fields_ = [("Usage", W.USHORT), ("UsagePage", W.USHORT), ("InLen", W.USHORT),
                ("OutLen", W.USHORT), ("FeatLen", W.USHORT), ("Rest", W.USHORT * 27)]


@dataclass
class HidInterface:
    """A top-level HID collection (Windows creates one path per collection)."""

    path: str
    vid: int
    pid: int
    release: int
    usage_page: int
    usage: int
    feature_len: int
    input_len: int
    manufacturer: str = ""
    product: str = ""
    serial: str = ""


_api_cache = None


def _api():
    global _api_cache
    if _api_cache:
        return _api_cache
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sa = ctypes.WinDLL("setupapi", use_last_error=True)
    hid = ctypes.WinDLL("hid", use_last_error=True)
    H, V = W.HANDLE, ctypes.c_void_p
    k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, V, W.DWORD, W.DWORD, H]
    k32.CreateFileW.restype = H
    k32.CloseHandle.argtypes = [H]
    sa.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), W.LPCWSTR, W.HWND, W.DWORD]
    sa.SetupDiGetClassDevsW.restype = H
    sa.SetupDiEnumDeviceInterfaces.argtypes = [H, V, ctypes.POINTER(_GUID), W.DWORD,
                                               ctypes.POINTER(_IFDATA)]
    sa.SetupDiGetDeviceInterfaceDetailW.argtypes = [H, ctypes.POINTER(_IFDATA), V, W.DWORD,
                                                    ctypes.POINTER(W.DWORD), V]
    sa.SetupDiDestroyDeviceInfoList.argtypes = [H]
    hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_GUID)]
    hid.HidD_GetAttributes.argtypes = [H, ctypes.POINTER(_ATTR)]
    hid.HidD_GetPreparsedData.argtypes = [H, ctypes.POINTER(V)]
    hid.HidD_FreePreparsedData.argtypes = [V]
    hid.HidP_GetCaps.argtypes = [V, ctypes.POINTER(_CAPS)]
    hid.HidD_SetFeature.argtypes = [H, V, W.ULONG]
    hid.HidD_GetFeature.argtypes = [H, V, W.ULONG]
    for fn in ("HidD_GetManufacturerString", "HidD_GetProductString",
               "HidD_GetSerialNumberString"):
        getattr(hid, fn).argtypes = [H, V, W.ULONG]
    _api_cache = (k32, sa, hid)
    return _api_cache


def open_path(path: str, access: int = GENERIC_RW):
    """Opens a HID path; ``access=0`` only queries (works even for keyboard/mouse)."""
    k32, _, _ = _api()
    h = k32.CreateFileW(path, access, 3, None, 3, 0, None)
    return None if h in (None, 0, _INVALID) else h


def close(handle) -> None:
    _api()[0].CloseHandle(handle)


def _string(fn, h) -> str:
    buf = ctypes.create_unicode_buffer(127)
    return buf.value if fn(h, buf, ctypes.sizeof(buf)) else ""


def enumerate_interfaces(vid: int, pid: int) -> list[HidInterface]:
    """HID collections present for ``vid:pid``, with capabilities and USB strings."""
    if not AVAILABLE:
        return []
    k32, sa, hid = _api()
    g = _GUID()
    hid.HidD_GetHidGuid(ctypes.byref(g))
    hdev = sa.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)  # PRESENT|INTERFACE
    out: list[HidInterface] = []
    i = 0
    try:
        while True:
            d = _IFDATA()
            d.cbSize = ctypes.sizeof(d)
            if not sa.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(g), i, ctypes.byref(d)):
                break
            i += 1
            need = W.DWORD()
            sa.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(d), None, 0, ctypes.byref(need), None)
            if not need.value:
                continue
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(W.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if not sa.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(d), buf, need, None, None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if f"vid_{vid:04x}&pid_{pid:04x}" not in path.lower():
                continue
            h = open_path(path, 0)
            if h is None:
                continue
            try:
                attr = _ATTR()
                attr.Size = ctypes.sizeof(attr)
                if not hid.HidD_GetAttributes(h, ctypes.byref(attr)):
                    continue
                pp = ctypes.c_void_p()
                if not hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                    continue
                c = _CAPS()
                hid.HidP_GetCaps(pp, ctypes.byref(c))
                hid.HidD_FreePreparsedData(pp)
                out.append(HidInterface(
                    path, attr.VendorID, attr.ProductID, attr.VersionNumber, c.UsagePage,
                    c.Usage, c.FeatLen, c.InLen,
                    _string(hid.HidD_GetManufacturerString, h),
                    _string(hid.HidD_GetProductString, h),
                    _string(hid.HidD_GetSerialNumberString, h)))
            finally:
                k32.CloseHandle(h)
    finally:
        sa.SetupDiDestroyDeviceInfoList(hdev)
    return out


def set_feature(handle, report: bytes) -> bool:
    _, _, hid = _api()
    buf = ctypes.create_string_buffer(bytes(report), len(report))
    return bool(hid.HidD_SetFeature(handle, buf, len(report)))


def get_feature(handle, report_id: int, length: int) -> Optional[bytes]:
    _, _, hid = _api()
    buf = ctypes.create_string_buffer(length)
    buf[0] = report_id
    return buf.raw if hid.HidD_GetFeature(handle, buf, length) else None
