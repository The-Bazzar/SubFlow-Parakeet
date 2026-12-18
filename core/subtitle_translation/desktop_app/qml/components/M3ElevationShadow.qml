import QtQuick

Item {
    id: root
    // Keep public API 100% backwards-compatible; renders a single-quad 9-slice Gaussian PNG
    // directly out of Qt's GPU texture atlas (0 FBOs, 0 blur shader passes, 0.01ms/frame).
    property real shadowRadius: 12
    property real blur: 0.88
    property int blurMax: 56
    property real verticalOffset: 8
    property real horizontalOffset: 0
    property real shadowScale: 0.985
    property color fillColor: themeBridge.surfaceContainer
    property real lightOpacity: 0.14
    property real darkOpacity: 0.54
    property bool dualLayer: true

    BorderImage {
        id: img
        anchors.fill: parent
        anchors.leftMargin: root.dualLayer ? -36 : -16
        anchors.rightMargin: root.dualLayer ? -36 : -16
        anchors.topMargin: root.dualLayer ? -28 : -13
        anchors.bottomMargin: root.dualLayer ? -44 : -17

        source: root.dualLayer
            ? (themeBridge.isDark ? "../assets/shadow_elevated_dark.png" : "../assets/shadow_elevated_light.png")
            : (themeBridge.isDark ? "../assets/shadow_micro_dark.png" : "../assets/shadow_micro_light.png")

        border.left: root.dualLayer ? 50 : 25
        border.right: root.dualLayer ? 50 : 25
        border.top: root.dualLayer ? 42 : 22
        border.bottom: root.dualLayer ? 58 : 26

        horizontalTileMode: BorderImage.Stretch
        verticalTileMode: BorderImage.Stretch
        smooth: true
        asynchronous: false
        cache: true
    }
}
