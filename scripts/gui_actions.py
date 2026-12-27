from __future__ import annotations

import subprocess
import time
from html import escape
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from scripts.full_auto import FULL_AUTO_READY
from scripts.game_navigation import NavigationStatus
from scripts.template_capture import TemplateCaptureOverlay
from scripts.workflow import Workflow
from scripts.task_runner import background_action
from scripts.task_control import ControlInterrupted, TaskPaused


class ActionsMixin:
    """Action handlers and workflows; view state is published through `_set_ui`."""

    _wegame_step_ids = ("wait_wegame", "click_more", "assets_manage", "delete_map", "restart_game")
    _stage_four_common_ids = ("detect_result", "restore_pak", "redownload_map")
    _stage_five_step_ids = ("claim_mail", "select_safebox", "custom_loadout")
    _stage_six_step_ids = ("wait_map_recovery", "switch_mode_reconnect", "suicide_exit", "loop_stage_one")
    _full_auto_step_ids = (*_stage_five_step_ids, *_stage_six_step_ids)
    _stage_four_step_ids = (*_stage_four_common_ids, "warehouse", *_full_auto_step_ids)

    # ── View State ───────────────────────────────────────────────────────────

    def _set_ui(self, **values) -> None:
        """Publish changed values to QML; unchanged ones trigger no rebinding."""
        for key, value in values.items():
            if key not in self._ui_state or self._ui_state[key] != value:
                self._ui_state[key] = value
                self.ui.insert(key, value)

    def _set_status(self, text: str, state: str) -> None:
        self._set_ui(statusText=text, statusState=state)

    def _build_steps(self) -> None:
        """Create the visible steps for the configured map."""
        map_name = self.config.map_name
        steps = {
            "nav_game": ("进图准备", "从当前游戏画面继续"),
            "rename_pak": ("屏蔽 Pak", ""),
            "open_paks": ("打开文件夹", "打开游戏的 Paks 文件夹"),
            "wait_wegame": ("等待就绪", "等待 WeGame 显示启动按钮"),
            "click_more": ("更多", "打开启动按钮旁的更多菜单"),
            "assets_manage": ("资源包管理", "打开游戏资源包管理器"),
            "delete_map": (f"删除{map_name}", "在 WeGame 中删除所选地图的资源包"),
            "restart_game": ("重新启动游戏", "从 WeGame 再次启动游戏"),
            "detect_result": ("返回大厅", ""),
            "restore_pak": ("恢复 Pak", ""),
            "redownload_map": ("下载地图", "在游戏里重新下载地图"),
            "warehouse": ("进入仓库", ""),
            "claim_mail": ("领取邮件", "全自动模式：第 2 轮起在配装前领取邮件中的金胸挂/红包（待实现）"),
            "select_safebox": ("切换安全箱", "全自动模式：在仓库界面将安全箱切换为 4/6/9 格（待实现）"),
            "custom_loadout": ("自定义配装", "全自动模式：穿戴自定义配装（待实现）"),
            "wait_map_recovery": ("等待恢复", "全自动模式：等待目标地图下载或校验完成（待实现）"),
            "switch_mode_reconnect": ("切换重连", "全自动模式：切换游戏模式并重连对局（待实现）"),
            "suicide_exit": ("自杀退出", "全自动模式：进入对局后自杀并退出至大厅（待实现）"),
            "loop_stage_one": ("循环下轮", "全自动模式：按循环次数重置并进入下一轮第一阶段"),
        }
        self._steps = {step_id: {"title": title, "state": "idle", "tooltip": tooltip}
                       for step_id, (title, tooltip) in steps.items()}
        self._nav_states = ["idle"] * len(self.workflow.game_navigator.steps)
        self._sync_full_auto_step_hints(publish=False)
        self._publish_steps()

    def _format_full_auto_round(self) -> str:
        limit = self.config.full_auto_loop_count
        return f"第 {self._full_auto_round} / {limit} 轮" if limit > 0 else f"第 {self._full_auto_round} 轮 · 无限"

    def _sync_full_auto_step_hints(self, *, publish: bool = True) -> None:
        """Dim optional full-auto steps when disabled so active steps stand out."""
        claim_step = self._steps.get("claim_mail")
        if claim_step and claim_step["state"] in ("idle", "skipped"):
            claim_step["state"] = "idle" if self.config.full_auto_claim_mail else "skipped"
        safebox_step = self._steps.get("select_safebox")
        if safebox_step and safebox_step["state"] in ("idle", "skipped"):
            safebox_step["state"] = "skipped" if self.config.full_auto_safebox_size == "default" else "idle"
        if publish:
            self._publish_steps()

    def _publish_steps(self) -> None:
        navigator_steps = self.workflow.game_navigator.steps
        self._set_ui(
            steps={step_id: {"text": info["title"], "state": info["state"], "tooltip": info["tooltip"]}
                   for step_id, info in self._steps.items()},
            navSteps=[{"text": step.name, "state": state}
                      for step, state in zip(navigator_steps, self._nav_states)],
        )

    def _set_running_controls(self, running: bool) -> None:
        """Update action button availability for start/stop cycles."""
        active = running or self.task_runner.busy
        self._set_ui(startEnabled=not active, stopEnabled=active,
                     mapEnabled=not (active or bool(self._resume_step)))
        self._set_pause_button_state(is_paused=False)

    @background_action
    def _run_debug_step(self, step_id, start_msg, action_fn, success_msg, fail_label):
        if not self._dbg_require_bound():
            return False
        self.workflow.control.paused.clear()
        self.set_step_state(step_id, "running")
        self.write_log(start_msg)
        try:
            result = yield partial(self.workflow.progress.run, "action", action_fn)
        except ControlInterrupted:
            raise
        except Exception as exc:
            if step_id == "delete_map" and "confirm" in self.workflow.progress.completed:
                fail_label = "关闭资源包管理器"
            if step_id in ("wait_wegame", "click_more", "assets_manage"):
                self._resume_step = step_id
            message = f"{fail_label}失败：{exc}"
            self.set_step_state(step_id, "failed", message)
            self.write_log(message)
            return False
        self.set_step_state(step_id, "success")
        self.write_log(success_msg(result) if callable(success_msg) else success_msg)
        return True

    def _wegame_steps(self):
        """Shared actions and messages for single-step and continuous execution."""
        client, cfg = self.workflow.wegame, self.config
        # Pass None so WeGame._read() resolves the live main window handle on every step,
        # rather than reusing a handle captured before the game exited.
        return {
            "wait_wegame": ("等待 WeGame 就绪...",
                partial(client.wait_ready, None, cfg.wegame_ready_timeout_seconds),
                "WeGame 已显示启动按钮。", "等待 WeGame 启动按钮", 0),
            "click_more": ("打开 WeGame 更多菜单...", partial(client.more, None),
                "更多菜单已打开。", "打开更多菜单", 0),
            "assets_manage": ("打开游戏资源包管理...", partial(client.open_manager, None),
                "已打开资源包管理。", "打开资源包管理", 0),
            "delete_map": (f"查找{cfg.map_name}资源包…", partial(client.delete_map, cfg),
                "删除确认弹窗已消失，资源包管理器已关闭。", f"删除{cfg.map_name}", 0),
            "restart_game": ("重新启动游戏...", partial(client.launch, None),
                "已点击 WeGame 启动按钮。", "重新启动游戏", 0),
        }

    def run_step(self, step_id: str) -> None:
        """Run the selected step."""
        if step_id == "rename_pak":
            self._dbg_rename_pak()
        elif step_id == "open_paks":
            self._dbg_open_paks()
        elif step_id in self._wegame_step_ids:
            self._run_wegame_post_process(start_step=step_id)
        elif step_id in self._stage_four_step_ids:
            self._run_stage_four(start_step=step_id, manual_start=True)

    # ── Log Management ───────────────────────────────────────────────────────

    def clear_log(self) -> None:
        """Clear current log console output."""
        self._log_buffer.clear()
        self._log_lines.clear()
        self.logReset.emit("")

    def copy_log(self) -> None:
        """Copy all log content to clipboard."""
        self._flush_log_buffer()
        if self._log_lines:
            QApplication.clipboard().setText("\n".join(plain for plain, _ in self._log_lines))
            self.write_log("日志已复制。")

    def write_log(self, message: str) -> None:
        """Append a timestamped message to the log buffer."""
        timestamp = time.strftime("%H:%M:%S")
        level = "info"
        if any(word in message for word in ("失败", "错误", "异常")):
            level = "error"
        elif any(word in message for word in ("请先", "警告", "提示", "未检测", "未绑定", "未找到", "超时")):
            level = "warning"
        elif any(word in message for word in ("成功", "完成", "已恢复", "已连接")):
            level = "success"
        self._log_buffer.append((f"[{timestamp}] {message}", level))

    def _log_html(self, lines) -> str:
        dark = self._ui_state["darkMode"]
        muted = "#A1ADBF" if dark else "#64748B"
        colors = {"info": "#CED4DF" if dark else "#334155",
                  "error": "#FFB4AB" if dark else "#B42318",
                  "warning": "#F8C56B" if dark else "#945200",
                  "success": "#83D6A6" if dark else "#166534"}
        return "<br>".join(
            f'<span style="color:{muted}">{line[:10]}</span> '
            f'<span style="color:{colors[level]}">{escape(line[11:]).replace(chr(10), "<br>")}</span>'
            for line, level in lines
        )

    def _flush_log_buffer(self) -> None:
        """Send buffered entries to the view in one batch, keeping the last 800."""
        if not self._log_buffer:
            return
        lines, self._log_buffer = self._log_buffer, []
        self._log_lines.extend(lines)
        if len(self._log_lines) > 1000:
            del self._log_lines[:-800]
            self.logReset.emit(self._log_html(self._log_lines))
        else:
            self.logAppended.emit(self._log_html(lines))

    # ── Window Binding ───────────────────────────────────────────────────────

    def bind_window_at(self, x: int, y: int) -> None:
        """Bind to target window at given screen coordinates."""
        try:
            bound_window = self.workflow.window_binder.bind_at_position(x, y)
        except Exception as exc:
            self.write_log(f"绑定失败：{exc}")
            return

        if bound_window.handle == self._window_handle():
            self.write_log("绑定到了工具窗口本身，请拖到 WeGame 窗口上再松开。")
            return

        self._set_wegame_binding(bound_window)

    def _wegame_process_running(self) -> bool:
        """True while WeGame's main process is alive (even if it hides its window in game mode)."""
        import psutil
        for proc in psutil.process_iter(("name",)):
            name = (proc.info.get("name") or "").lower()
            if name == "wegame.exe":
                return True
        return False

    def _ensure_wegame_bound(self) -> bool:
        if self.bound_window and self.bound_window.is_alive():
            return True
        window = self.workflow.window_binder.find_wegame()
        if window:
            self._set_wegame_binding(window)
            return True
        # In game mode WeGame hides its CEF main window to save resources; as long as the
        # process is alive it is still connected. Its main window returns after game exit,
        # and WeGame client steps poll for it then without forcing it visible now.
        if self._wegame_process_running():
            if not self._ui_state.get("connected"):
                self._set_ui(connected=True, connTitle="WeGame（游戏模式）",
                             connSubtitle="wegame.exe 运行中，游戏退出后自动恢复窗口",
                             connTooltip="WeGame 进程存活，无需在当前保持可见的窗口")
                if self._ui_state.get("statusState") == "warning" and "WeGame" in self._ui_state.get("statusText", ""):
                    self._set_status("准备就绪", "idle")
            return True
        if self.bound_window or self._ui_state.get("connected"):
            self.bound_window = None
            self._set_ui(connected=False, connTitle="未绑定窗口", connSubtitle="", connTooltip="")
        return False

    def _set_wegame_binding(self, bound_window):
        self.bound_window = bound_window
        if self._ui_state["statusState"] == "warning" and "WeGame" in self._ui_state["statusText"]:
            self._set_status("准备就绪", "idle")
        self._set_ui(
            connected=True,
            connTitle=bound_window.title or "<无标题>",
            connSubtitle=f"{bound_window.process_name or '<未知进程>'} · PID {bound_window.process_id or '-'}",
            connTooltip=f"窗口句柄：{bound_window.handle}",
        )
        self.write_log(
            "窗口绑定成功："
            f"{bound_window.title or '<无标题>'} | "
            f"{bound_window.process_name or '<未知进程>'} | "
            f"pid={bound_window.process_id or '-'}"
        )

    # ── Automation Control ───────────────────────────────────────────────────

    def _set_pause_button_state(self, is_paused: bool) -> None:
        self._set_ui(continueEnabled=is_paused, paused=is_paused)


    def _step_name(self, step: str) -> str:
        if step == "nav_game" and self.workflow.game_navigator.current_step:
            return self.workflow.game_navigator.current_step.name
        if step in self._steps:
            return self._steps[step]["title"]
        return {"launch": "启动游戏", "exit_game": "退出游戏", "next_round": "开始下一轮",
                "toggle_pak": "切换 Pak 状态"}.get(step, "当前操作")

    def _offer_continue(self, step: str) -> None:
        self._resume_step = step
        self._set_status(f"下一步 · {self._step_name(step)}", "waiting")
        self.write_log("已暂停，按 Ctrl+F12 继续。")

    def continue_navigation(self) -> None:
        if not (self.workflow.is_navigation_paused or self._resume_step):
            self.write_log("没有可继续的任务。")
            return
        if self.task_runner.busy:
            self.write_log("请等当前操作结束后再继续。")
        else:
            self.workflow.control.paused.clear()
            if self._resume_step:
                self._resume_interrupted()
            else:
                self._resume_navigation()

    @background_action
    def _resume_interrupted(self):
        step = self._resume_step
        self._resume_step = None
        self._continue_after_navigation = self.is_continuous_mode
        self.write_log("从上次中断的位置继续。")
        if step == "launch":
            yield from self.start_card_mail.__wrapped__(self, resume=True)
        elif step == "next_round":
            yield from self.start_card_mail.__wrapped__(self, resume=False, next_round=True)
        elif step == "nav_game":
            yield from self._resume_in_game()
        elif step == "exit_game":
            yield from self._finish_navigation()
        elif step == "rename_pak":
            yield from self._run_stage_two()
        elif step == "toggle_pak":
            yield from self._dbg_rename_pak.__wrapped__(self)
        elif step in self._wegame_step_ids:
            yield from self._run_wegame_post_process_tasks(start_step=step, realign=True)
        else:
            yield from self._run_stage_four_tasks(start_step=step)

    @background_action
    def _resume_navigation(self):
        try:
            event = yield self.workflow.resume_game_navigation
        except TaskPaused:
            self.workflow.game_navigator.finished = False
            self.workflow.game_navigator.pause()
            self._set_pause_button_state(True)
            return
        yield from self._advance_game_navigation_result(event)
        self._set_pause_button_state(self.workflow.is_navigation_paused)
        if not self.workflow.is_navigation_paused and not self.workflow.game_navigator.finished:
            self.navigation_timer.start()

    def emergency_stop(self) -> None:
        """Stop all automation tasks and bring tool window to foreground."""
        was_running = (
            self.task_runner.busy
            or self.navigation_timer.isActive()
            or self.game_process_timer.isActive()
            or self.workflow.is_navigation_paused
        )
        if was_running:
            self._resume_step = self.workflow.progress.step or None
        self.game_process_timer.stop()
        self.navigation_timer.stop()
        self.task_runner.cancel()
        self.workflow.cancel_game_navigation()
        self._continue_after_navigation = False
        self._set_running_controls(False)
        self._set_ui(continueEnabled=self._resume_step is not None and not self.task_runner.busy)

        self._bring_to_front()

        for step_id, info in self._steps.items():
            if info["state"] == "running":
                self.set_step_state(step_id, "idle")
        # Keep the cursor visible on the stopped navigation step, without the running pulse.
        self._nav_states = ["current" if state == "running" else state for state in self._nav_states]
        self._publish_steps()
        self._set_status(f"已停止 · 下次从「{self._step_name(self._resume_step)}」继续"
                         if self._resume_step else "任务已停止", "idle")

        if was_running:
            self.write_log("[任务停止] 已通过快捷键/按钮停止当前自动化任务。")
            if self._resume_step:
                self.write_log("已保留当前进度，点击“继续”接续或选择“重新开始”。")
        else:
            self.write_log("[任务停止] 当前无正在运行的自动化任务。")

    # ── Settings ─────────────────────────────────────────────────────────────

    def save_game_dir(self, game_install_dir: str) -> None:
        game_install_dir = game_install_dir.strip()
        if game_install_dir == self.config.game_install_dir:
            return

        updated_config = replace(self.config, game_install_dir=game_install_dir)
        try:
            updated_config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存游戏安装目录失败：{exc}")
            return

        self.config = updated_config
        self._set_ui(gameDir=game_install_dir)
        self.write_log("游戏安装目录已保存。")
        self._sync_pak_button_state()

    def choose_game_dir(self) -> str:
        """Pick the install directory; an empty result means the dialog was cancelled."""
        selected_dir = QFileDialog.getExistingDirectory(
            None,
            "选择包含 DeltaForce 文件夹的安装目录",
            self.config.game_install_dir or str(Path.home()),
        )
        if selected_dir:
            self.save_game_dir(selected_dir)
        return selected_dir

    def set_operation_mode(self, new_mode: str) -> None:
        if new_mode == self.config.operation_mode:
            return
        self.config = replace(self.config, operation_mode=new_mode)
        self._set_ui(operationMode=new_mode)
        try:
            self.config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存运行模式失败：{exc}")
        else:
            mode_name = "半自动模式" if new_mode == "semi_auto" else "全自动模式"
            self.write_log(f"已切换运行模式为：{mode_name}")

    def set_full_auto_loop_count(self, count: int) -> None:
        count = max(0, min(999, int(count)))
        if count == self.config.full_auto_loop_count:
            return
        self.config = replace(self.config, full_auto_loop_count=count)
        self._set_ui(fullAutoLoopCount=count, fullAutoRoundText=self._format_full_auto_round())
        try:
            self.config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存循环次数失败：{exc}")
        else:
            label = "无限循环" if count == 0 else f"{count} 轮"
            self.write_log(f"全自动循环次数已设为：{label}")

    def set_full_auto_claim_mail(self, enabled: bool) -> None:
        if enabled == self.config.full_auto_claim_mail:
            return
        self.config = replace(self.config, full_auto_claim_mail=enabled)
        self._set_ui(fullAutoClaimMail=enabled)
        self._sync_full_auto_step_hints()
        try:
            self.config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存领取邮件设置失败：{exc}")
        else:
            state = "开启（第 2 轮起自动领取）" if enabled else "关闭"
            self.write_log(f"配装前领取邮件：{state}")

    def set_full_auto_safebox_size(self, size: str) -> None:
        if size not in ("default", "4", "6", "9") or size == self.config.full_auto_safebox_size:
            return
        self.config = replace(self.config, full_auto_safebox_size=size)
        self._set_ui(fullAutoSafeboxSize=size)
        self._sync_full_auto_step_hints()
        try:
            self.config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存安全箱设置失败：{exc}")
        else:
            label = "不切换（默认2格）" if size == "default" else f"{size} 格安全箱"
            self.write_log(f"目标安全箱已设为：{label}")

    def set_map(self, map_id: str) -> None:
        if map_id == self.config.map_id or not self._ui_state["mapEnabled"]:
            return
        self.config = replace(self.config, map_id=map_id)
        self._set_ui(mapId=map_id)
        self.workflow.game_navigator.configure_map(self.config)
        self.workflow.progress.reset()
        self.workflow.game_navigator.step_index = 0
        self.reset_all_step_states()
        try:
            self.config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存目标地图失败：{exc}")
        self.write_log(f"目标地图：{self.config.map_name}。请确认对应模板已采集、Pak 文件名正确。")

    def set_fill_teammates(self, checked: bool) -> None:
        self.config = replace(self.config, check_fill_teammates=checked)
        self._set_ui(fillTeammates=checked)
        self.workflow.game_navigator.check_fill_teammates = checked
        self.workflow.game_navigator._fill_teammates_verified = self.workflow.game_navigator._fill_teammates_clicked = False
        try:
            self.config.save_to_file()
        except OSError as exc:
            self.write_log(f"保存补齐队友设置失败：{exc}")

    # ── Template Capture ─────────────────────────────────────────────────────

    def start_template_capture(self, name: str) -> None:
        if self._automation_active():
            self.write_log("请先停止当前任务，再采集模板。")
            return
        self.pending_template_name = name.strip()
        if not self.pending_template_name:
            self.write_log("模板名称不能为空。")
            return

        self.write_log("请框选要保存的画面。")
        self._hide_window()

        self.capture_overlay = TemplateCaptureOverlay()
        self.capture_overlay.selected.connect(self.save_template_from_rect)
        self.capture_overlay.canceled.connect(self.cancel_template_capture)

        QTimer.singleShot(200, self.capture_overlay.begin)

    def cancel_template_capture(self) -> None:
        self._show_window()
        self.write_log("已取消模板采集。")

    def save_template_from_rect(self, rect: QRect) -> None:
        physical_rect = self._to_physical_rect(rect)
        global_top_left = physical_rect.topLeft()
        global_bottom_right = physical_rect.bottomRight()

        try:
            output_path = self.workflow.screenshot.capture_region_to_template(
                name=self.pending_template_name,
                left=global_top_left.x(),
                top=global_top_left.y(),
                right=global_bottom_right.x() + 1,
                bottom=global_bottom_right.y() + 1,
            )
        except Exception as exc:
            self._show_window()
            self.write_log(f"模板保存失败：{exc}")
            self.toast.emit(f"模板保存失败：{exc}", "error")
            return

        self._show_window()
        self.write_log(f"模板已保存：{output_path}")
        self.toast.emit(f"模板已保存：{output_path.name}", "info")

    def _to_physical_rect(self, rect: QRect) -> QRect:
        screen = QApplication.screenAt(rect.center()) or QApplication.primaryScreen()
        if screen is None:
            return rect

        ratio = screen.devicePixelRatio()
        geometry = screen.geometry()
        left = geometry.x() + round((rect.left() - geometry.x()) * ratio)
        top = geometry.y() + round((rect.top() - geometry.y()) * ratio)
        right = geometry.x() + round((rect.right() - geometry.x()) * ratio)
        bottom = geometry.y() + round((rect.bottom() - geometry.y()) * ratio)
        return QRect(QPoint(left, top), QPoint(right, bottom)).normalized()

    # ── Core Workflow Actions ────────────────────────────────────────────────

    @background_action
    def start_card_mail(self, resume=False, *, next_round=False):
        if not resume:
            if not next_round:
                self._full_auto_round = 1
            self._set_ui(fullAutoRoundText=self._format_full_auto_round())
            self.reset_all_step_states()
            if self.config.operation_mode != "semi_auto":
                self.write_log(f"全自动模式：开始 {self._format_full_auto_round()} 流程。")
        self.workflow.progress.enter("launch")
        self._ensure_wegame_bound()
        self._continue_after_navigation = self.is_continuous_mode
        self.workflow.control.paused.clear()
        if not (yield from self._require_pak_targets()):
            return
        game_process = (yield lambda: self.workflow.find_game_process())
        if game_process is not None:
            self.write_log(
                "游戏已运行，正在接管："
                f"{game_process.name} | pid={game_process.process_id}"
            )
            yield from self._begin_navigation(game_process)
            return

        if self.bound_window is None and not self._wegame_process_running():
            self._set_status("请先打开 WeGame，或将右上角的连接状态拖到 WeGame 窗口", "warning")
            self.write_log("游戏未启动，WeGame 未连接。")
            self.write_log("请把右上角的连接状态拖到 WeGame 窗口。")
            return

        self._set_status("正在从 WeGame 启动游戏…", "running")
        self.write_log("正在从 WeGame 启动游戏…")
        try:
            yield partial(self.workflow.progress.run, "launch",
                          partial(self.workflow.wegame.launch, self.bound_window))
        except ControlInterrupted:
            raise
        except Exception as exc:
            self.write_log(f"启动失败：{exc}")
            self._set_status(f"启动失败：{exc}", "failed")
            return

        self._set_running_controls(True)
        self.game_process_deadline = time.monotonic() + self.config.game_process_timeout_seconds
        self.write_log("等待游戏进程…")
        self._set_status("等待游戏启动…", "running")
        self.game_process_timer.start()
        yield from self._check_game_process_tasks()

    def _require_pak_targets(self):
        """Check Pak targets up front: navigation ends by terminating the game."""
        try:
            yield lambda: self.workflow.require_pak_targets(
                self.config.game_install_dir, self.config.active_pak_names)
        except ControlInterrupted:
            raise
        except (OSError, RuntimeError) as exc:
            self.set_step_state("nav_game", "failed", str(exc))
            self.write_log(str(exc))
            return False
        return True

    @background_action
    def check_game_process(self):
        self.workflow.control.paused.clear()
        game_process = (yield lambda: self.workflow.find_game_process())
        if game_process is not None:
            self.game_process_timer.stop()
            self.write_log(
                "已找到三角洲行动游戏进程："
                f"{game_process.name} | pid={game_process.process_id}"
            )
            yield from self._begin_navigation(game_process)
            return

        if time.monotonic() >= self.game_process_deadline:
            self.game_process_timer.stop()
            self._set_running_controls(False)
            message = (
                f"在 {self.config.game_process_timeout_seconds} 秒内未检测到三角洲行动进程。"
            )
            self.write_log(message)
            self.set_step_state("nav_game", "failed", "未检测到游戏进程")
            self._set_status("等待启动超时", "failed")

    @background_action
    def advance_game_navigation(self):
        try:
            event = (yield lambda: self.workflow.advance_game_navigation())
        except TaskPaused:
            self.navigation_timer.stop()
            self.workflow.game_navigator.finished = False
            self.workflow.game_navigator.pause()
            self._set_pause_button_state(True)
            return
        except ControlInterrupted:
            raise
        except Exception as exc:
            self.navigation_timer.stop()
            self._set_running_controls(False)
            self.set_step_state("nav_game", "failed", str(exc))
            self.write_log(f"自动导航失败：{exc}")
            return

        yield from self._advance_game_navigation_result(event)

    def _advance_game_navigation_result(self, event):
        navigator = self.workflow.game_navigator
        step = navigator.current_step
        interval = self.config.navigation_poll_interval_ms
        if not navigator.bound_window or (step and step.key == "select_mode"):
            interval = max(interval, 500)
        elif step and step.action == "detect":
            interval = max(interval, 300)
        if self.navigation_timer.interval() != interval:
            self.navigation_timer.setInterval(interval)
        cur_step_idx = navigator.step_index
        self._update_nav_steps(cur_step_idx, event)
        if step and (event is None or event.status == NavigationStatus.RUNNING):
            self._set_status(f"当前步骤 · {step.name}", "running")
        if event is None:
            return

        self.write_log(event.message)
        if (event.status == NavigationStatus.RUNNING and event.step_completed
                and self._navigation_mode == "step"):
            self.navigation_timer.stop()
            self.workflow.game_navigator.pause()
            self.workflow.control.paused.set()
            self._set_pause_button_state(True)
            self._set_status(f"下一步 · {self._step_name('nav_game')}", "waiting")
            self.write_log("单步完成，按 Ctrl+F12 继续。")
            return
        if event.status == NavigationStatus.PAUSED:
            self.navigation_timer.stop()
            self.workflow.control.paused.set()
            self._set_pause_button_state(is_paused=True)
            self._set_status(event.message, "warning")
            return

        if event.status in (NavigationStatus.COMPLETE, NavigationStatus.FAILED):
            self.navigation_timer.stop()
            self._set_running_controls(False)

            if event.status == NavigationStatus.FAILED:
                self._resume_step = "nav_game"
                self.set_step_state("nav_game", "failed", event.message)
                return

            if event.status == NavigationStatus.COMPLETE:
                self.set_step_state("nav_game", "success")
                if self._navigation_mode == "step":
                    self.write_log("单步检测完成，停在选人界面。")
                    self._offer_continue("exit_game")
                    return
                yield from self._finish_navigation()

    def _finish_navigation(self):
        self.workflow.progress.enter("exit_game")
        process_exited, message = yield lambda: self.workflow.progress.run("exit", self.workflow.kill_game_process)
        self.write_log(message)
        if not process_exited:
            self.set_step_state("nav_game", "failed", message)
            return
        if self._continue_after_navigation:
            yield from self._run_stage_two()
        else:
            self.write_log("阶段完成：游戏导航及退出已完成，停止后续阶段。")
            self._offer_continue("rename_pak")

    def _run_stage_two(self):
        self.set_step_state("rename_pak", "running")
        try:
            messages = yield lambda: self.workflow.rename_pak_files(
                self.config.game_install_dir, self.config.active_pak_names, self.config.active_extra_files)
            for message in messages:
                self.write_log(message)
            yield lambda: self.workflow.require_paks_disabled(
                self.config.game_install_dir, self.config.active_pak_names, blocked_action="后续流程")
        except ControlInterrupted:
            raise
        except (OSError, RuntimeError) as exc:
            self.set_step_state("rename_pak", "failed", str(exc))
            self.write_log(f"屏蔽 Pak 失败：{exc}")
            self._sync_pak_button_state()
            return
        self.set_step_state("rename_pak", "success")
        self._sync_pak_button_state()
        if self.is_continuous_mode and self._ensure_wegame_bound():
            yield from self._run_wegame_post_process_tasks()
        else:
            self._offer_continue("wait_wegame")

    @background_action
    def _run_wegame_post_process(self, start_step: str = "wait_wegame", realign: bool = False):
        if not self._dbg_require_bound():
            return
        self.workflow.control.paused.clear()
        steps = self._wegame_steps()
        order = list(steps)
        requested_index = order.index(start_step) if start_step in steps else 0
        if realign and start_step in ("click_more", "assets_manage", "delete_map"):
            start_step = yield from self._realign_wegame_step(start_step)
        start_index = order.index(start_step) if start_step in steps else 0
        for step_id in order[start_index:]:
            start_msg, action, success_msg, fail_label, delay = steps[step_id]
            if delay:
                yield partial(self.workflow.control.wait, delay)
            succeeded = yield from self._run_debug_step_tasks(
                step_id, start_msg, action, success_msg, fail_label)
            if not succeeded:
                return
            # Steps redone after stepping back do not count as the single step.
            if self.execution_mode == "step" and order.index(step_id) >= requested_index:
                next_index = order.index(step_id) + 1
                self._offer_continue(order[next_index] if next_index < len(order) else "detect_result")
                return
        self._set_status("WeGame 阶段已完成", "success")
        if self.is_continuous_mode:
            yield from self._run_stage_four_tasks()
        else:
            self._offer_continue("detect_result")

    def _realign_wegame_step(self, step: str):
        """After a stop, continue from the step the WeGame screen is actually at."""
        progress = self.workflow.progress
        if step == "delete_map" and "bin" in progress.completed:
            # The delete click was sent; the deletion logic verifies the rest itself.
            return step
        try:
            located = yield partial(self.workflow.wegame.locate, self.bound_window)
        except ControlInterrupted:
            raise
        except Exception as exc:
            self.write_log(f"未能识别 WeGame 当前画面，按原步骤继续：{exc}")
            return step
        if located != step:
            self.write_log(f"从「{self._steps[located]['title']}」继续。")
        elif step != "delete_map":
            # The click may have been sent without taking effect; the screen says it is still due.
            progress.completed.pop("action", None)
        return located

    @background_action
    def _run_stage_four(self, start_step: str = "detect_result", *, manual_start: bool = False):
        self.workflow.control.paused.clear()
        if start_step == "warehouse" and self.config.operation_mode != "semi_auto":
            self.write_log("全自动模式不进入半自动仓库步骤。")
            return
        if start_step in self._full_auto_step_ids and self.config.operation_mode == "semi_auto":
            self.write_log("半自动模式不执行全自动后续步骤。")
            return
        if start_step == "detect_result":
            self.set_step_state("detect_result", "running")
            self.write_log("正在返回烽火大厅…")
            try:
                matched = yield lambda: self.workflow.detect_stage_four_result(
                    self.config.reconnect_notice_template, self.config.game_confirm_template,
                    self.config.reconnect_notice_threshold,
                    self.config.reconnect_notice_timeout_seconds)
            except ControlInterrupted:
                raise
            except Exception as exc:
                self.set_step_state("detect_result", "failed", str(exc))
                self.write_log(f"第四阶段进入大厅失败：{exc}；未执行 Pak 恢复或地图下载。")
                return
            self.set_step_state("detect_result", "success" if matched else "failed", "" if matched else "结果未确认")
            self._set_status("已返回烽火大厅" if matched else "结果未确认，未恢复 Pak",
                             "success" if matched else "failed")
            if not matched:
                return
            if self.execution_mode == "step":
                self._offer_continue("restore_pak")
                return
        if start_step in ("detect_result", "restore_pak"):
            self.set_step_state("restore_pak", "running")
            try:
                yield lambda: self.workflow.restore_stage_four_paks(
                    self.config.game_install_dir, self.config.active_pak_names, self.config.active_extra_files)
            except ControlInterrupted:
                raise
            except Exception as exc:
                self.set_step_state("restore_pak", "failed", str(exc))
                self.write_log(f"第四阶段地图恢复失败：{exc}")
                return
            self._sync_pak_button_state(keep_progress=True)
            self.set_step_state("restore_pak", "success")
            self.write_log("第四阶段：Pak 已恢复，接下来可发送地图恢复请求。")
            if self.execution_mode == "step":
                self._offer_continue("redownload_map")
                return
        if start_step in self._stage_four_common_ids:
            downloaded = yield from self._run_stage_four_redownload_tasks()
            if not downloaded:
                return
            if self.execution_mode == "step" and (self.config.operation_mode == "semi_auto" or FULL_AUTO_READY):
                next_step = "warehouse" if self.config.operation_mode == "semi_auto" else self._full_auto_step_ids[0]
                self._offer_continue(next_step)
                return
        if self.config.operation_mode != "semi_auto":
            if not FULL_AUTO_READY:
                self._set_status("已发起地图下载，后续步骤暂未开放", "idle")
                self.write_log("全自动阶段五、六尚未开放，已停止执行。")
                return
            full_auto_start = start_step if start_step in self._full_auto_step_ids else self._full_auto_step_ids[0]
            yield from self._run_full_auto_tasks(
                start_step=full_auto_start,
                manual_start=manual_start and start_step in self._full_auto_step_ids,
            )
            return
        self.set_step_state("warehouse", "running")
        self.write_log("正在进入仓库…")
        try:
            yield lambda: self.workflow.enter_stage_four_warehouse(
                self.config.warehouse_notice_template, self.config.game_confirm_template,
                self.config.warehouse_notice_threshold, self.config.navigation_step_timeout_seconds)
        except ControlInterrupted:
            raise
        except Exception as exc:
            self.set_step_state("warehouse", "failed", str(exc))
            self.write_log(f"第四阶段仓库确认失败：{exc}")
            return
        self.set_step_state("warehouse", "success")
        self._set_status("已进入仓库，请手动配装", "success")
        self.write_log("已进入仓库。请手动配装，等地图恢复后切到全面战场重连。")

    def _full_auto_steps(self):
        """Action definitions for full-auto steps after redownload_map."""
        wf, cfg = self.workflow, self.config
        return {
            "claim_mail": (
                "阶段五第 1 步：领取邮件中的金胸挂/红包...",
                partial(wf.claim_full_auto_mail, cfg),
                "邮件物品领取完成。",
                "领取邮件",
            ),
            "select_safebox": (
                f"阶段五第 2 步：切换为 {cfg.full_auto_safebox_size} 格安全箱...",
                partial(wf.select_full_auto_safebox, cfg),
                "安全箱切换完成。",
                "切换安全箱",
            ),
            "custom_loadout": (
                "阶段五第 3 步：执行自定义配装...",
                partial(wf.apply_full_auto_loadout, cfg),
                "自定义配装完成。",
                "自定义配装",
            ),
            "wait_map_recovery": (
                "阶段六第 1 步：等待目标地图恢复完成...",
                partial(wf.wait_full_auto_map_recovery, cfg),
                "目标地图已恢复完成。",
                "等待地图恢复",
            ),
            "switch_mode_reconnect": (
                "阶段六第 2 步：切换模式并重连对局...",
                partial(wf.switch_full_auto_mode_and_reconnect, cfg),
                "已切换模式并触发重连。",
                "切换模式重连",
            ),
            "suicide_exit": (
                "阶段六第 3 步：进入对局后执行自杀并退出...",
                partial(wf.full_auto_suicide_and_exit, cfg),
                "已退出对局并返回大厅。",
                "游戏内自杀并退出",
            ),
        }

    def _run_full_auto_tasks(self, start_step: str = "claim_mail", *, manual_start: bool = False):
        actions = self._full_auto_steps()
        step_ids = self._full_auto_step_ids
        start_index = step_ids.index(start_step)
        for index in range(start_index, len(step_ids)):
            step_id = step_ids[index]
            is_manual_target = manual_start and index == start_index
            if step_id == "loop_stage_one":
                self.set_step_state("loop_stage_one", "running")
                limit = self.config.full_auto_loop_count
                if limit > 0 and self._full_auto_round >= limit:
                    self.set_step_state("loop_stage_one", "success")
                    self._set_status("全自动已完成", "success")
                    self.write_log(f"全自动模式：已完成设定的 {limit} 轮循环，流程结束。")
                    return
                self._full_auto_round += 1
                self._set_ui(fullAutoRoundText=self._format_full_auto_round())
                self.write_log(f"阶段六第 4 步：本轮完成，准备进入 {self._format_full_auto_round()} 第一阶段...")
                self.set_step_state("loop_stage_one", "success")
                if not self.is_continuous_mode:
                    self._offer_continue("next_round")
                    return
                yield from self.start_card_mail.__wrapped__(self, resume=False, next_round=True)
                return
            if not is_manual_target:
                if step_id == "claim_mail":
                    if not self.config.full_auto_claim_mail:
                        self.set_step_state("claim_mail", "skipped")
                        self.write_log("未开启“第 2 轮起领取邮件”，跳过领取邮件步骤。")
                        continue
                    if self._full_auto_round < 2:
                        self.set_step_state("claim_mail", "skipped")
                        self.write_log("当前为第 1 轮，跳过领取邮件步骤（第 2 轮起自动执行）。")
                        continue
                elif step_id == "select_safebox" and self.config.full_auto_safebox_size == "default":
                    self.set_step_state("select_safebox", "skipped")
                    self.write_log("安全箱设为“不切换”，跳过切换安全箱步骤。")
                    continue
            start_msg, action_fn, success_msg, fail_label = actions[step_id]
            self.set_step_state(step_id, "running")
            self.write_log(start_msg)
            try:
                yield partial(self.workflow.progress.run, "action", action_fn)
            except ControlInterrupted:
                raise
            except Exception as exc:
                self.set_step_state(step_id, "failed", str(exc))
                self.write_log(f"{fail_label}失败：{exc}")
                return
            self.set_step_state(step_id, "success")
            self.write_log(success_msg)
            if self.execution_mode == "step" and index + 1 < len(step_ids):
                self._offer_continue(step_ids[index + 1])
                return

    def _run_stage_four_redownload_tasks(self):
        self.set_step_state("redownload_map", "running")
        self.write_log(f"正在恢复{self.config.map_name}…")
        try:
            yield lambda: self.workflow.redownload_stage_four_map(
                self.config.map_template(self.config.redownload_map_choice_template), self.config.map_template(self.config.redownload_map_panel_template),
                self.config.template_match_threshold,
                self.config.navigation_step_timeout_seconds)
        except ControlInterrupted:
            raise
        except Exception as exc:
            self.set_step_state("redownload_map", "failed", str(exc))
            self.write_log(f"第四阶段地图下载请求失败：{exc}；Pak 已经恢复。")
            return False
        self.set_step_state("redownload_map", "success")
        self._set_status("地图恢复请求已发送", "success")
        return True


    # ── Debug & Step Status Management ───────────────────────────────────────

    def set_step_state(self, step_id: str, state: str, detail: str = "", *, checkpoint=None) -> None:
        if state == "running" and step_id != "open_paks":
            self.workflow.progress.enter(checkpoint or step_id)
        info = self._steps.get(step_id)
        title = info["title"] if info else step_id
        if info:
            info["state"] = state
        self._publish_steps()
        if state == "skipped":
            return
        prefix = {"running": "进行中", "success": "已完成", "failed": "失败"}
        text = f"{prefix[state]}：{title}" if state in prefix else "准备就绪"
        self._set_status(detail or text, state if state in prefix else "idle")

    def _update_nav_steps(self, active_index: int, event=None) -> None:
        """Only check off actions we observed, including the final operator screen."""
        finished = event is not None and event.status == NavigationStatus.COMPLETE
        if finished:
            active_index = len(self._nav_states) - 1
        elif event and event.step_completed:
            self._nav_states[active_index - 1] = "success"
        for index, state in enumerate(self._nav_states):
            if index < active_index:
                self._nav_states[index] = "success" if state == "success" else "skipped"
            elif index == active_index:
                self._nav_states[index] = "success" if finished else "running"
            else:
                self._nav_states[index] = "idle"
        self._publish_steps()

    def reset_all_step_states(self) -> None:
        """Reset all steps and stage markers to idle."""
        self._resume_step = None
        self._set_ui(mapEnabled=not self._automation_active(),
                     continueEnabled=self.workflow.is_navigation_paused)
        self._build_steps()
        self._set_status("准备就绪", "idle")
        self._sync_pak_button_state()

    @property
    def execution_mode(self) -> str:
        return self._execution_mode

    @property
    def is_continuous_mode(self) -> bool:
        """Return True if continuous step execution mode is enabled."""
        return self.execution_mode == "continuous"

    def set_execution_mode(self, mode: str) -> None:
        """Switch between single-step, stage and continuous execution."""
        labels = {"step": "单步", "stage": "阶段", "continuous": "连续"}
        if mode == self._execution_mode or mode not in labels:
            return
        self._execution_mode = mode
        self._set_ui(executionMode=mode)
        self._navigation_mode = mode
        self._continue_after_navigation = self.is_continuous_mode
        self.write_log(f"已切换到{labels[mode]}模式")

    def _dbg_require_bound(self) -> bool:
        """Return True if WeGame window is bound; log an error otherwise."""
        if not self._ensure_wegame_bound():
            self._set_status("请先连接 WeGame", "warning")
            self.write_log("请先连接 WeGame。")
            return False
        return True

    def _resume_in_game(self):
        """Resume game navigation and auto-align with the current game screen."""
        self.workflow.control.paused.clear()
        if not (yield from self._require_pak_targets()):
            return
        game_process = (yield lambda: self.workflow.find_game_process())
        if game_process is None:
            self.write_log("请先启动游戏。")
            self.set_step_state("nav_game", "failed", "未检测到游戏进程")
            return

        self._continue_after_navigation = self.is_continuous_mode
        self.write_log(
            f"检测到游戏进程 {game_process.name} | pid={game_process.process_id}，正在识别当前画面…"
        )
        navigator = self.workflow.game_navigator
        initial_step = navigator.step_index if navigator.process_id == game_process.process_id else 0
        yield from self._begin_navigation(game_process, initial_step)

    @background_action
    def _on_step_pill_clicked(self, step_index: int):
        """Directly jump to and execute the selected navigation step."""
        self.workflow.control.paused.clear()
        if not (yield from self._require_pak_targets()):
            return
        game_process = (yield lambda: self.workflow.find_game_process())
        if game_process is None:
            self.write_log("请先启动游戏，再选择步骤。")
            return

        target_step = self.workflow.game_navigator.steps[step_index]
        self.write_log(
            f"跳到第 {step_index + 1} 步 · {target_step.name}"
        )
        self._continue_after_navigation = self.is_continuous_mode

        yield from self._begin_navigation(game_process, step_index, jump=True)

    def _begin_navigation(self, game_process, initial_step=0, jump=False):
        self._navigation_mode = self.execution_mode
        self._continue_after_navigation = self.is_continuous_mode
        wf = self.workflow
        wf._game_process = game_process
        navigator = wf.game_navigator
        if jump and navigator.process_id == game_process.process_id and navigator.bound_window:
            action = partial(wf.jump_to_navigation_step, initial_step)
        else:
            action = partial(wf.start_game_navigation, game_process, initial_step=initial_step, auto_align=not jump)
        self._set_running_controls(True)
        self.set_step_state("nav_game", "running")
        self._update_nav_steps(initial_step)
        event = yield action
        self.write_log(event.message)
        self.navigation_timer.start()
        yield from self._advance_game_navigation_tasks()

    def _sync_pak_button_state(self, *, keep_progress=False) -> None:
        disabled = self.workflow.get_pak_status(
            self.config.game_install_dir, self.config.active_pak_names) == "disabled"
        info = self._steps["rename_pak"]
        info["title"] = "恢复 Pak" if disabled else "屏蔽 Pak"
        info["tooltip"] = ("点击移除 .disabled 后缀，恢复为正常 .pak 文件" if disabled
                           else "点击重命名为 .disabled 以屏蔽加载，再点一次可恢复")
        if not keep_progress and info["state"] not in ("running", "failed"):
            info["state"] = "success" if disabled else "idle"
        self._publish_steps()


    @background_action
    def _dbg_rename_pak(self):
        self.workflow.control.paused.clear()
        if not self.config.game_install_dir:
            self.write_log("请先在设置中选择游戏目录。")
            self.set_step_state("rename_pak", "failed", "未配置游戏安装目录")
            return

        self.set_step_state("rename_pak", "running", checkpoint="toggle_pak")
        try:
            progress = self.workflow.progress
            target = progress.run("target", lambda: "restore" if self.workflow.get_pak_status(
                self.config.game_install_dir, self.config.active_pak_names) == "disabled" else "disable")
            action = "restored" if target == "restore" else "disabled"
            operation = self.workflow.restore_pak_files if target == "restore" else self.workflow.rename_pak_files
            results = yield lambda: operation(self.config.game_install_dir, self.config.active_pak_names,
                                              self.config.active_extra_files)
            for msg in results:
                self.write_log(f"  └─ {msg}")
            if action == "disabled":
                yield lambda: self.workflow.require_paks_disabled(
                    self.config.game_install_dir, self.config.active_pak_names, blocked_action="后续流程")
                self.set_step_state("rename_pak", "success")
                self.write_log("已屏蔽 Pak，再点一次可恢复。")
                if self.is_continuous_mode:
                    self.write_log("正在切回 WeGame…")
                    if self._ensure_wegame_bound():
                        yield from self._run_wegame_post_process_tasks()
                    else:
                        self.write_log("未绑定 WeGame 窗口，无法继续执行阶段 3。")
                else:
                    self._offer_continue("wait_wegame")
            else:
                self.set_step_state("rename_pak", "idle")
                self._set_status("已完成：恢复 Pak", "success")
                self.write_log("已恢复 Pak，再点一次可屏蔽。")
                if self.is_continuous_mode:
                    self.write_log("连续模式：已恢复 Pak（未屏蔽），停止后续 WeGame 删包流程。")

            self._sync_pak_button_state()
        except ControlInterrupted:
            raise
        except Exception as exc:
            self.set_step_state("rename_pak", "failed", str(exc))
            self.write_log(f"操作 pak 文件失败：{exc}")
            self._sync_pak_button_state()

    def _dbg_open_paks(self) -> None:
        if not self.config.game_install_dir:
            self.write_log("请先在设置中选择游戏目录。")
            self.set_step_state("open_paks", "failed", "未配置游戏安装目录")
            return
        paks_path = Workflow.get_paks_dir(self.config.game_install_dir)
        self.set_step_state("open_paks", "running")
        try:
            subprocess.Popen(["explorer", str(paks_path)])
            self.set_step_state("open_paks", "success")
            self.write_log(f"已打开 Paks 目录：{paks_path}")
        except OSError as exc:
            self.set_step_state("open_paks", "failed", str(exc))
            self.write_log(f"打开 Paks 目录失败：{exc}")

    _run_debug_step_tasks = _run_debug_step.__wrapped__
    _advance_game_navigation_tasks = advance_game_navigation.__wrapped__
    _check_game_process_tasks = check_game_process.__wrapped__
    _run_wegame_post_process_tasks = _run_wegame_post_process.__wrapped__
    _run_stage_four_tasks = _run_stage_four.__wrapped__
