import QtQuick
import QtQuick.Templates as T
import DfUi

T.Button {
    id: control

    // idle | running | current | success | failed | skipped
    property string stepState: "idle"
    property string tip: ""
    property bool compact: false

    readonly property bool active: stepState === "running" || stepState === "current"
    readonly property bool skipped: stepState === "skipped"
    implicitHeight: 28
    implicitWidth: implicitContentWidth + leftPadding + rightPadding
    leftPadding: compact ? 7 : 10
    rightPadding: leftPadding
    hoverEnabled: true
    font.pixelSize: 13

    background: Rectangle {
        radius: Theme.radius
        color: control.down ? Theme.fillPressed
             : control.stepState === "failed" ? Theme.dangerSoft
             : control.active ? Theme.primarySoft
             : control.hovered ? Theme.fillHover
             : control.stepState === "success" ? Theme.successSoft : "#F6F7F8"
        border.color: control.active || control.activeFocus ? Theme.primary : "transparent"
    }
    contentItem: Text {
        text: control.text
        font: control.font
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        color: control.stepState === "failed" ? Theme.danger
             : control.stepState === "success" ? Theme.success
             : control.active || control.hovered ? Theme.primary
             : !control.enabled || control.skipped ? Theme.textDisabled : Theme.textSecondary
    }

    Tip {
        visible: control.tip !== "" && control.hovered
        text: control.tip
    }
}
