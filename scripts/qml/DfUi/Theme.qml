pragma Singleton
import QtQuick

// Design tokens. Controls are separated by fill colour, never by hairline
// borders, so edges stay even at fractional display scales.
QtObject {
    readonly property color window: "#F5F6F7"
    readonly property color line: "#E6E9EB"
    readonly property color card: "#FFFFFF"
    readonly property color fill: "#EFF1F3"
    readonly property color fillHover: "#E4E9EB"
    readonly property color fillPressed: "#D8E0E2"
    readonly property color primary: "#086C61"
    readonly property color primaryHover: "#087F71"
    readonly property color primaryPressed: "#065048"
    readonly property color primarySoft: "#E1F3EE"
    readonly property color primarySoftHover: "#CEEBE4"
    readonly property color text: "#182125"
    readonly property color textSecondary: "#374449"
    readonly property color textMuted: "#637076"
    readonly property color textDisabled: "#A9ABB4"
    readonly property color success: "#177348"
    readonly property color successSoft: "#E9F6EE"
    readonly property color danger: "#DC2626"
    readonly property color dangerSoft: "#FDECEC"
    readonly property color dangerSoftHover: "#FBD5D5"
    readonly property color warning: "#D97706"
    readonly property color warningSoft: "#FEF3C7"
    readonly property color logSurface: "#192327"

    readonly property int radius: 5
    readonly property int cardRadius: 8
    readonly property int controlHeight: 32
    readonly property int fast: 120
}
