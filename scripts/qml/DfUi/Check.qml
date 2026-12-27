import QtQuick
import QtQuick.Templates as T
import DfUi

T.CheckBox {
    id: control

    property string tip: ""

    implicitHeight: 24
    implicitWidth: implicitContentWidth
    spacing: 8
    hoverEnabled: true

    indicator: Rectangle {
        y: (control.height - height) / 2
        width: 18
        height: 18
        radius: 6
        color: !control.enabled ? Theme.fill
             : control.checked ? (control.hovered ? Theme.primaryHover : Theme.primary)
             : control.hovered ? Theme.textMuted : Theme.track
        Behavior on color { ColorAnimation { duration: Theme.fast } }

        Glyph {
            anchors.centerIn: parent
            code: ""
            font.pixelSize: 12
            font.weight: Font.DemiBold
            color: control.enabled ? Theme.card : Theme.textMuted
            scale: control.checked ? 1 : 0
            Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutBack } }
        }
    }

    contentItem: Text {
        leftPadding: control.indicator.width + control.spacing
        text: control.text
        font: control.font
        color: control.enabled ? Theme.textSecondary : Theme.textDisabled
        verticalAlignment: Text.AlignVCenter
    }

    Tip {
        visible: control.tip !== "" && control.hovered
        text: control.tip
    }
}
