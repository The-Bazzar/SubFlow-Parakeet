import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import SubFlow 1.0
import "../components"

Item {
    id: root

    property string sceneMode: "dark"
    property bool rawVisible: false
    property var st: workbench.assState

    function ensureLoaded() {
        if (!st || !st.loaded) {
            workbench.loadAssTemplate()
        }
    }

    function saveTemplate() {
        workbench.saveAssTemplate()
    }

    function sendProp(obj) {
        workbench.updateAssProps(JSON.stringify(obj))
    }

    Component.onCompleted: ensureLoaded()

    // ── SIDE-BY-SIDE SPLIT STUDIO: LEFT STICKY 16:9 PREVIEW + RIGHT SCROLLABLE INSPECTOR ──
    RowLayout {
        anchors.fill: parent
        anchors.topMargin: 4
        anchors.bottomMargin: 4
        spacing: 14

        // ── LEFT PANE: ALWAYS-VISIBLE 16:9 LIVE PREVIEW & PRESETS ──
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 12

            M3Card {
                Layout.fillWidth: true
                Layout.fillHeight: true
                cardRadius: 15

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 12

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Text {
                            Layout.fillWidth: true
                            text: "实时样式预览（16:9）"
                            font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold
                            color: themeBridge.onSurface
                        }

                        M3SegmentedBar {
                            Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                            barHeight: 30
                            items: [
                                { key: "dark", label: "暗景电影" },
                                { key: "bright", label: "雪地亮景" },
                                { key: "vivid", label: "彩底" }
                            ]
                            currentKey: root.sceneMode
                            onSelectionChanged: function(k) { root.sceneMode = k }
                        }
                    }

                    Item {
                        id: previewHost
                        visible: !root.rawVisible
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: 230
                        clip: true

                        AssPreviewCanvas {
                            id: previewCanvas
                            anchors.centerIn: parent
                            property real settledW: 560
                            property real settledH: 315
                            Binding on settledW { when: !win.navAnimating && previewHost.width > 0; value: previewHost.width; restoreMode: Binding.RestoreNone }
                            Binding on settledH { when: !win.navAnimating && previewHost.height > 0; value: previewHost.height; restoreMode: Binding.RestoreNone }
                            width: settledW
                            height: settledH
                            zoomScale: themeBridge.uiZoom
                            sceneMode: root.sceneMode
                            editTarget: (root.st && root.st.target) ? root.st.target : "__bilingual__"
                            zhSample: zhPreviewInput.text
                            enSample: enPreviewInput.text
                            revision: workbench.assRevision

                            Timer {
                                id: assBindTimer
                                interval: 220
                                repeat: false
                                running: true
                                onTriggered: previewCanvas.bindBridge(workbench)
                            }
                        }
                    }

                    Loader {
                        active: root.rawVisible
                        visible: root.rawVisible
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        sourceComponent: M3CodeEditor {
                            readOnly: true
                            text: workbench.assRawText
                        }
                    }

                    RowLayout {
                        visible: !root.rawVisible
                        Layout.fillWidth: true
                        spacing: 8
                        M3TextField {
                            id: zhPreviewInput
                            Layout.fillWidth: true; fieldHeight: 32
                            text: "当年这颗 4 通道声音芯片，把 8-bit 硬件压榨到了极限"
                            placeholderText: "输入中文预览例句…"
                        }
                        M3TextField {
                            id: enPreviewInput
                            Layout.fillWidth: true; fieldHeight: 32
                            text: "This four-channel sound chip pushed 8-bit hardware to its limit."
                            placeholderText: "输入英文预览例句…"
                        }
                    }
                }
            }

            // Presets + Target + Quick Actions Bar
            M3Card {
                Layout.fillWidth: true
                implicitHeight: presetCol.implicitHeight + 28
                cardRadius: 14

                ColumnLayout {
                    id: presetCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 14
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Text { text: "风格预设"; font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                        Flow {
                            Layout.fillWidth: true; spacing: 6
                            Repeater {
                                model: workbench.assPresets
                                delegate: M3Button {
                                    required property var modelData
                                    text: modelData.name
                                    variant: "outlined"
                                    buttonHeight: 28
                                    buttonRadius: 14
                                    onClicked: workbench.applyAssPreset(modelData.id)
                                }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: themeBridge.outlineVariant; opacity: 0.55 }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Text { text: "编辑目标"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; Layout.minimumWidth: 110; comboHeight: 32
                            currentValue: (root.st && root.st.target) ? root.st.target : "__bilingual__"
                            model: {
                                var arr = []
                                var t = (root.st && root.st.targets) ? root.st.targets : []
                                for (var i = 0; i < t.length; ++i) arr.push({ value: t[i].key, label: t[i].label })
                                return arr
                            }
                            onActivated: function(v) { workbench.setAssEditTarget(v) }
                        }
                        M3Button {
                            text: root.rawVisible ? "返回预览" : (root.width < 880 ? "源码" : "原始 ASS")
                            iconGlyph: Icons.code; variant: "subtle"; buttonHeight: 32
                            onClicked: root.rawVisible = !root.rawVisible
                        }
                        M3Button {
                            text: root.width < 880 ? "默认" : "恢复默认"; iconGlyph: Icons.sync; variant: "outlined"; buttonHeight: 32
                            onClicked: workbench.resetAssTemplate()
                        }
                    }
                }
            }
        }

        // ── RIGHT PANE: INDEPENDENTLY SCROLLABLE TYPOGRAPHY & COLOR INSPECTOR ──
        M3ScrollView {
            Layout.preferredWidth: root.width < 820 ? 310 : (root.width < 980 ? 356 : 420)
            Layout.minimumWidth: 290
            Layout.fillHeight: true
            maxContentWidth: 99999
            centerContent: false
            paddingTop: 0
            paddingBottom: 12
            paddingHorizontal: 0

            // Card 1: Typography & Position
            M3Card {
                width: parent.width
                implicitHeight: typoCol.implicitHeight + 32

                ColumnLayout {
                    id: typoCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 16
                    spacing: 12

                    Text { text: "字体与排版"; font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "主字体家族"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; comboHeight: 34
                            currentValue: (root.st && root.st.fontname) ? root.st.fontname : "Noto Serif CJK SC"
                            model: workbench.assFonts
                            onActivated: function(v) { root.sendProp({ "fontname": v }) }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true; columns: 2; columnSpacing: 12; rowSpacing: 10

                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: "中文字号 (px)"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                            RowLayout {
                                spacing: 6
                                M3Button { text: "−"; buttonHeight: 30; onClicked: root.sendProp({ "zhSize": Math.max(24, (root.st.zhSize || 76) - 2) }) }
                                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: String(root.st.zhSize || 76); font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                M3Button { text: "+"; buttonHeight: 30; onClicked: root.sendProp({ "zhSize": Math.min(140, (root.st.zhSize || 76) + 2) }) }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: "英文字号 (px)"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                            RowLayout {
                                spacing: 6
                                enabled: !!(root.st && root.st.bilingual)
                                opacity: enabled ? 1.0 : 0.45
                                M3Button { text: "−"; buttonHeight: 30; onClicked: root.sendProp({ "enSize": Math.max(20, (root.st.enSize || 46) - 2) }) }
                                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: String(root.st.enSize || 46); font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                M3Button { text: "+"; buttonHeight: 30; onClicked: root.sendProp({ "enSize": Math.min(110, (root.st.enSize || 46) + 2) }) }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: "底边距 MarginV"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                            RowLayout {
                                spacing: 6
                                M3Button { text: "−"; buttonHeight: 30; onClicked: root.sendProp({ "marginV": Math.max(0, (root.st.marginV || 20) - 4) }) }
                                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: String(root.st.marginV || 20); font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                M3Button { text: "+"; buttonHeight: 30; onClicked: root.sendProp({ "marginV": Math.min(240, (root.st.marginV || 20) + 4) }) }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: "中英行距差"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                            RowLayout {
                                spacing: 6
                                enabled: !!(root.st && root.st.bilingual)
                                opacity: enabled ? 1.0 : 0.45
                                M3Button { text: "−"; buttonHeight: 30; onClicked: root.sendProp({ "lineGap": Math.max(0, (root.st.lineGap || 54) - 2) }) }
                                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: String(root.st.lineGap || 54); font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                M3Button { text: "+"; buttonHeight: 30; onClicked: root.sendProp({ "lineGap": Math.min(140, (root.st.lineGap || 54) + 2) }) }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 20
                        RowLayout { spacing: 8; M3Switch { checked: !!(root.st && root.st.bold); onToggled: function(c) { root.sendProp({ "bold": c }) } } Text { text: "粗体"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
                        RowLayout { spacing: 8; M3Switch { checked: !!(root.st && root.st.italic); onToggled: function(c) { root.sendProp({ "italic": c }) } } Text { text: "斜体"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
                        Item { Layout.fillWidth: true }
                    }
                }
            }

            // Card 2: Colors, Outline & Frosted Back Box
            M3Card {
                width: parent.width
                implicitHeight: colorCol.implicitHeight + 32

                ColumnLayout {
                    id: colorCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 16
                    spacing: 12

                    Text { text: "配色、描边与护眼底框"; font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface }

                    GridLayout {
                        Layout.fillWidth: true; columns: 2; columnSpacing: 10; rowSpacing: 8

                        Repeater {
                            model: [
                                { key: "primaryHex", label: "中文主色", val: (root.st && root.st.primaryHex) || "#fff2cc", enabled: true },
                                { key: "enPrimaryHex", label: "英文主色", val: (root.st && root.st.enPrimaryHex) || "#e6e6e6", enabled: !!(root.st && root.st.bilingual) },
                                { key: "outlineHex", label: "描边色", val: (root.st && root.st.outlineHex) || "#000000", enabled: true },
                                { key: "backHex", label: "底框 / 阴影", val: (root.st && root.st.backHex) || "#303030", enabled: true }
                            ]
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.preferredHeight: 46
                                radius: 9
                                opacity: modelData.enabled ? 1.0 : 0.42
                                color: swMa.containsMouse ? themeBridge.surfaceHigh : themeBridge.surfaceLow
                                border.width: 1; border.color: swMa.containsMouse ? themeBridge.outline : themeBridge.outlineVariant
                                Behavior on color { ColorAnimation { duration: 110 } }
                                Behavior on border.color { ColorAnimation { duration: 110 } }

                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10; spacing: 9
                                    Rectangle {
                                        width: 22; height: 22; radius: 6
                                        color: modelData.val
                                        border.width: 1; border.color: themeBridge.outline
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Text {
                                            Layout.fillWidth: true; elide: Text.ElideRight
                                            text: modelData.label
                                            font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.Medium
                                            color: themeBridge.onSurface
                                        }
                                        Text {
                                            Layout.fillWidth: true; elide: Text.ElideRight
                                            text: modelData.val.toUpperCase()
                                            font.family: Icons.monoFont; font.pixelSize: 10
                                            color: themeBridge.onSurfaceVariant
                                        }
                                    }
                                }
                                MouseArea {
                                    id: swMa; anchors.fill: parent; enabled: modelData.enabled; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        var picked = workbench.pickColorHex(modelData.val)
                                        if (picked) {
                                            var payload = {}
                                            payload[modelData.key] = picked
                                            root.sendProp(payload)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true; columns: 2; columnSpacing: 12; rowSpacing: 8

                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: "描边厚度"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                            RowLayout {
                                spacing: 6
                                M3Button { text: "−"; buttonHeight: 30; onClicked: root.sendProp({ "outline": Math.max(0, Number(((root.st.outline || 3.0) - 0.5).toFixed(1))) }) }
                                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: Number(root.st.outline || 3.0).toFixed(1); font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                M3Button { text: "+"; buttonHeight: 30; onClicked: root.sendProp({ "outline": Math.min(12, Number(((root.st.outline || 3.0) + 0.5).toFixed(1))) }) }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 4
                            Text { text: "投影深度"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                            RowLayout {
                                spacing: 6
                                M3Button { text: "−"; buttonHeight: 30; onClicked: root.sendProp({ "shadow": Math.max(0, Number(((root.st.shadow || 1.0) - 0.5).toFixed(1))) }) }
                                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: Number(root.st.shadow || 1.0).toFixed(1); font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                M3Button { text: "+"; buttonHeight: 30; onClicked: root.sendProp({ "shadow": Math.min(8, Number(((root.st.shadow || 1.0) + 0.5).toFixed(1))) }) }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "背景模式"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; comboHeight: 34
                            currentValue: String((root.st && root.st.borderStyle) ? root.st.borderStyle : 1)
                            model: [{value:"1",label:"纯描边 + 阴影 (BorderStyle=1)"},{value:"4",label:"半透明护眼底框 (BorderStyle=4)"}]
                            onActivated: function(v) { root.sendProp({ "borderStyle": parseInt(v) }) }
                        }
                    }

                    RowLayout {
                        visible: root.st && (root.st.borderStyle === 3 || root.st.borderStyle === 4)
                        Layout.fillWidth: true; spacing: 10
                        Text { text: "底框不透明度"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        Slider {
                            id: alphaSlider
                            Layout.fillWidth: true; implicitHeight: 26
                            from: 0; to: 255; stepSize: 5
                            value: (root.st && root.st.backAlpha !== undefined) ? root.st.backAlpha : 180
                            onMoved: root.sendProp({ "backAlpha": Math.round(value) })
                            background: Rectangle {
                                x: alphaSlider.leftPadding
                                y: alphaSlider.topPadding + alphaSlider.availableHeight / 2 - height / 2
                                width: alphaSlider.availableWidth
                                height: 4
                                radius: 2
                                color: themeBridge.surfaceHighest
                                Rectangle {
                                    width: alphaSlider.visualPosition * parent.width
                                    height: parent.height
                                    radius: 2
                                    color: themeBridge.primary
                                }
                            }
                            handle: Rectangle {
                                x: alphaSlider.leftPadding + alphaSlider.visualPosition * (alphaSlider.availableWidth - width)
                                y: alphaSlider.topPadding + alphaSlider.availableHeight / 2 - height / 2
                                width: 16; height: 16; radius: 8
                                color: alphaSlider.pressed ? themeBridge.primary : themeBridge.surfaceContainer
                                border.width: 2; border.color: themeBridge.primary
                                scale: alphaSlider.pressed ? 1.12 : (alphaSlider.hovered ? 1.06 : 1.0)
                                Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                                Behavior on color { ColorAnimation { duration: 120 } }
                            }
                        }
                        Text { text: Math.round(((root.st && root.st.backAlpha !== undefined) ? root.st.backAlpha : 180) / 2.55) + "%"; font.family: Icons.monoFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                    }
                }
            }
        }
    }
}
