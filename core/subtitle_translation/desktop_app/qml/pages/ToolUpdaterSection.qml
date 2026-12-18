import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Column {
    id: root
    spacing: 10

    property bool showTokenBox: false
    property bool showLogBox: false

    function iconForTool(tid) {
        if (tid === "ytdlp") return Icons.download
        if (tid === "ffmpeg") return Icons.video
        if (tid === "deno") return Icons.code
        return Icons.play
    }

    RowLayout {
        width: parent.width
        spacing: 10

        Text {
            text: "媒体工具更新与路径"
            font.family: Icons.uiFont
            font.pixelSize: 15
            font.weight: Font.DemiBold
            color: themeBridge.onSurface
        }

        M3Pill {
            visible: workbench.toolUpdatesCount > 0
            text: workbench.toolUpdatesCount + " 个可更新"
            tone: "primary"
            showDot: true
        }

        Item { Layout.fillWidth: true }

        M3Button {
            text: workbench.githubTokenSet ? "GitHub Token 已设" : "GitHub Token"
            iconGlyph: Icons.code
            variant: "subtle"
            buttonHeight: 30
            onClicked: root.showTokenBox = !root.showTokenBox
        }

        M3Button {
            text: workbench.toolsChecking ? "检查中…" : "检查更新"
            iconGlyph: Icons.sync
            variant: "tonal"
            buttonHeight: 32
            enabled: !workbench.toolsChecking && workbench.toolUpdatingId.length === 0
            onClicked: workbench.checkToolUpdates()
        }
    }

    M3Card {
        width: parent.width
        implicitHeight: bodyCol.implicitHeight + 16
        cardRadius: 14

        Column {
            id: bodyCol
            anchors.left: parent.left
            anchors.right: parent.right
            y: 8
            spacing: 0

            // ── TOP OPTIONS BAR: yt-dlp Channel + Startup Check ──
            Item {
                width: parent.width
                height: topOptGrid.implicitHeight + 20

                GridLayout {
                    id: topOptGrid
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.leftMargin: 18
                    anchors.rightMargin: 18
                    columns: root.width < 700 ? 1 : 2
                    columnSpacing: 14
                    rowSpacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        Text {
                            text: "yt-dlp 更新通道"
                            font.family: Icons.uiFont
                            font.pixelSize: 13
                            font.weight: Font.Medium
                            color: themeBridge.onSurface
                        }

                        M3SegmentedBar {
                            barHeight: 30
                            currentKey: workbench.ytdlpChannel
                            items: [
                                { key: "stable", label: "正式版" },
                                { key: "nightly", label: "每夜版 Nightly" },
                                { key: "master", label: "开发版 Master" }
                            ]
                            onSelectionChanged: function(k) { workbench.setYtdlpChannel(k) }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    RowLayout {
                        Layout.alignment: root.width < 700 ? Qt.AlignLeft : (Qt.AlignRight | Qt.AlignVCenter)
                        spacing: 10

                        Text {
                            text: "启动时静默检查更新"
                            font.family: Icons.uiFont
                            font.pixelSize: 12
                            color: themeBridge.onSurfaceVariant
                        }

                        M3Switch {
                            checked: workbench.checkUpdatesOnStartup
                            onText: "开"
                            offText: "关"
                            onToggled: function(c) { workbench.setCheckUpdatesOnStartup(c) }
                        }
                    }
                }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.65
                }
            }

            // ── OPTIONAL COLLAPSIBLE GITHUB TOKEN BAR ──
            Item {
                width: parent.width
                clip: true
                height: root.showTokenBox ? 56 : 0
                Behavior on height { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 18
                    anchors.rightMargin: 18
                    spacing: 8

                    M3TextField {
                        id: tokenField
                        Layout.fillWidth: true
                        fieldHeight: 34
                        secret: true
                        placeholderText: workbench.githubTokenSet
                            ? "已配置（留空保存可清除，或粘贴覆盖）"
                            : "可选：GitHub Token（避免匿名限流）"
                    }

                    M3Button {
                        text: "保存"
                        variant: "primary"
                        buttonHeight: 34
                        onClicked: {
                            workbench.setGithubToken(tokenField.text)
                            tokenField.text = ""
                            root.showTokenBox = false
                        }
                    }

                    M3Button {
                        visible: workbench.githubTokenSet
                        text: "清除"
                        variant: "outlined"
                        buttonHeight: 34
                        onClicked: {
                            workbench.setGithubToken("")
                            tokenField.text = ""
                            root.showTokenBox = false
                        }
                    }
                }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.55
                }
            }

            // ── ANIMATED LIVE DOWNLOAD / UPGRADE PROGRESS BAR ──
            Item {
                width: parent.width
                clip: true
                height: workbench.toolUpdatingId.length > 0 ? 48 : 0
                Behavior on height { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    anchors.topMargin: 8; anchors.bottomMargin: 8
                    spacing: 5

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: "正在处理 " + workbench.toolUpdatingId + "： " + workbench.toolUpdateStatus
                            font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.Medium
                            color: themeBridge.primary
                        }
                        Text {
                            text: workbench.toolUpdateProgress + "%"
                            font.family: Icons.monoFont; font.pixelSize: 12; font.weight: Font.DemiBold
                            color: themeBridge.primary
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 6
                        radius: 3
                        color: themeBridge.surfaceHigh
                        clip: true

                        Rectangle {
                            height: parent.height
                            radius: 3
                            width: Math.max(12, parent.width * Math.min(100, Math.max(0, workbench.toolUpdateProgress)) / 100.0)
                            color: themeBridge.primary
                            Behavior on width { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                        }
                    }
                }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.55
                }
            }

            // ── 4 MANAGED TOOL ROWS ──
            Repeater {
                model: workbench.managedTools
                delegate: Item {
                    id: tRow
                    required property var modelData
                    required property int index

                    property bool isBusy: workbench.toolUpdatingId === modelData.id
                    property bool anyBusy: workbench.toolUpdatingId.length > 0

                    width: bodyCol.width
                    height: Math.max(76, rowInner.implicitHeight + 22)

                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: 6
                        anchors.rightMargin: 6
                        anchors.topMargin: 2
                        anchors.bottomMargin: 3
                        radius: 10
                        color: themeBridge.surfaceHigh
                        opacity: rMa.containsMouse ? (themeBridge.isDark ? 0.42 : 0.34) : 0.0
                        Behavior on opacity { NumberAnimation { duration: 110 } }
                    }

                    MouseArea {
                        id: rMa
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.NoButton
                    }

                    RowLayout {
                        id: rowInner
                        anchors.left: parent.left; anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: 18; anchors.rightMargin: 18
                        spacing: 14

                        Rectangle {
                            width: 38; height: 38; radius: 10
                            color: modelData.installed ? themeBridge.surfaceHigh : themeBridge.warnContainer
                            Text {
                                anchors.centerIn: parent
                                text: root.iconForTool(modelData.id)
                                font.family: Icons.iconFont; font.pixelSize: 16
                                color: modelData.installed ? themeBridge.primary : themeBridge.warn
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Text {
                                    text: modelData.name || modelData.id
                                    font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold
                                    color: themeBridge.onSurface
                                }

                                M3Pill {
                                    text: modelData.originLabel || (modelData.installed ? "已安装" : "未安装")
                                    tone: modelData.installed ? "neutral" : "warn"
                                }

                                M3Pill {
                                    visible: modelData.installed && String(modelData.currentVersion || "").length > 0
                                    text: "v" + String(modelData.currentVersion || "")
                                    tone: "ok"
                                }

                                M3Pill {
                                    visible: Boolean(modelData.updateAvailable) && String(modelData.latestVersion || "").length > 0
                                    text: "新版 " + String(modelData.latestVersion || "")
                                    tone: "primary"
                                    showDot: true
                                }

                                M3Pill {
                                    visible: modelData.installed && !modelData.updateAvailable && String(modelData.latestVersion || "").length > 0
                                    text: "已是最新"
                                    tone: "ok"
                                }

                                Item { Layout.fillWidth: true }
                            }

                            Text {
                                Layout.fillWidth: true
                                elide: Text.ElideMiddle
                                text: modelData.checkError
                                    ? String(modelData.checkError)
                                    : (modelData.installed ? String(modelData.path || "") : String(modelData.description || "未检测到，可点击右侧安装"))
                                font.family: modelData.installed && !modelData.checkError ? Icons.monoFont : Icons.uiFont
                                font.pixelSize: 12
                                color: modelData.checkError ? themeBridge.warn : themeBridge.onSurfaceVariant
                            }
                        }

                        RowLayout {
                            spacing: 6
                            Layout.alignment: Qt.AlignVCenter | Qt.AlignRight

                            M3Button {
                                visible: Boolean(modelData.canSwitchStandalone) && Boolean(modelData.installed)
                                text: "改用独立版"
                                variant: "subtle"
                                buttonHeight: 32
                                enabled: !tRow.anyBusy
                                onClicked: workbench.updateTool(modelData.id, true)
                                tooltipDelay: 420
                                tooltipText: "下载官方独立 yt-dlp.exe，支持随时无缝切换正式版 / Nightly / Master"
                            }

                            M3Button {
                                text: tRow.isBusy
                                    ? "处理中…"
                                    : (!modelData.installed
                                        ? "一键安装"
                                        : (modelData.updateAvailable ? "立即更新" : "检查 / 升级"))
                                iconGlyph: modelData.installed ? Icons.sync : Icons.download
                                variant: (!modelData.installed || modelData.updateAvailable) ? "primary" : "outlined"
                                buttonHeight: 32
                                enabled: !tRow.anyBusy
                                onClicked: workbench.updateTool(modelData.id, false)
                            }

                            M3Button {
                                iconGlyph: Icons.edit
                                variant: "subtle"
                                buttonHeight: 32
                                enabled: !tRow.anyBusy
                                onClicked: {
                                    var picked = workbench.pickFile(
                                        "选择 " + modelData.name + " 可执行文件",
                                        "可执行文件 (*.exe);;所有文件 (*.*)",
                                        modelData.path ? "" : workbench.projectDir
                                    )
                                    if (picked) workbench.setToolCustomPath(modelData.id, picked)
                                }
                                tooltipDelay: 380
                                tooltipText: "手动指定可执行文件路径"
                            }

                            M3Button {
                                visible: Boolean(modelData.installed)
                                iconGlyph: Icons.folder
                                variant: "subtle"
                                buttonHeight: 32
                                onClicked: workbench.openPathInExplorer(String(modelData.path || ""))
                                tooltipDelay: 380
                                tooltipText: "在资源管理器中打开所在目录"
                            }

                            M3Button {
                                visible: Boolean(modelData.isCustom)
                                iconGlyph: Icons.close
                                variant: "subtle"
                                buttonHeight: 32
                                enabled: !tRow.anyBusy
                                onClicked: workbench.setToolCustomPath(modelData.id, "")
                                tooltipDelay: 380
                                tooltipText: "清除自定义路径，恢复自动探测系统 PATH"
                            }
                        }
                    }

                    Rectangle {
                        visible: index < workbench.managedTools.length - 1 || workbench.toolUpdateLog.length > 0
                        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                        anchors.leftMargin: 18; anchors.rightMargin: 18
                        height: 1; color: themeBridge.outlineVariant; opacity: 0.55
                    }
                }
            }

            // ── LIVE UPDATER OUTPUT LOG CONSOLE ──
            Item {
                visible: workbench.toolUpdateLog.length > 0
                width: parent.width
                height: visible ? 176 : 0

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    anchors.topMargin: 10; anchors.bottomMargin: 8
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: "安装 / 更新实时输出"
                            font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold
                            color: themeBridge.onSurfaceVariant
                        }
                        Item { Layout.fillWidth: true }
                        M3Button {
                            text: "清空"
                            variant: "subtle"
                            buttonHeight: 26
                            enabled: workbench.toolUpdatingId.length === 0
                            onClicked: workbench.clearToolUpdateLog()
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: 10
                        color: themeBridge.consoleBg
                        border.width: 1
                        border.color: themeBridge.outlineVariant
                        clip: true

                        ScrollView {
                            anchors.fill: parent
                            anchors.margins: 8
                            TextArea {
                                readOnly: true
                                selectByMouse: true
                                wrapMode: TextArea.WrapAnywhere
                                text: workbench.toolUpdateLog
                                font.family: Icons.monoFont
                                font.pixelSize: 12
                                color: themeBridge.consoleFg
                                background: null
                                onTextChanged: cursorPosition = length
                            }
                        }
                    }
                }
            }
        }
    }
}
