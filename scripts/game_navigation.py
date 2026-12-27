from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
import time
from typing import Literal

import win32con
import win32gui

from scripts.task_control import TaskControl, ControlInterrupted
from scripts.step_progress import StepProgress
from scripts.clicker import Clicker
from scripts.element_locator import ElementLocator, ElementPosition
from scripts.keyboard import KeyboardController
from scripts.window_binding import BoundWindow, WindowBinder


class NavigationStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETE = "complete"
    FAILED = "failed"


@dataclass(frozen=True)
class NavigationEvent:
    status: NavigationStatus
    message: str
    step_completed: bool = False
    map_entry: ElementPosition | None = None


@dataclass(frozen=True)
class NavigationStep:
    key: str
    name: str
    action: Literal["click", "press_sequence", "detect"]
    template_name: str = ""
    key_sequence: tuple[tuple[int, int], ...] = ()
    delay_after: float = 0.1


NAVIGATION_STEPS = (
    NavigationStep("select_mode", "选择烽火地带模式", "click", "df_mode_choose.png", delay_after=2.0),
    NavigationStep(
        "enter_lobby",
        "进入烽火地带大厅",
        "press_sequence",
        key_sequence=((win32con.VK_SPACE, 2), (win32con.VK_TAB, 1)),
        delay_after=0.3,
    ),
    NavigationStep("open_map", "打开地图选择", "click", "df_map_choose.png"),
    NavigationStep("select_map", "选择长弓溪谷", "click", "df_changgong_map_option.png"),
    NavigationStep("start_action", "开始行动", "click", "df_start_manoeuver.png"),
    NavigationStep("confirm_loadout", "确认配装", "click", "df_confirm_loadout.png"),
    NavigationStep("still_continue", "确认继续", "click", "df_still_continue.png"),
    NavigationStep("depart", "点击出发", "click", "df_go.png", delay_after=0.3),
    NavigationStep("wait_operator", "等待选人界面", "detect", "df_operator_select.png", delay_after=0.0),
)

# Recognition order is deliberate: the lobby screen wins over earlier menu
# screens, so a partly advanced UI is never mistaken for its predecessor.
RESYNC_ORDER = ("wait_operator", "depart", "still_continue", "confirm_loadout",
                "start_action", "select_map", "open_map", "select_mode")
# Before the lobby, the map card is checked ahead of the loading screen.
RESYNC_ORDER_EARLY = ("wait_operator", "still_continue", "confirm_loadout",
                      "select_map", "open_map", "depart", "start_action", "select_mode")


def step_by_key(key: str, steps=NAVIGATION_STEPS) -> NavigationStep:
    return next(step for step in steps if step.key == key)



class GameNavigator:
    """Advance through menu states and stop at the operator selection screen."""

    def __init__(
        self,
        template_dir: Path,
        threshold: float,
        step_timeout_seconds: int,
        window_timeout_seconds: int,
        window_binder: WindowBinder,
        locator: ElementLocator,
        clicker: Clicker,
        keyboard: KeyboardController,
        control: TaskControl | None = None,
        progress: StepProgress | None = None,
    ) -> None:
        self.control = control or TaskControl()
        self.progress = progress or StepProgress(self.control)
        self.template_dir = template_dir
        self.threshold = threshold
        self.step_timeout_seconds = step_timeout_seconds
        self.window_timeout_seconds = window_timeout_seconds
        self.window_binder = window_binder
        self.locator = locator
        self.clicker = clicker
        self.keyboard = keyboard
        self.process_id: int | None = None
        self.bound_window: BoundWindow | None = None
        self.step_index = 0
        self.deadline = 0.0
        self.next_action_at = 0.0
        self.finished = True
        self.is_paused = False
        self._last_resync_check = 0.0
        self._depart_retry_at = 0.0
        self._map_clicks = 0
        self.last_confidence = 0.0
        self.best_confidence = 0.0
        self.auto_align = True
        self.steps = NAVIGATION_STEPS
        self.selected_map_template = "df_changgong_map_selected.png"
        self.check_fill_teammates = False
        self._fill_teammates_verified = False
        self._fill_teammates_clicked = False

    def configure_map(self, config) -> None:
        self.steps = tuple(replace(step, template_name=config.map_template(step.template_name),
                                  name=f"选择{config.map_name}" if step.key == "select_map" else step.name)
                           for step in NAVIGATION_STEPS)
        self.selected_map_template = config.map_template("df_changgong_map_selected.png")
        self.check_fill_teammates = config.check_fill_teammates

    @property
    def current_step(self) -> NavigationStep | None:
        return self.steps[self.step_index] if self.step_index < len(self.steps) else None

    def step_index_of(self, key: str) -> int:
        """Return the cursor position of a step key in the active map configuration."""
        return next(index for index, step in enumerate(self.steps) if step.key == key)

    def start(self, process_id: int, initial_step: int = 0, auto_align: bool = True) -> NavigationEvent:
        if self.process_id != process_id:
            self.progress.completed.clear()
        self.auto_align = auto_align
        self._map_clicks = 0
        self._fill_teammates_verified = self._fill_teammates_clicked = False
        self.process_id = process_id
        self.bound_window = None
        self.step_index = max(0, min(initial_step, len(self.steps) - 1))
        self.deadline = time.monotonic() + self.window_timeout_seconds
        self.next_action_at = 0.0
        self.finished = False
        self.is_paused = False
        self._last_resync_check = 0.0
        self.last_confidence = 0.0
        self.best_confidence = 0.0
        if self.step_index > 0:
            step_name = self.steps[self.step_index].name
            return NavigationEvent(
                NavigationStatus.RUNNING,
                f"正在连接游戏窗口，准备从步骤【{step_name}】推进...",
            )
        return NavigationEvent(NavigationStatus.RUNNING, "正在等待三角洲行动主窗口...")

    def jump_to_step(self, step_index: int) -> NavigationEvent:
        """Manually jump to a specific step index and immediately prepare for execution."""
        step_index = max(0, min(step_index, len(self.steps) - 1))
        self.step_index = step_index
        self.auto_align = False
        self._map_clicks = 0
        self._fill_teammates_verified = self._fill_teammates_clicked = False
        self.deadline = time.monotonic() + self.step_timeout_seconds
        self.next_action_at = 0.0
        self.finished = False
        self.is_paused = False
        self.last_confidence = 0.0
        self.best_confidence = 0.0


        target_step = self.steps[step_index]
        return NavigationEvent(
            NavigationStatus.RUNNING,
            f"[跳转] 手动跳转至步骤【{target_step.name}】，立即执行...",
        )

    def cancel(self) -> None:
        self.finished = True
        self.is_paused = False

    def reset(self) -> None:
        self.cancel()
        self.process_id = None
        self.bound_window = None
        self.step_index = 0

    def pause(self) -> NavigationEvent:
        self.is_paused = True
        step_name = (
            self.steps[self.step_index].name
            if self.step_index < len(self.steps)
            else "当前步骤"
        )
        return NavigationEvent(
            NavigationStatus.PAUSED,
            f"[已暂停] 自动化已暂停（当前处于：{step_name}）。"
            "请在游戏中处理弹窗/违禁物品，处理完毕后按 Ctrl+F12 或点击“继续”恢复运行。",
        )

    def resume(self) -> NavigationEvent:
        self.is_paused = False
        self.deadline = time.monotonic() + self.step_timeout_seconds
        self.next_action_at = 0.0
        resync_event = self.resync_state()
        if resync_event is not None:
            return resync_event

        step_name = (
            self.steps[self.step_index].name
            if self.step_index < len(self.steps)
            else "未知步骤"
        )
        return NavigationEvent(
            NavigationStatus.RUNNING,
            f"[已继续] 自动化已恢复运行，正在推进步骤：【{step_name}】。",
        )

    def resync_state(self, *, allow_backtrack: bool = True, source=None) -> NavigationEvent | None:
        """Scan current game window across candidate steps and align step_index to actual UI."""
        self.control.check()
        if self.process_id is None or self.finished:
            return None

        if source is None:
            if self.bound_window is None or not win32gui.IsWindow(self.bound_window.handle):
                self.bound_window = self.window_binder.bind_by_process_id(self.process_id)
                if self.bound_window is None:
                    return None
            try:
                self.bound_window = self.window_binder.bind_by_handle(self.bound_window.handle)
                source = self.locator.grab_window_bgr(self.bound_window)
            except (OSError, win32gui.error):
                return None

        # 1. Check for forbidden items / popup alert template if exists
        for forbidden_name in ("df_forbidden.png", "df_popup_forbidden.png"):
            forb_path = self.template_dir / forbidden_name
            if forb_path.exists():
                res = self.locator.match_in_source(
                    source, forb_path, self.bound_window, self.threshold
                )
                if res.matched:
                    self.is_paused = True
                    return NavigationEvent(
                        NavigationStatus.PAUSED,
                        "[警告] 检测到违禁物品弹窗，游戏提示禁止进入！已自动为您暂停。"
                        "请在游戏中移出保险箱中的四级弹/违禁物品，处理完毕后按 Ctrl+F12 继续！",
                    )

        # 2. Candidate steps to inspect, ordered from downstream to upstream.
        order = RESYNC_ORDER_EARLY if self.step_index <= 2 else RESYNC_ORDER
        positions = {step.key: index for index, step in enumerate(self.steps)}
        for key in order:
            idx = positions.get(key)
            if idx is None or (not allow_backtrack and idx < self.step_index):
                continue
            cand_step = self.steps[idx]
            candidate_tmpl_names = [cand_step.template_name]
            if key == "select_mode":
                candidate_tmpl_names.extend(["df_change_mode.png", "df_mode_init.png"])

            match_res = None
            for tname in candidate_tmpl_names:
                tmpl_path = self.template_dir / tname
                if not tmpl_path.exists():
                    continue
                res = self.locator.match_in_source(
                    source, tmpl_path, self.bound_window, max(self.threshold, 0.90),
                    exhaustive=cand_step.action == "detect",
                )
                if res.matched:
                    match_res = res
                    break

            if key == "open_map" and match_res is None:
                card = self.template_dir / self.selected_map_template
                threshold = max(self.threshold, 0.90)
                if card.is_file():
                    entry = self.locator.find_map_entry(source, self.bound_window, card, threshold)
                    if entry and not self.locator.matches_map_card(source, card, threshold):
                        event = self._align_to_step(idx, entry.confidence)
                        return replace(event, message="大厅保留了其他地图，准备切换。", map_entry=entry)

            if match_res is not None:
                if key in ("start_action", "depart") and self.step_index <= 2:
                    card = self.template_dir / self.selected_map_template
                    if card.is_file() and self.locator.matches_map_card(source, card, max(self.threshold, 0.90)):
                        return self._align_to_step(idx, match_res.position.confidence)
                    self.is_paused = True
                    return NavigationEvent(
                        NavigationStatus.PAUSED,
                        "未能确认当前地图与目标一致。请手动打开地图选择后继续。",
                    )
                return self._align_to_step(idx, match_res.position.confidence)

        return None

    def _align_to_step(self, index: int, confidence: float) -> NavigationEvent:
        old_index = self.step_index
        self.step_index = index
        if index < old_index:
            # Earlier inputs must be sent again, not skipped as already done.
            for key in [key for key in self.progress.completed if isinstance(key, tuple) and key[0] == "lobby"]:
                del self.progress.completed[key]
        # Repeated recognition of one screen must not extend its timeout forever.
        if old_index != index:
            self._map_clicks = 0
            self.deadline = time.monotonic() + self.step_timeout_seconds
            self.next_action_at = 0.0
        self.last_confidence = confidence
        self.best_confidence = max(self.best_confidence, confidence) if old_index == index else confidence
        step = self.steps[index]
        if step.action == "detect":
            return self._complete()
        if old_index != index:
            return NavigationEvent(
                NavigationStatus.RUNNING,
                f"[对齐] 识别到游戏画面处于【{step.name}】"
                f"（相似度={confidence:.3f}），已同步执行进度！",
            )
        return NavigationEvent(
            NavigationStatus.RUNNING,
            f"[对齐] 当前画面对齐【{step.name}】（相似度={confidence:.3f}），继续执行...",
        )

    def tick(self) -> NavigationEvent | None:
        if self.finished or self.process_id is None or self.is_paused:
            return None

        self.control.check()
        now = time.monotonic()
        need_rebind = False
        if self.bound_window is None or not win32gui.IsWindow(self.bound_window.handle):
            need_rebind = True
        elif not self.bound_window.title.strip():
            candidate = self.window_binder.bind_by_process_id(self.process_id)
            if candidate and candidate.handle != self.bound_window.handle and candidate.title.strip():
                self.bound_window = candidate
                return NavigationEvent(
                    NavigationStatus.RUNNING,
                    f"已切换至游戏主窗口：{self.bound_window.title} | handle={self.bound_window.handle}",
                )

        if need_rebind:
            self.bound_window = self.window_binder.bind_by_process_id(self.process_id)
            if self.bound_window is None:
                if now >= self.deadline:
                    return self._fail("等待三角洲行动主窗口超时。")
                return None

            self.deadline = now + self.step_timeout_seconds
            # A takeover trusts the screen over the remembered step: while stopped, the game
            # may have moved either way (a cancelled match returns to the lobby). Explicit
            # jumps retain their target.
            resync_msg = ""
            if self.auto_align:
                resync_event = self.resync_state()
                if resync_event is not None:
                    if resync_event.status in (NavigationStatus.COMPLETE, NavigationStatus.PAUSED):
                        return resync_event
                    resync_msg = f" | {resync_event.message}"

            return NavigationEvent(
                NavigationStatus.RUNNING,
                f"已绑定游戏窗口：{self.bound_window.title or '<无标题>'} | "
                f"handle={self.bound_window.handle}{resync_msg}",
            )

        if now < self.next_action_at:
            return None

        try:
            self.bound_window = self.window_binder.bind_by_handle(self.bound_window.handle)
        except win32gui.error:
            # The window closed after the validity check; the next tick rebinds it.
            self.bound_window = None
            return None
        if self.step_index >= len(self.steps):
            return self._complete()

        step = self.steps[self.step_index]
        if step.action == "detect" and not (self.template_dir / step.template_name).is_file():
            return self._fail(f"缺少步骤“{step.name}”的模板：{step.template_name}。")
        if step.key == "enter_lobby":
            aligned = self.resync_state(allow_backtrack=False)
            current_key = self.current_step.key if self.current_step else None
            if aligned is not None and (current_key != "enter_lobby"
                                        or aligned.status != NavigationStatus.RUNNING):
                return aligned
        position = None
        matched_cand_name = ""
        if step.template_name:
            candidate_names: list[str] = [step.template_name]
            if step.key == "select_mode":
                candidate_names.append("df_change_mode.png")
                candidate_names.append("df_mode_init.png")

            matched_result = None
            best_cand_confidence = 0.0

            try:
                source = self.locator.grab_window_bgr(self.bound_window)
            except OSError as exc:
                return self._wait_or_fail(f"步骤“{step.name}”截图失败：{exc}")
            if step.key == "select_map" and self._map_clicks:
                action = self.step_index_of("start_action")
                action_path = self.template_dir / self.steps[action].template_name
                if not action_path.is_file():
                    return self._fail(f"缺少开始行动模板：{action_path.name}")
                result = self.locator.match_in_source(
                    source, action_path, self.bound_window, self.threshold)
                if result.matched:
                    self._align_to_step(action, result.position.confidence)
                    return NavigationEvent(NavigationStatus.RUNNING,
                                           f"步骤完成：{step.name}，已看到开始行动。", step_completed=True)
                if now >= self.deadline:
                    return self._fail(f"未能确认{step.name}成功，请检查当前游戏画面。")
            for cand_name in candidate_names:
                self.control.check()
                tmpl_path = self.template_dir / cand_name
                if not tmpl_path.exists():
                    continue
                cand_res = self.locator.match_in_source(
                    source, tmpl_path,
                    self.bound_window,
                    # Recognizing operator select ends the game process; do not accept a loose match.
                    max(self.threshold, 0.90) if step.action == "detect" else self.threshold,
                    exhaustive=step.action == "detect",
                )
                if cand_res.position.confidence > best_cand_confidence:
                    best_cand_confidence = cand_res.position.confidence
                if cand_res.matched:
                    matched_result = cand_res
                    matched_cand_name = cand_name
                    break

            self.last_confidence = best_cand_confidence
            self.best_confidence = max(self.best_confidence, self.last_confidence)

            if matched_result is None and step.action == "detect":
                if now < self._depart_retry_at:
                    return None
                # Matchmaking has no fixed length, so this step never times out. Pressing
                # depart replaces that button with the matchmaking one; if depart is still
                # (or again) on screen, the click missed or the match was cancelled.
                depart_index = self.step_index_of("depart")
                depart = self.locator.match_in_source(
                    source, self.template_dir / self.steps[depart_index].template_name,
                    self.bound_window, max(self.threshold, 0.90))
                if depart.matched:
                    self._align_to_step(depart_index, depart.position.confidence)
                    return NavigationEvent(
                        NavigationStatus.RUNNING,
                        "出发按钮仍在画面上（未点中或匹配已取消），重新点击出发。"
                        f"相似度={depart.position.confidence:.3f}",
                    )
                return None

            if matched_result is None:
                step_elapsed = now - (self.deadline - self.step_timeout_seconds)

                # Align before any recovery key: the user may already be in a lobby.
                if (step.key in ("select_mode", "open_map") or step_elapsed >= 3.0) \
                        and now - self._last_resync_check >= 2.5:
                    self._last_resync_check = now
                    previous_index = self.step_index
                    aligned = self.resync_state(allow_backtrack=False, source=source)
                    if aligned is not None and (
                        self.step_index != previous_index or aligned.status != NavigationStatus.RUNNING
                    ):
                        return aligned
                    if aligned is not None and aligned.map_entry:
                        position = aligned.map_entry

                if position is None and now >= self.deadline:
                    return self._fail(
                        f"步骤“{step.name}”匹配超时，"
                        f"最高相似度={self.best_confidence:.3f}。"
                    )
                if position is None:
                    return None
            else:
                position = matched_result.position
                if step.key == "select_map":
                    if self._map_clicks >= 2:
                        return self._fail(f"两次点击后仍停在选图页，请手动{step.name}后重试。")
                    # The template includes the title above the clickable map model.
                    position = replace(position, y=position.y + position.height // 6)

        recognized_window = self.bound_window
        # Only activate window when ready to perform an action (click or keypress),
        # so polling doesn't repeatedly steal foreground focus from user
        try:
            if not self.clicker.foreground_belongs_to(self.bound_window.handle):
                self.bound_window = self.window_binder.activate(self.bound_window)
                self.control.wait(0.15)
        except ControlInterrupted:
            raise
        except Exception as exc:
            rebound = self.window_binder.bind_by_process_id(self.process_id)
            if rebound is not None and rebound.handle != self.bound_window.handle:
                try:
                    self.bound_window = self.window_binder.activate(rebound)
                    self.control.wait(0.15)
                except ControlInterrupted:
                    raise
                except Exception as inner_exc:
                    return self._wait_or_fail(f"激活游戏窗口失败：{inner_exc}")
            else:
                return self._wait_or_fail(f"激活游戏窗口失败：{exc}")

        self.control.check()
        if position is not None and self.bound_window != recognized_window:
            if (self.bound_window.right - self.bound_window.left, self.bound_window.bottom - self.bound_window.top) != (recognized_window.right - recognized_window.left, recognized_window.bottom - recognized_window.top):
                return None
            position = replace(position, x=position.x + self.bound_window.left - recognized_window.left, y=position.y + self.bound_window.top - recognized_window.top)
        fill_note = ""
        if self.check_fill_teammates and step.key in ("start_action", "depart"):
            try:
                source = self.locator.grab_window_bgr(self.bound_window)
            except OSError as exc:
                return self._wait_or_fail(f"步骤“{step.name}”截图失败：{exc}")
            fill = self.locator.find_fill_teammates(
                source, self.bound_window, self.template_dir / "df_fill_teammates_checked.png")
            if fill is not None:
                checkbox, checked = fill
                if checked:
                    self._fill_teammates_verified = True
                    self._fill_teammates_clicked = False
                    fill_note = "；补齐队友已勾选"
                elif not self._fill_teammates_clicked:
                    self._fill_teammates_verified = False
                    try:
                        self.clicker.click(checkbox, self.bound_window.handle)
                    except (RuntimeError, win32gui.error) as exc:
                        return self._wait_or_fail(f"点击补齐队友失败：{exc}")
                    self._fill_teammates_clicked = True
                    self.next_action_at = time.monotonic() + 0.4
                    return NavigationEvent(NavigationStatus.RUNNING, "已点击补齐队友，等待确认勾选状态。")
                else:
                    if time.monotonic() >= self.deadline:
                        return self._fail("补齐队友点击后仍未确认勾选，请手动检查后继续。")
                    return None
            elif self._fill_teammates_clicked or (step.key == "depart" and not self._fill_teammates_verified):
                if time.monotonic() >= self.deadline:
                    return self._fail("未识别到补齐队友选项，未点击出发；可手动检查或关闭此项检查。")
                return None
        try:
            if step.action == "click" and position is not None:
                self.clicker.click(position, self.bound_window.handle)
                if step.key == "select_map":
                    self._map_clicks += 1
                    self.next_action_at = time.monotonic() + (0.7 if self._map_clicks == 1 else 1.5)
                    return NavigationEvent(NavigationStatus.RUNNING,
                                           f"{step.name}，等待游戏确认（第 {self._map_clicks} 次点击）。")
            elif step.action == "press_sequence" and step.key_sequence:
                self.progress.keys("lobby", self.keyboard, step.key_sequence, self.bound_window.handle)
        except (RuntimeError, win32gui.error) as exc:
            return self._wait_or_fail(f"步骤“{step.name}”发送操作失败：{exc}")
        if step.action == "detect":
            return self._complete()


        completed_key = step.key
        self.step_index += 1
        sent_at = time.monotonic()
        if completed_key == "enter_lobby":
            # During the transition the action button can appear before the map card.
            self._last_resync_check = sent_at
        if completed_key == "depart":
            self._depart_retry_at = sent_at + 2.0
        self.next_action_at = sent_at + step.delay_after
        self.deadline = self.next_action_at + self.step_timeout_seconds
        matched_confidence = self.last_confidence
        self.last_confidence = 0.0
        self.best_confidence = 0.0
        extra_note = fill_note
        if completed_key == "select_mode" and matched_cand_name == "df_change_mode.png":
            extra_note = "（通过模式切换菜单匹配）"
        return NavigationEvent(
            NavigationStatus.RUNNING,
            f"步骤完成：{step.name}{extra_note}"
            + (f" | confidence={matched_confidence:.3f}" if step.template_name else ""),
            step_completed=True,
        )

    def _complete(self) -> NavigationEvent:
        self.finished = True
        self.is_paused = False
        return NavigationEvent(
            NavigationStatus.COMPLETE,
            "已识别到选人界面，自动导航已停止。"
            f"相似度={self.last_confidence:.3f}",
        )

    def _wait_or_fail(self, message: str) -> NavigationEvent | None:
        """Keep polling through a transient error until the step times out."""
        return self._fail(message) if time.monotonic() >= self.deadline else None

    def _fail(self, message: str) -> NavigationEvent:
        self.finished = True
        self.is_paused = False
        return NavigationEvent(NavigationStatus.FAILED, message)
