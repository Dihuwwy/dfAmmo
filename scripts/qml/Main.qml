import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Templates as T
import DfUi

// The view only renders `ui` (state published by the controller) and calls
// `backend` slots; it holds no workflow state of its own.
ApplicationWindow {
    id: window

    readonly property bool semiAuto: ui.operationMode === "semi_auto"
    property Item expandedStage: null
    onSemiAutoChanged: if (semiAuto && expandedStage && expandedStage.number > 4) expandedStage = null

    title: ui.windowTitle
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint | Qt.WindowMinMaxButtonsHint
    readonly property bool maximized: visibility === Window.Maximized
    function toggleMaximized() {
        if (maximized) showNormal()
        else showMaximized()
    }
    width: 1000
    height: 640
    minimumWidth: 820
    minimumHeight: 560
    color: Theme.window
    font.family: ui.uiFont
    font.pixelSize: 13
    onClosing: (event) => { event.accepted = backend.windowClosing() }

    function scrollLogToEnd() {
        const flickable = logScroll.contentItem
        flickable.contentY = Math.max(0, flickable.contentHeight - flickable.height)
    }

    Repeater {
        model: [Qt.LeftEdge, Qt.RightEdge, Qt.TopEdge, Qt.BottomEdge,
                Qt.TopEdge | Qt.LeftEdge, Qt.TopEdge | Qt.RightEdge,
                Qt.BottomEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge]
        MouseArea {
            required property int modelData
            readonly property bool side: (modelData & (Qt.LeftEdge | Qt.RightEdge)) !== 0
            readonly property bool endEdge: (modelData & (Qt.TopEdge | Qt.BottomEdge)) !== 0
            readonly property int grip: side && endEdge ? 9 : 5
            visible: !window.maximized
            z: 10
            width: side ? grip : parent.width
            height: endEdge ? grip : parent.height
            x: (modelData & Qt.RightEdge) ? parent.width - width : 0
            y: (modelData & Qt.BottomEdge) ? parent.height - height : 0
            cursorShape: !side ? Qt.SizeVerCursor : !endEdge ? Qt.SizeHorCursor
                       : modelData === (Qt.TopEdge | Qt.LeftEdge) || modelData === (Qt.BottomEdge | Qt.RightEdge)
                         ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor
            onPressed: window.startSystemResize(modelData)
        }
    }

    component SectionTitle: Text {
        color: Theme.text
        font.pixelSize: 14
        font.weight: Font.DemiBold
    }

    component CaptionButton: T.Button {
        id: button
        required property string symbol
        property bool closeAction: false
        implicitWidth: 40
        implicitHeight: 34
        hoverEnabled: true
        Accessible.name: text
        background: Rectangle {
            radius: 7
            color: button.closeAction && (button.hovered || button.down) ? "#C42B1C"
                 : button.down ? Theme.fillPressed
                 : button.hovered || button.visualFocus ? Theme.fillHover : "transparent"
            Behavior on color { ColorAnimation { duration: Theme.fast } }
        }
        contentItem: Glyph {
            code: button.symbol
            font.pixelSize: 11
            color: button.closeAction && (button.hovered || button.down) ? "white" : Theme.textSecondary
        }
        Tip { visible: button.hovered; text: button.text }
    }

    component Stage: Item {
        id: stage
        required property int number
        required property string title
        property var stepIds: []
        readonly property bool expanded: window.expandedStage === stage
        readonly property var entries: number === 1 ? ui.navSteps : stepIds.map(key => ui.steps[key])
        readonly property int total: entries.filter(item => item.state !== "skipped").length
        readonly property int done: entries.filter(item => item.state === "success").length
        readonly property int activeIndex: entries.findIndex(item => item.state === "running")
        readonly property var current: entries[activeIndex]
        readonly property int failureIndex: entries.findIndex(item => item.state === "failed")
        readonly property var failure: entries[failureIndex]
        readonly property string status: {
            const result = number === 1 ? ui.steps.nav_game.state
                         : current ? "running" : failure ? "failed"
                         : total && done === total ? "success" : "idle"
            return result === "running" && (ui.paused || !ui.stopEnabled) ? "current" : result
        }
        function followStep() {
            if (!expanded || unfolding.running || !stepperScroll.visible) return
            const view = stepperScroll.contentItem
            if (view.moving) return
            const index = activeIndex >= 0 ? activeIndex : failureIndex
            const row = index >= 0 ? stepItems.itemAt(index) : null
            const top = row ? row.mapToItem(stepper, 0, 0).y : y
            const bottom = top + (row ? row.height : Math.min(height, view.height))
            scrollMotion.stop()
            if (top >= view.contentY && bottom <= view.contentY + view.height) return
            const margin = row ? row.height : 0
            const target = top < view.contentY ? top - margin : bottom + margin - view.height
            scrollMotion.to = Math.max(0, Math.min(target, view.contentHeight - view.height))
            scrollMotion.start()
        }
        onActiveIndexChanged: {
            if (activeIndex >= 0) {
                window.expandedStage = stage
                Qt.callLater(followStep)
            }
        }
        onStatusChanged: {
            if (status === "running" || status === "failed") {
                window.expandedStage = stage
                Qt.callLater(followStep)
            }
        }
        property real openness: expanded ? 1 : 0
        Behavior on openness {
            NumberAnimation {
                id: unfolding
                duration: 190
                easing.type: Easing.OutCubic
                onRunningChanged: {
                    if (running) scrollMotion.stop()
                    else if (stage.expanded) Qt.callLater(stage.followStep)
                }
            }
        }
        Layout.fillWidth: true
        clip: openness < 1
        readonly property int detailHeight: steps.implicitHeight + 10
        implicitHeight: header.height + Math.round(openness * detailHeight)

        T.Button {
            id: header
            width: stage.width
            height: stepper.rowHeight
            leftPadding: 10
            rightPadding: 14
            hoverEnabled: true
            text: stage.title
            onClicked: window.expandedStage = stage.expanded ? null : stage
            background: Rectangle {
                radius: Theme.radius
                color: header.down ? Theme.fillPressed
                     : header.hovered || header.visualFocus ? Theme.stepFill : "transparent"
            }
            contentItem: RowLayout {
                spacing: 12
                ProgressMark { id: marker; status: stage.status }
                Text {
                    text: stage.title
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: stage.status === "running" ? Theme.primary : Theme.text
                }
                Text {
                    Layout.fillWidth: true
                    text: stage.current ? stage.current.text : stage.failure ? stage.failure.text : ""
                    color: stage.status === "failed" ? Theme.danger : Theme.textMuted
                    elide: Text.ElideRight
                }
                Text {
                    visible: stage.done > 0 && stage.done < stage.total
                    text: stage.done + " / " + stage.total
                    color: Theme.textMuted
                    font.pixelSize: 12
                }
                Glyph {
                    code: "\uE76C"
                    font.pixelSize: 12
                    color: Theme.textMuted
                    rotation: stage.expanded ? 90 : 0
                    Behavior on rotation { NumberAnimation { duration: 190; easing.type: Easing.OutCubic } }
                }
            }
        }

        Rectangle {
            id: upperLine
            visible: stage.number > 1
            x: header.leftPadding + (marker.width - width) / 2
            width: 1
            height: (header.height - marker.height) / 2
            color: Theme.line
        }
        Rectangle {
            visible: stage.number < (window.semiAuto ? 4 : 6)
            x: upperLine.x
            y: upperLine.height + marker.height
            width: 1
            height: stage.height - y
            color: Theme.line
        }
        Column {
            id: steps
            visible: stage.openness > 0
            opacity: stage.openness
            enabled: stage.expanded
            x: 32
            y: header.height
            width: stage.width - x - 10
            Repeater {
                id: stepItems
                model: stage.entries.length
                StepEntry {
                    required property int index
                    ordinal: index + 1
                    readonly property string stepKey: stage.number === 1 ? "" : stage.stepIds[index]
                    readonly property var info: stage.entries[index]
                    width: steps.width
                    text: stepKey === "rename_pak" && info.state === "success" ? "屏蔽 Pak" : info.text
                    actionLabel: info.text !== text ? info.text : ""
                    tip: info.tooltip || ""
                    stepState: info.state === "running" ? stage.status : info.state
                    onClicked: stepKey ? backend.runStep(stepKey) : backend.jumpToStep(index)
                }
            }
            AppButton {
                visible: stage.number === 2
                kind: "ghost"
                glyph: "\uE8B7"
                text: ui.steps.open_paks.text
                tip: ui.steps.open_paks.tooltip
                onClicked: backend.runStep("open_paks")
            }
        }
        Rectangle {
            visible: stage.number > 1
            x: steps.x + 8
            width: parent.width - x
            height: 1
            color: Theme.line
        }
    }

    component Sheet: Popup {
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 22
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            radius: 20
            color: Theme.card
        }
        Overlay.modal: Rectangle {
            color: "#660F172A"
        }
        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 150 }
                NumberAnimation { property: "scale"; from: 0.94; to: 1; duration: 180; easing.type: Easing.OutCubic }
            }
        }
        exit: Transition {
            NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 110 }
        }
    }

    Binding { target: Theme; property: "dark"; value: ui.darkMode }

    property bool logsOnly: false
    onLogsOnlyChanged: {
        if (logsOnly && logText.selectedText === "")
            Qt.callLater(window.scrollLogToEnd)
    }

    component AppMark: Image {
        source: "app-icon.svg"
        sourceSize: Qt.size(192, 192)
        mipmap: true
    }

    readonly property bool narrow: width < 940
    readonly property int gutter: narrow ? 18 : 28

    component RailAction: T.Button {
        id: railButton
        required property string symbol
        property bool selected: false
        Layout.fillWidth: true
        Layout.leftMargin: 10
        Layout.rightMargin: 10
        implicitHeight: 39
        hoverEnabled: true
        background: Rectangle {
            radius: 9
            color: railButton.down || railButton.selected ? Theme.fillPressed
                 : railButton.hovered || railButton.activeFocus ? Theme.fillHover : "transparent"
            Behavior on color { ColorAnimation { duration: Theme.fast } }
        }
        contentItem: Row {
            leftPadding: 12
            spacing: 11
            Glyph {
                width: 20
                anchors.verticalCenter: parent.verticalCenter
                code: railButton.symbol
                font.pixelSize: 17
                color: railButton.selected ? Theme.text : Theme.textSecondary
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: railButton.text
                font.pixelSize: 14
                font.weight: railButton.selected ? Font.DemiBold : Font.Normal
                color: railButton.selected ? Theme.text : Theme.textSecondary
            }
        }
    }

    Item {
        id: titleBar
        width: parent.width
        height: 44
        MouseArea {
            anchors.fill: parent
            property point origin
            onPressed: mouse => origin = Qt.point(mouse.x, mouse.y)
            onPositionChanged: mouse => {
                if (pressed && Math.hypot(mouse.x - origin.x, mouse.y - origin.y) >= Qt.styleHints.startDragDistance)
                    window.startSystemMove()
            }
            onDoubleClicked: window.toggleMaximized()
        }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 6
            spacing: 8
            AppMark { Layout.preferredWidth: 22; Layout.preferredHeight: 22 }
            Text {
                text: "dfAmmo"
                font.pixelSize: 15
                font.weight: Font.DemiBold
                color: Theme.text
            }
            Item { Layout.fillWidth: true }
            RowLayout {
                spacing: 0
                CaptionButton { text: "最小化"; symbol: "\uE921"; onClicked: window.showMinimized() }
                CaptionButton {
                    text: window.maximized ? "还原" : "最大化"
                    symbol: window.maximized ? "\uE923" : "\uE922"
                    onClicked: window.toggleMaximized()
                }
                CaptionButton { text: "关闭"; symbol: "\uE8BB"; closeAction: true; onClicked: window.close() }
            }
        }
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
    }

    ColumnLayout {
        id: rail
        anchors.left: parent.left
        anchors.top: titleBar.bottom
        anchors.bottom: parent.bottom
        anchors.topMargin: 12
        anchors.bottomMargin: 16
        width: Math.min(202, Math.round(window.width * 0.18))
        spacing: 4
        RailAction { text: "概览"; symbol: "\uE80F"; selected: !window.logsOnly; onClicked: window.logsOnly = false }
        RailAction { text: "日志"; symbol: "\uE9D5"; selected: window.logsOnly; onClicked: window.logsOnly = true }
        Item { Layout.fillHeight: true }
        RailAction { text: "设置"; symbol: "\uE713"; onClicked: settingsDialog.open() }
        RailAction { text: "关于"; symbol: "\uE946"; onClicked: aboutDialog.open() }
    }

    component Divider: Rectangle {
        implicitWidth: 1
        implicitHeight: 20
        color: Theme.line
    }

    Rectangle {
        id: workspace
        anchors.left: rail.right
        anchors.right: parent.right
        anchors.top: titleBar.bottom
        anchors.bottom: parent.bottom
        color: Theme.card
        Rectangle { width: 1; height: parent.height; color: Theme.line }
    }

    ColumnLayout {
        anchors.fill: workspace
        anchors.leftMargin: window.gutter
        anchors.rightMargin: window.gutter
        anchors.topMargin: 14
        anchors.bottomMargin: 16
        spacing: 16

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: window.logsOnly ? "运行日志" : "概览"; font.pixelSize: 23; font.weight: Font.DemiBold; color: Theme.text }
            Item { Layout.fillWidth: true }
            AppButton {
                visible: !window.logsOnly
                enabled: !ui.controlsLocked
                kind: "ghost"
                glyph: "\uE722"
                text: "采集模板"
                tip: "截取游戏画面，保存为识别模板"
                onClicked: captureDialog.open()
            }
            AppButton {
                visible: !ui.gameDir
                kind: "soft"
                glyph: "\uE713"
                text: "设置游戏目录"
                onClicked: settingsDialog.open()
            }
            Rectangle {
                implicitWidth: 7
                implicitHeight: 7
                radius: 4
                color: ui.connected ? Theme.success : Theme.warning
            }
            Text {
                text: bindArea.pressed ? "松开鼠标绑定" : ui.connected ? "WeGame 已连接" : "WeGame 未连接"
                color: Theme.textSecondary
                font.pixelSize: 12
                MouseArea {
                    id: bindArea
                    anchors.fill: parent
                    enabled: !ui.controlsLocked
                    hoverEnabled: true
                    cursorShape: pressed ? Qt.CrossCursor : Qt.OpenHandCursor
                    onPressed: backend.beginBind()
                    onReleased: backend.endBind()
                    onCanceled: backend.cancelBind()
                }
                Tip {
                    visible: bindArea.containsMouse && !bindArea.pressed
                    text: [ui.connTitle, ui.connSubtitle, ui.connTooltip, "拖到 WeGame 窗口即可绑定"].filter(Boolean).join("\n")
                }
            }
        }

        RowLayout {
            visible: !window.logsOnly
            enabled: !ui.controlsLocked
            Layout.fillWidth: true
            spacing: 10
            Text { text: "模式"; color: Theme.textMuted }
            Segmented {
                Layout.fillWidth: true
                segmentWidth: 106
                options: [{ label: "半自动", value: "semi_auto" }, { label: "全自动·开发中", value: "full_auto" }]
                value: ui.operationMode
                tip: "全自动目前只支持到恢复地图这一步。"
                onChosen: value => backend.setOperationMode(value)
            }
            AppButton {
                visible: !window.semiAuto
                kind: "ghost"
                glyph: "\uE713"
                tip: "全自动设置"
                onClicked: fullAutoSheet.open()
            }
            Divider {}
            Text { text: "地图"; color: Theme.textMuted }
            Segmented {
                Layout.fillWidth: true
                segmentWidth: 78
                enabled: ui.mapEnabled
                options: [{ label: "长弓溪谷", value: "changgong" }, { label: "AZ3", value: "az3" }]
                value: ui.mapId
                tip: ui.mapEnabled ? "" : "切换地图前，请先停止任务并重置进度"
                onChosen: value => backend.setMapId(value)
            }
            Divider {}
            RowLayout {
                Layout.preferredWidth: 144
                T.Switch {
                    id: fillToggle
                    Layout.fillWidth: true
                    implicitHeight: 34
                    implicitWidth: implicitContentWidth + 48
                    text: "检查补齐队友"
                    hoverEnabled: true
                    contentItem: Text {
                        text: fillToggle.text
                        color: fillToggle.enabled ? Theme.textSecondary : Theme.textDisabled
                        verticalAlignment: Text.AlignVCenter
                    }
                    indicator: Rectangle {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        width: 38
                        height: 22
                        radius: 11
                        opacity: fillToggle.enabled ? 1 : 0.5
                        color: fillToggle.checked ? Theme.primary : Theme.track
                        Rectangle {
                            x: 3 + fillToggle.visualPosition * 16
                            y: 3
                            width: 16
                            height: 16
                            radius: 8
                            color: Theme.card
                            Behavior on x { NumberAnimation { duration: Theme.fast } }
                        }
                    }
                    Tip { visible: fillToggle.hovered; text: "出发前检查并勾选补齐队友。关闭后保留游戏内的选择。" }
                    checked: ui.fillTeammates
                    onToggled: {
                        backend.setFillTeammates(checked)
                        checked = Qt.binding(() => ui.fillTeammates)
                    }
                }
            }
        }

        Card {
            id: actions
            readonly property bool running: ui.stopEnabled && !ui.continueEnabled
            readonly property bool failed: ui.statusState === "failed"
            Layout.fillWidth: true
            implicitHeight: 68
            color: Theme.stepFill
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 18
                anchors.rightMargin: 14
                spacing: 8

                Text {
                    id: statusLabel
                    Layout.fillWidth: true
                    font.pixelSize: 15
                    text: ui.statusText
                    color: ({ success: Theme.success, failed: Theme.danger, warning: Theme.warning })[ui.statusState] || Theme.text
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    font.weight: Font.Medium
                    HoverHandler { id: statusHover }
                    Tip {
                        visible: statusLabel.truncated && statusHover.hovered
                        text: ui.statusText
                    }
                }
                AppButton {
                    visible: actions.failed && !actions.running && !window.logsOnly
                    kind: "ghost"
                    text: "查看日志"
                    onClicked: window.logsOnly = true
                }
                AppButton {
                    visible: ui.continueEnabled && ui.statusState === "idle"
                    kind: "ghost"
                    text: "重新开始"
                    tip: "清除本次进度，从头开始"
                    enabled: !ui.controlsLocked
                    onClicked: backend.startCardMail()
                }
                AppButton {
                    kind: actions.running ? "danger" : "primary"
                    glyph: actions.running ? "" : ui.continueEnabled ? "" : ""
                    text: actions.running ? "停止" : !ui.continueEnabled ? "开始卡邮件"
                        : actions.failed ? "重试"
                        : ui.executionMode === "step" && ui.statusState === "waiting" ? "执行下一步" : "继续"
                    tip: actions.running ? "停止任务 (Shift+F12)" : ui.continueEnabled ? text + " (Ctrl+F12)" : ""
                    enabled: actions.running || (!ui.controlsLocked && (ui.startEnabled || ui.continueEnabled))
                    onClicked: {
                        if (actions.running) backend.emergencyStop()
                        else if (ui.continueEnabled) backend.continueNavigation()
                        else backend.startCardMail()
                    }
                }
            }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: window.logsOnly ? 1 : 0

            ColumnLayout {
                Layout.minimumHeight: 0
                enabled: !ui.controlsLocked
                spacing: 0

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: false
                    Layout.bottomMargin: 8
                    spacing: 8

                    SectionTitle { text: "执行流程"; font.pixelSize: 17 }
                    Rectangle {
                        visible: !window.semiAuto
                        implicitHeight: 24
                        implicitWidth: roundBadgeText.implicitWidth + 16
                        radius: Theme.radius
                        color: Theme.primarySoft

                        Text {
                            id: roundBadgeText
                            anchors.centerIn: parent
                            text: ui.fullAutoRoundText
                            color: Theme.primary
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                        }
                    }
                    Item { Layout.fillWidth: true }
                    Segmented {
                        segmentWidth: 54
                        options: [{ label: "单步", value: "step" }, { label: "阶段", value: "stage" },
                                  { label: "连续", value: "continuous" }]
                        value: ui.executionMode
                        tip: "单步只跑一步，阶段跑完当前阶段，连续一直跑到任务结束。"
                        onChosen: (value) => backend.setExecutionMode(value)
                    }
                    AppButton {
                        kind: "ghost"
                        glyph: ""
                        text: "重置进度"
                        enabled: !ui.controlsLocked && (!ui.stopEnabled || ui.paused)
                        tip: "清除当前进度，从头开始"
                        onClicked: {
                            window.expandedStage = null
                            backend.resetStates()
                        }
                    }
                }

                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }
                ScrollView {
                    id: stepperScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 0
                    contentWidth: availableWidth
                    contentHeight: stepper.implicitHeight
                    clip: true
                    onAvailableHeightChanged: if (window.expandedStage) Qt.callLater(window.expandedStage.followStep)
                    onVisibleChanged: if (visible && window.expandedStage) Qt.callLater(window.expandedStage.followStep)

                    NumberAnimation {
                        id: scrollMotion
                        target: stepperScroll.contentItem
                        property: "contentY"
                        duration: 180
                        easing.type: Easing.OutCubic
                    }
                    Connections {
                        target: stepperScroll.contentItem
                        function onMovementStarted() { scrollMotion.stop() }
                        function onMovementEnded() {
                            const stage = window.expandedStage
                            if (stage && stage.status === "running") Qt.callLater(stage.followStep)
                        }
                    }

                    ColumnLayout {
                        id: stepper
                        width: stepperScroll.availableWidth
                        spacing: 0
                        readonly property int detailHeight: window.expandedStage ? window.expandedStage.detailHeight : 0
                        property int rowHeight: Math.max(40, Math.min(window.expandedStage ? 54 : 68,
                            Math.floor((stepperScroll.availableHeight - detailHeight) / (window.semiAuto ? 4 : 6))))
                        Behavior on rowHeight { NumberAnimation { duration: 190; easing.type: Easing.OutCubic } }

                        Stage { number: 1; title: "进图准备" }
                        Stage { number: 2; title: "屏蔽地图"; stepIds: ["rename_pak"] }
                        Stage {
                            number: 3
                            title: "重启游戏"
                            stepIds: ["wait_wegame", "click_more", "assets_manage", "delete_map", "restart_game"]
                        }
                        Stage {
                            number: 4
                            title: "恢复地图"
                            stepIds: window.semiAuto ? ["detect_result", "restore_pak", "redownload_map", "warehouse"]
                                                  : ["detect_result", "restore_pak", "redownload_map"]
                        }
                        Stage {
                            visible: !window.semiAuto
                            number: 5
                            title: "配装"
                            stepIds: ["claim_mail", "select_safebox", "custom_loadout"]
                        }
                        Stage {
                            visible: !window.semiAuto
                            number: 6
                            title: "重连对局"
                            stepIds: ["wait_map_recovery", "switch_mode_reconnect", "suicide_exit", "loop_stage_one"]
                        }
                    }
                }
            }

            Card {
                Layout.minimumHeight: 0

                ColumnLayout {
                    anchors.fill: parent
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: false
                        spacing: 6

                        SectionTitle { text: "本次运行" }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            kind: "ghost"
                            glyph: ""
                            text: "复制"
                            tip: "复制全部日志"
                            implicitHeight: 30
                            onClicked: backend.copyLog()
                        }
                        AppButton {
                            kind: "ghost"
                            glyph: ""
                            text: "清空"
                            tip: "清空日志"
                            implicitHeight: 30
                            onClicked: backend.clearLog()
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: Theme.radius
                        color: Theme.logSurface

                        ScrollView {
                            id: logScroll
                            anchors.fill: parent
                            anchors.margins: 4
                            clip: true

                            TextArea {
                                id: logText
                                readOnly: true
                                selectByMouse: true
                                textFormat: TextEdit.RichText
                                wrapMode: TextEdit.Wrap
                                padding: 8
                                color: Theme.textSecondary
                                selectionColor: Theme.primarySoftHover
                                selectedTextColor: Theme.text
                                font: ui.logFont
                                ContextMenu.menu: TextMenu { target: logText }
                                background: null
                            }
                        }
                    }
                }
            }
        }
    }

    // ── Toast ────────────────────────────────────────────────────────────
    Rectangle {
        id: toast

        property string kind: "info"

        z: 10
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 28
        width: toastText.width + 32
        height: toastText.implicitHeight + 20
        radius: Theme.radius
        color: kind === "error" ? "#B91C1C" : "#263043"
        opacity: 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 180 } }

        Text {
            id: toastText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, window.width - 112)
            color: "#FFFFFF"
            wrapMode: Text.WrapAnywhere
        }
        Timer {
            id: toastTimer
            interval: 4000
            onTriggered: toast.opacity = 0
        }
    }

    Connections {
        target: backend

        function onLogAppended(html) {
            const flickable = logScroll.contentItem
            const follow = window.logsOnly && logText.selectedText === ""
                && flickable.contentY >= flickable.contentHeight - flickable.height - 12
            logText.append(html)
            if (follow)
                Qt.callLater(window.scrollLogToEnd)
        }
        function onLogReset(html) {
            logText.text = html
            Qt.callLater(window.scrollLogToEnd)
        }
        function onToast(message, kind) {
            toastText.text = message
            toast.kind = kind
            toast.opacity = 1
            toastTimer.restart()
        }
    }

    Sheet {
        id: settingsDialog
        width: 580
        contentItem: ColumnLayout {
            spacing: 14
            RowLayout {
                SectionTitle { text: "设置"; font.pixelSize: 18 }
                Item { Layout.fillWidth: true }
                AppButton { kind: "ghost"; glyph: ""; tip: "关闭"; onClicked: settingsDialog.close() }
            }
            SectionTitle { text: "游戏安装目录" }
            RowLayout {
                enabled: !ui.controlsLocked
                Field {
                    Layout.fillWidth: true
                    text: ui.gameDir
                    placeholderText: "选择包含 DeltaForce 文件夹的目录"
                    onEditingFinished: backend.setGameDir(text)
                }
                AppButton { text: "浏览…"; onClicked: backend.chooseGameDir() }
            }
            Text { text: "未自动连接时，把右上角的连接状态拖到 WeGame 窗口。"; color: Theme.textMuted }

            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }
            RowLayout {
                SectionTitle { text: "软件更新" }
                Item { Layout.fillWidth: true }
                Text { text: "版本 " + ui.appVersion; color: Theme.textMuted }
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: false
                spacing: 12

                Text {
                    text: "更新渠道"
                    color: Theme.textSecondary
                }
                Segmented {
                    enabled: ui.canCheckUpdate
                    segmentWidth: 72
                    options: [{ label: "正式版", value: "stable" }, { label: "测试版", value: "beta" }]
                    value: ui.updateChannel
                    onChosen: (value) => backend.setUpdateChannel(value)
                }
                Item { Layout.fillWidth: true }
            }

            Check {
                text: "启动时检查更新"
                checked: ui.checkOnStartup
                onToggled: {
                    backend.setCheckOnStartup(checked)
                    checked = Qt.binding(() => ui.checkOnStartup)
                }
            }
            Check {
                text: "空闲时自动安装更新"
                checked: ui.autoUpdate
                onToggled: {
                    backend.setAutoUpdate(checked)
                    checked = Qt.binding(() => ui.autoUpdate)
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.topMargin: 4
                spacing: 8

                AppButton {
                    Layout.fillWidth: true
                    text: "检查更新"
                    enabled: ui.canCheckUpdate
                    onClicked: backend.checkUpdates()
                }
                AppButton {
                    Layout.fillWidth: true
                    kind: "soft"
                    text: "更新并重启"
                    enabled: ui.canInstallUpdate
                    onClicked: backend.installUpdate()
                }
                AppButton {
                    Layout.fillWidth: true
                    text: "取消更新"
                    enabled: ui.canCancelUpdate
                    onClicked: backend.cancelUpdate()
                }
            }
        }
    }

    // ── About ────────────────────────────────────────────────
    Sheet {
        id: aboutDialog
        objectName: "aboutDialog"
        width: 440

        contentItem: ColumnLayout {
            spacing: 14

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: false
                spacing: 12

                AppMark {
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                }
                ColumnLayout {
                    Layout.fillWidth: false
                    spacing: 2

                    Text {
                        text: "dfAmmo"
                        color: Theme.text
                        font.pixelSize: 22
                        font.weight: Font.DemiBold
                    }
                    Text {
                        text: "版本 " + ui.appVersion + "  ·  " + ui.runtime
                        color: Theme.textMuted
                    }
                }
                Item { Layout.fillWidth: true }
                AppButton {
                    Layout.alignment: Qt.AlignTop
                    kind: "ghost"
                    glyph: ""
                    implicitWidth: 28
                    implicitHeight: 28
                    onClicked: aboutDialog.close()
                }
            }

            Text {
                text: '<a href="' + ui.repoUrl + '" style="color:' + Theme.primary + ';text-decoration:none;">GitHub 项目主页</a>'
                textFormat: Text.RichText
                onLinkActivated: (link) => Qt.openUrlExternally(link)

                HoverHandler {
                    cursorShape: parent.hoveredLink !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor
                }
            }
        }
    }

    // ── Full-auto settings ───────────────────────────────────────────────
    Sheet {
        id: fullAutoSheet
        width: 460

        contentItem: ColumnLayout {
            spacing: 14

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: false

                SectionTitle { text: "全自动设置（开发中）" }
                Item { Layout.fillWidth: true }
                AppButton {
                    kind: "ghost"
                    glyph: ""
                    implicitWidth: 28
                    implicitHeight: 28
                    onClicked: fullAutoSheet.close()
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: "循环次数（填 0 不限次数）"
                    color: Theme.textSecondary
                    font.weight: Font.Medium
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: false
                    spacing: 8

                    Field {
                        id: loopCountField
                        Layout.preferredWidth: 76
                        horizontalAlignment: Text.AlignHCenter
                        text: String(ui.fullAutoLoopCount)
                        validator: IntValidator { bottom: 0; top: 999 }
                        onEditingFinished: {
                            const parsed = parseInt(text, 10)
                            backend.setFullAutoLoopCount(isNaN(parsed) ? 0 : parsed)
                            text = Qt.binding(() => String(ui.fullAutoLoopCount))
                        }
                    }
                    Repeater {
                        model: [
                            { label: "1轮", value: 1 },
                            { label: "3轮", value: 3 },
                            { label: "5轮", value: 5 },
                            { label: "无限", value: 0 }
                        ]

                        AppButton {
                            kind: ui.fullAutoLoopCount === modelData.value ? "soft" : "surface"
                            text: modelData.label
                            implicitHeight: 30
                            onClicked: backend.setFullAutoLoopCount(modelData.value)
                        }
                    }
                    Item { Layout.fillWidth: true }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: "安全箱"
                    color: Theme.textSecondary
                    font.weight: Font.Medium
                }
                Segmented {
                    segmentWidth: 74
                    options: [
                        { label: "不切换", value: "default" },
                        { label: "4格", value: "4" },
                        { label: "6格", value: "6" },
                        { label: "9格", value: "9" }
                    ]
                    value: ui.fullAutoSafeboxSize
                    onChosen: (value) => backend.setFullAutoSafeboxSize(value)
                }
                Text {
                    Layout.fillWidth: true
                    text: "重进游戏后安全箱会恢复为 2 格。此选项尚未生效。"
                    color: Theme.textMuted
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                Check {
                    text: "第 2 轮起在配装前领取邮件"
                    checked: ui.fullAutoClaimMail
                    onToggled: {
                        backend.setFullAutoClaimMail(checked)
                        checked = Qt.binding(() => ui.fullAutoClaimMail)
                    }
                }
                Text {
                    Layout.fillWidth: true
                    Layout.leftMargin: 26
                    text: "领取上轮邮件中的金胸挂、红包等物品。此选项尚未生效。"
                    color: Theme.textMuted
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.topMargin: 4

                Item { Layout.fillWidth: true }
                AppButton {
                    kind: "primary"
                    text: "完成"
                    onClicked: fullAutoSheet.close()
                }
            }
        }
    }

    // ── Template capture ─────────────────────────────────────────────────
    Sheet {
        id: captureDialog
        width: 420
        onOpened: {
            captureName.text = ""
            captureName.forceActiveFocus()
        }

        function confirm() {
            if (captureName.text.trim() === "")
                return
            close()
            backend.startTemplateCapture(captureName.text)
        }

        contentItem: ColumnLayout {
            spacing: 12

            SectionTitle { text: "采集模板" }
            Text {
                Layout.fillWidth: true
                text: "输入名称后框选画面，按 Esc 取消。无需填写 .png，同名模板会被覆盖。"
                color: Theme.textMuted
                wrapMode: Text.Wrap
            }
            Field {
                id: captureName
                Layout.fillWidth: true
                placeholderText: "例如 df_confirm"
                onAccepted: captureDialog.confirm()
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.topMargin: 4
                spacing: 8

                Item { Layout.fillWidth: true }
                AppButton {
                    text: "取消"
                    onClicked: captureDialog.close()
                }
                AppButton {
                    kind: "soft"
                    glyph: ""
                    text: "开始框选"
                    enabled: captureName.text.trim() !== ""
                    onClicked: captureDialog.confirm()
                }
            }
        }
    }
}
