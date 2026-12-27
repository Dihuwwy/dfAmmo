from __future__ import annotations

from dataclasses import dataclass

import psutil
import win32con
import win32gui
import win32process

from scripts.dpi import physical_coordinates


@dataclass(frozen=True)
class BoundWindow:
    """Represents a user-selected target window."""

    handle: int
    title: str = ""
    process_name: str = ""
    process_id: int | None = None
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0

    def is_alive(self) -> bool:
        try:
            return (win32gui.IsWindow(self.handle)
                    and win32process.GetWindowThreadProcessId(self.handle)[1] == self.process_id)
        except win32gui.error:
            return False


class WindowBinder:
    """Responsible for listing and binding target windows."""



    def bind_by_handle(self, handle: int) -> BoundWindow:
        with physical_coordinates():
            root_handle = win32gui.GetAncestor(handle, win32con.GA_ROOT) or handle
            _, process_id = win32process.GetWindowThreadProcessId(root_handle)
            left, top, right, bottom = win32gui.GetWindowRect(root_handle)
            title = win32gui.GetWindowText(root_handle)

        try:
            process_name = psutil.Process(process_id).name()
        except psutil.Error:
            process_name = ""

        return BoundWindow(
            handle=root_handle,
            title=title,
            process_name=process_name,
            process_id=process_id,
            left=left,
            top=top,
            right=right,
            bottom=bottom,
        )

    def bind_at_position(self, x: int, y: int) -> BoundWindow:
        with physical_coordinates():
            handle = win32gui.WindowFromPoint((x, y))
        if not handle:
            raise RuntimeError("没有识别到鼠标位置下的窗口。")

        return self.bind_by_handle(handle)

    def _window_candidates(self, process_id=None, title="", class_name="", *, include_hidden=False) -> list[BoundWindow]:
        candidates = []
        def collect(handle, _):
            try:
                if not include_hidden and not win32gui.IsWindowVisible(handle):
                    return True
                if process_id is not None and win32process.GetWindowThreadProcessId(handle)[1] != process_id:
                    return True
                if title and title not in win32gui.GetWindowText(handle):
                    return True
                if class_name and win32gui.GetClassName(handle) != class_name:
                    return True
                window = self.bind_by_handle(handle)
                if window.right > window.left and window.bottom > window.top:
                    candidates.append(window)
            except Exception:
                pass  # Windows may disappear during enumeration.
            return True
        with physical_coordinates():
            win32gui.EnumWindows(collect, None)
        return candidates

    def bind_by_process_id(self, process_id: int) -> BoundWindow | None:
        return max(self._window_candidates(process_id=process_id), default=None,
                   key=lambda w: (bool(w.title.strip()), (w.right-w.left)*(w.bottom-w.top)))


    def find_wegame(self) -> BoundWindow | None:
        # After game mode exits WeGame rebuilds its CefTopWindow with an empty title first,
        # then sets "WeGame" once the CEF document loads. Accept both, never tiny popups.
        matches = [w for w in self._window_candidates(class_name="CefTopWindow", include_hidden=True)
                   if w.title in ("WeGame", "") and w.process_name.lower() == "browser.exe"
                   and (w.right - w.left) >= 640 and (w.bottom - w.top) >= 480]
        if len(matches) > 1:
            named = [w for w in matches if w.title == "WeGame"]
            if len(named) == 1:
                matches = named
            else:
                matches = [w for w in matches if win32gui.IsWindowVisible(w.handle)] or matches
        return matches[0] if matches else None

    def find_battle_report(self) -> BoundWindow | None:
        title = "EOG_SUMMARIZE_WINDOW"
        return next((w for w in self._window_candidates(title=title, class_name="TWINCONTROL")
                     if w.title == title and w.process_name.lower() == "df_helper_main.exe"), None)

    def find_resource_manager(self) -> BoundWindow | None:
        matches = [w for w in self._window_candidates(title="资源包管理", class_name="TWINCONTROL")
                   if w.title in ("资源包管理", "游戏资源包管理", "资源包管理器", "游戏资源包管理器")
                   and w.process_name.lower() == "wegame.exe"]
        if len(matches) > 1:
            raise RuntimeError("发现多个 WeGame 资源包管理器，请只保留目标窗口。")
        return matches[0] if matches else None


    def activate(self, bound_window: BoundWindow) -> BoundWindow:
        bound_window = self.resolve(bound_window)
        with physical_coordinates():
            if not win32gui.IsWindow(bound_window.handle):
                raise RuntimeError(f"无效的窗口句柄：{bound_window.handle}")

            if win32gui.IsIconic(bound_window.handle):
                win32gui.ShowWindow(bound_window.handle, win32con.SW_RESTORE)

            try:
                import win32api
                foreground_hwnd = win32gui.GetForegroundWindow()
                if foreground_hwnd and foreground_hwnd != bound_window.handle:
                    foreground_tid, _ = win32process.GetWindowThreadProcessId(foreground_hwnd)
                    current_tid = win32api.GetCurrentThreadId()

                    if foreground_tid != current_tid:
                        import ctypes
                        user32 = ctypes.windll.user32
                        user32.AttachThreadInput(current_tid, foreground_tid, True)
                        try:
                            win32gui.SetForegroundWindow(bound_window.handle)
                            win32gui.BringWindowToTop(bound_window.handle)
                        finally:
                            user32.AttachThreadInput(current_tid, foreground_tid, False)
                    else:
                        win32gui.SetForegroundWindow(bound_window.handle)
                        win32gui.BringWindowToTop(bound_window.handle)
                else:
                    win32gui.SetForegroundWindow(bound_window.handle)
                    win32gui.BringWindowToTop(bound_window.handle)
            except Exception:
                win32gui.ShowWindow(bound_window.handle, win32con.SW_SHOW)
                try:
                    win32gui.BringWindowToTop(bound_window.handle)
                    win32gui.SetForegroundWindow(bound_window.handle)
                except Exception:
                    pass

        return self.resolve(bound_window)

    def resolve(self, bound_window: BoundWindow) -> BoundWindow:
        """Refresh a binding after a window was destroyed or its handle reused."""
        def matches(window):
            return (
                (not bound_window.process_name or
                 window.process_name.casefold() == bound_window.process_name.casefold())
                and (not bound_window.title or window.title == bound_window.title)
            )

        if win32gui.IsWindow(bound_window.handle):
            try:
                current = self.bind_by_handle(bound_window.handle)
                if (bound_window.process_id is None or
                        current.process_id == bound_window.process_id) and matches(current):
                    return current
            except (psutil.Error, win32gui.error):
                pass

        if not (bound_window.process_name or bound_window.title):
            raise RuntimeError(f"窗口句柄已失效且缺少重新绑定信息：{bound_window.handle}")

        if bound_window.title == "WeGame" and bound_window.process_name.lower() == "browser.exe":
            current = self.find_wegame()
            candidates = [current] if current else []
        else:
            candidates = [window for window in self._window_candidates() if matches(window)]
        if not candidates:
            raise RuntimeError(
                f"暂未找到原绑定窗口：{bound_window.title or '<无标题>'} | "
                f"{bound_window.process_name or '<未知进程>'}；旧句柄={bound_window.handle}"
            )
        same_process = [window for window in candidates
                        if window.process_id == bound_window.process_id]
        candidates = same_process or candidates
        if len({window.process_id for window in candidates}) > 1:
            raise RuntimeError("发现多个同名目标进程，请重新手动绑定窗口。")
        return max(candidates, key=lambda window:
                   (window.right - window.left) * (window.bottom - window.top))
