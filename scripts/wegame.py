"""WeGame controls. UIA bounds are only compared within the same document."""
from __future__ import annotations

import ctypes
import time
from ctypes.wintypes import POINT, RECT

import win32con
import win32gui

from scripts.dpi import physical_coordinates
from scripts.uia import documents

MENU = "游戏资源包管理"
PROMPT = "是否确定删除资源包"
GROUP, BUTTON = 50026, 50005


def _start(doc):
    for text in doc.walk():
        if text.kind not in (50020, BUTTON) or text.name.strip() != "启动" or text.offscreen:
            continue
        box = text if text.kind == BUTTON else text.parent
        if (box and box.kind in (GROUP, BUTTON) and not box.offscreen
                and 0 < box.height < doc.height / 4 and 0 < text.width <= box.width < doc.width / 2):
            return box


def _start_reason(doc):
    if not doc.find("烽火地带"):
        return "未找到烽火地带"
    if doc.find("清理中"):
        return "WeGame 正在清理资源"
    text = next((n for n in doc.walk() if n.name.strip() == "启动"), None)
    if not text:
        return "详情页中没有启动控件"
    box = text if text.kind == BUTTON else text.parent
    return (f"启动控件未通过筛选：类型={text.kind}，不可见={text.offscreen}，"
            f"宽={text.width}，容器={box.kind if box else '无'}"
            + (f" {box.width}×{box.height}，不可见={box.offscreen}" if box else ""))


_MENU_LABELS = {MENU, "DLC 管理", "无痕登录", "管理", "助手设置"}


def _more(doc):
    start = _start(doc)
    if not start:
        return None
    bar = start.parent
    for _ in range(4):
        if not bar or bar is doc:
            break
        candidates = [c for c in bar.children if c.kind == GROUP and not c.offscreen
                      and c.rect.left >= start.rect.right and 0.5 * start.height < c.width < 2 * start.height
                      and 0.5 * c.width < c.height < 1.6 * c.width
                      and not any(n.name and n.name not in _MENU_LABELS for n in c.walk())]
        if candidates:
            target = candidates[-1]
            # The outer wrapper div's Invoke() is a no-op in WeGame; invoke the inner content node.
            while True:
                inner = next((c for c in target.children if c.kind == GROUP and not c.offscreen
                              and not c.name and c.width >= 0.7 * target.width
                              and c.height >= 0.7 * target.height), None)
                if not inner:
                    break
                target = inner
            return target
        bar = bar.parent


def _bin(text):
    body = text.parent and text.parent.parent
    if not body or body.kind != GROUP or len(body.children) != 3:
        return None
    candidates = [c for c in body.children if c.kind == GROUP and not c.name and not c.offscreen
                  and 0.4 * body.height <= c.width <= 0.8 * body.height
                  and 0.9 * c.width <= c.height <= 1.1 * c.width
                  and abs(c.rect.right - body.rect.right) < c.width / 2]
    return candidates[0] if len(candidates) == 1 else None


def _confirm(doc):
    title = doc.find(PROMPT)
    box = title and title.parent
    while box and box is not doc and box.height < doc.height * 0.75:
        if box.height > 3 * title.height and box.width > title.width:
            ok, cancel = box.find("确定", BUTTON), box.find("取消", BUTTON)
            if (ok and cancel and ok.parent is cancel.parent and ok.rect.right <= cancel.rect.left
                    and abs(ok.rect.top - cancel.rect.top) < ok.height / 2):
                return ok
        box = box.parent


class WeGame:
    def __init__(self, workflow):
        self.workflow = workflow
        self.control = workflow.control
        self.binder = workflow.window_binder

    def _dismiss_report(self):
        report = self.binder.find_battle_report()
        if not report:
            return
        self.control.check()
        try:
            win32gui.PostMessage(report.handle, win32con.WM_CLOSE, 0, 0)
        except win32gui.error as exc:
            self.workflow.report_progress(f"战报关闭请求失败，继续操作 WeGame：{exc}")
            return
        # The helper keeps hidden windows alive after dismissal.
        for _ in range(10):
            self.control.wait(0.1)
            if not win32gui.IsWindowVisible(report.handle):
                self.workflow.report_progress("已后台关闭战报。")
                return
        self.workflow.report_progress("战报仍可见，继续操作 WeGame。")

    def _read(self, window, operation, label, timeout=5, *, manager=False, wait_ready=False):
        """Each attempt owns a fresh raw tree. None means the UI is still loading."""
        if not manager:
            timeout = max(timeout, 30)
        started = time.monotonic()
        deadline = started + timeout
        attempts = errors = 0
        last_handle = last_state = None
        last_report = started

        def report(message, *, force=False):
            nonlocal last_state, last_report
            now = time.monotonic()
            state = (last_handle, message)
            if not force and last_state and now - last_report < (10 if state == last_state else 1):
                return
            last_state, last_report = state, now
            self.workflow.report_progress(
                f"[UIA] {label} · 第{attempts}次 · {now - started:.1f}s | {message}"
                + (f" | {trace}" if trace else ""))

        while True:
            self.control.check()
            attempts += 1
            trace = ""
            reason = "等待目标控件"
            if manager:
                current = self.binder.find_resource_manager()
                if not current or not window or (current.handle, current.process_id) != (window.handle, window.process_id):
                    raise RuntimeError("资源包管理器窗口已变化，已停止操作。")
            else:
                # Always prefer the latest live main window handle: WeGame rebuilds its CEF window
                # after exiting game mode, so a handle captured before the game exited goes stale.
                current = self.binder.find_wegame()
                if current is None and window is not None and window.is_alive():
                    try:
                        current = self.binder.resolve(window)
                    except (OSError, RuntimeError):
                        current = None
                if current is None:
                    last_handle = None
                    expired = time.monotonic() >= deadline
                    report("未找到唯一的 WeGame 主窗口", force=expired)
                    if expired:
                        raise TimeoutError(f"{label}超时：等待 WeGame 主窗口恢复后仍未出现。")
                    self.control.wait(0.5)
                    continue
                window = current
            try:
                restore = win32gui.IsIconic(current.handle) or (not manager and not win32gui.IsWindowVisible(current.handle))
                if current.handle != last_handle:
                    last_handle = current.handle
                    self.workflow.report_progress(
                        f"[UIA] {label} | 窗口={last_handle}，PID={current.process_id}，"
                        f"限时 {timeout:g}s" + ("，正在恢复窗口" if restore else ""))
                if restore:
                    win32gui.ShowWindow(current.handle, win32con.SW_RESTORE)
                    self.control.wait(0.3)
                title = "资源包管理" if manager else "WeGame"
                with documents(current.handle, title, self.control.check) as (docs, trace):
                    if len(docs) != 1:
                        reason = f"匹配到 {len(docs)} 个{title}页面"
                    if not manager and docs:
                        matched = [d for d in docs if d.find("三角洲行动") and
                                   (d.find("烽火地带") or d.find("首页", BUTTON))]
                        if not matched:
                            reason = "未定位到详情页：" + "，".join(
                                f"{name}={'有' if any(d.find(name, kind) for d in docs) else '无'}"
                                for name, kind in (("三角洲行动", 50020), ("首页", BUTTON), ("烽火地带", 50020)))
                        elif len(matched) > 1:
                            reason = "识别到多个三角洲行动页面"
                        docs = matched
                    if len(docs) == 1:
                        doc = docs[0]
                        result = operation(doc)
                        if result is not None:
                            report("完成", force=True)
                            return result
                        reason = _start_reason(doc) if wait_ready else "等待目标控件"
                    errors = 0
            except win32gui.error as exc:
                reason = f"窗口调用失败：{exc}"
            except OSError as exc:
                errors += 1
                report(f"连续异常 {errors}/3：{exc}", force=True)
                if errors >= 3 or time.monotonic() >= deadline:
                    raise RuntimeError(f"{label}失败，请检查 WeGame 权限和窗口状态：{exc}") from exc
                self.control.wait(0.5)
                continue
            except RuntimeError as exc:
                # Transient UI refresh (e.g. '清理中' -> '启动') or a container without InvokePattern.
                # Keep polling until the deadline instead of aborting the whole step.
                reason = str(exc)
            expired = time.monotonic() >= deadline
            report(reason, force=expired)
            if expired:
                raise TimeoutError(f"{label}超时：{reason}（窗口 {current.handle}）。")
            self.control.wait(0.3 if manager else 0.1)

    def _invoke(self, node):
        self.control.check()
        node.invoke()
        return True

    def _home(self, window, action, label, timeout):
        self._dismiss_report()
        switched = False
        def visit(doc):
            nonlocal switched
            if not doc.find("烽火地带"):
                home = doc.find("首页", BUTTON)
                if home and not switched:
                    self._invoke(home)
                    switched = True
                return None
            start = _start(doc)
            if start:
                return self._invoke(start) if action else True
            return None
        return self._read(window, visit, label, timeout, wait_ready=True)

    def wait_ready(self, window, timeout):
        return self._home(window, False, "等待启动按钮", timeout)

    def launch(self, window):
        return self._home(window, True, "调用启动按钮", 60)

    def locate(self, window):
        if self.binder.find_resource_manager():
            return "delete_map"
        return self._read(window, lambda d: "assets_manage" if d.find(MENU) else "click_more", "定位菜单")

    def more(self, window):
        self._dismiss_report()
        def open_menu(doc):
            if doc.find(MENU):
                return True
            button = _more(doc)
            if button:
                return self._invoke(button)
        self._read(window, open_menu, "定位更多按钮")
        self._read(window, lambda d: True if d.find(MENU) else None, "等待资源包管理菜单", 3)

    def open_manager(self, window):
        if self.binder.find_resource_manager():
            return
        self._dismiss_report()
        def select(doc):
            text = doc.find(MENU)
            item = text and text.parent
            if (item and item.kind == GROUP and text.height <= item.height < 3 * text.height
                    and text.width <= item.width < 3 * text.width):
                return self._invoke(item)
        self._read(window, select, "打开资源包管理菜单")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.control.check()
            if self.binder.find_resource_manager():
                return
            self.control.wait(0.1)
        raise TimeoutError("未检测到 WeGame 资源包管理器窗口。")

    def delete_map(self, cfg):
        progress = self.workflow.progress
        manager = self.binder.find_resource_manager()
        if not manager:
            if "confirm" in progress.completed:
                return
            raise RuntimeError("请先打开 WeGame 资源包管理器。")
        title = "烽火地带-" + cfg.map_name

        def guard():
            self.workflow.require_paks_disabled(cfg.game_install_dir, cfg.active_pak_names)

        def select(doc):
            if doc.find(PROMPT):
                raise RuntimeError("已有删除弹窗，无法确认目标地图。请手动取消弹窗后重试。")
            targets = [n for n in doc.walk() if n.kind == 50020 and n.name == title]
            if len(targets) != 1 or not doc.find("三角洲行动"):
                return None
            text = targets[0]
            if text.offscreen or text.width <= 0 or text.height <= 0:
                self._scroll(manager, text.rect.top < doc.rect.top)
                return None
            button = _bin(text)
            if button:
                guard()
                # The trash icon stays pointer-events:none until hovered; hover the card first.
                self._hover_card(text)
                target = button
                while True:
                    inner = next((c for c in target.children if c.kind == GROUP and not c.offscreen
                                  and not c.name and c.width >= target.width * 0.85
                                  and c.height >= target.height * 0.85), None)
                    if not inner:
                        break
                    target = inner
                self.workflow.report_progress(f"已定位「{title}」的删除控件，Pak 屏蔽检查通过。")
                return self._invoke(target)

        def confirm(doc):
            button = _confirm(doc)
            if button:
                guard()
                return self._invoke(button)

        def dismiss():
            for attempt in range(3):
                self._read(manager, confirm, "定位目标资源包确认弹窗", cfg.confirm_delete_timeout_seconds, manager=True)
                self.workflow.report_progress(f"已调用{cfg.map_name}删除确认，等待弹窗消失。")
                try:
                    self._read(manager, lambda d: True if not d.find(PROMPT) and d.find("三角洲行动") else None,
                               "等待删除弹窗关闭", 10, manager=True)
                    return True
                except TimeoutError:
                    if attempt == 2:
                        raise TimeoutError("资源包删除确认弹窗仍未关闭，已停止后续操作。") from None

        if "confirm" not in progress.completed:
            guard()
            # Never adopt an unverified generic dialog after a stop.
            progress.completed.pop("bin", None)
            progress.run("bin", lambda: self._read(manager, select, f"定位{title}删除控件",
                                                   cfg.delete_map_timeout_seconds, manager=True))
            progress.run("confirm", dismiss)
        progress.run("close", lambda: self.workflow.close_resource_manager(manager.handle))

    def _hover_card(self, text):
        """Post WM_MOUSEMOVE over the card body so the hover-only trash icon is shown.

        Coordinates are scaled from UIA document bounds to physical client bounds,
        so it adapts to any window size, position or DPI scaling without moving the cursor.
        """
        body = text.parent and text.parent.parent
        card = body.parent if body else None
        box = card or body
        doc = text
        while doc.parent is not None:
            doc = doc.parent
        if not box or doc.width <= 0 or doc.height <= 0:
            return
        manager = self.binder.find_resource_manager()
        if not manager:
            return
        hwnd = manager.handle
        client = RECT()
        origin = POINT(0, 0)
        rwh = []
        win32gui.EnumChildWindows(hwnd, lambda h, _: rwh.append(h) or True, None)
        render = next((h for h in rwh if win32gui.GetClassName(h) == "Chrome_RenderWidgetHostHWND"), hwnd)
        with physical_coordinates():
            u32 = ctypes.windll.user32
            u32.GetClientRect(hwnd, ctypes.byref(client))
            u32.ClientToScreen(hwnd, ctypes.byref(origin))
        client_w = max(1, client.right - client.left)
        client_h = max(1, client.bottom - client.top)

        rel_x = ((box.rect.left + box.rect.right) / 2 - doc.rect.left) / doc.width
        rel_y = ((box.rect.top + box.rect.bottom) / 2 - doc.rect.top) / doc.height
        pt = POINT(int(origin.x + rel_x * client_w), int(origin.y + rel_y * client_h))
        with physical_coordinates():
            u32.ScreenToClient(render, ctypes.byref(pt))
        for dx in (0, 4, -2):
            self.control.check()
            win32gui.PostMessage(render, win32con.WM_MOUSEMOVE, 0,
                                 ((pt.y & 0xffff) << 16) | ((pt.x + dx) & 0xffff))
            self.control.wait(0.08)
        self.control.wait(0.6)

    def _scroll(self, manager, up):
        # Wheel coordinates come from Win32, never from the virtual UIA rectangles.
        x = (manager.left + manager.right) // 2
        y = (manager.top + manager.bottom) // 2
        self.control.check()
        win32gui.PostMessage(manager.handle, win32con.WM_MOUSEWHEEL,
                             ((120 if up else -120) & 0xffff) << 16, (x & 0xffff) | ((y & 0xffff) << 16))
