pragma Singleton
import QtQuick

// Neutral desktop surfaces with a single indigo accent.
QtObject {
    readonly property color window: "#F5F5F7"
    readonly property color line: "#E4E4EA"
    readonly property color card: "#FFFFFF"
    readonly property color fill: "#EFEFF3"
    readonly property color fillHover: "#E6E6EC"
    readonly property color fillPressed: "#DCDDE6"
    readonly property color primary: "#494AC4"
    readonly property color primaryHover: "#5859D3"
    readonly property color primaryPressed: "#373898"
    readonly property color primarySoft: "#EEEEFF"
    readonly property color primarySoftHover: "#DEDEFC"
    readonly property color text: "#1C1C24"
    readonly property color textSecondary: "#41414E"
    readonly property color textMuted: "#676775"
    readonly property color textDisabled: "#A9ABB4"
    readonly property color success: "#425478"
    readonly property color successSoft: "#E9EEF8"
    readonly property color danger: "#DC2626"
    readonly property color dangerSoft: "#FDECEC"
    readonly property color dangerSoftHover: "#FBD5D5"
    readonly property color warning: "#AE6208"
    readonly property color warningSoft: "#FEF3C7"
    readonly property color logSurface: "#1E1E29"

    readonly property int radius: 5
    readonly property int cardRadius: 8
    readonly property int controlHeight: 32
    readonly property int fast: 120
}
