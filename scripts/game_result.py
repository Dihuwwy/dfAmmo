from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import win32con
import win32gui

from scripts.game_navigation import step_by_key
from scripts.element_locator import ElementPosition
from scripts.window_binding import BoundWindow

# Windows closing mid-call, a refused foreground, or a screen that cannot be captured.
TRANSIENT_ERRORS = (OSError, RuntimeError, win32gui.error)


def notice_confirmation_region(notice, window):
    left = max(window.left, notice.x - notice.width // 2)
    top = notice.y - notice.height // 2 + notice.height
    return BoundWindow(0, left=left, top=top,
                       right=min(window.right, left + notice.width),
                       bottom=min(window.bottom, top + notice.height * 5))


def _active_game_window(workflow):
    """Return the game window, bringing it back if a long wait cost it the foreground."""
    process = workflow.find_game_process()
    window = workflow.window_binder.bind_by_process_id(process.process_id) if process else None
    if window is not None and not workflow.clicker.foreground_belongs_to(window.handle):
        window = workflow.window_binder.activate(window)
        workflow.control.wait(0.15)
    return window


def _wait_for_game_window(workflow, timeout, action):
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        workflow.control.check()
        try:
            window = _active_game_window(workflow)
            if window is not None:
                return window
        except TRANSIENT_ERRORS as exc:
            last_error = str(exc)
        workflow.control.wait(min(0.7, max(0, deadline - time.monotonic())))
    raise RuntimeError(f"第四阶段未能取得游戏窗口，未发送{action}。{last_error}")


def _screen_shows(workflow, paths, threshold):
    """Look at the game once: the name of the first template on screen, or None."""
    try:
        window = _active_game_window(workflow)
        if window is None:
            return None
        source = workflow.locator.grab_window_bgr(window)
    except TRANSIENT_ERRORS:
        return None
    for path in paths:
        if path.is_file() and workflow.locator.match_in_source(source, path, window, threshold).matched:
            return path.name
    return None


def _find_green_button(source, window):
    """Locate a Delta Force dialog primary button by its bright-green rectangular border.

    Button labels vary ('确定', '仍要继续', ...), so template matching the text misses them.
    All primary confirm buttons share the green border frame with a ~5:1 aspect ratio.
    Sizes are derived relative to the captured frame, independent of resolution or DPI.
    """
    import cv2
    import numpy as np

    height, width = source.shape[:2]
    hsv = cv2.cvtColor(source, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([65, 150, 85]), np.array([92, 255, 255]))
    k = max(9, int(width * 0.006))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, k), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((max(3, k // 2), 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    candidates = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        ratio = bw / max(1, bh)
        if not (width * 0.09 <= bw <= width * 0.36 and height * 0.022 <= bh <= height * 0.08):
            continue
        if not (2.5 <= ratio <= 7.5):
            continue
        # Prefer buttons in the lower half (confirm dialog buttons sit near the bottom).
        cy_rel = (y + bh / 2) / height
        score = cy_rel - abs(ratio - 5.0) * 0.05
        candidates.append((score, ElementPosition(width=x + bw // 2, height=bh,
                                                  x=window.left + x + bw // 2, y=window.top + y + bh // 2)))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _forget(progress, *names):
    """Drop checkpoints, including per-key ones, so their inputs are sent again."""
    for key in list(progress.completed):
        if key in names or (isinstance(key, tuple) and key[0] in names):
            del progress.completed[key]


def _mark_keys_sent(progress, name, sequence):
    for index, (_, repeat) in enumerate(sequence):
        for number in range(repeat):
            progress.completed[(name, index, number)] = None


def wait_for_reconnect_notice(workflow, template_path: Path, confirm_path: Path,
                             threshold: float, timeout: float) -> bool:
    """Recognize the notice, then click its associated confirmation command."""
    for path in (template_path, confirm_path):
        if not path.is_file():
            raise FileNotFoundError(f"缺少第四阶段识别模板：{path.name}")
    deadline = time.monotonic() + timeout
    best_confidence = 0.0
    active_handle = None
    while time.monotonic() < deadline:
        workflow.control.check()
        try:
            window = _active_game_window(workflow)
            if window is not None:
                if window.handle != active_handle:
                    active_handle = window.handle
                    workflow.report_progress(f"第四阶段已绑定游戏窗口：handle={window.handle}")
                result = workflow.locator.match_by_image(template_path, window, threshold)
                best_confidence = max(best_confidence, result.position.confidence)
                confirmation = None
                if result.matched:
                    region = notice_confirmation_region(result.position, window)
                    if region.right > region.left and region.bottom > region.top:
                        confirmation = workflow.locator.match_by_image(confirm_path, region, threshold)
                if confirmation is not None and confirmation.matched:
                    workflow.control.check()
                    workflow.clicker.click(replace(confirmation.position, width=0, height=0), window.handle)
                    workflow.report_progress(
                        f"已识别成功大退标志：存在未下载的资源，无法重连入局。"
                        f"相似度={result.position.confidence:.3f}；"
                        f"已点击确认：x={confirmation.position.x}, y={confirmation.position.y}"
                    )
                    return True
        except TRANSIENT_ERRORS as exc:
            active_handle = None
            workflow.report_progress(f"第四阶段等待游戏窗口就绪：{exc}")
        workflow.control.wait(min(0.7, max(0, deadline - time.monotonic())))
    workflow.report_progress(
        f"第四阶段识别或确认按钮等待超时（{timeout:g}秒），结果未确认，未据此判定死亡；"
        f"最高相似度={best_confidence:.3f}"
    )
    return False


def _wait_for_game_ui(workflow, template_paths, threshold, timeout):
    """Wait for a known screen without sending recovery keys."""
    paths = [path for path in template_paths if path.is_file()]
    if not paths:
        raise FileNotFoundError("缺少第四阶段界面模板：" + ", ".join(p.name for p in template_paths))
    deadline = time.monotonic() + timeout
    best_confidence = 0.0
    last_error = ""
    while time.monotonic() < deadline:
        workflow.control.check()
        try:
            window = _active_game_window(workflow)
            if window is not None:
                source = workflow.locator.grab_window_bgr(window)
                for path in paths:
                    result = workflow.locator.match_in_source(source, path, window, threshold)
                    best_confidence = max(best_confidence, result.position.confidence)
                    if result.matched:
                        return window, result.position, path.name
        except TRANSIENT_ERRORS as exc:
            last_error = str(exc)
        workflow.control.wait(min(0.15, max(0, deadline - time.monotonic())))
    raise TimeoutError(
        f"第四阶段等待界面超时（{timeout:g}秒，{', '.join(p.name for p in paths)}）；"
        f"最高相似度={best_confidence:.3f}。未继续后续操作。{last_error}"
    )


def _has_tab_start_hint(source):
    """Detect the static bottom-center 'Tab 开始游戏' keycap hint in the 特勤处 scene.

    Only the small white Tab keycap frame is matched (not the dynamic 3D scene),
    sized relative to the frame so it works at any resolution or DPI.
    """
    import cv2
    import numpy as np

    height, width = source.shape[:2]
    x0, x1 = int(width * 0.44), int(width * 0.56)
    y0, y1 = int(height * 0.90), int(height * 0.95)
    roi = source[y0:y1, x0:x1]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    white = (gray > 200).astype(np.uint8) * 255
    contours, _ = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    w_exp, h_exp = width * 0.013, height * 0.017
    for contour in contours:
        _, _, bw, bh = cv2.boundingRect(contour)
        if (w_exp * 0.55 <= bw <= w_exp * 1.7 and h_exp * 0.55 <= bh <= h_exp * 1.7
                and 0.6 <= bw / max(1, bh) <= 1.7
                and cv2.contourArea(contour) > bw * bh * 0.6):
            return True
    return False


def confirm_notices_and_enter_lobby(workflow, template_path, confirm_path, threshold, timeout):
    """Navigate back to the 烽火地带 lobby from whichever post-launch screen is present.

    Depending on server/session state, after relaunching the game may show the
    missing-resource notice, go straight to the mode picker, show additional
    notices after mode selection, or pass through activity pages. Drive by what
    is actually on screen instead of waiting for one fixed notice order.
    """
    directory = template_path.parent
    if not template_path.is_file() or not confirm_path.is_file():
        raise FileNotFoundError(f"缺少第四阶段识别模板：{template_path.name} 或 {confirm_path.name}")
    mode_path = directory / "df_mode_choose.png"
    if not mode_path.is_file():
        raise FileNotFoundError(f"缺少第四阶段识别模板：{mode_path.name}")
    lobby_paths = [directory / "df_map_choose.png", directory / workflow.game_navigator.selected_map_template,
                   directory / "df_start_manoeuver.png"]
    mode_threshold = max(threshold, 0.90)
    deadline = time.monotonic() + timeout

    last_notice_click = 0.0
    last_mode_click = 0.0
    last_recovery_keys = 0.0
    unknown_since = None
    unknown_hits = 0
    last_log_state = ""
    best_conf = 0.0

    while True:
        workflow.control.check()
        now = time.monotonic()
        if now >= deadline:
            break

        # 1. Lobby already reached -> done.
        seen_lobby = _screen_shows(workflow, lobby_paths, threshold)
        if seen_lobby:
            workflow.report_progress(f"第四阶段已进入烽火大厅：{seen_lobby}，本步完成。")
            return True

        try:
            window = _active_game_window(workflow)
            if window is None:
                workflow.control.wait(0.5)
                continue
            source = workflow.locator.grab_window_bgr(window)
        except TRANSIENT_ERRORS as exc:
            workflow.report_progress(f"第四阶段等待游戏画面：{exc}")
            workflow.control.wait(0.7)
            continue

        # 2. Missing-resource notice -> click its green confirm button.
        notice = workflow.locator.match_in_source(source, template_path, window, threshold)
        best_conf = max(best_conf, notice.position.confidence)
        if notice.matched and now - last_notice_click >= 3.0:
            region = notice_confirmation_region(notice.position, window)
            left = max(0, region.left - window.left)
            top = max(0, region.top - window.top)
            right = min(source.shape[1], region.right - window.left)
            bottom = min(source.shape[0], region.bottom - window.top)
            if right > left and bottom > top:
                cropped = source[top:bottom, left:right]
                confirm = workflow.locator.match_in_source(cropped, confirm_path, region, threshold)
                if confirm.matched:
                    workflow.control.check()
                    workflow.clicker.click(replace(confirm.position, width=0, height=0), window.handle)
                    last_notice_click = now
                    unknown_since = None
                    workflow.report_progress(
                        f"第四阶段：已识别未下载资源提示并点击确认（相似度={notice.position.confidence:.3f}）。")
                    workflow.control.wait(1.0)
                    continue

        # 3. Mode picker screen -> click 烽火地带 card (never Tab here, Tab switches top category).
        mode_match = workflow.locator.match_in_source(source, mode_path, window, mode_threshold)
        best_conf = max(best_conf, mode_match.position.confidence)
        if mode_match.matched:
            unknown_since = None
            if now - last_mode_click >= 4.0:
                workflow.control.check()
                workflow.clicker.click(replace(mode_match.position, width=0, height=0), window.handle)
                last_mode_click = now
                workflow.report_progress(
                    f"第四阶段：已在模式选择页点击烽火地带（相似度={mode_match.position.confidence:.3f}）。")
                workflow.control.wait(1.5)
            else:
                workflow.control.wait(0.5)
            continue

        # 4. 特勤处 3D scene (static bottom-center Tab keycap): press Tab to open lobby menu.
        if _has_tab_start_hint(source):
            unknown_since = None
            if now - last_recovery_keys >= 2.5:
                workflow.control.check()
                workflow.keyboard.press(win32con.VK_TAB, repeat=1, interval=0.2, window_handle=window.handle)
                last_recovery_keys = now
                workflow.report_progress("第四阶段：已进入特勤处场景，按 Tab 打开烽火大厅。")
                workflow.control.wait(2.0)
            else:
                workflow.control.wait(0.4)
            continue

        # 5. Static activity page (not lobby, not notice, not mode picker, not 特勤处):
        # press Space ONCE to skip it; the next iteration handles the 特勤处 Tab step above.
        if unknown_since is None:
            unknown_since = now
        elapsed_unknown = now - unknown_since
        if elapsed_unknown >= 1.5 and now - last_recovery_keys >= 3.0 and now - last_notice_click >= 3.0:
            try:
                window = _active_game_window(workflow) or window
                workflow.keyboard.press(win32con.VK_SPACE, repeat=1, interval=0.2, window_handle=window.handle)
                last_recovery_keys = now
                workflow.report_progress("第四阶段：当前为活动页面，按一次空格跳过。")
                workflow.control.wait(1.5)
                continue
            except TRANSIENT_ERRORS as exc:
                workflow.report_progress(f"第四阶段发送跳过按键暂失败：{exc}")

        # 2b. Generic green primary dialog button ('仍要继续', '确定', etc.) when not a known screen.
        if now - last_recovery_keys >= 5.0:
            green = _find_green_button(source, window)
            if green is not None and now - last_notice_click >= 3.0:
                workflow.control.check()
                workflow.clicker.click(green, window.handle)
                last_notice_click = now
                unknown_since = None
                workflow.report_progress("第四阶段：识别到绿色弹窗确认按钮（如仍要继续/确定），已点击。")
                workflow.control.wait(1.2)
                continue
        workflow.control.wait(min(0.5, max(0.05, deadline - time.monotonic())))

    workflow.report_progress(
        f"第四阶段进入烽火大厅超时（{timeout:g}秒），未确认结果，未据此恢复 Pak；最高相似度={best_conf:.3f}")
    return False


def request_map_redownload(workflow, directory, choice_name, panel_name, threshold, timeout):
    """Request the map in-game, then leave verification to the game's own loader."""
    choice, panel = [directory / name for name in (choice_name, panel_name)]
    for path in (choice, panel):
        if not path.is_file():
            raise FileNotFoundError(f"缺少第四阶段地图恢复模板：{path.name}")
    steps = [([directory / "df_map_choose.png", directory / workflow.game_navigator.selected_map_template], "打开地图选择"),
             ([choice], "选择待恢复的地图")]
    progress = workflow.progress
    if progress.completed:
        # Resuming: a later screen is handled below; an earlier one means its click must be redone.
        seen = _screen_shows(workflow, [panel, choice, *steps[0][0]], threshold)
        if seen in {path.name for path in steps[0][0]}:
            if "download" in progress.completed:
                _mark_keys_sent(progress, "return_lobby", ((win32con.VK_ESCAPE, 2),))
            else:
                _forget(progress, "map_0", "map_1")
        elif seen == choice.name and "download" not in progress.completed:
            _forget(progress, "map_1")
        if seen:
            workflow.report_progress(f"[对齐] 第四阶段当前画面：{seen}，据此继续。")
    def choose(paths, label, following):
        window, position, name = _wait_for_game_ui(workflow, following + paths, threshold, timeout)
        if name in {path.name for path in paths}:
            workflow.clicker.click(replace(position, width=0, height=0), window.handle)
        workflow.report_progress(f"第四阶段：{label} | template={name}, confidence={position.confidence:.3f}")
    for index, (paths, label) in enumerate(steps):
        following = [panel, choice] if index == 0 else [panel]
        workflow.progress.run(f"map_{index}", lambda: choose(paths, label, following))
        workflow.control.wait(0.1)
    workflow.progress.run("download", lambda: _click_map_download(
        workflow, panel, threshold, timeout))
    workflow.control.wait(0.5)
    window = _wait_for_game_window(workflow, timeout, "ESC")
    workflow.progress.keys("return_lobby", workflow.keyboard, ((win32con.VK_ESCAPE, 2),), window.handle)
    workflow.report_progress("第四阶段：已按两次 ESC 返回大厅，地图恢复请求已发送；由游戏自行校验文件。")


def _click_map_download(workflow, panel, threshold, timeout):
    window, position, _ = _wait_for_game_ui(workflow, [panel], threshold, timeout)
    left, top = position.x - position.width // 2, position.y - position.height // 2
    # The download icon is 41px below the 528px-wide upper panel, at x=190.
    download = replace(position, x=left + round(position.width * 190 / 528),
                       y=top + position.height + round(position.width * 41 / 528),
                       width=0, height=0)
    workflow.control.check()
    workflow.clicker.click(download, window.handle)
    workflow.report_progress(f"第四阶段：已点击地图下载图标：x={download.x}, y={download.y}")


def enter_warehouse_and_confirm(workflow, notice_path, confirm_path, threshold, timeout):
    """Finish semi-auto mode without equipping, reconnecting or looping."""
    for path in (notice_path, confirm_path):
        if not path.is_file():
            raise FileNotFoundError(f"缺少仓库提示模板：{path.name}")
    directory = notice_path.parent
    if "warehouse_confirm" in workflow.progress.completed:
        return
    # A retry may already be at the notice; never toggle E on an unknown screen.
    window, _, name = _wait_for_game_ui(
        workflow, [notice_path, directory / "df_map_choose.png",
                   directory / workflow.game_navigator.selected_map_template, directory / "df_start_manoeuver.png"],
        threshold, timeout)
    if name != notice_path.name:
        workflow.control.check()
        # Back in the lobby, an earlier E no longer counts.
        workflow.progress.completed.pop("warehouse_enter", None)
        window = workflow.window_binder.activate(window)
        workflow.progress.run("warehouse_enter", lambda: workflow.keyboard.press(ord("E"), window_handle=window.handle))
        workflow.report_progress("第四阶段：已在大厅按 E，等待仓库提示...")
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        workflow.control.check()
        try:
            window = _active_game_window(workflow)
            if window is not None:
                source = workflow.locator.grab_window_bgr(window)
                notice = workflow.locator.match_in_source(source, notice_path, window, threshold)
                if notice.matched:
                    region = notice_confirmation_region(notice.position, window)
                    if region.right > region.left and region.bottom > region.top:
                        cropped = source[region.top - window.top:region.bottom - window.top,
                                         region.left - window.left:region.right - window.left]
                        confirmation = workflow.locator.match_in_source(cropped, confirm_path, region, threshold)
                        click_pos = None
                        if confirmation.matched:
                            click_pos = replace(confirmation.position, width=0, height=0)
                        else:
                            fallback = _find_green_button(source, window)
                            if fallback is not None and abs(fallback.y - notice.position.y) < notice.height * 6:
                                click_pos = fallback
                        if click_pos is not None:
                            workflow.control.check()
                            workflow.progress.run("warehouse_confirm", lambda: workflow.clicker.click(
                                click_pos, window.handle))
                            workflow.report_progress(
                                f"已识别仓库提示并点击确认：x={confirmation.position.x}, "
                                f"y={confirmation.position.y}, confidence={confirmation.position.confidence:.3f}")
                            return
        except TRANSIENT_ERRORS as exc:
            last_error = str(exc)
        workflow.control.wait(min(0.7, max(0, deadline - time.monotonic())))
    raise TimeoutError(f"等待仓库提示及其确认按钮超时（{timeout:g}秒），未点击其他位置。{last_error}")
