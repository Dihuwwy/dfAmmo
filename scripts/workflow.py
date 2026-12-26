from __future__ import annotations

import time
from pathlib import Path

import psutil
import win32api
import win32con
import win32event
import win32gui
from scripts.task_control import TaskControl
from scripts.step_progress import StepProgress

from scripts.clicker import Clicker
from scripts.config import TEMPLATE_DIR, DEFAULT_PAK_NAMES
from scripts.element_locator import ElementLocator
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
from scripts.window_binding import WindowBinder
from scripts.wegame import WeGame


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
        self.wegame = WeGame(self)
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

    def close_resource_manager(self, window_handle: int, timeout=5.0):
        manager = self.window_binder.find_resource_manager()
        if manager is None or manager.handle != window_handle:
            raise RuntimeError("资源包管理器窗口已变化，已取消关闭请求。")
        self.control.check()
        try:
            win32gui.PostMessage(window_handle, win32con.WM_CLOSE, 0, 0)
        except win32gui.error as exc:
            if exc.winerror == 5:
                raise RuntimeError("关闭请求被拒绝，请以管理员身份运行 dfAmmo。") from exc
            raise
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.control.check()
            if not win32gui.IsWindow(window_handle) or not win32gui.IsWindowVisible(window_handle):
                self.report_progress("资源包管理器已关闭。")
                return
            self.control.wait(0.1)
        raise TimeoutError("已发送关闭请求，资源包管理器仍未关闭，已停止后续启动。")

