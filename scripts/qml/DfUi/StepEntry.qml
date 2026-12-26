import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T
import DfUi

T.Button {
    id: control

    required property string stepState
    property string tip: ""
    property string actionLabel: ""
    readonly property bool highlightedStep: stepState === "running" || stepState === "current"
    implicitHeight: 32
    leftPadding: 8
    rightPadding: leftPadding
    hoverEnabled: true
    HoverHandler { cursorShape: Qt.PointingHandCursor }

    background: Rectangle {
        radius: 7
        color: control.down ? Theme.fillPressed
             : control.hovered || control.visualFocus ? Theme.fill : "transparent"
    }

    contentItem: RowLayout {
        spacing: 9
        ProgressMark { size: 14; status: control.stepState }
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
