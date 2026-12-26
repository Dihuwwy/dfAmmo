import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T
import DfUi

T.Button {
    id: control

    required property string stepState
    required property int ordinal
    opacity: stepState === "skipped" ? 0.6 : 1
    property string tip: ""
    property string actionLabel: ""
    readonly property bool highlightedStep: stepState === "running" || stepState === "current"
    implicitHeight: 28
    leftPadding: 8
    rightPadding: leftPadding
    hoverEnabled: true
    HoverHandler { cursorShape: Qt.PointingHandCursor }

    background: Rectangle {
        radius: 7
        color: control.down ? Theme.fillPressed
             : control.hovered || control.visualFocus ? Theme.fill
             : control.highlightedStep ? Theme.stepFill : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }

    contentItem: RowLayout {
        spacing: 9
        Item {
            implicitWidth: 18
            implicitHeight: 16
            Text {
                id: numberLabel
                anchors.centerIn: parent
                visible: control.stepState === "idle" || control.stepState === "skipped" || control.stepState === "current"
                text: control.ordinal.toString().padStart(2, "0")
                color: control.highlightedStep ? Theme.text : Theme.textMuted
                font.pixelSize: 11
            }
            ProgressMark {
                anchors.centerIn: parent
                visible: !numberLabel.visible
                size: 14
                status: control.stepState
            }
        }
        Text {
            Layout.fillWidth: true
            text: control.text
            elide: Text.ElideRight
            color: control.stepState === "failed" ? Theme.danger
                 : control.highlightedStep ? Theme.primary
                 : control.stepState === "skipped" ? Theme.textMuted : Theme.textSecondary
            font.weight: control.highlightedStep ? Font.DemiBold : Font.Normal
        }
        Text {
            visible: control.actionLabel !== ""
            text: control.actionLabel
            color: Theme.primary
            font.pixelSize: 12
        }
        Glyph {
            visible: control.enabled && (control.hovered || control.visualFocus)
            code: "\uE768"
            font.pixelSize: 12
            color: Theme.primary
        }
    }

    Tip {
        visible: control.tip !== "" && control.hovered
        text: control.tip
    }
}
