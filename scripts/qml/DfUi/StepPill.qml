import QtQuick
import QtQuick.Templates as T
import DfUi

T.Button {
    id: control

    // idle | running | current | success | failed | skipped
    property string stepState: "idle"
    property string tip: ""
    property bool compact: false
    property int stepNumber: 0
    readonly property bool active: stepState === "running" || stepState === "current"
    readonly property bool done: stepState === "success"
    readonly property bool failed: stepState === "failed"
    readonly property color foreground: failed ? Theme.danger : done ? Theme.success
        : active || hovered ? Theme.primary
        : !enabled || stepState === "skipped" ? Theme.textDisabled : Theme.textSecondary

    implicitHeight: 34
    implicitWidth: implicitContentWidth + leftPadding + rightPadding
    leftPadding: compact ? 4 : 9
    rightPadding: leftPadding
    hoverEnabled: true
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    font.pixelSize: 13

    background: Rectangle {
        radius: 8
        color: control.down ? Theme.primarySoftHover
             : control.failed ? Theme.dangerSoft
             : control.active ? Theme.primarySoftHover
             : control.hovered || control.activeFocus ? Theme.primarySoft
             : control.done ? Theme.successSoft : Theme.stepFill
        border.color: control.active || control.activeFocus ? Theme.primary
                    : control.hovered ? Theme.primary : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }

    contentItem: Row {
        spacing: 5
        Text {
            visible: control.stepNumber > 0
            width: 11
            horizontalAlignment: Text.AlignHCenter
            anchors.verticalCenter: parent.verticalCenter
            text: control.done ? "✓" : control.failed ? "!" : control.stepNumber
            color: control.stepState === "idle" ? Theme.textMuted : control.foreground
            font.pixelSize: 11
            font.weight: Font.DemiBold
        }
        Text {
            text: control.text
            font: control.font
            color: control.foreground
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    Tip {
        visible: control.tip !== "" && control.hovered
        text: control.tip
    }
}
