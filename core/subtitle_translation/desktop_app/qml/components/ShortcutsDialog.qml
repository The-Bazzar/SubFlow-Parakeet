import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: root
    objectName: "shortcutsDialog"
    property real animScale: 1.0
    property real hostWidth: 1200

    anchors.centerIn: Overlay.overlay
    width: Math.min(500, Math.max(360, hostWidth - 48))
    modal: true
    focus: true
    padding: 22
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    transformOrigin: Item.Center
    scale: themeBridge.uiZoom * animScale

    Overlay.modal: Rectangle {
        color: themeBridge.isDark ? Qt.rgba(0, 0, 0, 0.56) : Qt.rgba(0.06, 0.09, 0.16, 0.28)
        Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    }

    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 175; easing.type: Easing.OutCubic }
            NumberAnimation { target: root; property: "animScale"; from: 0.94; to: 1.0; duration: 225; easing.type: Easing.OutQuint }
        }
    }
    exit: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 130; easing.type: Easing.OutCubic }
            NumberAnimation { target: root; property: "animScale"; from: 1.0; to: 0.96; duration: 130; easing.type: Easing.OutCubic }
        }
    }

    background: Item {
        M3ElevationShadow {
            anchors.fill: scCard
            shadowRadius: scCard.radius
            blur: 0.92
            blurMax: 64
            verticalOffset: 14
            shadowScale: 0.985
            fillColor: scCard.color
            lightOpacity: 0.20
            darkOpacity: 0.68
        }

        Rectangle {
            id: scCard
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
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: "键盘快捷键"
                font.family: Icons.uiFont; font.pixelSize: 16; font.weight: Font.DemiBold
                color: themeBridge.onSurface
            }
            M3Button {
                iconGlyph: Icons.close; variant: "subtle"; buttonHeight: 28
                onClicked: root.close()
            }
        }

        Column {
            Layout.fillWidth: true
            spacing: 4

            Repeater {
                model: [
                    { keys: "Ctrl + 1 ~ 4", desc: "切换 开始制作 / 审校 / 工具箱 / 设置" },
                    { keys: "Ctrl + S", desc: "保存当前字幕或配置" },
                    { keys: "Ctrl + F", desc: "聚焦当前页搜索框" },
                    { keys: "Ctrl + H", desc: "字幕审校查找与批量替换" },
                    { keys: "Ctrl + Z / Y", desc: "撤销 / 重做字幕编辑" },
                    { keys: "Ctrl + = / - / 0", desc: "放大 / 缩小 / 复位 100% 缩放" },
                    { keys: "Tab / 方向键", desc: "键盘导航控件与下拉选项" },
                    { keys: "Ctrl + / · F1", desc: "打开或关闭此快捷键面板" }
                ]
                delegate: Item {
                    required property var modelData
                    required property int index
                    width: parent.width
                    height: 34

                    RowLayout {
                        anchors.fill: parent
                        spacing: 16

                        Text {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: modelData.desc
                            font.family: Icons.uiFont; font.pixelSize: 13
                            color: themeBridge.onSurface
                        }

                        Rectangle {
                            Layout.preferredWidth: kTxt.implicitWidth + 16
                            Layout.preferredHeight: 24
                            radius: 6
                            color: themeBridge.surfaceHigh
                            border.width: 1
                            border.color: themeBridge.outlineVariant
                            Text {
                                id: kTxt
                                anchors.centerIn: parent
                                text: modelData.keys
                                font.family: Icons.monoFont; font.pixelSize: 11; font.weight: Font.Medium
                                color: themeBridge.onSurfaceVariant
                            }
                        }
                    }

                    Rectangle {
                        visible: index < 7
                        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                        height: 1; color: themeBridge.outlineVariant; opacity: 0.45
                    }
                }
            }
        }
    }
}
