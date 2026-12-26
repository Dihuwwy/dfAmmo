import QtQuick
import DfUi

// Single-choice selector with a sliding indicator.
Rectangle {
    id: root

    property var options: []      // [{ label, value }]
    property var value
    property int segmentWidth: 88
    property string tip: ""
    signal chosen(var value)

    readonly property int currentIndex: {
        for (let i = 0; i < options.length; i++)
            if (options[i].value === value)
                return i
        return -1
    }

    implicitHeight: Theme.controlHeight
    implicitWidth: options.length * segmentWidth + 6
    readonly property real cellWidth: (width - 6) / options.length
    radius: Theme.radius
    color: Theme.fill
    opacity: enabled ? 1 : 0.55
    activeFocusOnTab: true
    border.width: activeFocus ? 1 : 0
    border.color: Theme.primary

    Keys.onLeftPressed: root.chooseRelative(-1)
    Keys.onRightPressed: root.chooseRelative(1)

    function chooseRelative(offset) {
        const index = Math.min(options.length - 1, Math.max(0, currentIndex + offset))
        if (index >= 0 && index !== currentIndex)
            chosen(options[index].value)
    }

    Rectangle {
        visible: root.currentIndex >= 0
        x: 3 + root.currentIndex * root.cellWidth
        y: 3
        width: root.cellWidth
        height: root.height - 6
        radius: Theme.radius - 3
        color: Theme.dark ? Theme.fillPressed : Theme.card
        Behavior on x { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    }

    Row {
        x: 3
        y: 3

        Repeater {
            model: root.options

            Item {
                width: root.cellWidth
                height: root.height - 6

                Text {
                    anchors.centerIn: parent
                    text: modelData.label
                    font.weight: index === root.currentIndex ? Font.DemiBold : Font.Normal
                    color: index === root.currentIndex ? Theme.text : hover.hovered ? Theme.primary : Theme.textSecondary
                    Behavior on color { ColorAnimation { duration: Theme.fast } }
                }
                HoverHandler { id: hover }
                TapHandler {
                    onTapped: {
                        root.forceActiveFocus(Qt.MouseFocusReason)
                        if (modelData.value !== root.value)
                            root.chosen(modelData.value)
                    }
                }
            }
        }
    }

    HoverHandler { id: rootHover }
    Tip {
        visible: root.tip !== "" && rootHover.hovered
        text: root.tip
    }
}
