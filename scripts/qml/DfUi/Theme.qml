pragma Singleton
import QtQuick

// Design tokens. Controls are separated by fill colour, never by hairline
// borders, so edges stay even at fractional display scales.
QtObject {
    property bool dark: false
    readonly property color onPrimary: dark ? "#102E57" : "#FFFFFF"
    readonly property color track: dark ? "#546071" : "#CBD5E1"
    readonly property color stepFill: dark ? "#292F3A" : "#F3F6FA"
    readonly property color window: dark ? "#14161C" : "#F1F4F9"
    readonly property color line: dark ? "#353B47" : "#E2E8F0"
    readonly property color card: dark ? "#1E222B" : "#FFFFFF"
    readonly property color fill: dark ? "#292F3A" : "#EDF0F6"
    readonly property color fillHover: dark ? "#363E4D" : "#E1E7F3"
    readonly property color fillPressed: dark ? "#414D61" : "#D3DCEE"
    readonly property color primary: dark ? "#A8C7FA" : "#0B57D0"
    readonly property color primaryHover: dark ? "#C3D9FF" : "#1B66C9"
    readonly property color primaryPressed: dark ? "#86AFF0" : "#0842A0"
    readonly property color primarySoft: dark ? "#233550" : "#E8F0FE"
    readonly property color primarySoftHover: dark ? "#314B71" : "#D3E3FD"
    readonly property color text: dark ? "#E8EAF0" : "#191C20"
    readonly property color textSecondary: dark ? "#CED4DF" : "#44474E"
    readonly property color textMuted: dark ? "#A1ADBF" : "#64748B"
    readonly property color textDisabled: dark ? "#828C9D" : "#A9ABB4"
    readonly property color success: dark ? "#83D6A6" : "#15803D"
    readonly property color successSoft: dark ? "#1B3B33" : "#DCFCE7"
    readonly property color danger: dark ? "#FFB4AB" : "#DC2626"
    readonly property color dangerSoft: dark ? "#482A2F" : "#FDECEC"
    readonly property color dangerSoftHover: dark ? "#65343B" : "#FBD5D5"
    readonly property color warning: dark ? "#F8C56B" : "#D97706"
    readonly property color warningSoft: dark ? "#46341D" : "#FEF3C7"
    readonly property color logSurface: dark ? "#171A21" : "#F7F9FC"

    readonly property int radius: 12
    readonly property int cardRadius: 18
    readonly property int controlHeight: 34
    readonly property int fast: 120
}
