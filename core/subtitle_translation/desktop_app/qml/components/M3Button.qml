import QtQuick
import QtQuick.Layouts

Item {
    id: root
    property string text: ""
    property string iconGlyph: ""
    property string variant: "outlined" // primary | tonal | outlined | subtle | danger
    property bool checked: false
    property int buttonHeight: 36
    property int buttonRadius: 9
    property int horizontalPadding: text.length > 0 ? 14 : 9
    property string tooltipText: ""
    property int tooltipDelay: 380
    readonly property bool hovered: ma.containsMouse

    signal clicked()

    activeFocusOnTab: enabled
    implicitHeight: buttonHeight
    implicitWidth: Math.max(buttonHeight, row.implicitWidth + horizontalPadding * 2)
    opacity: enabled ? 1.0 : 0.42

    scale: (ma.pressed || _keyPressed) && enabled ? 0.965 : 1.0
    property bool _keyPressed: false
    Behavior on scale {
        SpringAnimation { spring: 6.0; damping: 0.48; epsilon: 0.002 }
    }

    Keys.onPressed: function(event) {
        if (!root.enabled) return
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            if (!event.isAutoRepeat) root._keyPressed = true
            event.accepted = true
        }
    }
    Keys.onReleased: function(event) {
        if (!root.enabled) return
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            if (!event.isAutoRepeat && root._keyPressed) {
                root._keyPressed = false
                root.clicked()
            }
            event.accepted = true
        }
    }
    onActiveFocusChanged: if (!activeFocus) _keyPressed = false

    // Keyboard-only focus halo (:focus-visible parity)
    Rectangle {
        anchors.fill: parent
        anchors.margins: -3
        radius: root.buttonRadius + 3
        color: "transparent"
        border.width: 2
        border.color: Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.72 : 0.55)
        opacity: root.activeFocus && root.enabled ? 1.0 : 0.0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    }

    Rectangle {
        id: bg
        anchors.fill: parent
        radius: root.buttonRadius
        color: {
            if (root.variant === "primary" || root.checked) return themeBridge.primary
            if (root.variant === "tonal") return themeBridge.primaryContainer
            if (root.variant === "danger") return themeBridge.dangerContainer
            if (root.variant === "subtle") return ma.containsMouse ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0)
            return ma.containsMouse ? themeBridge.surfaceHigh : themeBridge.surfaceContainer
        }
        border.width: (root.variant === "outlined" && !root.checked) ? 1 : 0
        border.color: ma.containsMouse ? themeBridge.outline : themeBridge.outlineVariant

        Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
        Behavior on border.color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }

        // Subtle top specular highlight on filled primary/checked buttons
        Rectangle {
            visible: root.variant === "primary" || root.checked
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: root.buttonRadius
            anchors.rightMargin: root.buttonRadius
            anchors.topMargin: 1
            height: 1
            color: "#ffffff"
            opacity: themeBridge.isDark ? 0.18 : 0.24
        }

        // Hover / press state layer
        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: {
                if (root.variant === "primary" || root.checked)
                    return (ma.pressed || root._keyPressed) ? Qt.rgba(0, 0, 0, 0.16) : (ma.containsMouse ? Qt.rgba(1, 1, 1, 0.10) : Qt.rgba(1, 1, 1, 0.0))
                return (ma.pressed || root._keyPressed) ? Qt.rgba(0.5, 0.5, 0.5, 0.14) : (ma.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.06) : Qt.rgba(0.5, 0.5, 0.5, 0.0))
            }
            Behavior on color { ColorAnimation { duration: 110 } }
        }
    }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: (root.iconGlyph.length > 0 && root.text.length > 0) ? 7 : 0

        Text {
            visible: root.iconGlyph.length > 0
            text: root.iconGlyph
            font.family: Icons.iconFont
            font.pixelSize: 13
            color: fgColor()
            Behavior on color { ColorAnimation { duration: 130 } }
        }

        Text {
            visible: root.text.length > 0
            text: root.text
            font.family: Icons.uiFont
            font.pixelSize: 13
            font.weight: (root.variant === "primary" || root.variant === "tonal" || root.checked) ? Font.DemiBold : Font.Normal
            color: fgColor()
            Behavior on color { ColorAnimation { duration: 130 } }
        }
    }

    function fgColor() {
        if (root.variant === "primary" || root.checked) return themeBridge.onPrimary
        if (root.variant === "tonal") return themeBridge.onPrimaryContainer
        if (root.variant === "danger") return themeBridge.danger
        return themeBridge.onSurface
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onPressed: if (root.activeFocus) root.focus = false
        onClicked: root.clicked()
    }

    M3ToolTip {
        visible: root.tooltipText.length > 0 && ma.containsMouse
        delay: root.tooltipDelay
        text: root.tooltipText
    }
}
