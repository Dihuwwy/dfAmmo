from __future__ import annotations

from pathlib import Path

import win32api
import win32con
import win32gui

from PySide6.QtCore import QObject, QRect, QSettings, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QCursor, QFont, QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, QQmlPropertyMap
from PySide6.QtQuickControls2 import QQuickStyle

from scripts.config import APP_ICON_PATH, AppConfig
from scripts.dpi import physical_coordinates
from scripts.element_locator import ElementLocator
from scripts.gui_actions import ActionsMixin
from scripts.template_capture import TemplateCaptureOverlay
from scripts.window_binding import BoundWindow
from scripts.workflow import Workflow
from scripts.task_runner import TaskRunner
from scripts.update_ui import UpdateMixin


QML_DIR = Path(__file__).resolve().parent / "qml"


def _first_installed(families: tuple[str, ...]) -> str:
    installed = set(QFontDatabase.families())
    return next((family for family in families if family in installed), families[-1])


class MainController(ActionsMixin, UpdateMixin, QObject):
    """Owns the workflows and publishes view state to the Qt Quick window.

    QML reads the `ui` property map and calls the slots below; it never
    reaches into the workflow, and the workflow never touches QML items.
    """

    logAppended = Signal(str)
    logReset = Signal(str)
    lobbyDetected = Signal(bool)
    toast = Signal(str, str)

    def __init__(self, config: AppConfig | None = None) -> None:
        super().__init__()
        self.config = config or AppConfig.load_from_file()
        self.workflow = Workflow(
            game_process_names=self.config.game_process_names,
            template_threshold=self.config.template_match_threshold,
            navigation_step_timeout_seconds=self.config.navigation_step_timeout_seconds,
            game_window_timeout_seconds=self.config.game_window_timeout_seconds,
        )
        self.bound_window: BoundWindow | None = None
        self.workflow.game_navigator.configure_map(self.config)
        self.capture_overlay: TemplateCaptureOverlay | None = None
        self.pending_template_name = ""
        self.game_process_deadline = 0.0
        self._execution_mode = "continuous"
        self._navigation_mode = "continuous"
        self._continue_after_navigation = True
        self._resume_step = None
        self._full_auto_round = 1
        self._binding = False
        self._closed = False
        self._close_pending = False
        self._log_buffer: list[tuple[str, str]] = []
        self._log_lines: list[tuple[str, str]] = []
        self._ui_state: dict = {}
        self.ui = QQmlPropertyMap(self)

        self.task_runner = TaskRunner(self.workflow.control, self)
        self.task_runner.progress.connect(self.write_log)
        self.workflow.report_progress = self.task_runner.progress.emit
        self.task_runner.busy_changed.connect(self._on_worker_busy_changed)
        self.task_runner.failed.connect(self._on_worker_failed)

        self.wegame_timer = QTimer(self)
        self._preview_locator = ElementLocator()
        self.lobbyDetected.connect(self._preview_lobby)
        self.wegame_timer.timeout.connect(self._poll_wegame)
        self.game_process_timer = QTimer(self)
        self.game_process_timer.setInterval(self.config.game_process_poll_interval_ms)
        self.game_process_timer.timeout.connect(self.check_game_process)

        self.navigation_timer = QTimer(self)
        self.navigation_timer.setInterval(self.config.navigation_poll_interval_ms)
        self.navigation_timer.timeout.connect(self.advance_game_navigation)

        self._log_flush_timer = QTimer(self)
        self._log_flush_timer.setInterval(150)
        self._log_flush_timer.timeout.connect(self._flush_log_buffer)
        self._log_flush_timer.start()

        self._hotkey_down = False
        # RegisterHotKey is disabled; polling observes keys without reserving them.
        self.hotkey_timer = QTimer(self)
        self.hotkey_timer.setInterval(60)
        self.hotkey_timer.timeout.connect(self._check_hotkey)
        self.hotkey_timer.start()

        hints = QGuiApplication.styleHints()
        self._apply_color_scheme(hints.colorScheme())
        hints.colorSchemeChanged.connect(self._apply_color_scheme)
        self._init_state()
        self._init_updates()
        self._load_window()
        self._restore_geometry()
        if self.config.save_error:
            self.write_log(self.config.save_error)
        self.wegame_timer.start(1500)
        if not self._ensure_wegame_bound():
            self.write_log("等待 WeGame 窗口出现后自动连接，也可拖动右上角的连接状态手动绑定。")

    def _poll_wegame(self) -> None:
        if not self._binding and not self._close_pending:
            self._ensure_wegame_bound()
            if self._can_preview_lobby() and self.window.isExposed():
                self.task_runner.executor.submit(self._detect_lobby)

    def _can_preview_lobby(self):
        return (not self._closed and not self._automation_active() and not self._resume_step
                and self._steps["nav_game"]["state"] == "idle"
                and all(state in ("idle", "skipped") for state in self._nav_states))

    def _detect_lobby(self):
        wf = self.workflow
        try:
            game = wf.find_game_process()
            window = game and wf.window_binder.bind_by_process_id(game.process_id)
            visible = bool(window and not win32gui.IsIconic(window.handle) and self._preview_locator.lobby_visible(
                window, wf.game_navigator.template_dir / "df_map_choose.png"))
        except (OSError, win32gui.error):
            return
        self.lobbyDetected.emit(visible)

    def _preview_lobby(self, visible):
        if not self._can_preview_lobby():
            return
        start = self.workflow.game_navigator.step_index_of("open_map") if visible else 0
        states = ["skipped" if i < start else "idle" for i in range(len(self._nav_states))]
        if states != self._nav_states:
            self._nav_states = states
            self._publish_steps()

    # ── View Setup ───────────────────────────────────────────────────────────

    def _apply_color_scheme(self, scheme) -> None:
        self._set_ui(darkMode=scheme == Qt.ColorScheme.Dark)
        if self._log_lines:
            self.logReset.emit(self._log_html(self._log_lines))

    def _init_state(self) -> None:
        """Publish every key the view binds to before QML is loaded."""
        ui_font = _first_installed(("HarmonyOS Sans SC", "Microsoft YaHei UI", "Segoe UI"))
        # Latin from a monospace face, Chinese from the interface font rather than a serif fallback.
        log_font = QFont()
        log_font.setFamilies([_first_installed(("JetBrains Mono", "Cascadia Mono", "Cascadia Code", "Consolas")), ui_font])
        log_font.setPixelSize(12)
        self._set_ui(
            windowTitle=self.config.window_title,
            uiFont=ui_font,
            logFont=log_font,
            iconFont=_first_installed(("Segoe Fluent Icons", "Segoe MDL2 Assets")),
            connected=False,
            connTitle="未绑定窗口",
            connSubtitle="",
            connTooltip="",
            gameDir=self.config.game_install_dir,
            operationMode=self.config.operation_mode,
            fullAutoLoopCount=self.config.full_auto_loop_count,
            fullAutoClaimMail=self.config.full_auto_claim_mail,
            fullAutoSafeboxSize=self.config.full_auto_safebox_size,
            fullAutoRoundText=self._format_full_auto_round(),
            mapId=self.config.map_id,
            fillTeammates=self.config.check_fill_teammates,
            executionMode=self._execution_mode,
            startEnabled=True,
            continueEnabled=False,
            paused=False,
            stopEnabled=False,
            mapEnabled=True,
            controlsLocked=False,
        )
        self._set_status("准备就绪", "idle")
        self._build_steps()
        self._sync_pak_button_state()

    def _load_window(self) -> None:
        QQuickStyle.setStyle("Basic")
        self.engine = QQmlApplicationEngine(self)
        errors: list[str] = []
        self.engine.warnings.connect(lambda warnings: errors.extend(item.toString() for item in warnings))
        self.engine.addImportPath(str(QML_DIR))
        context = self.engine.rootContext()
        context.setContextProperty("backend", self)
        context.setContextProperty("ui", self.ui)
        self.engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        if not self.engine.rootObjects():
            raise RuntimeError("界面加载失败：\n" + "\n".join(errors or [str(QML_DIR / "Main.qml")]))
        self.window = self.engine.rootObjects()[0]
        self.window.setIcon(QIcon(str(APP_ICON_PATH)))

    def _restore_geometry(self) -> None:
        saved = QSettings("dfAmmo", "Assistant").value("quick/geometry")
        if isinstance(saved, QRect) and any(
                screen.availableGeometry().intersects(saved) for screen in QGuiApplication.screens()):
            self.window.setGeometry(saved)
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        width = max(self.window.minimumWidth(), min(self.window.width(), int(available.width() * 0.9)))
        height = max(self.window.minimumHeight(), min(self.window.height(), int(available.height() * 0.9)))
        self.window.setGeometry(available.x() + (available.width() - width) // 2,
                                available.y() + (available.height() - height) // 2, width, height)

    # ── Window ───────────────────────────────────────────────────────────────

    def show(self) -> None:
        self.window.show()

    def _show_window(self) -> None:
        self.window.show()

    def _hide_window(self) -> None:
        self.window.hide()

    def _window_handle(self) -> int:
        return int(self.window.winId())

    def _bring_to_front(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.requestActivate()
        try:
            win32gui.SetForegroundWindow(self._window_handle())
        except Exception:
            pass

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._shutdown_updates()
        for timer in (self.wegame_timer, self.game_process_timer, self.navigation_timer, self.hotkey_timer, self._log_flush_timer):
            timer.stop()
        self.task_runner.shutdown()
        self.workflow.cancel_game_navigation()

    @Slot(result=bool)
    def windowClosing(self) -> bool:
        if self.task_runner.busy:
            if not self._close_pending:
                self._close_pending = True
                self.game_process_timer.stop()
                self.navigation_timer.stop()
                self.hotkey_timer.stop()
                self.window.contentItem().setEnabled(False)
                self.write_log("正在停止当前任务，操作结束后将关闭窗口。")
                self.task_runner.cancel()
            return False

        if not self._closed:
            QSettings("dfAmmo", "Assistant").setValue("quick/geometry", self.window.geometry())
        self.shutdown()
        QGuiApplication.quit()
        return True

    # ── Worker and Hotkeys ───────────────────────────────────────────────────

    def _on_worker_busy_changed(self, busy: bool) -> None:
        if self._close_pending:
            if not busy and not self._closed:
                QTimer.singleShot(0, self.window.close)
            return

        running = self.navigation_timer.isActive() or self.game_process_timer.isActive()
        paused = self.workflow.is_navigation_paused
        self._set_ui(
            mapEnabled=not (busy or running or paused or bool(self._resume_step)),
            startEnabled=not (busy or running or paused),
            stopEnabled=busy or running or paused,
            continueEnabled=not busy and not running and (paused or self._resume_step is not None),
        )

    def _on_worker_failed(self, message: str) -> None:
        self.game_process_timer.stop()
        self.navigation_timer.stop()
        self.workflow.cancel_game_navigation()
        self._set_running_controls(False)
        self._set_status(f"后台任务失败：{message}", "failed")
        self.write_log(f"后台任务失败：{message}")

    def _check_hotkey(self) -> None:
        f12 = bool(win32api.GetAsyncKeyState(win32con.VK_F12) & 0x8000)
        shift = bool(win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000)
        ctrl = bool(win32api.GetAsyncKeyState(win32con.VK_CONTROL) & 0x8000)
        down = f12 and (shift or ctrl)
        if down and not self._hotkey_down:
            self.emergency_stop() if shift else self.continue_navigation()
        self._hotkey_down = down

    # ── Slots called from QML ────────────────────────────────────────────────

    @Slot()
    def startCardMail(self) -> None:
        self.start_card_mail()

    @Slot()
    def continueNavigation(self) -> None:
        self.continue_navigation()

    @Slot()
    def emergencyStop(self) -> None:
        self.emergency_stop()

    @Slot()
    def resetStates(self) -> None:
        if self.task_runner.busy or self.navigation_timer.isActive() or self.game_process_timer.isActive():
            self.write_log("任务正在执行，请先停止再重置。")
            return
        self.workflow.game_navigator.reset()
        self.workflow.progress.reset()
        self.workflow.control.paused.clear()
        self._continue_after_navigation = False
        self._set_pause_button_state(False)
        self.reset_all_step_states()
        self._on_worker_busy_changed(False)

    @Slot(int)
    def jumpToStep(self, index: int) -> None:
        self._on_step_pill_clicked(index)

    @Slot(str)
    def runStep(self, step_id: str) -> None:
        self.run_step(step_id)

    @Slot()
    def beginBind(self) -> None:
        self._binding = True
        QGuiApplication.setOverrideCursor(QCursor(Qt.CursorShape.CrossCursor))

    @Slot()
    def endBind(self) -> None:
        if not self._binding:
            return
        self.cancelBind()
        # Qt reports logical pixels on a scaled desktop; binding needs the
        # same physical coordinates as the later screenshots and clicks.
        with physical_coordinates():
            x, y = win32api.GetCursorPos()
        self.bind_window_at(x, y)

    @Slot()
    def cancelBind(self) -> None:
        if self._binding:
            self._binding = False
            QGuiApplication.restoreOverrideCursor()

    @Slot(str)
    def setGameDir(self, path: str) -> None:
        self.save_game_dir(path)

    @Slot(result=str)
    def chooseGameDir(self) -> str:
        return self.choose_game_dir()

    @Slot(str)
    def setOperationMode(self, mode: str) -> None:
        self.set_operation_mode(mode)

    @Slot(int)
    def setFullAutoLoopCount(self, count: int) -> None:
        self.set_full_auto_loop_count(count)

    @Slot(bool)
    def setFullAutoClaimMail(self, enabled: bool) -> None:
        self.set_full_auto_claim_mail(enabled)

    @Slot(str)
    def setFullAutoSafeboxSize(self, size: str) -> None:
        self.set_full_auto_safebox_size(size)

    @Slot(str)
    def setMapId(self, map_id: str) -> None:
        self.set_map(map_id)

    @Slot(bool)
    def setFillTeammates(self, checked: bool) -> None:
        self.set_fill_teammates(checked)

    @Slot(str)
    def setExecutionMode(self, mode: str) -> None:
        self.set_execution_mode(mode)

    @Slot(str)
    def startTemplateCapture(self, name: str) -> None:
        self.start_template_capture(name)

    @Slot()
    def copyLog(self) -> None:
        self.copy_log()

    @Slot()
    def clearLog(self) -> None:
        self.clear_log()

    @Slot()
    def checkUpdates(self) -> None:
        self.check_updates()

    @Slot()
    def installUpdate(self) -> None:
        self.install_update()

    @Slot()
    def cancelUpdate(self) -> None:
        self.cancel_update()

    @Slot(str)
    def setUpdateChannel(self, channel: str) -> None:
        self._save_update_setting("update_channel", channel)

    @Slot(bool)
    def setCheckOnStartup(self, checked: bool) -> None:
        self._save_update_setting("check_updates_on_startup", checked)

    @Slot(bool)
    def setAutoUpdate(self, checked: bool) -> None:
        self._save_update_setting("auto_update", checked)
