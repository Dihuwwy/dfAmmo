from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import psutil
import win32api
import win32con
import win32event
from scripts.task_control import TaskControl, ControlInterrupted
from scripts.step_progress import StepProgress

from scripts.clicker import Clicker
from scripts.config import TEMPLATE_DIR, DEFAULT_PAK_NAMES
from scripts.element_locator import ElementLocator, ElementPosition, MatchResult
from scripts.game_process import GameProcess, GameProcessFinder
from scripts.game_navigation import GameNavigator, NavigationEvent
from scripts.full_auto import (
    apply_custom_loadout,
    claim_mail_items,
    select_safebox,
    suicide_and_exit_match,
    switch_mode_and_reconnect,
    wait_for_map_recovery,
)
from scripts.game_result import confirm_notices_and_enter_lobby, request_map_redownload, enter_warehouse_and_confirm
from scripts.keyboard import KeyboardController
from scripts.screenshot import ScreenshotService
from scripts.window_binding import BoundWindow, WindowBinder


class BattleReportError(RuntimeError):
    """The report is still visible after the local retry limit."""


class Workflow:
    """Game navigation, WeGame actions and Pak file operations."""

    def __init__(
        self,
        game_process_names: tuple[str, ...] = (),
        template_threshold: float = 0.78,
        navigation_step_timeout_seconds: int = 60,
        game_window_timeout_seconds: int = 90,
    ) -> None:
        self.control = TaskControl()
        self.progress = StepProgress(self.control)
        self.report_progress = lambda message: None
        self.window_binder = WindowBinder()
        self.screenshot = ScreenshotService()
        self.locator = ElementLocator(self.control)
        self.clicker = Clicker(self.control)
        self.keyboard = KeyboardController(self.control)
        self.game_process_finder = GameProcessFinder(game_process_names)
        self._game_process: GameProcess | None = None
        self.game_navigator = GameNavigator(
            template_dir=TEMPLATE_DIR,
            threshold=template_threshold,
            step_timeout_seconds=navigation_step_timeout_seconds,
            window_timeout_seconds=game_window_timeout_seconds,
            window_binder=self.window_binder,
            locator=self.locator,
            clicker=self.clicker,
            keyboard=self.keyboard,
            control=self.control,
            progress=self.progress,
        )

    def close_battle_report(self, bound_window: BoundWindow) -> tuple[np.ndarray, float, bool]:
        """Return the unobstructed frame for button matching, including after a close."""
        for attempt in range(3):
            source = self.locator.grab_window_bgr()
            height, width = source.shape[:2]
            corner = BoundWindow(0, left=width // 2, top=height // 2, right=width, bottom=height)
            report = self.locator.match_in_source(
                source[corner.top:, corner.left:], TEMPLATE_DIR / "wegame_battle_report.png", corner, 0.90,
                exhaustive=attempt > 0)
            if not report.matched:
                if attempt:
                    self.report_progress("WeGame 战报已消失。")
                return source, report.position.confidence, attempt > 0
            if attempt == 2:
                raise BattleReportError("两次尝试后 WeGame 战报仍可见，已停止操作。")

            # The close icon stays in the same column even when the report height changes.
            x, y = report.position.x, report.position.y
            strip = BoundWindow(0, left=x + 415, right=min(width, x + 495), bottom=y)
            close = self.locator.match_in_source(
                source[:y, strip.left:strip.right], TEMPLATE_DIR / "wegame_battle_report_close.png", strip, 0.90)
            if close.matched:
                self.clicker.click(close.position, bound_window.handle)
                self.report_progress(f"已点击关闭 WeGame 战报（第 {attempt + 1} 次尝试），等待确认。")
                self.control.wait(0.4)
            else:
                self.report_progress(f"已识别战报，未找到关闭按钮（相似度={close.position.confidence:.3f}，阈值=0.90）。")
                self.control.wait(0.25)

    def _find_wegame_button(
        self,
        bound_window: BoundWindow,
        template_names: tuple[str, ...],
        threshold: float,
        label: str,
    ) -> tuple[ElementPosition, Path]:
        existing_templates = [TEMPLATE_DIR / name for name in template_names if (TEMPLATE_DIR / name).exists()]
        if not existing_templates:
            names = ", ".join(template_names)
            raise FileNotFoundError(f"没有找到{label}模板，请先采集模板：{names}")

        # Try the usual button area first. On a miss, allow a late report to appear.
        corner = replace(
            bound_window,
            left=bound_window.left + (bound_window.right - bound_window.left) // 3,
            top=(bound_window.top + bound_window.bottom) // 2,
        )
        for attempt, area in enumerate((corner, bound_window)):
            if attempt:
                self.control.wait(0.25)
            frame, report_score, _ = self.close_battle_report(bound_window)
            height, width = frame.shape[:2]
            if 0 <= area.left and 0 <= area.top and area.right <= width and area.bottom <= height:
                source = frame[area.top:area.bottom, area.left:area.right]
            else:
                source = self.locator.grab_window_bgr(area)
            best_result: tuple[MatchResult, Path] | None = None
            for template_path in existing_templates:
                result = self.locator.match_in_source(source, template_path, area, threshold)
                if best_result is None or result.position.confidence > best_result[0].position.confidence:
                    best_result = (result, template_path)
                if result.matched:
                    return result.position, template_path

        result, template_path = best_result
        raise RuntimeError(
            f"重试后仍未在绑定窗口里匹配到{label}。战报标志相似度={report_score:.3f}（阈值=0.90）。"
            f"最佳模板={template_path.name}，"
            f"最高相似度={result.position.confidence:.3f}，"
            f"阈值={threshold:.3f}，"
            f"最佳坐标=({result.position.x}, {result.position.y})。"
        )

    def _bring_to_front(self, bound_window: BoundWindow, timeout: float = 5.0) -> BoundWindow:
        """Activate until the window holds the foreground; a closing child window can take it back."""
        deadline = time.monotonic() + timeout
        window = self.window_binder.activate(bound_window)
        self.control.wait(0.25)
        while not self.clicker.foreground_belongs_to(window.handle):
            if time.monotonic() >= deadline:
                raise RuntimeError("未能确认 WeGame 窗口在前台，已取消输入。")
            window = self.window_binder.activate(window)
            self.control.wait(0.25)
        return window

    def locate_wegame_step(self, bound_window: BoundWindow, menu_template_name: str,
                           threshold: float = 0.78) -> str:
        """Tell which WeGame step the screen is at, for resuming after a stop."""
        self.control.check()
        if self.window_binder.bind_by_title("资源包管理") is not None:
            return "delete_map"
        self._bring_to_front(bound_window)
        menu_path = TEMPLATE_DIR / menu_template_name
        if menu_path.exists() and self.locator.match_on_screen(menu_path, threshold).matched:
            return "assets_manage"
        return "click_more"

    def click_start_button(
        self,
        bound_window: BoundWindow,
        template_names: tuple[str, ...],
        threshold: float = 0.78,
    ) -> tuple[ElementPosition, Path]:
        self.control.check()
        current_window = self._bring_to_front(bound_window)
        position, template_path = self._find_wegame_button(current_window, template_names, threshold, "启动按钮")
        if self.window_binder.resolve(current_window) != current_window:
            raise RuntimeError("定位启动按钮后 WeGame 窗口已变化，已取消点击。")
        self.clicker.click(position, current_window.handle)
        return position, template_path

    def find_game_process(self) -> GameProcess | None:
        return self.game_process_finder.find()

    def start_game_navigation(self, game_process: GameProcess, initial_step: int = 0, auto_align: bool = True) -> NavigationEvent:
        self._game_process = game_process
        return self.game_navigator.start(game_process.process_id, initial_step=initial_step, auto_align=auto_align)

    def jump_to_navigation_step(self, step_index: int) -> NavigationEvent:
        return self.game_navigator.jump_to_step(step_index)

    def advance_game_navigation(self) -> NavigationEvent | None:
        return self.game_navigator.tick()

    def cancel_game_navigation(self) -> None:
        self.control.cancelled.set()
        self.game_navigator.cancel()


    def resume_game_navigation(self) -> NavigationEvent:
        return self.game_navigator.resume()

    @property
    def is_navigation_paused(self) -> bool:
        return self.game_navigator.is_paused

    def kill_game_process(self, timeout: float = 15.0) -> tuple[bool, str]:
        if self._game_process is None:
            return False, "没有已记录的三角洲行动游戏进程。"

        game_process = self._game_process
        handle = None
        try:
            proc = psutil.Process(game_process.process_id)
            same_name = proc.name().casefold() == game_process.name.casefold()
            same_start = abs(proc.create_time() - game_process.create_time) < 0.01
            if not (same_name and same_start):
                self._game_process = None
                return False, "原游戏进程已退出，PID 已被其他进程复用。"
            self.control.check()
            # Wait on the original kernel object, not a PID that may be reused.
            handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, game_process.process_id)
            proc.terminate()
            deadline = time.monotonic() + max(0, timeout)
            while True:
                self.control.check()
                remaining = max(0, deadline - time.monotonic())
                result = win32event.WaitForSingleObject(handle, min(100, int(remaining * 1000)))
                if result == win32event.WAIT_OBJECT_0:
                    self._game_process = None
                    return True, "游戏进程已终止并退出。"
                if result != win32event.WAIT_TIMEOUT:
                    raise RuntimeError(f"等待游戏进程退出失败：返回码={result}")
                if time.monotonic() >= deadline:
                    # A fresh identity check also covers a disappearing process.
                    if not proc.is_running():
                        self._game_process = None
                        return True, "原游戏进程已退出。"
                    return False, (
                        f"等待游戏进程退出超时（{timeout:g}秒，PID={game_process.process_id}）；"
                        "已保留进程记录，停止后续文件操作。"
                    )
        except psutil.NoSuchProcess:
            self._game_process = None
            return True, "游戏进程已经退出。"
        except psutil.AccessDenied:
            return False, "没有权限终止游戏进程。"
        except win32api.error as exc:
            if not proc.is_running():
                self._game_process = None
                return True, "原游戏进程已退出。"
            return False, f"无法确认游戏进程退出：{exc}"
        finally:
            if handle is not None:
                handle.Close()

    @staticmethod
    def get_paks_dir(game_install_dir: str) -> Path:
        """Return the Delta Force Paks directory path for given game install directory."""
        return Path(game_install_dir) / "DeltaForce" / "PackContent" / "Paks"

    def rename_pak_files(self, game_install_dir: str, pak_names=DEFAULT_PAK_NAMES, extra_files=()) -> list[str]:
        return self._rename_map_files(game_install_dir, pak_names, extra_files, restore=False)

    def restore_pak_files(self, game_install_dir: str, pak_names=DEFAULT_PAK_NAMES, extra_files=()) -> list[str]:
        return self._rename_map_files(game_install_dir, pak_names, extra_files, restore=True)

    def restore_stage_four_paks(self, game_install_dir: str, pak_names=DEFAULT_PAK_NAMES, extra_files=()) -> list[str]:
        if not game_install_dir or not pak_names:
            raise ValueError("请先配置游戏安装目录及 Pak 文件列表。")
        messages = self.restore_pak_files(game_install_dir, pak_names, extra_files)
        for message in messages:
            self.report_progress(message)
        pak_dir = self.get_paks_dir(game_install_dir)
        incomplete = [name for name in pak_names
                      if not (pak_dir / name).is_file() or (pak_dir / f"{name}.disabled").exists()]
        if incomplete:
            raise RuntimeError(f"地图恢复未完成：{', '.join(incomplete)}；未发送地图下载请求。")
        return messages

    def detect_stage_four_result(self, template_name: str, confirm_template_name: str,
                                 threshold: float, timeout: float) -> bool:
        return confirm_notices_and_enter_lobby(self, TEMPLATE_DIR / template_name,
                                               TEMPLATE_DIR / confirm_template_name, threshold, timeout)

    def redownload_stage_four_map(self, choice_name: str, panel_name: str,
                                  threshold: float, timeout: float) -> None:
        request_map_redownload(self, TEMPLATE_DIR, choice_name, panel_name, threshold, timeout)

    def enter_stage_four_warehouse(self, notice_name: str, confirm_name: str,
                                   threshold: float, timeout: float) -> None:
        enter_warehouse_and_confirm(self, TEMPLATE_DIR / notice_name, TEMPLATE_DIR / confirm_name,
                                    threshold, timeout)

    def claim_full_auto_mail(self, config) -> None:
        claim_mail_items(self, config)

    def select_full_auto_safebox(self, config) -> None:
        select_safebox(self, config)

    def apply_full_auto_loadout(self, config) -> None:
        apply_custom_loadout(self, config)

    def wait_full_auto_map_recovery(self, config) -> None:
        wait_for_map_recovery(self, config)

    def switch_full_auto_mode_and_reconnect(self, config) -> None:
        switch_mode_and_reconnect(self, config)

    def full_auto_suicide_and_exit(self, config) -> None:
        suicide_and_exit_match(self, config)

    def _rename_map_files(self, game_install_dir, pak_names, extra_files, restore):
        pak_dir = self.get_paks_dir(game_install_dir)
        if not game_install_dir or not pak_dir.is_dir():
            raise FileNotFoundError(f"Paks 目录不存在：{pak_dir}")

        files = [(pak_dir / name, False) for name in pak_names]
        files.extend((Path(game_install_dir) / name, True) for name in extra_files)
        pairs = [(normal, normal.with_name(f"{normal.name}.disabled"), optional)
                 for normal, optional in files]
        for normal, disabled, _ in pairs:
            self.control.check()
            if normal.exists() and disabled.exists():
                raise FileExistsError(f"地图文件冲突，已保留两份：{normal} 和 {disabled.name}")

        results = []
        for normal, disabled, optional in pairs:
            self.control.check()
            source, target = (disabled, normal) if restore else (normal, disabled)
            if not source.exists():
                if not optional:
                    state = "正常" if restore else "重命名"
                    results.append(f"文件已是{state}状态：{target.name}" if target.exists()
                                   else f"文件不存在：{normal.name}")
                continue
            if not source.is_file():
                raise OSError(f"不能重命名地图文件：{source} 不是普通文件。")
            # On Windows rename refuses to replace a destination created after the conflict check.
            source.rename(target)
            action = "恢复正常" if restore else "重命名"
            results.append(f"已{action}：{source.name} -> {target.name}")
        return results


    def get_pak_status(self, game_install_dir: str, pak_names=DEFAULT_PAK_NAMES) -> str:
        pak_dir = self.get_paks_dir(game_install_dir)
        if not game_install_dir or not pak_dir.is_dir():
            return "unknown"
        if any((pak_dir / f"{name}.disabled").exists() for name in pak_names):
            return "disabled"
        return "normal" if any((pak_dir / name).exists() for name in pak_names) else "missing"


    def require_pak_targets(self, game_install_dir: str, pak_names=DEFAULT_PAK_NAMES) -> None:
        """Refuse a flow that would end the game before its Pak step can work."""
        self.control.check()
        pak_dir = self.get_paks_dir(game_install_dir)
        if not game_install_dir or not pak_names or not pak_dir.is_dir():
            raise RuntimeError(f"启动检查失败：请先配置有效的游戏安装目录，Paks 目录不存在：{pak_dir}")
        missing = [name for name in pak_names
                   if not (pak_dir / name).is_file() and not (pak_dir / f"{name}.disabled").is_file()]
        if missing:
            raise RuntimeError(f"启动检查失败：Paks 目录缺少目标文件：{', '.join(missing)}")

    def require_paks_disabled(self, game_install_dir: str, pak_names=DEFAULT_PAK_NAMES,
                              blocked_action: str = "WeGame 删地图") -> None:
        """Never send a WeGame deletion click while any original Pak remains exposed."""
        self.control.check()
        pak_dir = self.get_paks_dir(game_install_dir)
        if not game_install_dir or not pak_names or not pak_dir.is_dir():
            raise RuntimeError(f"已阻止{blocked_action}：安装目录或 Pak 文件列表无效，无法确认屏蔽状态。")
        unsafe = []
        for name in pak_names:
            normal, disabled = pak_dir / name, pak_dir / f"{name}.disabled"
            if normal.exists():
                unsafe.append(f"{name} 原文件仍存在")
            elif not disabled.is_file():
                unsafe.append(f"{name}.disabled 不存在或不是文件")
        if unsafe:
            raise RuntimeError(f"已阻止{blocked_action}：目标 Pak 未全部屏蔽；" + "；".join(unsafe))


    def wait_for_wegame_ready(
        self,
        bound_window: BoundWindow,
        template_names: tuple[str, ...],
        threshold: float = 0.78,
        timeout: float = 60.0,
        poll_interval: float = 1.0,
    ) -> tuple[ElementPosition, Path]:
        """Activate WeGame window and poll until the start button reappears.

        If the originally-bound handle has become stale (e.g. WeGame rebuilt its
        main window after the game process exited), this method re-enumerates all
        visible windows owned by the same WeGame process and retries with the
        refreshed handle instead of failing outright.
        """
        deadline = time.monotonic() + timeout
        last_error = ""
        current_bound = bound_window  # may be refreshed inside the loop

        while time.monotonic() < deadline:
            self.control.check()
            try:
                current_window = self.window_binder.activate(current_bound)
                current_bound = current_window
                self.control.wait(0.3)
                return self._find_wegame_button(current_window, template_names, threshold, "启动按钮")
            except (ControlInterrupted, FileNotFoundError, BattleReportError):
                raise
            except Exception as exc:
                last_error = str(exc)
                self.control.wait(min(poll_interval, max(0, deadline - time.monotonic())))

        raise TimeoutError(f"等待 WeGame 启动按钮重新出现超时（{timeout:.0f}秒）：{last_error}")

    def click_wegame_more(
        self,
        bound_window: BoundWindow,
        template_name: str = "wegame_more.png",
        threshold: float = 0.78,
    ) -> ElementPosition:
        """Click the '...' (more) button on the WeGame window."""
        self.control.check()
        current_window = self.window_binder.activate(bound_window)
        self.control.wait(0.3)
        position, _ = self._find_wegame_button(current_window, (template_name,), threshold, "更多按钮")
        self.clicker.click(position, current_window.handle)
        return position

    def click_assets_manage(
        self,
        bound_window: BoundWindow,
        template_name: str = "wegame_resource_manager_menu.png",
        threshold: float = 0.78,
        timeout: float = 6.0,
        more_template: str = "wegame_more.png",
    ) -> ElementPosition:
        """Click '游戏资源包管理' from the popup menu."""
        template_path = TEMPLATE_DIR / template_name
        if not template_path.exists():
            raise FileNotFoundError(f"缺少游戏资源包管理模板：{template_name}")

        deadline = time.monotonic() + timeout
        best_confidence = 0.0
        current_window = bound_window
        reopened = False

        while time.monotonic() < deadline:
            self.control.check()
            current_window = self.window_binder.activate(current_window)
            result = self.locator.match_by_image(template_path, current_window, threshold)
            best_confidence = max(best_confidence, result.position.confidence)
            if result.matched:
                self.clicker.click(result.position, current_window.handle)
                return result.position

            frame, _, dismissed = self.close_battle_report(current_window)
            height, width = frame.shape[:2]
            screen_result = self.locator.match_in_source(
                frame, template_path, BoundWindow(0, right=width, bottom=height), threshold)
            best_confidence = max(best_confidence, screen_result.position.confidence)
            if screen_result.matched:
                # The popup menu can be a separate WeGame window; the foreground
                # check accepts any window owned by the same client process.
                self.clicker.click(screen_result.position, current_window.handle)
                return screen_result.position

            if dismissed and not reopened:
                self.report_progress("战报消失后仍未找到资源包管理菜单，重新点击更多按钮。")
                self.click_wegame_more(current_window, more_template, threshold)
                reopened = True
                deadline = time.monotonic() + timeout
            self.control.wait(0.5)

        raise RuntimeError(
            f"未能匹配到“游戏资源包管理”菜单项（{template_name}），"
            f"最高相似度={best_confidence:.3f}，阈值={threshold:.3f}"
        )

    def delete_changgong_map(
        self,
        template_name: str = "wegame_changgong_map_card.png",
        threshold: float = 0.78,
        timeout: float = 30.0,
        scroll_step: int = 3,
        scroll_interval: float = 0.8,
        confirm_template_name: str = "wegame_resource_delete_confirm.png",
        confirm_timeout: float = 10.0,
        bin_template_name: str = "wegame_bin.png",
        manager_header_template: str = "wegame_resource_manager_header.png",
        game_install_dir: str = "",
        pak_names: tuple[str, ...] = DEFAULT_PAK_NAMES,
    ) -> ElementPosition:
        """Find the resource management window and click delete for changgong map.

        Match the card, hover to reveal its controls, then match the trash icon
        within that card before clicking. No fixed icon offsets are used.

        If the delete button is not visible immediately the method scrolls the
        window downward by *scroll_step* wheel-clicks every *scroll_interval*
        seconds until the button appears or *timeout* is reached.
        """
        guard = lambda: self.require_paks_disabled(game_install_dir, pak_names)
        guard()
        self.report_progress("Pak 屏蔽检查通过：所有目标 .disabled 文件存在，原名文件不存在。")
        template_path = TEMPLATE_DIR / template_name
        if not template_path.exists():
            raise FileNotFoundError(f"缺少目标地图资源包模板：{template_name}")
        if not (TEMPLATE_DIR / confirm_template_name).exists():
            raise FileNotFoundError(f"缺少确认删除资源包模板：{confirm_template_name}")
        bin_path = TEMPLATE_DIR / bin_template_name
        if not bin_path.exists():
            raise FileNotFoundError(f"缺少垃圾桶图标模板：{bin_template_name}")
        if not (TEMPLATE_DIR / manager_header_template).exists():
            raise FileNotFoundError(f"缺少资源管理器顶部模板：{manager_header_template}")

        if "bin" not in self.progress.completed:
            dialog = self.locator.match_on_screen(TEMPLATE_DIR / confirm_template_name, threshold,
                                                  exhaustive=True)
            if dialog.matched:
                self.progress.completed["bin"] = dialog.position
        if "bin" in self.progress.completed:
            return self._finish_resource_delete(confirm_template_name, manager_header_template,
                                                threshold, confirm_timeout, guard)

        deadline = time.monotonic() + timeout
        best_confidence = 0.0
        last_scroll_at = 0.0

        while time.monotonic() < deadline:
            self.control.check()
            # Ensure the resource manager window is active so it renders in focus (better match confidence)
            # and receives the scroll events properly.
            resource_window = self.window_binder.bind_by_title("资源包管理")
            if resource_window:
                try:
                    self.window_binder.activate(resource_window)
                except ControlInterrupted:
                    raise
                except Exception:
                    pass
            self.control.wait(max(0, scroll_interval - (time.monotonic() - last_scroll_at)))
            result = self.locator.match_resource_card(template_path, threshold)
            best_confidence = max(best_confidence, result.position.confidence)
            if result.matched:
                pos = result.position
                self.report_progress(
                    f"卡片匹配：中心=({pos.x}, {pos.y}), 尺寸={pos.width}x{pos.height}, "
                    f"confidence={pos.confidence:.3f}；悬停后识别 {bin_template_name}"
                )
                self.clicker.move(pos)
                self.control.wait(0.4)
                settled = self.locator.match_resource_card(template_path, threshold)
                if not settled.matched or abs(settled.position.y - pos.y) > 3:
                    continue
                manager_handle = (resource_window or self.window_binder.bind_at_position(pos.x, pos.y)).handle
                self.progress.completed["manager_handle"] = manager_handle
                try:
                    click_pos = self.progress.run("bin", lambda: self.click_card_bin(
                        settled.position, bin_path, threshold, timeout=min(1.5, max(0, deadline - time.monotonic())),
                        before_click=guard, window_handle=manager_handle))
                except TimeoutError:
                    self.report_progress("卡片已匹配但垃圾桶尚未显示，继续向下滚动一格后重新定位。")
                    self._scroll_active_window_down(1, manager_handle)
                    last_scroll_at = time.monotonic()
                    continue
                self.report_progress(f"已发送删除点击：x={click_pos.x}, y={click_pos.y}；等待确认删除弹窗验证。")
                return self._finish_resource_delete(confirm_template_name, manager_header_template,
                                                    threshold, confirm_timeout, guard, manager_handle)

            # Scroll the resource-manager window downward every scroll_interval seconds
            now = time.monotonic()
            if now - last_scroll_at >= scroll_interval:
                last_scroll_at = now
                hwnd_to_scroll = resource_window.handle if resource_window else None
                self._scroll_active_window_down(scroll_step, hwnd_to_scroll)

            self.control.wait(0.3)

        raise RuntimeError(
            f"未在资源包管理窗口中找到目标地图删除按钮（{template_name}），"
            f"最高相似度={best_confidence:.3f}，阈值={threshold:.3f}"
        )

    def _finish_resource_delete(self, confirmation, header, threshold, timeout, guard,
                                manager_handle: int | None = None):
        self.progress.run("confirm", lambda: self.confirm_resource_delete(
            confirmation, threshold, timeout, before_click=guard, window_handle=manager_handle))
        self.progress.run("close", lambda: self.close_resource_manager(
            header, threshold, window_handle=manager_handle or self.progress.completed.get("manager_handle")))
        return self.progress.completed["bin"]

    def click_card_bin(
        self, card: ElementPosition, template_path: Path,
        threshold: float = 0.78, timeout: float = 3.0,
        before_click: Callable[[], None] | None = None,
        window_handle: int | None = None,
    ) -> ElementPosition:
        if card.width <= 0 or card.height <= 0:
            raise ValueError("卡片识别区域无效，无法定位垃圾桶。")
        left, top = card.x - card.width // 2, card.y - card.height // 2
        region = BoundWindow(0, left=left, top=top,
                             right=left + card.width, bottom=top + card.height)
        deadline = time.monotonic() + timeout
        best_confidence = 0.0
        while time.monotonic() < deadline:
            self.control.check()
            result = self.locator.match_by_image(template_path, region, threshold, exhaustive=True)
            best_confidence = max(best_confidence, result.position.confidence)
            if result.matched:
                position = result.position
                self.report_progress(
                    f"垃圾桶已匹配：x={position.x}, y={position.y}, "
                    f"confidence={position.confidence:.3f}, template={template_path.name}"
                )
                self.control.check()
                if before_click is not None:
                    before_click()
                self.clicker.click(replace(position, width=0, height=0), window_handle)
                return position
            self.control.wait(min(0.2, max(0, deadline - time.monotonic())))
        raise TimeoutError(
            f"悬停后未在目标地图卡片内匹配到垃圾桶（{template_path.name}）；"
            f"最高相似度={best_confidence:.3f}，阈值={threshold:.3f}。未发送删除点击。"
        )

    def confirm_resource_delete(
        self,
        template_name: str = "wegame_resource_delete_confirm.png",
        threshold: float = 0.78,
        timeout: float = 10.0,
        before_click: Callable[[], None] | None = None,
        window_handle: int | None = None,
    ) -> ElementPosition:
        """Match the complete dialog before clicking its orange confirmation button."""
        template_path = TEMPLATE_DIR / template_name
        if not template_path.exists():
            raise FileNotFoundError(f"缺少确认删除资源包模板：{template_name}")
        self.report_progress(f"确认删除使用模板：{template_path.resolve()}")
        button_offset = self.locator.delete_confirmation_offset(template_path)
        deadline = time.monotonic() + timeout
        best_confidence = 0.0
        while time.monotonic() < deadline:
            self.control.check()
            # One full-screen match covers dialogs outside the manager's bounds.
            result = self.locator.match_on_screen(template_path, threshold, exhaustive=True)
            best_confidence = max(best_confidence, result.position.confidence)
            if result.matched:
                self.control.check()
                position = result.position
                left = position.x - position.width // 2
                top = position.y - position.height // 2
                click_position = ElementPosition(
                    left + round(position.width * button_offset[0]),
                    top + round(position.height * button_offset[1]),
                    position.confidence,
                )
                self.report_progress(
                    f"已匹配完整删除弹窗：区域=({left}, {top}, {position.width}, {position.height})；"
                    f"确定按钮=({click_position.x}, {click_position.y})"
                )
                if before_click is not None:
                    before_click()
                return self._click_delete_confirmation(
                    position, click_position=click_position, window_handle=window_handle,
                )
            self.control.wait(min(0.2, max(0, deadline - time.monotonic())))
        raise TimeoutError(
            f"等待确认删除资源包按钮超时（{timeout:g}秒，{template_name}）；"
            f"最高相似度={best_confidence:.3f}，阈值={threshold:.3f}"
        )

    def _click_delete_confirmation(self, position, click_position=None, window_handle=None):
        """Send one confirmation click without waiting for a visual state change."""
        click_position = click_position or replace(position, width=0, height=0)
        self.control.check()
        self.report_progress(
            f"点击确认删除：x={click_position.x}, y={click_position.y}, "
            f"confidence={position.confidence:.3f}"
        )
        self.clicker.click(click_position, window_handle)
        return position

    def close_resource_manager(self, template_name="wegame_resource_manager_header.png", threshold=0.78,
                               timeout=10.0, window_handle=None):
        template_path = TEMPLATE_DIR / template_name
        if not template_path.exists():
            raise FileNotFoundError(f"缺少资源管理器顶部模板：{template_name}")
        # Only the minimize/close pair is stable across WeGame header layouts.
        icons = self.locator.get_template(template_path)[10:50, -98:-10]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.control.check()
            manager = (self.window_binder.bind_by_handle(window_handle) if window_handle
                       else self.window_binder.bind_by_title("资源包管理"))
            if manager is None:
                self.control.wait(0.3)
                continue
            corner = replace(manager, left=manager.right - 160, bottom=manager.top + 80)
            result = self.locator.match_in_source(
                self.locator.grab_window_bgr(corner), icons, corner, threshold)
            if result.matched:
                # The close icon is 24 px to the right of the pair's midpoint.
                position = ElementPosition(result.position.x + 24, result.position.y, result.position.confidence)
                self.clicker.click(position, manager.handle)
                self.report_progress(f"已发送资源管理器关闭点击：x={position.x}, y={position.y}")
                return
            self.control.wait(min(0.3, max(0, deadline - time.monotonic())))
        raise TimeoutError("已点击确认删除，但未定位到资源包管理器关闭按钮，已停止后续启动。")

    def _scroll_active_window_down(self, clicks: int = 3, hwnd: int | None = None) -> None:
        """Scroll the resource manager downward through the shared SendInput path."""
        self.control.check()
        self.clicker.scroll(clicks, hwnd)

