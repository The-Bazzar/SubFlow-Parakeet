import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    property real animScale: 1.0
    signal confirmed()

    anchors.centerIn: Overlay.overlay
    width: 428
    modal: true
    focus: true
    padding: 24
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    transformOrigin: Item.Center
    scale: themeBridge.uiZoom * animScale

    Overlay.modal: Rectangle {
        color: themeBridge.isDark ? Qt.rgba(0, 0, 0, 0.56) : Qt.rgba(0.06, 0.09, 0.16, 0.28)
        Behavior on opacity { NumberAnimation { duration: 190; easing.type: Easing.OutCubic } }
    }

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 185; easing.type: Easing.OutCubic }
            NumberAnimation { target: root; property: "animScale"; from: 0.93; to: 1.0; duration: 240; easing.type: Easing.OutQuint }
        }
    }
    exit: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 145; easing.type: Easing.OutCubic }
            NumberAnimation { target: root; property: "animScale"; from: 1.0; to: 0.96; duration: 145; easing.type: Easing.OutCubic }
        }
    }

    background: Item {
        M3ElevationShadow {
            anchors.fill: modalCard
            shadowRadius: modalCard.radius
            blur: 0.92
            blurMax: 64
            verticalOffset: 14
            shadowScale: 0.985
            fillColor: modalCard.color
            lightOpacity: 0.20
            darkOpacity: 0.68
        }

        Rectangle {
            id: modalCard
            anchors.fill: parent
            radius: 16
            color: themeBridge.isDark ? "#252a34" : "#ffffff"
            border.width: 1
            border.color: themeBridge.isDark
                ? Qt.rgba(1, 1, 1, 0.11)
                : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.08)
        }
    }

    contentItem: ColumnLayout {
        spacing: 16
        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Rectangle {
                width: 36; height: 36; radius: 18
                color: themeBridge.dangerContainer
                Text {
                    anchors.centerIn: parent
                    text: Icons.warning
                    font.family: Icons.iconFont; font.pixelSize: 15
                    color: themeBridge.danger
                }
            }

            Text {
                Layout.fillWidth: true
                text: "确认退出烤肉工作台"
                font.family: Icons.uiFont; font.pixelSize: 16; font.weight: Font.DemiBold
                color: themeBridge.onSurface
            }
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.Wrap
            lineHeight: 1.4
            text: "当前仍有任务正在运行，退出将立即终止正在运行的任务进程树。确定要关闭吗？"
            font.family: Icons.uiFont; font.pixelSize: 13
            color: themeBridge.onSurfaceVariant
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Item { Layout.fillWidth: true }
            M3Button {
                text: "继续运行"; variant: "outlined"; buttonHeight: 36
                onClicked: root.close()
            }
            M3Button {
                text: "终止并退出"; variant: "danger"; buttonHeight: 36
                onClicked: {
                    root.close()
                    root.confirmed()
                }
            }
        }
    }
}
