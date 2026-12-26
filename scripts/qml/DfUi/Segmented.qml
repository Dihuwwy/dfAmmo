import QtQuick
import DfUi

// Desktop tabs with a sliding underline.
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
    radius: 4
    color: "transparent"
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
        x: 3 + root.currentIndex * root.segmentWidth
        y: root.height - 3
        width: root.segmentWidth
        height: 2
        radius: 1
        color: Theme.primary
        Behavior on x { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    }

    Row {
        x: 3
        y: 3

        Repeater {
            model: root.options

            Rectangle {
                radius: 4
                color: hover.hovered ? Theme.primarySoft : "transparent"
                width: root.segmentWidth
                height: root.height - 6

                Text {
                    anchors.centerIn: parent
                    text: modelData.label
                    font.weight: index === root.currentIndex ? Font.DemiBold : Font.Medium
                    color: index === root.currentIndex || hover.hovered ? Theme.primary : Theme.textSecondary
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
