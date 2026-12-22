import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: bottomStrip
    height: 28
    color: themeBridge.surface
    Behavior on color { ColorAnimation { duration: 180 } }

    signal openSettingsSectionRequested(string section)
    signal switchTabRequested(int idx)
    signal shortcutsRequested()
    signal zoomResetRequested()

    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        height: 1; color: themeBridge.outlineVariant; opacity: 0.7
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: bottomStrip.width < 840 ? 8 : 12

        Repeater {
            model: ["parakeet", "mfa", "harness", "gpu"]
            delegate: Item {
                required property string modelData
                required property int index
                property var info: workbench.healthInfo[modelData] || ({ "short": modelData, "dot": "neutral" })
                visible: index < 2 || bottomStrip.width >= 760
                implicitWidth: dotRow.implicitWidth + 4
                implicitHeight: 22

                RowLayout {
                    id: dotRow
                    anchors.centerIn: parent
                    spacing: 5

                    Rectangle {
                        width: 7; height: 7; radius: 3.5
                        color: {
                            var d = info.dot || "neutral"
                            if (d === "ok") return themeBridge.ok
                            if (d === "warn") return themeBridge.warn
                            if (d === "danger") return themeBridge.danger
                            return themeBridge.onSurfaceVariant
                        }
                        Behavior on color { ColorAnimation { duration: 200 } }
                    }

                    Text {
                        text: info.short || modelData
                        Layout.maximumWidth: 108
                        elide: Text.ElideRight
                        font.family: Icons.uiFont
                        font.pixelSize: 12
                        color: dotMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                        Behavior on color { ColorAnimation { duration: 120 } }
                    }
                }

                MouseArea {
                    id: dotMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bottomStrip.openSettingsSectionRequested("env")
                }
            }
        }

        Item { Layout.fillWidth: true; Layout.minimumWidth: 4 }

        // Clickable active job telemetry pill (jumps to Deck)
        Item {
            Layout.preferredHeight: 20
            Layout.preferredWidth: Math.min(bottomStrip.width < 880 ? 150 : 216, activeJobTxt.implicitWidth + 12)
            Layout.maximumWidth: bottomStrip.width < 880 ? 150 : 216
            clip: true
            Rectangle {
                anchors.fill: parent
                radius: 5
                color: workbench.hasActiveJob
                    ? Qt.alpha(themeBridge.primaryContainer, jobStripMa.containsMouse ? 0.95 : 0.65)
                    : themeBridge.surfaceHigh
                opacity: (workbench.hasActiveJob || jobStripMa.containsMouse) ? 1.0 : 0.0
                Behavior on opacity { NumberAnimation { duration: 110 } }
                Behavior on color { ColorAnimation { duration: 120 } }
            }
            Text {
                id: activeJobTxt
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: 6; anchors.rightMargin: 6
                text: workbench.activeJobSummary
                elide: Text.ElideRight
                font.family: Icons.uiFont
                font.pixelSize: 12
                font.weight: workbench.hasActiveJob ? Font.DemiBold : Font.Normal
                color: workbench.hasActiveJob ? themeBridge.primary : (jobStripMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
            }
            MouseArea {
                id: jobStripMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bottomStrip.switchTabRequested(0)
            }
            M3ToolTip {
                visible: jobStripMa.containsMouse
                delay: 420
                text: workbench.hasActiveJob
                    ? (workbench.activeJobSummary + "\n点击跳转至「开始制作」查看各环节进度")
                    : "当前无运行中任务 · 点击回到「开始制作」"
            }
        }

        Rectangle {
            visible: bottomStrip.width >= 960
            width: 1; height: 12; color: themeBridge.outlineVariant
        }

        // Clickable workspace indicator (opens Explorer)
        Item {
            visible: bottomStrip.width >= 960
            Layout.preferredHeight: 20
            Layout.preferredWidth: Math.min(bottomStrip.width < 1120 ? 140 : 196, wsStripTxt.implicitWidth + 10)
            Layout.maximumWidth: bottomStrip.width < 1120 ? 140 : 196
            clip: true
            Rectangle {
                anchors.fill: parent
                radius: 5
                color: themeBridge.surfaceHigh
                opacity: wsStripMa.containsMouse ? 1.0 : 0.0
                Behavior on opacity { NumberAnimation { duration: 110 } }
            }
            Text {
                id: wsStripTxt
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: 5; anchors.rightMargin: 5
                text: "工作区：" + workbench.workspaceDir
                elide: Text.ElideMiddle
                font.family: Icons.uiFont
                font.pixelSize: 12
                color: wsStripMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                Behavior on color { ColorAnimation { duration: 110 } }
            }
            MouseArea {
                id: wsStripMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: workbench.openPathInExplorer(workbench.workspaceDir)
            }
            M3ToolTip {
                visible: wsStripMa.containsMouse
                delay: 420
                text: "在资源管理器中打开工作区\n" + workbench.workspaceDir
            }
        }

        Rectangle { width: 1; height: 12; color: themeBridge.outlineVariant }

        // Compact keyboard shortcuts trigger (?)
        Item {
            Layout.preferredWidth: 20; Layout.preferredHeight: 20
            Rectangle {
                anchors.fill: parent; radius: 5
                color: themeBridge.surfaceHigh
                opacity: keyHelpMa.containsMouse ? 1.0 : 0.0
                Behavior on opacity { NumberAnimation { duration: 110 } }
            }
            Text {
                anchors.centerIn: parent
                text: "?"
                font.family: Icons.monoFont
                font.pixelSize: 12
                font.weight: Font.DemiBold
                color: keyHelpMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                Behavior on color { ColorAnimation { duration: 110 } }
            }
            MouseArea {
                id: keyHelpMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bottomStrip.shortcutsRequested()
            }
            M3ToolTip {
                visible: keyHelpMa.containsMouse
                delay: 380
                text: "键盘快捷键一览 (Ctrl+/)"
            }
        }

        // Compact inline UI Zoom control (- 100% +)
        Rectangle {
            id: zoomPill
            implicitHeight: 20
            implicitWidth: zoomPillRow.implicitWidth + 4
            radius: 6
            color: themeBridge.uiZoomPercent !== 100
                ? Qt.alpha(themeBridge.primaryContainer, 0.72)
                : (zoomPillHover.hovered ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0))
            border.width: themeBridge.uiZoomPercent !== 100 ? 1 : 0
            border.color: Qt.alpha(themeBridge.primary, 0.35)
            Behavior on color { ColorAnimation { duration: 120 } }

            HoverHandler { id: zoomPillHover }

            Row {
                id: zoomPillRow
                anchors.centerIn: parent
                spacing: 1

                Item {
                    width: 18; height: 18
                    opacity: themeBridge.canZoomOut ? 1.0 : 0.35
                    Rectangle {
                        anchors.fill: parent; radius: 5
                        color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                        opacity: zOutMa.pressed ? 0.14 : (zOutMa.containsMouse && themeBridge.canZoomOut ? 0.08 : 0.0)
                    }
                    Text {
                        anchors.centerIn: parent
                        text: "−"
                        font.family: Icons.monoFont; font.pixelSize: 12; font.weight: Font.Medium
                        color: zOutMa.containsMouse && themeBridge.canZoomOut ? themeBridge.primary : themeBridge.onSurfaceVariant
                    }
                    MouseArea {
                        id: zOutMa; anchors.fill: parent; hoverEnabled: true
                        enabled: themeBridge.canZoomOut
                        cursorShape: Qt.PointingHandCursor
                        onClicked: themeBridge.zoomOut()
                    }
                    M3ToolTip { visible: zOutMa.containsMouse; delay: 420; text: "缩小界面（Ctrl + -）" }
                }

                Item {
                    width: Math.max(38, zPctTxt.implicitWidth + 8); height: 18
                    Rectangle {
                        anchors.fill: parent; radius: 5
                        color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                        opacity: zResetMa.pressed ? 0.14 : (zResetMa.containsMouse ? 0.08 : 0.0)
                    }
                    Text {
                        id: zPctTxt
                        anchors.centerIn: parent
                        text: themeBridge.uiZoomPercent + "%"
                        font.family: Icons.monoFont
                        font.pixelSize: 11
                        font.weight: themeBridge.uiZoomPercent !== 100 ? Font.DemiBold : Font.Normal
                        color: themeBridge.uiZoomPercent !== 100 ? themeBridge.primary : themeBridge.onSurfaceVariant
                    }
                    MouseArea {
                        id: zResetMa; anchors.fill: parent; hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (themeBridge.uiZoomPercent !== 100) {
                                bottomStrip.zoomResetRequested()
                            } else {
                                bottomStrip.openSettingsSectionRequested("appearance")
                            }
                        }
                    }
                    M3ToolTip {
                        visible: zResetMa.containsMouse
                        delay: 420
                        text: themeBridge.uiZoomPercent !== 100
                            ? "当前缩放 " + themeBridge.uiZoomPercent + "% · 点击恢复默认 100%（Ctrl+0）"
                            : "界面缩放 100% · 点击打开外观缩放设置\n快捷键：Ctrl++ 放大 / Ctrl+- 缩小 / Ctrl+0 复位"
                    }
                }

                Item {
                    width: 18; height: 18
                    opacity: themeBridge.canZoomIn ? 1.0 : 0.35
                    Rectangle {
                        anchors.fill: parent; radius: 5
                        color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                        opacity: zInMa.pressed ? 0.14 : (zInMa.containsMouse && themeBridge.canZoomIn ? 0.08 : 0.0)
                    }
                    Text {
                        anchors.centerIn: parent
                        text: "+"
                        font.family: Icons.monoFont; font.pixelSize: 12; font.weight: Font.Medium
                        color: zInMa.containsMouse && themeBridge.canZoomIn ? themeBridge.primary : themeBridge.onSurfaceVariant
                    }
                    MouseArea {
                        id: zInMa; anchors.fill: parent; hoverEnabled: true
                        enabled: themeBridge.canZoomIn
                        cursorShape: Qt.PointingHandCursor
                        onClicked: themeBridge.zoomIn()
                    }
                    M3ToolTip { visible: zInMa.containsMouse; delay: 420; text: "放大界面（Ctrl + =）" }
                }
            }
        }
    }
}
