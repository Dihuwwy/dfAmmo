"""Windows UI Automation raw-view snapshots. All COM references belong to one read."""
from __future__ import annotations

import ctypes as ct
from contextlib import contextmanager
from ctypes.wintypes import RECT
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

    trace = [] if hosts else ["未找到网页子窗口"]

    def pages(root, source):
        nodes = list(root.walk())
        documents = [n for n in nodes if n.kind == 50030]
        visible = [n for n in documents if not n.offscreen
                   and any(c.name and not c.offscreen for child in n.children for c in child.walk())]
        trace.append(f"{source} {len(nodes)} 节点，文档 {len(documents)}，可读 {len(visible)}")
        return [n for n in visible if n.name == title] or [
            n for n in visible if n is root or n.parent is root]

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
        with physical_coordinates():
            for host in hosts:
                check()
                try:
                    snapshot = interface(client, 10, Ptr(host), request)  # ElementFromHandleBuildCache
                    if snapshot:
                        docs.extend(pages(build(snapshot), f"网页窗口 {host}"))
                    else:
                        trace.append(f"网页窗口 {host} 快照为空")
                except OSError:
                    if win32gui.IsWindow(host):
                        raise
                    trace.append(f"网页窗口 {host} 已失效")
            # A renderer can still be an empty pane after leaving game mode.
            # Walk the live parent before requesting a fresh full-window snapshot.
            if not docs:
                check()
                window = interface(client, 6, Ptr(hwnd))  # ElementFromHandle
                if window:
                    child = interface(walker, 4, window)  # GetFirstChildElement
                    if child:
                        free_string(_read(child, 23, Ptr))  # CurrentName, uncached
                    docs = pages(build(interface(window, 9, request)), "主窗口")  # BuildUpdatedCache
                else:
                    trace.append("未获取到主窗口 UIA 元素")
        yield docs, " → ".join(trace)
    finally:
        for ptr in reversed(refs):
            _call(ptr, 2)  # Release before leaving this COM apartment
        uninitialize()
