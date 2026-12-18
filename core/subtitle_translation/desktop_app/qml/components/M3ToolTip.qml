import QtQuick
import QtQuick.Controls

ToolTip {
    id: control
    property real animScale: 1.0
    delay: 380
    timeout: 5500
    margins: 10
    padding: 0
    leftPadding: 11
    rightPadding: 11
    topPadding: 7
    bottomPadding: 7
    transformOrigin: Item.Bottom
    scale: themeBridge.uiZoom * animScale

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 150; easing.type: Easing.OutCubic }
            NumberAnimation { target: control; property: "animScale"; from: 0.94; to: 1.0; duration: 185; easing.type: Easing.OutQuint }
        }
    }
    exit: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 115; easing.type: Easing.OutCubic }
            NumberAnimation { target: control; property: "animScale"; from: 1.0; to: 0.96; duration: 115; easing.type: Easing.OutCubic }
        }
    }

    background: Item {
        M3ElevationShadow {
            anchors.fill: tipBox
            shadowRadius: tipBox.radius
            blur: 0.68
            verticalOffset: 4
            fillColor: tipBox.color
            lightOpacity: 0.18
            darkOpacity: 0.52
        }

        Rectangle {
            id: tipBox
            anchors.fill: parent
            radius: 8
            color: themeBridge.isDark ? "#2d323e" : "#1f2430"
            border.width: 1
            border.color: themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.12) : Qt.rgba(1, 1, 1, 0.08)
        }
    }

    Text {
        id: measureText
        visible: false
        text: control.text
        font.family: Icons.uiFont
        font.pixelSize: 12
    }

    contentItem: Item {
        implicitWidth: Math.min(280, measureText.implicitWidth)
        implicitHeight: tipText.implicitHeight

        Text {
            id: tipText
            width: parent.implicitWidth
            text: control.text
            font.family: Icons.uiFont
            font.pixelSize: 12
            lineHeight: 1.32
            wrapMode: Text.Wrap
            color: "#f4f6fb"
        }
    }
}
