import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

M3ScrollView {
    id: root
    property int windowWidth: 1360
    property int windowHeight: 860

    maxContentWidth: 1060
    centerContent: false
    paddingTop: 6
    paddingHorizontal: 0

    Text { text: "主题模式"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }

    RowLayout {
        width: parent.width
        spacing: 14

        Repeater {
            model: [
                { key: "auto", title: "跟随系统", split: true, dark: false },
                { key: "light", title: "浅色外观", split: false, dark: false },
                { key: "dark", title: "深色外观", split: false, dark: true }
            ]
            delegate: M3Card {
                required property var modelData
                property bool selected: themeBridge.themeMode === modelData.key
                Layout.fillWidth: true
                Layout.preferredHeight: 126
                cardRadius: 14
                border.width: selected ? 2 : 1
                border.color: selected ? themeBridge.primary : (tmMa.containsMouse ? themeBridge.outline : themeBridge.outlineVariant)
                scale: tmMa.pressed ? 0.98 : 1.0
                Behavior on scale { SpringAnimation { spring: 6.0; damping: 0.48 } }

                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 10

                    Rectangle {
                        Layout.fillWidth: true; Layout.fillHeight: true; radius: 8; clip: true
                        color: modelData.dark ? "#16191e" : "#f3f5f8"
                        border.width: 1; border.color: modelData.dark ? "#2f3540" : "#dce0e8"

                        Rectangle {
                            visible: modelData.split
                            anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
                            width: parent.width / 2
                            color: "#16191e"
                        }

                        Rectangle {
                            x: 8; y: 10; width: 26; height: parent.height - 20; radius: 4
                            color: modelData.dark ? "#232830" : "#e5eaf2"
                        }
                        Rectangle {
                            x: 42; y: 10; width: parent.width - 52; height: 18; radius: 4
                            color: themeBridge.primary
                            opacity: 0.85
                        }
                        Rectangle {
                            x: 42; y: 34; width: parent.width - 78; height: 12; radius: 3
                            color: modelData.dark ? "#2b313b" : "#dce2ec"
                        }
                        Rectangle {
                            x: 42; y: 52; width: parent.width - 102; height: 10; radius: 3
                            color: modelData.dark ? "#232830" : "#e5eaf2"
                        }

                        Rectangle {
                            visible: parent.parent.parent.selected
                            anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 6
                            width: 22; height: 22; radius: 11
                            color: themeBridge.primary
                            Text { anchors.centerIn: parent; text: Icons.check; font.family: Icons.iconFont; font.pixelSize: 11; color: themeBridge.onPrimary }
                        }
                    }

                    Text { text: modelData.title; font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: parent.parent.selected ? themeBridge.primary : themeBridge.onSurface }
                }

                MouseArea {
                    id: tmMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: themeBridge.applyAppearance(modelData.key, themeBridge.accentPreset)
                }
            }
        }
    }

    Text { text: "主题色"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: swCol.implicitHeight + 32

        ColumnLayout {
            id: swCol
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 16
            spacing: 10

            Flow {
                Layout.fillWidth: true
                spacing: 12

                Repeater {
                    model: themeBridge.accentPresets
                    delegate: Rectangle {
                        required property var modelData
                        property bool active: themeBridge.accentPreset === modelData.key
                        width: swRow.implicitWidth + 24
                        height: 42
                        radius: 21
                        color: active ? themeBridge.primaryContainer : (sMa.containsMouse ? themeBridge.surfaceHigh : themeBridge.surfaceLow)
                        border.width: active ? 2 : 1
                        border.color: active ? themeBridge.primary : themeBridge.outlineVariant
                        scale: sMa.pressed ? 0.96 : 1.0
                        Behavior on scale { SpringAnimation { spring: 6.0; damping: 0.45 } }
                        Behavior on color { ColorAnimation { duration: 150 } }

                        RowLayout {
                            id: swRow
                            anchors.centerIn: parent
                            spacing: 9

                            Rectangle {
                                width: 22; height: 22; radius: 11
                                color: modelData.hex
                                Text {
                                    visible: parent.parent.parent.active
                                    anchors.centerIn: parent
                                    text: Icons.check; font.family: Icons.iconFont; font.pixelSize: 11; color: "#ffffff"
                                }
                            }
                            Text {
                                text: modelData.label
                                font.family: Icons.uiFont; font.pixelSize: 13
                                font.weight: parent.parent.active ? Font.DemiBold : Font.Normal
                                color: parent.parent.active ? themeBridge.onPrimaryContainer : themeBridge.onSurface
                            }
                        }

                        MouseArea {
                            id: sMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: themeBridge.applyAppearance(themeBridge.themeMode, modelData.key)
                        }
                    }
                }
            }
        }
    }

    Text { text: "界面缩放"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: zoomCol.implicitHeight + 8
        Column {
            id: zoomCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
            M3SettingRow {
                iconGlyph: Icons.search; title: "缩放比例"
                description: "快捷键：Ctrl + = / - / 0"
                M3Button {
                    text: "−"
                    variant: "outlined"
                    buttonHeight: 34
                    enabled: themeBridge.canZoomOut
                    onClicked: themeBridge.zoomOut()
                }
                M3ComboBox {
                    Layout.preferredWidth: root.width < 840 ? 156 : 186
                    comboHeight: 34
                    model: themeBridge.uiZoomChoices
                    currentValue: themeBridge.uiZoomSetting
                    onActivated: function(v) { themeBridge.setUiZoomFromStr(v) }
                }
                M3Button {
                    text: "+"
                    variant: "outlined"
                    buttonHeight: 34
                    enabled: themeBridge.canZoomIn
                    onClicked: themeBridge.zoomIn()
                }
                M3Button {
                    text: "恢复 100%"
                    variant: "subtle"
                    buttonHeight: 34
                    enabled: themeBridge.uiZoomPercent !== 100
                    onClicked: themeBridge.resetZoom()
                }
            }
            M3SettingRow {
                iconGlyph: Icons.apps; title: "当前显示"; showDivider: false
                description: themeBridge.displaySummary
                M3Pill { text: "窗口 " + Math.round(root.windowWidth) + "×" + Math.round(root.windowHeight); tone: "neutral"; mono: true }
            }
        }
    }

    Text { text: "字体"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: fontCol.implicitHeight + 8
        Column {
            id: fontCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
            M3SettingRow {
                iconGlyph: Icons.edit; title: "界面主字体"
                M3ComboBox {
                    Layout.preferredWidth: root.width < 840 ? 220 : 310
                    model: themeBridge.uiFontChoices
                    currentValue: themeBridge.uiFontSetting
                    onActivated: function(v) { themeBridge.applyFonts(v, themeBridge.monoFontSetting) }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.code; title: "等宽字体"; showDivider: false
                M3ComboBox {
                    Layout.preferredWidth: root.width < 840 ? 220 : 310
                    model: themeBridge.monoFontChoices
                    currentValue: themeBridge.monoFontSetting
                    onActivated: function(v) { themeBridge.applyFonts(themeBridge.uiFontSetting, v) }
                }
            }
        }
    }

    Text { text: "桌面行为"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: dskCol.implicitHeight + 8
        Column {
            id: dskCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
            M3SettingRow {
                iconGlyph: Icons.minimize; title: "关闭窗口时最小化到托盘"
                M3Switch {
                    checked: workbench.minimizeToTray; onText: "开"; offText: "关"
                    onToggled: function(c) { workbench.setMinimizeToTray(c) }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.document; title: "实时日志自动滚屏"; showDivider: false
                M3Switch {
                    checked: workbench.autoScrollLogs; onText: "开"; offText: "关"
                    onToggled: function(c) { workbench.setAutoScrollLogs(c) }
                }
            }
        }
    }

    Text { text: "维护与关于"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: maintCol.implicitHeight + 18
        Column {
            id: maintCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
            spacing: 0
            M3SettingRow {
                iconGlyph: Icons.info
                title: "烤肉工作台 · SubFlow Parakeet"
                description: String((workbench.appBuildInfo && workbench.appBuildInfo.build_summary) || ("v" + workbench.appVersion))
                M3Button {
                    text: "复制版本"
                    iconGlyph: Icons.copy
                    variant: "subtle"
                    buttonHeight: 32
                    onClicked: workbench.copyText(String((workbench.appBuildInfo && workbench.appBuildInfo.build_summary) || ("v" + workbench.appVersion)))
                }
            }
            M3SettingRow {
                iconGlyph: Icons.sparkle
                title: "硬件加速与设备画像"
                description: workbench.hardwareSummary
            }
            M3SettingRow {
                iconGlyph: Icons.tools
                title: "诊断与维护操作"
                description: "诊断包仅含脱敏日志与环境报告，不含 .env 和 cookies"
                showDivider: false
            }
            Flow {
                width: parent.width - 36
                x: 18
                spacing: 8
                M3Button {
                    text: "导出诊断包"
                    iconGlyph: Icons.download
                    variant: "tonal"
                    buttonHeight: 32
                    onClicked: workbench.exportDiagnostics()
                }
                M3Button {
                    text: "数据与日志目录"
                    iconGlyph: Icons.folder
                    variant: "outlined"
                    buttonHeight: 32
                    onClicked: workbench.openDesktopDataDir()
                }
                M3Button {
                    text: "重置窗口与缩放"
                    iconGlyph: Icons.undo
                    variant: "outlined"
                    buttonHeight: 32
                    onClicked: workbench.resetWindowUi()
                }
                M3Button {
                    text: "全量刷新"
                    iconGlyph: Icons.sync
                    variant: "subtle"
                    buttonHeight: 32
                    onClicked: workbench.reloadAllConfig()
                }
            }
        }
    }
}
