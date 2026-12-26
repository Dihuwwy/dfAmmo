import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Shapes
import QtQuick.Templates as T
import DfUi

// The view only renders `ui` (state published by the controller) and calls
// `backend` slots; it holds no workflow state of its own.
ApplicationWindow {
    id: window

    readonly property bool semiAuto: ui.operationMode === "semi_auto"

    title: ui.windowTitle
    width: 960
    height: 730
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

    component SectionTitle: Text {
        color: Theme.text
        font.pixelSize: 14
        font.weight: Font.DemiBold
    }

    component Stage: Item {
        id: stage
        required property int number
        required property string title
        property var stepIds: []
        readonly property string stateName: ui.stages[number - 1]
        readonly property bool last: number === (window.semiAuto ? 4 : 6)
        Layout.fillWidth: true
        implicitHeight: steps.implicitHeight + 24

        Rectangle {
            x: 13
            y: stage.number === 1 ? 27 : 0
            width: 2
            height: (stage.last ? 27 : stage.height) - y
            color: Theme.line
        }
        Rectangle {
            y: 13
            width: 28
            height: 28
            radius: 14
            color: ({ running: Theme.primary, success: Theme.successSoft,
                      failed: Theme.dangerSoft })[stage.stateName] || Theme.fill
            Text {
                anchors.centerIn: parent
                text: stage.stateName === "success" ? "✓" : stage.stateName === "failed" ? "!" : stage.number
                color: ({ running: "white", success: Theme.success,
                          failed: Theme.danger })[stage.stateName] || Theme.textMuted
                font.weight: Font.DemiBold
            }
        }
        Text {
            x: 39
            y: 12
            height: 30
            verticalAlignment: Text.AlignVCenter
            text: stage.title
            color: stage.stateName === "running" ? Theme.primary : Theme.text
            font.weight: Font.DemiBold
        }
        Flow {
            id: steps
            x: 132
            y: 12
            width: parent.width - x
            spacing: 5
            Repeater {
                model: stage.number === 1 ? ui.navPills.length : stage.stepIds
                StepPill {
                    readonly property string stepKey: stage.number === 1 ? "" : modelData
                    readonly property var info: stepKey ? ui.steps[stepKey] : ui.navPills[index]
                    text: info.text
                    tip: info.tooltip
                    stepState: info.state
                    stepNumber: stage.number === 2 ? 0 : index + 1
                    compact: stage.number === 1 && steps.width < 620
                    onClicked: stepKey ? backend.runStep(stepKey) : backend.jumpToStep(index)
                }
            }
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

    property bool logsOnly: false

    component AppMark: Rectangle {
        radius: width * 0.28
        color: Theme.primary
        Shape {
            width: 40
            height: 40
            anchors.centerIn: parent
            scale: parent.width / 40
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillColor: "#FFFFFF"
                PathSvg { path: "M20 5 L29 20 L24 20 L20 13 L16 20 L11 20 Z" }
            }
            ShapePath {
                strokeWidth: -1
                fillColor: "#A8CEFF"
                PathSvg { path: "M7 19 L16 25 L7 31 Z M33 19 L33 31 L24 25 Z" }
            }
            ShapePath {
                strokeWidth: -1
                fillColor: "#FFFFFF"
                PathSvg { path: "M8 32 L17.5 26 L20 27.6 L22.5 26 L32 32 Z M12 22 L28 22 L20 25.8 Z" }
            }
        }
    }

    component RailAction: T.Button {
        id: railButton
        required property string symbol
        property bool selected: false
        Layout.alignment: Qt.AlignHCenter
        implicitWidth: 76
        implicitHeight: 64
        hoverEnabled: true
        background: Item {
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                y: 3
                width: 56
                height: 32
                radius: 16
                color: railButton.selected || railButton.down ? Theme.primarySoftHover
                     : railButton.hovered || railButton.activeFocus ? Theme.fillHover : "transparent"
                Behavior on color { ColorAnimation { duration: Theme.fast } }
                Glyph {
                    anchors.centerIn: parent
                    code: railButton.symbol
                    font.pixelSize: 19
                    color: railButton.selected ? Theme.primary : Theme.textSecondary
                }
            }
        }
        contentItem: Text {
            text: railButton.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignBottom
            bottomPadding: 7
            font.pixelSize: 12
            font.weight: railButton.selected ? Font.DemiBold : Font.Normal
            color: railButton.selected ? Theme.primary : Theme.textSecondary
        }
    }

    ColumnLayout {
        id: rail
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.topMargin: 15
        anchors.bottomMargin: 12
        width: 84
        spacing: 4
        AppMark {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 36
            Layout.preferredHeight: 36
            Layout.bottomMargin: 14
        }
        RailAction { text: "概览"; symbol: "\uE80F"; selected: !window.logsOnly; onClicked: window.logsOnly = false }
        RailAction { text: "日志"; symbol: "\uE9D5"; selected: window.logsOnly; onClicked: window.logsOnly = true }
        RailAction { text: "采集模板"; symbol: "\uE722"; onClicked: captureDialog.open() }
        Item { Layout.fillHeight: true }
        RailAction { text: "设置"; symbol: "\uE713"; onClicked: settingsDialog.open() }
        RailAction { text: "关于"; symbol: "\uE946"; onClicked: aboutDialog.open() }
    }

    component OptionCard: Card {
        id: option
        required property string label
        required property string symbol
        default property alias controls: optionRow.data
        Layout.fillWidth: true
        implicitHeight: 96
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 10
            RowLayout {
                spacing: 8
                Glyph { code: option.symbol; color: Theme.primary; font.pixelSize: 16 }
                SectionTitle { text: option.label }
            }
            RowLayout { id: optionRow; Layout.fillWidth: true; Layout.preferredHeight: 34; spacing: 6 }
        }
    }

    ColumnLayout {
        anchors.left: rail.right
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.rightMargin: 16
        anchors.topMargin: 15
        anchors.bottomMargin: 16
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: window.logsOnly ? "运行日志" : "概览"; font.pixelSize: 21; font.weight: Font.DemiBold; color: Theme.text }
            Item { Layout.fillWidth: true }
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
                text: bindArea.pressed ? "松开完成绑定" : ui.connected ? "WeGame 已连接" : "WeGame 未连接"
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
                    text: [ui.connTitle, ui.connSubtitle, ui.connTooltip, "拖到 WeGame 窗口手动绑定"].filter(Boolean).join("\n")
                }
            }
        }

        RowLayout {
            visible: !window.logsOnly
            enabled: !ui.controlsLocked
            Layout.fillWidth: true
            spacing: 12
            OptionCard {
                label: "运行模式"
                symbol: "\uE9D9"
                Layout.preferredWidth: 284
                Segmented {
                    Layout.fillWidth: true
                    options: [{ label: "半自动", value: "semi_auto" }, { label: "全自动·开发中", value: "full_auto" }]
                    segmentWidth: 96
                    tip: "全自动模式目前只执行到第四阶段的地图恢复请求。"
                    value: ui.operationMode
                    onChosen: (value) => backend.setOperationMode(value)
                }
                AppButton {
                    visible: !window.semiAuto
                    kind: "soft"
                    glyph: ""
                    tip: "全自动设置"
                    onClicked: fullAutoSheet.open()
                }
            }
            OptionCard {
                label: "目标地图"
                symbol: "\uE707"
                Layout.preferredWidth: 218
                Segmented {
                    Layout.fillWidth: true
                    enabled: ui.mapEnabled
                    segmentWidth: 78
                    options: [{ label: "长弓溪谷", value: "changgong" }, { label: "AZ3", value: "az3" }]
                    value: ui.mapId
                    tip: ui.mapEnabled ? "" : "任务执行或保留继续进度时不能切换地图"
                    onChosen: (value) => backend.setMapId(value)
                }
            }
            OptionCard {
                label: "匹配选项"
                symbol: "\uE716"
                Layout.preferredWidth: 174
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
                        color: fillToggle.checked ? Theme.primary : "#CBD5E1"
                        Rectangle {
                            x: 3 + fillToggle.visualPosition * 16
                            y: 3
                            width: 16
                            height: 16
                            radius: 8
                            color: "white"
                            Behavior on x { NumberAnimation { duration: Theme.fast } }
                        }
                    }
                    Tip { visible: fillToggle.hovered; text: "行动前检查补齐队友，未勾选时自动开启" }
                    checked: ui.fillTeammates
                    onToggled: {
                        backend.setFillTeammates(checked)
                        checked = Qt.binding(() => ui.fillTeammates)
                    }
                }
            }
        }

        Card {
            Layout.fillWidth: true
            implicitHeight: 66
            color: Theme.primarySoft
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 18
                anchors.rightMargin: 14
                spacing: 8

                Text {
                    Layout.fillWidth: true
                    font.pixelSize: 15
                    text: ui.statusText
                    color: ({ running: Theme.primary, success: Theme.success, failed: Theme.danger })[ui.statusState] || Theme.text
                    elide: Text.ElideRight
                    font.weight: Font.Medium
                    HoverHandler { id: statusHover }
                    Tip {
                        visible: ui.statusTooltip !== "" && statusHover.hovered
                        text: ui.statusTooltip
                    }
                }
                AppButton {
                    kind: "primary"
                    glyph: ""
                    text: "开始卡邮件"
                    enabled: ui.startEnabled
                    onClicked: backend.startCardMail()
                }
                AppButton {
                    kind: ui.paused ? "soft" : "tonal"
                    glyph: ""
                    text: "继续"
                    tip: "继续执行 (Ctrl+F12)"
                    enabled: ui.continueEnabled
                    onClicked: backend.continueNavigation()
                }
                AppButton {
                    kind: "danger"
                    glyph: ""
                    text: "停止"
                    tip: "停止任务 (Shift+F12)"
                    enabled: ui.stopEnabled
                    onClicked: backend.emergencyStop()
                }
            }
        }

        // ── Flow and log ─────────────────────────────────────────────────
        SplitView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: Qt.Vertical

            handle: Item {
                id: grip
                implicitHeight: 12

                Rectangle {
                    anchors.centerIn: parent
                    width: 40
                    height: 4
                    radius: 2
                    color: "#B8BECC"
                    opacity: grip.SplitHandle.hovered || grip.SplitHandle.pressed ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                }
            }

            ScrollView {
                id: stepperScroll
                visible: !window.logsOnly
                SplitView.preferredHeight: stepperCard.implicitHeight
                SplitView.minimumHeight: 124
                contentWidth: availableWidth
                contentHeight: stepperCard.implicitHeight
                clip: true

                Card {
                    id: stepperCard
                    width: stepperScroll.availableWidth
                    height: implicitHeight
                    implicitHeight: stepper.implicitHeight + 28
                    enabled: !ui.controlsLocked

                    ColumnLayout {
                        id: stepper
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.leftMargin: 16
                        anchors.rightMargin: 16
                        anchors.topMargin: 14
                        spacing: 0

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: false
                            Layout.bottomMargin: 8
                            spacing: 8

                            SectionTitle { text: "执行流程" }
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
                                tip: "单步：完成一个动作后暂停；阶段：完成当前阶段后停止；连续：衔接后续阶段"
                                onChosen: (value) => backend.setExecutionMode(value)
                            }
                            AppButton {
                                kind: "soft"
                                glyph: ""
                                text: "接管导航"
                                tip: "检测游戏窗口并自动推进游戏菜单与模式步骤"
                                onClicked: backend.takeoverNavigation()
                            }
                            AppButton {
                                kind: "ghost"
                                glyph: ""
                                text: "重置状态"
                                enabled: !ui.controlsLocked && (!ui.stopEnabled || ui.paused)
                                tip: "重置所有步骤状态为待命"
                                onClicked: backend.resetStates()
                            }
                        }

                        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }
                        Stage { number: 1; title: "游戏导航" }
                        Stage { number: 2; title: "隔离 Pak"; stepIds: ["rename_pak", "open_paks"] }
                        Stage {
                            number: 3
                            title: "资源与重启"
                            stepIds: ["wait_wegame", "click_more", "assets_manage", "delete_map", "restart_game"]
                        }
                        Stage {
                            number: 4
                            title: "返回与恢复"
                            stepIds: window.semiAuto ? ["detect_result", "restore_pak", "redownload_map", "warehouse"]
                                                  : ["detect_result", "restore_pak", "redownload_map"]
                        }
                        Stage {
                            visible: !window.semiAuto
                            number: 5
                            title: "战备整备"
                            stepIds: ["claim_mail", "select_safebox", "custom_loadout"]
                        }
                        Stage {
                            visible: !window.semiAuto
                            number: 6
                            title: "重连与循环"
                            stepIds: ["wait_map_recovery", "switch_mode_reconnect", "suicide_exit", "loop_stage_one"]
                        }
                    }
                }
            }

            Card {
                SplitView.fillHeight: true
                SplitView.minimumHeight: 150

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    anchors.topMargin: 12
                    anchors.bottomMargin: 14
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: false
                        spacing: 6

                        SectionTitle { text: window.logsOnly ? "全部记录" : "运行日志" }
                        AppButton {
                            kind: "ghost"
                            glyph: window.logsOnly ? "\uE73F" : "\uE740"
                            tip: window.logsOnly ? "返回概览" : "展开日志"
                            implicitHeight: 28
                            onClicked: window.logsOnly = !window.logsOnly
                        }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            kind: "ghost"
                            glyph: ""
                            text: "复制"
                            tip: "复制当前所有运行日志"
                            implicitHeight: 30
                            onClicked: backend.copyLog()
                        }
                        AppButton {
                            kind: "ghost"
                            glyph: ""
                            text: "清空"
                            tip: "清空当前显示的日志"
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
            const follow = logText.selectedText === ""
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
                    placeholderText: "请选择包含 DeltaForce 文件夹的安装目录"
                    onEditingFinished: backend.setGameDir(text)
                }
                AppButton { text: "浏览…"; onClicked: backend.chooseGameDir() }
            }
            Text { text: "WeGame 会自动连接。需要手动绑定时，将顶部连接状态拖到 WeGame 窗口。"; color: Theme.textMuted }

            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }
            RowLayout {
                SectionTitle { text: "软件更新" }
                Item { Layout.fillWidth: true }
                Text { text: "当前版本  " + ui.appVersion; color: Theme.textMuted }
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
                text: "自动安装更新（任务空闲时）"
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
                    text: "循环次数（0 表示无限循环）"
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
                    text: "目标安全箱规格"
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
                    text: "大退删地图重进后安全箱会重置为 2 格，设置后会在阶段五自动切回目标规格。"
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
                    text: "用于领回上一轮卡进邮件的金胸挂、红包等无法在交易行购买的物品。"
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
                text: "输入模板名称（不含 .png），然后框选目标区域；框选时按 Esc 取消。同名模板会被覆盖。"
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
