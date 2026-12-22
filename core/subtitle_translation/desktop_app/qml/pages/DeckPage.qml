import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page

    property string mode: "single" // single | batch
    property bool logExpanded: false
    property bool onboardingDismissed: false
    property string selectedJobId: workbench.selectedLogJobId

    function focusSearch() {
        if (logExpanded) logSearch.focusAndSelect()
        else primaryInput.focusAndSelect()
    }

    function schedulePreview() {
        previewDebounce.restart()
    }

    function submitCurrent() {
        var ok = workbench.submitDeckJob(
            mode,
            primaryInput.text,
            batchUrlsArea.text,
            batchReportField.text,
            overridesCard.jsonPath,
            overridesCard.assPath,
            overridesCard.srcLang,
            overridesCard.tgtLang,
            overridesCard.overridesJson()
        )
        if (ok) {
            if (mode === "single") primaryInput.text = ""
            else batchUrlsArea.text = ""
            logExpanded = true
        }
    }

    Timer {
        id: previewDebounce
        interval: 180
        repeat: false
        onTriggered: workbench.previewStages(
            page.mode,
            primaryInput.text,
            batchUrlsArea.text,
            overridesCard.jsonPath,
            overridesCard.assPath,
            overridesCard.srcLang,
            overridesCard.tgtLang,
            overridesCard.overridesJson()
        )
    }

    Connections {
        target: workbench
        function onDropHandled(kind, val) {
            if (kind === "batch") {
                page.mode = "batch"
                modeSeg.currentKey = "batch"
                batchUrlsArea.text = batchUrlsArea.text.trim().length > 0 ? (batchUrlsArea.text.trim() + "\n" + val) : val
            } else if (kind === "json") {
                page.mode = "single"
                modeSeg.currentKey = "single"
                overridesCard.jsonPath = val
                overridesCard.expanded = true
            } else if (kind === "ass") {
                page.mode = "single"
                modeSeg.currentKey = "single"
                overridesCard.assPath = val
                overridesCard.expanded = true
            } else {
                page.mode = "single"
                modeSeg.currentKey = "single"
                primaryInput.text = val
            }
            page.schedulePreview()
        }
        function onSelectedLogJobIdChanged() {
            if (!page.selectedJobId && workbench.selectedLogJobId) {
                page.selectedJobId = workbench.selectedLogJobId
            }
        }
    }

    M3ScrollView {
        anchors.fill: parent
        maxContentWidth: 1060

        // ── 0. FIRST-RUN ONBOARDING GUARD (only visible on unconfigured machines) ──
        M3Card {
            visible: !page.onboardingDismissed && !!(workbench.onboardingStatus && workbench.onboardingStatus.needsSetup)
            width: parent.width
            implicitHeight: visible ? (onbRow.implicitHeight + 24) : 0
            cardRadius: 14

            RowLayout {
                id: onbRow
                anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 18; anchors.rightMargin: 16
                spacing: 12

                Rectangle {
                    width: 32; height: 32; radius: 9
                    color: themeBridge.warnContainer
                    Text {
                        anchors.centerIn: parent
                        text: Icons.warning; font.family: Icons.iconFont; font.pixelSize: 15
                        color: themeBridge.warn
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: String((workbench.onboardingStatus && workbench.onboardingStatus.summary) || "尚有运行环境未配置")
                    elide: Text.ElideRight
                    font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.Medium
                    color: themeBridge.onSurface
                }

                M3Button {
                    text: "环境与引擎"
                    iconGlyph: Icons.tools
                    variant: "tonal"
                    buttonHeight: 30
                    onClicked: workbench.openSettingsSection("env")
                }

                M3Button {
                    text: "常用设置"
                    iconGlyph: Icons.settings
                    variant: "outlined"
                    buttonHeight: 30
                    onClicked: workbench.openSettingsSection("common")
                }

                M3Button {
                    text: "稍后"
                    variant: "subtle"
                    buttonHeight: 30
                    onClicked: page.onboardingDismissed = true
                }
            }
        }

        // ── 1. HERO CREATION CARD ──
        M3Card {
            id: heroCard
            width: parent.width
            implicitHeight: heroCol.implicitHeight + 40
            cardRadius: 16

            ColumnLayout {
                id: heroCol
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 22
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        Layout.fillWidth: true
                        text: "开始制作"
                        font.family: Icons.uiFont; font.pixelSize: 22; font.weight: Font.Bold
                        color: themeBridge.onSurface
                    }

                    M3SegmentedBar {
                        id: modeSeg
                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                        items: [
                            { key: "single", label: "单个视频" },
                            { key: "batch", label: "批量链接" }
                        ]
                        currentKey: page.mode
                        onSelectionChanged: function(k) {
                            page.mode = k
                            page.schedulePreview()
                        }
                    }
                }

                // Single Mode Bar
                RowLayout {
                    visible: page.mode === "single"
                    Layout.fillWidth: true
                    spacing: 10

                    M3TextField {
                        id: primaryInput
                        Layout.fillWidth: true
                        fieldHeight: 44
                        placeholderText: "粘贴视频链接，或拖入本地视频 / JSON / ASS…"
                        onTextEdited: page.schedulePreview()
                        onAccepted: page.submitCurrent()
                    }

                    M3Button {
                        buttonHeight: 44
                        iconGlyph: Icons.folder
                        variant: "outlined"
                        tooltipText: "选择本地视频、JSON 或 ASS 文件"
                        onClicked: {
                            var f = workbench.pickFile(
                                "选择本地视频、JSON 或 ASS",
                                "音视频与字幕 (*.mp4 *.mkv *.webm *.mov *.avi *.flv *.m4v *.json *.ass);;所有文件 (*.*)",
                                workbench.workspaceDir
                            )
                            if (f) workbench.handleDroppedPaths([f])
                        }
                    }

                    M3Button {
                        buttonHeight: 44
                        horizontalPadding: 20
                        iconGlyph: Icons.play
                        text: "开始制作"
                        variant: "primary"
                        onClicked: page.submitCurrent()
                    }
                }

                // Batch Mode Area
                ColumnLayout {
                    visible: page.mode === "batch"
                    Layout.fillWidth: true
                    spacing: 10

                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 112

                        Rectangle {
                            anchors.fill: batchBox
                            anchors.margins: -2
                            radius: batchBox.radius + 2
                            color: "transparent"
                            border.width: 2
                            border.color: Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.34 : 0.22)
                            opacity: batchUrlsArea.activeFocus ? 1.0 : 0.0
                            visible: opacity > 0.01
                            Behavior on opacity { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
                        }

                        Rectangle {
                            id: batchBox
                            anchors.fill: parent
                            radius: 10
                            color: batchUrlsArea.activeFocus ? themeBridge.surfaceContainer : themeBridge.surfaceLow
                            border.width: 1
                            border.color: batchUrlsArea.activeFocus ? themeBridge.primary : themeBridge.outlineVariant
                            Behavior on color { ColorAnimation { duration: 130 } }
                            Behavior on border.color { ColorAnimation { duration: 130 } }
                            clip: true

                            Flickable {
                                anchors.fill: parent
                                contentHeight: batchUrlsArea.implicitHeight + 16
                                clip: true
                                TextArea {
                                    id: batchUrlsArea
                                    width: parent.width
                                    height: Math.max(parent.height, implicitHeight)
                                    padding: 10
                                    selectByMouse: true
                                    wrapMode: TextEdit.Wrap
                                    font.family: Icons.uiFont; font.pixelSize: 13
                                    color: themeBridge.onSurface
                                    placeholderText: "每行粘贴一个视频链接，或拖入多个视频…"
                                    placeholderTextColor: themeBridge.onSurfaceVariant
                                    background: Item {}
                                    onTextChanged: page.schedulePreview()
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        M3TextField {
                            id: batchReportField
                            Layout.preferredWidth: 320
                            fieldHeight: 36
                            placeholderText: "批量报告文件名（可选）"
                        }
                        Item { Layout.fillWidth: true }
                        M3Button {
                            buttonHeight: 38
                            horizontalPadding: 18
                            iconGlyph: Icons.play
                            text: "批量加入队列"
                            variant: "primary"
                            onClicked: page.submitCurrent()
                        }
                    }
                }

                // Quiet Engine Summary + M3 Stage Pill Strip (1-line Row on wide, full-width Flow on narrow)
                GridLayout {
                    Layout.fillWidth: true
                    columns: page.width < 980 ? 1 : 2
                    columnSpacing: 10
                    rowSpacing: 6

                    Text {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: workbench.engineSummary
                        font.family: Icons.uiFont; font.pixelSize: 12
                        color: themeBridge.onSurfaceVariant
                    }

                    Row {
                        visible: page.width >= 980
                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                        spacing: 5
                        Repeater {
                            model: page.width >= 980 ? workbench.stagePills : []
                            delegate: Row {
                                required property var modelData
                                required property int index
                                spacing: 5
                                Text {
                                    visible: index > 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "›"
                                    font.family: Icons.uiFont; font.pixelSize: 12
                                    color: themeBridge.onSurfaceVariant
                                }
                                M3Pill {
                                    text: modelData.label
                                    tone: modelData.primary ? "primary" : "neutral"
                                }
                            }
                        }
                    }

                    Flow {
                        visible: page.width < 980
                        Layout.fillWidth: true
                        spacing: 5
                        Repeater {
                            model: page.width < 980 ? workbench.stagePills : []
                            delegate: Row {
                                required property var modelData
                                required property int index
                                spacing: 5
                                Text {
                                    visible: index > 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "›"
                                    font.family: Icons.uiFont; font.pixelSize: 12
                                    color: themeBridge.onSurfaceVariant
                                }
                                M3Pill {
                                    text: modelData.label
                                    tone: modelData.primary ? "primary" : "neutral"
                                }
                            }
                        }
                    }
                }

                M3Pill {
                    visible: workbench.stageError.length > 0
                    text: workbench.stageError
                    tone: "danger"
                }
            }
        }

        // ── 2. SMOOTH GPU COLLAPSIBLE ADVANCED OVERRIDES ──
        DeckOverridesCard {
            id: overridesCard
            width: parent.width
            onChanged: page.schedulePreview()
        }

        // ── 3. VIRTUALIZED TASK QUEUE CARD ──
        TaskQueueCard {
            id: taskQueueCard
            width: parent.width
            selectedJobId: page.selectedJobId
            onJobSelected: function(id) {
                page.selectedJobId = id
                workbench.selectLogJob(id)
            }
        }

        // ── 4. SMOOTH GPU COLLAPSIBLE LIVE LOGS CARD ──
        M3Card {
            width: parent.width
            clip: true
            implicitHeight: 56 + (page.logExpanded ? 326 : 0)
            Behavior on implicitHeight { NumberAnimation { duration: 245; easing.type: Easing.OutQuint } }

            Item {
                id: logHead
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                height: 56

                Rectangle {
                    anchors.fill: parent
                    anchors.leftMargin: 6; anchors.rightMargin: 6; anchors.topMargin: 5; anchors.bottomMargin: 5
                    radius: 10
                    color: themeBridge.surfaceHigh
                    opacity: logHMa.containsMouse ? (themeBridge.isDark ? 0.45 : 0.38) : 0.0
                    Behavior on opacity { NumberAnimation { duration: 120 } }
                }

                MouseArea {
                    id: logHMa
                    anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: page.logExpanded = !page.logExpanded
                }

                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 18; anchors.rightMargin: 18
                    spacing: 12

                    Rectangle {
                        width: 32; height: 32; radius: 8; color: page.logExpanded ? themeBridge.primaryContainer : themeBridge.surfaceHigh
                        Behavior on color { ColorAnimation { duration: 150 } }
                        Text { anchors.centerIn: parent; text: Icons.code; font.family: Icons.iconFont; font.pixelSize: 13; color: themeBridge.primary }
                    }
                    Text { text: "实时运行日志"; font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                    Text {
                        Layout.fillWidth: true; elide: Text.ElideRight
                        text: page.selectedJobId ? ("任务 ID：" + page.selectedJobId) : "未选中任务"
                        font.family: Icons.monoFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant
                    }
                    M3Switch {
                        checked: page.logExpanded; onText: "展开"; offText: "收起"
                        onToggled: function(c) { page.logExpanded = c }
                    }
                }
            }

            ColumnLayout {
                anchors.top: logHead.bottom; anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: 18; anchors.rightMargin: 18
                spacing: 8
                opacity: page.logExpanded ? 1.0 : 0.0
                transform: Translate {
                    y: page.logExpanded ? 0 : -8
                    Behavior on y { NumberAnimation { duration: 225; easing.type: Easing.OutQuint } }
                }
                Behavior on opacity { NumberAnimation { duration: 175; easing.type: Easing.OutCubic } }

                RowLayout {
                    Layout.fillWidth: true; spacing: 8
                    M3ComboBox {
                        id: logLevelCombo
                        Layout.preferredWidth: 126; comboHeight: 32; currentValue: "ALL"
                        model: [{value:"ALL",label:"全部级别"},{value:"INFO",label:"INFO+"},{value:"WARNING",label:"WARNING+"},{value:"ERROR",label:"ERROR"}]
                        onActivated: function(v) { workbench.setLogFilter(v, logSearch.text) }
                    }
                    M3TextField {
                        id: logSearch
                        Layout.fillWidth: true; fieldHeight: 32; leadingIcon: Icons.search
                        placeholderText: "筛选日志关键词…"
                        onTextEdited: function(t) { workbench.setLogFilter(logLevelCombo.currentValue, t) }
                    }
                    M3Button {
                        buttonHeight: 32; iconGlyph: Icons.copy; text: "复制"; variant: "subtle"
                        onClicked: workbench.copyText(workbench.logText)
                    }
                }

                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 266
                    radius: 10; color: themeBridge.consoleBg; border.width: 1; border.color: themeBridge.outlineVariant; clip: true

                    Flickable {
                        id: logFlick
                        anchors.fill: parent
                        contentWidth: Math.max(width, logArea.implicitWidth + 16)
                        contentHeight: Math.max(height, logArea.implicitHeight + 16)
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                        TextArea {
                            id: logArea
                            width: Math.max(logFlick.width, implicitWidth)
                            height: Math.max(logFlick.height, implicitHeight)
                            readOnly: true
                            selectByMouse: true
                            padding: 10
                            font.family: Icons.monoFont; font.pixelSize: 12
                            color: themeBridge.consoleFg
                            text: workbench.logText
                            background: Item {}
                            onTextChanged: {
                                if (workbench.autoScrollLogs && logFlick.contentHeight > logFlick.height) {
                                    logFlick.contentY = logFlick.contentHeight - logFlick.height
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
