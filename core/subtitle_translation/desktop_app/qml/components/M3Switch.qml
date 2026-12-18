import QtQuick

Item {
    id: root
    property bool checked: false
    property string onText: ""
    property string offText: ""

    signal toggled(bool checked)

    activeFocusOnTab: enabled
    implicitWidth: track.width + (labelText.visible ? labelText.implicitWidth + 8 : 0)
    implicitHeight: 28
    opacity: enabled ? 1.0 : 0.45

    Keys.onPressed: function(event) {
        if (!root.enabled) return
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            root.checked = !root.checked
            root.toggled(root.checked)
            event.accepted = true
        }
    }

    Rectangle {
        anchors.fill: track
        anchors.margins: -3
        radius: track.radius + 3
        color: "transparent"
        border.width: 2
        border.color: Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.72 : 0.55)
        opacity: root.activeFocus && root.enabled ? 1.0 : 0.0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    }

    Rectangle {
        id: track
        width: 46
        height: 26
        radius: 13
        anchors.verticalCenter: parent.verticalCenter
        color: root.checked ? themeBridge.primary : (ma.containsMouse ? themeBridge.surfaceHigh : themeBridge.surfaceHighest)
        border.width: root.checked ? 0 : 1
        border.color: ma.containsMouse ? themeBridge.onSurfaceVariant : themeBridge.outline

        Behavior on color { ColorAnimation { duration: 150; easing.type: Easing.OutQuint } }
        Behavior on border.color { ColorAnimation { duration: 140 } }

        Rectangle {
            id: thumb
            property real baseSize: root.checked ? 20 : 16
            width: ma.pressed ? baseSize + 4 : baseSize
            height: baseSize
            radius: height / 2
            anchors.verticalCenter: parent.verticalCenter
            x: root.checked ? (track.width - width - 3) : 4
            color: root.checked ? themeBridge.onPrimary : themeBridge.onSurfaceVariant

            Behavior on x {
                SpringAnimation { spring: 9.0; damping: 0.62; epsilon: 0.2 }
            }
            Behavior on width { NumberAnimation { duration: 130; easing.type: Easing.OutQuint } }
            Behavior on height { NumberAnimation { duration: 130; easing.type: Easing.OutQuint } }
            Behavior on color { ColorAnimation { duration: 140 } }
        }
    }

    Text {
        id: labelText
        visible: (root.checked ? root.onText : root.offText).length > 0
        anchors.left: track.right
        anchors.leftMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        text: root.checked ? root.onText : root.offText
        font.family: Icons.uiFont
        font.pixelSize: 13
        color: themeBridge.onSurfaceVariant
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onPressed: if (root.activeFocus) root.focus = false
        onClicked: {
            root.checked = !root.checked
            root.toggled(root.checked)
        }
    }
}
