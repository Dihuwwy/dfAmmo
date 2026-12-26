import QtQuick
import DfUi

Item {
    id: mark
    required property string status
    property int size: 18
    implicitWidth: size
    implicitHeight: size

    Rectangle {
        anchors.fill: parent
        visible: mark.status !== "success"
        radius: width / 2
        color: "transparent"
        antialiasing: true
        border.width: mark.size > 15 ? 2 : 1
        border.color: mark.status === "failed" ? Theme.danger
                    : mark.status === "current" ? Theme.primary
                    : mark.status === "running" ? Theme.primarySoftHover : Theme.track
    }
    Canvas {
        id: arc
        anchors.fill: parent
        visible: mark.status === "running"
        property color stroke: Theme.primary
        onStrokeChanged: requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            ctx.beginPath()
            ctx.arc(width / 2, height / 2, width / 2 - 1, 0, Math.PI * 1.4)
            ctx.strokeStyle = stroke
            ctx.lineWidth = 2
            ctx.lineCap = "round"
            ctx.stroke()
        }
        RotationAnimator on rotation {
            running: arc.visible
            from: 0
            to: 360
            loops: Animation.Infinite
            duration: 900
        }
    }
    Glyph {
        anchors.centerIn: parent
        visible: mark.status === "success" || mark.status === "failed"
        code: mark.status === "success" ? "\uE73E" : "!"
        color: mark.status === "success" ? Theme.success : Theme.danger
        font.family: mark.status === "success" ? ui.iconFont : ui.uiFont
        font.pixelSize: mark.status === "success" ? mark.size : mark.size - 4
        font.weight: Font.DemiBold
    }
}
