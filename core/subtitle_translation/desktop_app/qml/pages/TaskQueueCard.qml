import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

M3Card {
    id: root
    property string selectedJobId: ""

    signal jobSelected(string jobId)

    implicitHeight: qCol.implicitHeight + 34

    ColumnLayout {
        id: qCol
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.margins: 18
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "任务队列"; font.family: Icons.uiFont; font.pixelSize: 16; font.weight: Font.DemiBold; color: themeBridge.onSurface }
            Text { text: "共 " + jobModel.count + " 条记录"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
            Item { Layout.fillWidth: true }

            M3Button {
                text: "停止"; iconGlyph: Icons.stop; buttonHeight: 32; variant: "outlined"
                enabled: root.selectedJobId.length > 0
                tooltipText: "优雅停止当前选中任务"
                onClicked: workbench.stopJob(root.selectedJobId, "graceful")
            }
            M3Button {
                text: "去审校"; iconGlyph: Icons.edit; buttonHeight: 32; variant: "tonal"
                enabled: root.selectedJobId.length > 0
                tooltipText: "在「字幕审校」中打开此任务（双击任务行也可直达）"
                onClicked: workbench.openJobInMonitor(root.selectedJobId)
            }
            M3Button {
                iconGlyph: Icons.folder; buttonHeight: 32; variant: "subtle"
                enabled: root.selectedJobId.length > 0
                tooltipText: "在资源管理器中打开任务目录"
                onClicked: workbench.openJobDir(root.selectedJobId)
            }
            M3Button {
                iconGlyph: Icons.sync; buttonHeight: 32; variant: "subtle"
                enabled: root.selectedJobId.length > 0
                tooltipText: "按相同参数重新执行此任务"
                onClicked: workbench.retryJob(root.selectedJobId)
            }
            M3Button {
                iconGlyph: Icons.trash; buttonHeight: 32; variant: "subtle"
                enabled: root.selectedJobId.length > 0
                tooltipText: "从任务队列移除此记录"
                onClicked: workbench.deleteJob(root.selectedJobId)
            }
        }

        // Live Multi-Stage Progress Panel for Active or Selected Job
        Rectangle {
            id: stageProgressBox
            property var prog: workbench.selectedJobProgress || ({})
            property bool isRunningJob: String(prog.jobStatus || "") === "running" || String(prog.jobStatus || "") === "stopping"
            property bool isDoneJob: String(prog.jobStatus || "") === "succeeded"
            property bool isFailJob: String(prog.jobStatus || "") === "failed"
            visible: Boolean(prog && prog.hasData)
            Layout.fillWidth: true
            implicitHeight: visible ? (spCol.implicitHeight + 24) : 0
            radius: 11
            color: themeBridge.surfaceLow
            border.width: 1
            border.color: isRunningJob
                ? Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.40 : 0.30)
                : themeBridge.outlineVariant
            Behavior on border.color { ColorAnimation { duration: 180 } }

            ColumnLayout {
                id: spCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.margins: 12
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Rectangle {
                        width: 8; height: 8; radius: 4
                        color: stageProgressBox.isDoneJob
                            ? themeBridge.ok
                            : (stageProgressBox.isFailJob ? themeBridge.danger : (stageProgressBox.isRunningJob ? themeBridge.primary : themeBridge.onSurfaceVariant))
                        SequentialAnimation on opacity {
                            running: stageProgressBox.isRunningJob
                            loops: Animation.Infinite
                            NumberAnimation { from: 1.0; to: 0.28; duration: 750; easing.type: Easing.InOutSine }
                            NumberAnimation { from: 0.28; to: 1.0; duration: 750; easing.type: Easing.InOutSine }
                        }
                    }

                    Text {
                        text: stageProgressBox.isDoneJob
                            ? ("已完成 · " + Number(stageProgressBox.prog.totalStages || 0) + " 个环节")
                            : (stageProgressBox.isFailJob
                                ? ("执行失败 · " + String(stageProgressBox.prog.currentLabel || ""))
                                : (String(stageProgressBox.prog.currentLabel || "准备中")
                                    + (Number(stageProgressBox.prog.currentPercent || 0) > 0
                                        ? (" " + Number(stageProgressBox.prog.currentPercent) + "%")
                                        : "")))
                        font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.DemiBold
                        color: stageProgressBox.isFailJob ? themeBridge.danger : themeBridge.onSurface
                    }

                    Text {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: String(stageProgressBox.prog.currentDetail || "")
                        visible: text.length > 0 && !stageProgressBox.isDoneJob
                        font.family: Icons.monoFont; font.pixelSize: 12
                        color: themeBridge.onSurfaceVariant
                    }

                    Item {
                        Layout.fillWidth: true
                        visible: !stageProgressBox.prog.currentDetail || stageProgressBox.isDoneJob
                    }

                    Text {
                        property string elTxt: String(stageProgressBox.prog.elapsedLabel || "")
                        property string cntTxt: Number(stageProgressBox.prog.completedStages || 0) + "/" + Number(stageProgressBox.prog.totalStages || 0) + " 环节"
                        text: elTxt.length > 0 ? (elTxt + "  ·  " + cntTxt) : cntTxt
                        font.family: Icons.monoFont; font.pixelSize: 12
                        color: themeBridge.onSurfaceVariant
                    }

                    Text {
                        Layout.leftMargin: 4
                        text: Number(stageProgressBox.prog.overallPercent || 0) + "%"
                        font.family: Icons.monoFont; font.pixelSize: 13; font.weight: Font.Bold
                        color: stageProgressBox.isDoneJob
                            ? themeBridge.ok
                            : (stageProgressBox.isFailJob ? themeBridge.danger : themeBridge.primary)
                    }
                }

                Rectangle {
                    id: overallTrack
                    Layout.fillWidth: true
                    height: 6; radius: 3
                    color: themeBridge.surfaceHigh
                    clip: true

                    Rectangle {
                        id: overallFill
                        height: parent.height; radius: 3
                        width: Math.max(
                            stageProgressBox.isRunningJob ? 18 : 0,
                            parent.width * Math.max(0, Math.min(100, Number(stageProgressBox.prog.overallPercent || 0))) / 100.0
                        )
                        color: stageProgressBox.isDoneJob
                            ? themeBridge.ok
                            : (stageProgressBox.isFailJob ? themeBridge.danger : themeBridge.primary)
                        clip: true
                        Behavior on width { NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
                        Behavior on color { ColorAnimation { duration: 180 } }

                        Rectangle {
                            visible: stageProgressBox.isRunningJob && overallFill.width > 24
                            width: Math.min(72, overallFill.width * 0.45)
                            height: parent.height
                            radius: 3
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.0) }
                                GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0.34) }
                                GradientStop { position: 1.0; color: Qt.rgba(1, 1, 1, 0.0) }
                            }
                            NumberAnimation on x {
                                running: stageProgressBox.isRunningJob
                                from: -72; to: overallFill.width + 24
                                duration: 1350; loops: Animation.Infinite; easing.type: Easing.InOutQuad
                            }
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 6

                    Repeater {
                        model: stageProgressBox.prog.stages || []
                        delegate: Rectangle {
                            id: stChip
                            required property var modelData
                            property string stStatus: String(modelData.status || "pending")
                            property bool isDone: stStatus === "done"
                            property bool isRunning: stStatus === "running"
                            property bool isFailed: stStatus === "failed"
                            property bool isSkipped: stStatus === "skipped"
                            property int stPct: Number(modelData.percent || 0)
                            property string stElapsed: String(modelData.elapsedLabel || "")
                            property string stDetail: String(modelData.detail || "")

                            height: 32
                            width: stRow.implicitWidth + 22
                            radius: 8
                            color: isRunning
                                ? themeBridge.primaryContainer
                                : (isDone ? themeBridge.okContainer : (isFailed ? themeBridge.dangerContainer : themeBridge.surface))
                            border.width: 1
                            border.color: isRunning
                                ? Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.65 : 0.55)
                                : (isDone ? Qt.alpha(themeBridge.ok, 0.35) : (isFailed ? themeBridge.danger : themeBridge.outlineVariant))
                            opacity: isSkipped ? 0.62 : 1.0
                            Behavior on color { ColorAnimation { duration: 160 } }
                            Behavior on border.color { ColorAnimation { duration: 160 } }

                            RowLayout {
                                id: stRow
                                anchors.centerIn: parent
                                anchors.verticalCenterOffset: stChip.isRunning ? -1.5 : 0
                                spacing: 5

                                Item {
                                    width: 13; height: 13
                                    Text {
                                        visible: stChip.isDone || stChip.isFailed
                                        anchors.centerIn: parent
                                        text: stChip.isDone ? Icons.check : Icons.close
                                        font.family: Icons.iconFont; font.pixelSize: 10
                                        color: stChip.isDone ? themeBridge.ok : themeBridge.danger
                                    }
                                    Rectangle {
                                        visible: !stChip.isDone && !stChip.isFailed
                                        anchors.centerIn: parent
                                        width: stChip.isRunning ? 7 : 6
                                        height: width; radius: width / 2
                                        color: stChip.isRunning ? themeBridge.primary : Qt.alpha(themeBridge.onSurfaceVariant, 0.42)
                                        SequentialAnimation on opacity {
                                            running: stChip.isRunning
                                            loops: Animation.Infinite
                                            NumberAnimation { from: 1.0; to: 0.3; duration: 680; easing.type: Easing.InOutSine }
                                            NumberAnimation { from: 0.3; to: 1.0; duration: 680; easing.type: Easing.InOutSine }
                                        }
                                    }
                                }

                                Text {
                                    text: String(modelData.label || "")
                                    font.family: Icons.uiFont; font.pixelSize: 12
                                    font.weight: stChip.isRunning ? Font.DemiBold : Font.Medium
                                    color: stChip.isRunning
                                        ? themeBridge.onPrimaryContainer
                                        : (stChip.isDone ? themeBridge.ok : (stChip.isFailed ? themeBridge.danger : themeBridge.onSurfaceVariant))
                                }

                                Text {
                                    property string metaTxt: stChip.isRunning
                                        ? (stChip.stPct > 0 ? (stChip.stPct + "%") : stChip.stElapsed)
                                        : (stChip.isDone ? stChip.stElapsed : (stChip.isSkipped ? "跳过" : (stChip.isFailed ? "失败" : "")))
                                    visible: metaTxt.length > 0
                                    text: metaTxt
                                    font.family: Icons.monoFont; font.pixelSize: 11
                                    color: stChip.isRunning
                                        ? themeBridge.primary
                                        : (stChip.isDone ? Qt.alpha(themeBridge.ok, 0.85) : themeBridge.onSurfaceVariant)
                                }
                            }

                            Rectangle {
                                visible: stChip.isRunning
                                anchors.left: parent.left; anchors.right: parent.right
                                anchors.leftMargin: 9; anchors.rightMargin: 9
                                anchors.bottom: parent.bottom; anchors.bottomMargin: 3
                                height: 2; radius: 1
                                color: Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.24 : 0.16)
                                clip: true

                                Rectangle {
                                    anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
                                    radius: 1
                                    width: stChip.stPct > 0
                                        ? Math.max(4, parent.width * Math.min(1.0, stChip.stPct / 100.0))
                                        : Math.max(8, parent.width * 0.22)
                                    color: themeBridge.primary
                                    Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
                                }
                            }

                            MouseArea {
                                id: stHover
                                anchors.fill: parent
                                hoverEnabled: true
                            }

                            M3ToolTip {
                                visible: stHover.containsMouse
                                delay: 260
                                text: String(modelData.label || "")
                                    + (stChip.isDone ? (" · 已完成" + (stChip.stElapsed ? (" (" + stChip.stElapsed + ")") : ""))
                                        : (stChip.isRunning ? (" · 进行中 " + (stChip.stPct > 0 ? (stChip.stPct + "%") : ""))
                                            : (stChip.isSkipped ? " · 已跳过" : (stChip.isFailed ? " · 失败" : " · 等待中"))))
                                    + (stChip.stDetail.length > 0 ? ("\n" + stChip.stDetail) : "")
                            }
                        }
                    }
                }
            }
        }

        // Fallback shimmer only when an active job has no structured stage data yet
        Rectangle {
            visible: workbench.hasActiveJob && !stageProgressBox.visible
            Layout.fillWidth: true
            height: 3; radius: 1.5
            color: themeBridge.primaryContainer
            clip: true
            Rectangle {
                width: parent.width * 0.34; height: parent.height; radius: 1.5
                color: themeBridge.primary
                NumberAnimation on x {
                    running: workbench.hasActiveJob && !stageProgressBox.visible
                    from: -width; to: parent.width
                    duration: 1250; loops: Animation.Infinite; easing.type: Easing.InOutQuad
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(280, Math.max(150, jobModel.count * 44 + 34))
            radius: 10
            color: themeBridge.surfaceLow
            border.width: 1
            border.color: themeBridge.outlineVariant
            clip: true

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 32
                    color: themeBridge.surfaceHigh
                    RowLayout {
                        anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12; spacing: 8
                        Text { Layout.preferredWidth: root.width < 780 ? 82 : 94; text: "状态"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                        Text { Layout.preferredWidth: root.width < 780 ? 96 : 112; text: "命令"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                        Text { Layout.preferredWidth: root.width < 780 ? 104 : 128; text: "阶段"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                        Text { Layout.fillWidth: true; text: "目标 / 摘要"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                        Text { Layout.preferredWidth: root.width < 780 ? 116 : 136; text: "时间"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                    }
                }

                ListView {
                    id: jobList
                    Layout.fillWidth: true; Layout.fillHeight: true
                    clip: true
                    reuseItems: true
                    model: jobModel
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    Text {
                        visible: jobModel.count === 0
                        anchors.centerIn: parent
                        text: "暂无任务记录"
                        font.family: Icons.uiFont; font.pixelSize: 13
                        color: themeBridge.onSurfaceVariant
                    }

                    delegate: Rectangle {
                        required property string jobId
                        required property string status
                        required property string statusLabel
                        required property string tone
                        required property string command
                        required property string stage
                        required property string stageLabel
                        required property int overallPercent
                        required property string summary
                        required property string createdAt

                        property bool isSel: jobId === root.selectedJobId
                        width: jobList.width
                        height: 46
                        color: isSel ? themeBridge.primaryContainer : (jMa.containsMouse ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0))
                        Behavior on color { ColorAnimation { duration: 110 } }

                        Rectangle {
                            visible: parent.isSel
                            width: 3.5; height: 26; radius: 2
                            anchors.left: parent.left; anchors.leftMargin: 2
                            anchors.verticalCenter: parent.verticalCenter
                            color: themeBridge.primary
                        }

                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12; spacing: 8

                            Item {
                                Layout.preferredWidth: root.width < 780 ? 82 : 94; Layout.fillHeight: true; clip: true
                                M3Pill { anchors.verticalCenter: parent.verticalCenter; text: statusLabel; tone: parent.parent.parent.tone; showDot: true }
                            }
                            Item {
                                Layout.preferredWidth: root.width < 780 ? 96 : 112; Layout.fillHeight: true; clip: true
                                M3Pill { anchors.verticalCenter: parent.verticalCenter; text: command; tone: "neutral"; mono: true }
                            }
                            Text {
                                Layout.preferredWidth: root.width < 780 ? 104 : 128; elide: Text.ElideRight
                                text: stageLabel
                                font.family: Icons.uiFont; font.pixelSize: 12
                                font.weight: status === "running" ? Font.DemiBold : Font.Normal
                                color: status === "running" ? themeBridge.primary : (isSel ? themeBridge.onPrimaryContainer : themeBridge.onSurfaceVariant)
                            }
                            Text {
                                Layout.fillWidth: true; elide: Text.ElideRight
                                text: summary; font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.Medium
                                color: isSel ? themeBridge.onPrimaryContainer : themeBridge.onSurface
                            }
                            Text {
                                Layout.preferredWidth: root.width < 780 ? 116 : 136; elide: Text.ElideRight
                                text: createdAt; font.family: Icons.monoFont; font.pixelSize: 12
                                color: isSel ? themeBridge.onPrimaryContainer : themeBridge.onSurfaceVariant
                            }
                        }

                        Rectangle {
                            visible: status === "running" && overallPercent > 0
                            anchors.left: parent.left; anchors.bottom: parent.bottom
                            height: 2; width: parent.width * Math.max(0, Math.min(100, overallPercent)) / 100.0
                            color: themeBridge.primary
                            Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
                        }

                        Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: themeBridge.outlineVariant; opacity: 0.45 }

                        MouseArea {
                            id: jMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: root.jobSelected(jobId)
                            onDoubleClicked: workbench.openJobInMonitor(jobId)
                        }
                    }
                }
            }
        }
    }
}
