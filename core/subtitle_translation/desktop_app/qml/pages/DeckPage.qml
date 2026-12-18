import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page

    property string mode: "single" // single | batch
    property bool advExpanded: false
    property bool logExpanded: false
    property bool onboardingDismissed: false
    property string selectedJobId: workbench.selectedLogJobId

    // Override states
    property string ovAsr: ""
    property string ovPkBackend: ""
    property string ovSem: ""
    property string ovHarness: ""
    property string ovMfa: ""
    property string ovBurn: ""
    property bool ovProofread: false
    property bool ovRebuild: false
    property bool ovDryrun: false
    readonly property int activeOverrideCount: (
        (jsonPathField.text.trim().length > 0 ? 1 : 0)
        + (assPathField.text.trim().length > 0 ? 1 : 0)
        + (srcLangField.text.trim().length > 0 ? 1 : 0)
        + (tgtLangField.text.trim().length > 0 ? 1 : 0)
        + (ovAsr.length > 0 ? 1 : 0)
        + (ovPkBackend.length > 0 ? 1 : 0)
        + (ovSem.length > 0 ? 1 : 0)
        + (ovHarness.length > 0 ? 1 : 0)
        + (ovMfa.length > 0 ? 1 : 0)
        + (ovBurn.length > 0 ? 1 : 0)
        + (ovProofread ? 1 : 0)
        + (ovRebuild ? 1 : 0)
        + (ovDryrun ? 1 : 0)
    )

    function focusSearch() {
        if (logExpanded) logSearch.focusAndSelect()
        else primaryInput.focusAndSelect()
    }

    function overridesJson() {
        var o = {}
        if (ovAsr) o["ASR_ENGINE"] = ovAsr
        if (ovPkBackend) o["PARAKEET_BACKEND"] = ovPkBackend
        if (ovSem) o["SEMANTIC_BACKEND"] = ovSem
        if (ovHarness) o["HARNESS_PROVIDER"] = ovHarness
        if (ovMfa) o["MFA_ENABLED"] = ovMfa
        if (ovBurn) o["PIPELINE_SKIP_BURN"] = ovBurn
        if (ovProofread) o["PROOFREAD"] = "1"
        if (ovRebuild) o["FORCE_REBUILD"] = "1"
        if (ovDryrun) o["DRY_RUN"] = "1"
        return JSON.stringify(o)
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
            jsonPathField.text,
            assPathField.text,
            srcLangField.text,
            tgtLangField.text,
            overridesJson()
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
            jsonPathField.text,
            assPathField.text,
            srcLangField.text,
            tgtLangField.text,
            page.overridesJson()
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
                jsonPathField.text = val
                page.advExpanded = true
            } else if (kind === "ass") {
                page.mode = "single"
                modeSeg.currentKey = "single"
                assPathField.text = val
                page.advExpanded = true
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
        M3Card {
            width: parent.width
            clip: true
            implicitHeight: advHeader.height + (page.advExpanded ? advBody.implicitHeight + 16 : 0)
            Behavior on implicitHeight { NumberAnimation { duration: 255; easing.type: Easing.OutQuint } }

            Item {
                id: advHeader
                width: parent.width
                height: 52

                Rectangle {
                    anchors.fill: parent
                    anchors.leftMargin: 6; anchors.rightMargin: 6; anchors.topMargin: 5; anchors.bottomMargin: 5
                    radius: 10
                    color: themeBridge.surfaceHigh
                    opacity: advHMa.containsMouse ? (themeBridge.isDark ? 0.45 : 0.38) : 0.0
                    Behavior on opacity { NumberAnimation { duration: 120 } }
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 20; anchors.rightMargin: 20
                    spacing: 12

                    Rectangle {
                        width: 32; height: 32; radius: 8; color: page.advExpanded ? themeBridge.primaryContainer : themeBridge.surfaceHigh
                        Behavior on color { ColorAnimation { duration: 150 } }
                        Text { anchors.centerIn: parent; text: Icons.tools; font.family: Icons.iconFont; font.pixelSize: 14; color: themeBridge.primary }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "高级参数覆盖（仅本次）"
                        font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.Medium; color: themeBridge.onSurface
                    }
                    M3Pill {
                        visible: page.activeOverrideCount > 0
                        text: "已覆写 " + page.activeOverrideCount + " 项"
                        tone: "primary"
                    }
                    Text {
                        text: Icons.chevronDown
                        font.family: Icons.iconFont; font.pixelSize: 12
                        color: page.advExpanded ? themeBridge.primary : themeBridge.onSurfaceVariant
                        rotation: page.advExpanded ? 180 : 0
                        Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutQuint } }
                        Behavior on color { ColorAnimation { duration: 140 } }
                    }
                }

                MouseArea {
                    id: advHMa
                    anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: page.advExpanded = !page.advExpanded
                }
            }

            ColumnLayout {
                id: advBody
                anchors.top: advHeader.bottom
                anchors.left: parent.left; anchors.right: parent.right
                anchors.leftMargin: 20; anchors.rightMargin: 20
                spacing: 12
                opacity: page.advExpanded ? 1.0 : 0.0
                transform: Translate {
                    y: page.advExpanded ? 0 : -8
                    Behavior on y { NumberAnimation { duration: 230; easing.type: Easing.OutQuint } }
                }
                Behavior on opacity { NumberAnimation { duration: 185; easing.type: Easing.OutCubic } }

                Rectangle { Layout.fillWidth: true; height: 1; color: themeBridge.outlineVariant; opacity: 0.6 }

                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 16; rowSpacing: 8

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "已有听录 JSON"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        RowLayout {
                            Layout.fillWidth: true; spacing: 6
                            M3TextField { id: jsonPathField; Layout.fillWidth: true; fieldHeight: 34; placeholderText: "跳过识别（可选）"; onTextEdited: page.schedulePreview() }
                            M3Button { buttonHeight: 34; iconGlyph: Icons.folder; onClicked: { var f = workbench.pickFile("选择 JSON", "JSON (*.json);;所有文件 (*.*)", workbench.workspaceDir); if (f) { jsonPathField.text = f; page.schedulePreview() } } }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "已有双语 ASS"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        RowLayout {
                            Layout.fillWidth: true; spacing: 6
                            M3TextField { id: assPathField; Layout.fillWidth: true; fieldHeight: 34; placeholderText: "直接压制（可选）"; onTextEdited: page.schedulePreview() }
                            M3Button { buttonHeight: 34; iconGlyph: Icons.folder; onClicked: { var f = workbench.pickFile("选择 ASS", "ASS (*.ass);;所有文件 (*.*)", workbench.workspaceDir); if (f) { assPathField.text = f; page.schedulePreview() } } }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "源语言覆盖"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3TextField { id: srcLangField; Layout.fillWidth: true; fieldHeight: 34; placeholderText: "如 en（留空默认）" }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "目标语言覆盖"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3TextField { id: tgtLangField; Layout.fillWidth: true; fieldHeight: 34; placeholderText: "如 zh（留空默认）" }
                    }
                }

                GridLayout {
                    Layout.fillWidth: true
                    columns: 3
                    columnSpacing: 14; rowSpacing: 8

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "ASR 引擎"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; currentValue: page.ovAsr
                            model: [{value:"",label:"沿用默认"},{value:"parakeet",label:"Parakeet TDT"},{value:"auto",label:"Auto 智能路由"},{value:"qwen_asr",label:"Qwen3-ASR"},{value:"whisperx",label:"WhisperX"}]
                            onActivated: function(v) { page.ovAsr = v; page.schedulePreview() }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "Parakeet 后端"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; currentValue: page.ovPkBackend
                            model: [{value:"",label:"沿用默认"},{value:"onnx",label:"ONNX 原生 GPU"},{value:"wsl",label:"WSL NeMo"},{value:"auto",label:"Auto 自动"}]
                            onActivated: function(v) { page.ovPkBackend = v; page.schedulePreview() }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "翻译模式"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; currentValue: page.ovSem
                            model: [{value:"",label:"沿用默认"},{value:"harness",label:"AI Harness"},{value:"api",label:"OpenAI 兼容 API"}]
                            onActivated: function(v) { page.ovSem = v; page.schedulePreview() }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "Harness 厂商"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; currentValue: page.ovHarness
                            model: [{value:"",label:"沿用默认"},{value:"antigravity",label:"Antigravity (agy)"},{value:"codex",label:"Codex"},{value:"deepseek",label:"DeepSeek (dsh)"}]
                            onActivated: function(v) { page.ovHarness = v; page.schedulePreview() }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "MFA 对轴"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; currentValue: page.ovMfa
                            model: [{value:"",label:"沿用默认"},{value:"1",label:"强制开启"},{value:"0",label:"本次关闭"}]
                            onActivated: function(v) { page.ovMfa = v; page.schedulePreview() }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "视频硬压"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox {
                            Layout.fillWidth: true; currentValue: page.ovBurn
                            model: [{value:"",label:"沿用默认"},{value:"0",label:"本次硬压成片"},{value:"1",label:"仅出字幕不硬压"}]
                            onActivated: function(v) { page.ovBurn = v; page.schedulePreview() }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 18
                    RowLayout { spacing: 8; M3Switch { checked: page.ovProofread; onToggled: function(c) { page.ovProofread = c; page.schedulePreview() } } Text { text: "开启校对"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
                    RowLayout { spacing: 8; M3Switch { checked: page.ovRebuild; onToggled: function(c) { page.ovRebuild = c; page.schedulePreview() } } Text { text: "强制重建"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
                    RowLayout { spacing: 8; M3Switch { checked: page.ovDryrun; onToggled: function(c) { page.ovDryrun = c; page.schedulePreview() } } Text { text: "演练预览"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
                    Item { Layout.fillWidth: true }
                    M3Button {
                        text: "重置覆盖"; iconGlyph: Icons.sync; variant: "subtle"; buttonHeight: 32
                        onClicked: {
                            jsonPathField.text = ""; assPathField.text = ""; srcLangField.text = ""; tgtLangField.text = ""
                            page.ovAsr = ""; page.ovPkBackend = ""; page.ovSem = ""; page.ovHarness = ""; page.ovMfa = ""; page.ovBurn = ""
                            page.ovProofread = false; page.ovRebuild = false; page.ovDryrun = false
                            page.schedulePreview()
                        }
                    }
                }
            }
        }

        // ── 3. VIRTUALIZED TASK QUEUE CARD ──
        M3Card {
            width: parent.width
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
                        enabled: page.selectedJobId.length > 0
                        tooltipText: "优雅停止当前选中任务"
                        onClicked: workbench.stopJob(page.selectedJobId, "graceful")
                    }
                    M3Button {
                        text: "去审校"; iconGlyph: Icons.edit; buttonHeight: 32; variant: "tonal"
                        enabled: page.selectedJobId.length > 0
                        tooltipText: "在「字幕审校」中打开此任务（双击任务行也可直达）"
                        onClicked: workbench.openJobInMonitor(page.selectedJobId)
                    }
                    M3Button {
                        iconGlyph: Icons.folder; buttonHeight: 32; variant: "subtle"
                        enabled: page.selectedJobId.length > 0
                        tooltipText: "在资源管理器中打开任务目录"
                        onClicked: workbench.openJobDir(page.selectedJobId)
                    }
                    M3Button {
                        iconGlyph: Icons.sync; buttonHeight: 32; variant: "subtle"
                        enabled: page.selectedJobId.length > 0
                        tooltipText: "按相同参数重新执行此任务"
                        onClicked: workbench.retryJob(page.selectedJobId)
                    }
                    M3Button {
                        iconGlyph: Icons.trash; buttonHeight: 32; variant: "subtle"
                        enabled: page.selectedJobId.length > 0
                        tooltipText: "从任务队列移除此记录"
                        onClicked: workbench.deleteJob(page.selectedJobId)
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

                        // Top Summary: Active Stage + Live Sub-Detail + Overall % & Elapsed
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

                        // Overall Determinate Progress Bar with subtle travelling sheen while running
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

                        // Per-Stage Stepper Flow (auto-wraps cleanly across all widths & zoom levels)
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

                                        // Status Icon / Dot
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

                                    // Clean inset rounded mini progress bar inside active stage chip (never touches rounded corners)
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

                        // Header Row
                        Rectangle {
                            Layout.fillWidth: true; Layout.preferredHeight: 32
                            color: themeBridge.surfaceHigh
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12; spacing: 8
                                Text { Layout.preferredWidth: page.width < 820 ? 82 : 94; text: "状态"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                Text { Layout.preferredWidth: page.width < 820 ? 96 : 112; text: "命令"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                Text { Layout.preferredWidth: page.width < 820 ? 104 : 128; text: "阶段"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                Text { Layout.fillWidth: true; text: "目标 / 摘要"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                Text { Layout.preferredWidth: page.width < 820 ? 116 : 136; text: "时间"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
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

                                property bool isSel: jobId === page.selectedJobId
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
                                        Layout.preferredWidth: page.width < 820 ? 82 : 94; Layout.fillHeight: true; clip: true
                                        M3Pill { anchors.verticalCenter: parent.verticalCenter; text: statusLabel; tone: parent.parent.parent.tone; showDot: true }
                                    }
                                    Item {
                                        Layout.preferredWidth: page.width < 820 ? 96 : 112; Layout.fillHeight: true; clip: true
                                        M3Pill { anchors.verticalCenter: parent.verticalCenter; text: command; tone: "neutral"; mono: true }
                                    }
                                    Text {
                                        Layout.preferredWidth: page.width < 820 ? 104 : 128; elide: Text.ElideRight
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
                                        Layout.preferredWidth: page.width < 820 ? 116 : 136; elide: Text.ElideRight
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
                                    onClicked: {
                                        page.selectedJobId = jobId
                                        workbench.selectLogJob(jobId)
                                    }
                                    onDoubleClicked: workbench.openJobInMonitor(jobId)
                                }
                            }
                        }
                    }
                }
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
