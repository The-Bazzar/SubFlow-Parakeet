import QtQuick

Rectangle {
    id: root
    property bool elevated: false
    property bool interactive: false
    property bool hovered: false
    property int cardRadius: 14

    radius: cardRadius
    color: {
        if (interactive && hovered) return themeBridge.surfaceHigh
        return themeBridge.surfaceContainer
    }
    border.width: 1
    border.color: (interactive && hovered) ? themeBridge.outline : themeBridge.outlineVariant

    Behavior on color { ColorAnimation { duration: 150; easing.type: Easing.OutQuint } }
    Behavior on border.color { ColorAnimation { duration: 150; easing.type: Easing.OutQuint } }

    // Subtle dark-mode top inner sheen (avoid overlapping light-mode border at 150% DPI)
    Rectangle {
        visible: themeBridge.isDark
        z: 10
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: root.cardRadius
        anchors.rightMargin: root.cardRadius
        anchors.topMargin: 1
        height: 1
        color: "#ffffff"
        opacity: (root.interactive && root.hovered) ? 0.10 : 0.045
        Behavior on opacity { NumberAnimation { duration: 150 } }
    }
}
