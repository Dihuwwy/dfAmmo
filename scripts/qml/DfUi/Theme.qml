pragma Singleton
import QtQuick

// Design tokens. Controls are separated by fill colour, never by hairline
// borders, so edges stay even at fractional display scales.
QtObject {
    property bool dark: false
    readonly property color onPrimary: card
    readonly property color track: dark ? "#66666D" : "#C2C2C9"
    readonly property color stepFill: dark ? "#2C2C2F" : "#F7F7F8"
    readonly property color window: dark ? "#18181A" : "#F6F6F7"
    readonly property color line: dark ? "#363639" : "#EAEAEC"
    readonly property color card: dark ? "#202022" : "#FFFFFF"
    readonly property color fill: dark ? "#2C2C2F" : "#F0F0F2"
    readonly property color fillHover: dark ? "#323236" : "#ECECEE"
    readonly property color fillPressed: dark ? "#3B3B40" : "#E6E6EA"
    readonly property color primary: text
    readonly property color primaryHover: textSecondary
    readonly property color primaryPressed: textMuted
    readonly property color primarySoft: fill
    readonly property color primarySoftHover: fillPressed
    readonly property color text: dark ? "#F2F2F3" : "#202024"
    readonly property color textSecondary: dark ? "#D0D0D5" : "#45454B"
    readonly property color textMuted: dark ? "#ABABB4" : "#707078"
    readonly property color textDisabled: dark ? "#85858B" : "#A9A9AF"
    readonly property color success: dark ? "#83D6A6" : "#15803D"
    readonly property color successSoft: dark ? "#1B3B33" : "#DCFCE7"
    readonly property color danger: dark ? "#FFB4AB" : "#DC2626"
    readonly property color dangerSoft: dark ? "#482A2F" : "#FDECEC"
    readonly property color dangerSoftHover: dark ? "#65343B" : "#FBD5D5"
    readonly property color warning: dark ? "#F8C56B" : "#D97706"
    readonly property color warningSoft: dark ? "#46341D" : "#FEF3C7"
    readonly property color logSurface: dark ? "#1B1B1E" : "#F8F8F9"

    readonly property int radius: 9
    readonly property int cardRadius: 14
    readonly property int controlHeight: 34
    readonly property int fast: 120
}
