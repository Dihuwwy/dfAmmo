"""Windows UI Automation raw-view snapshots. All COM references belong to one read."""
from __future__ import annotations

import ctypes as ct
import time
from contextlib import contextmanager
from ctypes.wintypes import DWORD, RECT
from dataclasses import dataclass, field
from functools import lru_cache
from uuid import UUID

import win32gui

from scripts.dpi import physical_coordinates

Ptr = ct.c_void_p
Int = ct.c_int
ole = ct.OleDLL("ole32")
uninitialize = ct.windll.ole32.CoUninitialize
uninitialize.restype = None
free_string = ct.windll.oleaut32.SysFreeString
free_string.argtypes = [Ptr]
free_string.restype = None


def _guid(value):
    return (ct.c_ubyte * 16).from_buffer_copy(UUID(value).bytes_le)


_CLSID = _guid("ff48dba4-60ef-4201-aa87-54103eef594e")
_AUTOMATION = _guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")
_INVOKE = _guid("fb377fbe-8ea6-46d5-9c73-6499642d3059")
_USER32 = ct.WinDLL("user32", use_last_error=True)
_USER32.SendMessageTimeoutW.argtypes = (Ptr, ct.c_uint, Ptr, Ptr, ct.c_uint, ct.c_uint, ct.POINTER(ct.c_size_t))
_USER32.SendMessageTimeoutW.restype = ct.c_size_t
_WM_GETOBJECT = 0x003D
_SMTO_ABORTIFHUNG = 0x0002
_OBJID_CLIENT_PTR = ct.c_void_p(0xFFFFFFFC)


def _wake_ax(host):
    """Ask Chromium to expose its full UIA DOM tree via WM_GETOBJECT(OBJID_CLIENT).

    WM_GETOBJECT is the native UIA activation handshake Chromium listens for;
    AccessibleObjectFromWindow alone can return the legacy MSAA bridge instead.
    """
    result = ct.c_size_t(0)
    _USER32.SendMessageTimeoutW(Ptr(host), _WM_GETOBJECT, None, _OBJID_CLIENT_PTR,
                                _SMTO_ABORTIFHUNG, 1500, ct.byref(result))


@lru_cache(None)
def _method(address, types):
    return ct.WINFUNCTYPE(ct.c_long, Ptr, *types)(address)


def _call(obj, slot, *args):
    # Slots include IUnknown; signatures follow Windows SDK UIAutomationClient.h.
    address = ct.cast(obj, ct.POINTER(ct.POINTER(Ptr)))[0][slot]
    hr = _method(address, tuple(map(type, args)))(obj, *args)
    if hr < 0:
        raise OSError(f"UI Automation HRESULT 0x{hr & 0xffffffff:08X}")


def _read(obj, slot, kind=Int):
    value = kind()
    _call(obj, slot, ct.pointer(value))
    return value


@dataclass(eq=False, slots=True)
class Node:
    element: Ptr
    kind: int
    name: str
    rect: RECT
    offscreen: bool
    parent: Node | None
    children: list[Node] = field(default_factory=list)

    @property
    def width(self):
        return self.rect.right - self.rect.left

    @property
    def height(self):
        return self.rect.bottom - self.rect.top

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def find(self, name, kind=50020):
        return next((n for n in self.walk() if n.kind == kind and n.name == name
                     and not n.offscreen), None)

    def invoke(self):
        if self.offscreen or self.width <= 0 or self.height <= 0:
            raise RuntimeError("WeGame 控件当前不可见，已取消操作。")
        pattern = Ptr()
        _call(self.element, 14, Int(10000), ct.pointer(_INVOKE), ct.pointer(pattern))
        if not pattern:
            raise RuntimeError("WeGame 控件不支持 Invoke。")
        try:
            _call(pattern, 3)
        finally:
            _call(pattern, 2)


@contextmanager
def documents(hwnd, title, check):
    """Read Chromium's raw subtree in one cache request per renderer on the worker."""
    hosts = []
    def collect(child, _):
        if win32gui.GetClassName(child) == "Chrome_RenderWidgetHostHWND":
            hosts.append(child)
        return True
    win32gui.EnumChildWindows(hwnd, collect, None)

    refs = []
    def interface(obj, slot, *args):
        ptr = Ptr()
        _call(obj, slot, *args, ct.pointer(ptr))
        if ptr:
            refs.append(ptr)
        return ptr

    def build(element, parent=None):
        check()
        text = _read(element, 55, Ptr)
        try:
            name = ct.wstring_at(text) if text else ""
        finally:
            free_string(text)
        node = Node(element, _read(element, 53).value, name, _read(element, 75, RECT),
                    bool(_read(element, 70).value), parent)
        children = interface(element, 19)  # GetCachedChildren
        if children:
            for i in range(_read(children, 3).value):
                node.children.append(build(interface(children, 4, Int(i)), node))
        return node

    ole.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
    try:
        client = Ptr()
        ole.CoCreateInstance(ct.byref(_CLSID), None, 1, ct.byref(_AUTOMATION), ct.byref(client))
        refs.append(client)
        request = interface(client, 20)  # CreateCacheRequest
        _call(request, 7, Int(7))  # TreeScope_Subtree
        # Cache the RawViewWalker tree, including otherwise filtered Group nodes.
        walker = interface(client, 16)
        _call(request, 9, interface(walker, 15))  # put_TreeFilter(walker.Condition)
        for prop in (30003, 30005, 30022, 30001):  # type, name, offscreen, bounds
            _call(request, 3, Int(prop))
        docs = []
        wake_deadline = time.monotonic() + 2.0
        while True:
            for host in hosts:
                check()
                if win32gui.IsWindow(host):
                    _wake_ax(host)
            docs = []
            # Read bounding rectangles as physical pixels so they match Win32 window coordinates
            # regardless of the calling thread's DPI awareness or monitor scaling.
            with physical_coordinates():
                for host in hosts:
                    check()
                    if not win32gui.IsWindow(host):
                        continue
                    try:
                        root = build(interface(client, 10, Ptr(host), request))  # ElementFromHandleBuildCache
                    except OSError:
                        if not win32gui.IsWindow(host):
                            continue
                        raise
                    matched_docs = [n for n in root.walk() if n.kind == 50030 and n.name == title and not n.offscreen]
                    if not matched_docs:
                        # Newly rebuilt windows may expose a Document whose title is not set yet;
                        # accept a top-level document root and let callers verify page text.
                        matched_docs = [n for n in root.children if n.kind == 50030 and not n.offscreen] or (
                            [root] if root.kind == 50030 and not root.offscreen else [])
                    docs.extend(matched_docs)
            # A newly requested AX tree may first expose an empty Document shell; wait briefly until
            # Chromium publishes its children before handing the snapshot to callers.
            if any(sum(1 for _ in d.walk()) >= 10 for d in docs) or time.monotonic() >= wake_deadline:
                break
            time.sleep(0.15)
        yield docs
    finally:
        for ptr in reversed(refs):
            _call(ptr, 2)  # Release before leaving this COM apartment
        uninitialize()
