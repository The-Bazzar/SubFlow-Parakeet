import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page

    property string currentSection: "env" // env | download | common | styles | appearance | advanced
    property int secDir: 1
    property string advSubTab: "all_env" // all_env | prompts
    readonly property var sectionOrder: ["env", "download", "common", "styles", "appearance", "advanced"]

    // Common settings model state
    property var commonVals: ({})
    property bool commonLoaded: false

    // Full .env model state
    property var envGroups: []
    property var envValues: ({})
    property string envRawText: ""
    property bool envRawMode: false
    property bool envLoaded: false
    property string envSearchText: ""
    property var expandedGroups: ({ "0": true })

    // Config files state
    property var cfgFiles: []
    property string currentCfgKey: ""
    property var currentCfgMeta: ({})
    property string currentCfgText: ""
    property string currentCfgExampleText: ""
    property bool showExampleDiff: false
    property bool cfgLoaded: false
    property bool harnessHelpOpen: false
    property bool customModelMode: false

    function apiModelContextLength(modelId) {
        var list = workbench.apiModelsList || []
        for (var i = 0; i < list.length; ++i) {
            if (list[i] && String(list[i].value || "") === String(modelId || "")) {
                return Number(list[i].context_length || 0)
            }
        }
        return 0
    }

    function selectSection(key) {
        if (key === "prompts") {
            advSubTab = "prompts"
            key = "advanced"
        }
        if (sectionOrder.indexOf(key) < 0) return
        if (key === "download" && !downloadLoader.active) { downloadLoader.asynchronous = false; downloadLoader.active = true }
        else if (key === "appearance" && !appearanceLoader.active) { appearanceLoader.asynchronous = false; appearanceLoader.active = true }
        else if (key === "common" && !commonLoader.active) { commonLoader.asynchronous = false; commonLoader.active = true }
        else if (key === "styles" && !stylesLoader.active) { stylesLoader.asynchronous = false; stylesLoader.active = true }
        else if (key === "advanced" && !advancedLoader.active) { advancedLoader.asynchronous = false; advancedLoader.active = true }

        if (currentSection !== key) {
            var oldIdx = sectionOrder.indexOf(currentSection)
            var newIdx = sectionOrder.indexOf(key)
            secDir = (newIdx >= oldIdx) ? 1 : -1
            currentSection = key
            secAnim.restart()
        }
        Qt.callLater(function() {
            if (key === "download" && downloadLoader.item) downloadLoader.item.ensureLoaded()
            if (key === "common" && !commonLoaded) loadCommon()
            if (key === "styles" && stylesLoader.item) stylesLoader.item.ensureLoaded()
            if (key === "advanced") {
                if (advSubTab === "all_env" && !envLoaded) loadAllEnv()
                if (advSubTab === "prompts" && !cfgLoaded) loadCfgFiles()
            }
        })
    }

    // Gentle staggered background pre-warmer for Settings sub-sections (zero first-click hitch)
    property int rackPrewarmStep: 0
    Timer {
        id: rackPrewarmTimer
        interval: 340
        repeat: true
        running: page.visible && page.rackPrewarmStep < 5
        onTriggered: {
            if (win.navAnimating || secAnim.running) return
            if (page.rackPrewarmStep === 0) {
                if (!downloadLoader.active) { downloadLoader.asynchronous = true; downloadLoader.active = true }
            } else if (page.rackPrewarmStep === 1) {
                if (!commonLoader.active) { commonLoader.asynchronous = true; commonLoader.active = true }
            } else if (page.rackPrewarmStep === 2) {
                if (!appearanceLoader.active) { appearanceLoader.asynchronous = true; appearanceLoader.active = true }
            } else if (page.rackPrewarmStep === 3) {
                if (!stylesLoader.active) { stylesLoader.asynchronous = true; stylesLoader.active = true }
            } else if (page.rackPrewarmStep === 4) {
                if (!advancedLoader.active) { advancedLoader.asynchronous = true; advancedLoader.active = true }
            }
            page.rackPrewarmStep++
        }
    }

    function openCookiesEditor() {
        currentCfgKey = "cookies"
        advSubTab = "prompts"
        selectSection("advanced")
        if (cfgLoaded) openCfgFile("cookies")
    }

    function openProvidersEditor() {
        currentCfgKey = "providers"
        advSubTab = "prompts"
        selectSection("advanced")
        if (cfgLoaded) openCfgFile("providers")
    }

    function openEnvKeySearch(keyword) {
        advSubTab = "all_env"
        envRawMode = false
        envSearchText = keyword || ""
        selectSection("advanced")
    }

    function triggerSave() {
        if (currentSection === "download") {
            if (downloadLoader.item && downloadLoader.item.saveAll()) envLoaded = false
        } else if (currentSection === "common") saveCommon()
        else if (currentSection === "styles") {
            if (stylesLoader.item) stylesLoader.item.saveTemplate()
        } else if (currentSection === "advanced") {
            if (advSubTab === "all_env") saveAllEnv()
            else saveCurrentCfg()
        }
    }

    function focusSearch() {
        if (currentSection === "advanced" && advancedLoader.item && advancedLoader.item.focusSearch) {
            advancedLoader.item.focusSearch()
        }
    }

    function loadCommon() {
        commonVals = workbench.loadCommonEnv()
        commonLoaded = true
    }

    function setCommonVal(k, v) {
        var copy = Object.assign({}, commonVals)
        copy[k] = v
        commonVals = copy
    }

    function saveCommon() {
        var keys = ["ASR_ENGINE", "PARAKEET_BACKEND", "PARAKEET_MODEL", "MFA_ENABLED", "PARAKEET_MAX_CHUNK_SECONDS",
                    "SEMANTIC_BACKEND", "HARNESS_PROVIDER", "HARNESS_SENTENCE_PART_SIZE", "PIPELINE_SKIP_BURN",
                    "PROOFREAD", "ZH_PUNCTUATION_NORMALIZE"]
        var out = {}
        for (var i = 0; i < keys.length; ++i) {
            var k = keys[i]
            if (commonVals[k] !== undefined) out[k] = String(commonVals[k])
        }
        if (workbench.saveCommonEnv(JSON.stringify(out))) {
            envLoaded = false
        }
    }

    function loadAllEnv() {
        var data = workbench.loadFullEnv()
        envGroups = data.groups || []
        envValues = data.values || {}
        envRawText = data.raw_text || ""
        envLoaded = true
    }

    function setEnvVal(k, v) {
        var copy = Object.assign({}, envValues)
        copy[k] = v
        envValues = copy
    }

    function saveAllEnv() {
        var rawTxt = (advancedLoader.item && advancedLoader.item.getRawEnvText) ? advancedLoader.item.getRawEnvText() : envRawText
        var ok = envRawMode ? workbench.saveRawEnv(rawTxt) : workbench.saveFullEnv(JSON.stringify(envValues))
        if (ok) {
            commonLoaded = false
            if (downloadLoader.item) downloadLoader.item.loaded = false
            loadAllEnv()
        }
    }

    function toggleGroupExpanded(idx) {
        var copy = Object.assign({}, expandedGroups)
        var key = String(idx)
        copy[key] = !copy[key]
        expandedGroups = copy
    }

    function isGroupExpanded(idx) {
        if (envSearchText.trim().length > 0) return true
        return !!expandedGroups[String(idx)]
    }

    function filteredFields(fields) {
        var q = envSearchText.trim().toLowerCase()
        if (!q) return fields
        var res = []
        for (var i = 0; i < fields.length; ++i) {
            var f = fields[i]
            var hay = (String(f.key || "") + " " + String(f.label || "") + " " + String(f.description || "")).toLowerCase()
            if (hay.indexOf(q) >= 0) res.push(f)
        }
        return res
    }

    function loadCfgFiles() {
        cfgFiles = workbench.listConfigFiles()
        cfgLoaded = true
        if (cfgFiles.length > 0) {
            var target = currentCfgKey || cfgFiles[0].key
            openCfgFile(target)
        }
    }

    function openCfgFile(key) {
        currentCfgKey = key
        var meta = workbench.readConfigFile(key)
        currentCfgMeta = meta || {}
        currentCfgText = String(currentCfgMeta.content || "")
        currentCfgExampleText = String(currentCfgMeta.example_content || "")
        if (advancedLoader.item && advancedLoader.item.setCfgTexts) {
            advancedLoader.item.setCfgTexts(currentCfgText, currentCfgExampleText)
        }
        if (!currentCfgMeta.example_content) showExampleDiff = false
    }

    function saveCurrentCfg() {
        if (!currentCfgKey || !advancedLoader.item || !advancedLoader.item.getCfgText) return
        if (workbench.saveConfigFile(currentCfgKey, advancedLoader.item.getCfgText())) {
            cfgFiles = workbench.listConfigFiles()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.topMargin: 20
        anchors.leftMargin: 24
        anchors.rightMargin: 24
        anchors.bottomMargin: 12
        spacing: 14

        // ── TOP SETTINGS HEADER & 165Hz SLIDING PIVOT BAR ──
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Text { text: "设置"; font.family: Icons.uiFont; font.pixelSize: 22; font.weight: Font.Bold; color: themeBridge.onSurface }
            Item { Layout.fillWidth: true }
            M3Button {
                visible: page.currentSection === "env"
                text: workbench.healthLoading ? "探测中…" : "重新探测环境"
                iconGlyph: Icons.sync; variant: "outlined"; buttonHeight: 34
                enabled: !workbench.healthLoading
                onClicked: workbench.refreshHealth()
            }
            M3Button {
                visible: page.currentSection === "download"
                text: "保存下载与压制"
                iconGlyph: Icons.save; variant: "primary"; buttonHeight: 34
                onClicked: { if (downloadLoader.item && downloadLoader.item.saveAll()) page.envLoaded = false }
            }
            M3Button {
                visible: page.currentSection === "common"
                text: "保存常用设置"
                iconGlyph: Icons.save; variant: "primary"; buttonHeight: 34
                onClicked: page.saveCommon()
            }
            M3Button {
                visible: page.currentSection === "styles"
                text: (workbench.assState && workbench.assState.dirty) ? "保存样式 *" : "保存样式到 template.ass"
                iconGlyph: Icons.save; variant: "primary"; buttonHeight: 34
                onClicked: { if (stylesLoader.item) stylesLoader.item.saveTemplate() }
            }
        }

        Flickable {
            Layout.fillWidth: true
            Layout.preferredHeight: sectionBar.implicitHeight
            contentWidth: sectionBar.implicitWidth
            contentHeight: sectionBar.implicitHeight
            clip: true
            interactive: contentWidth > width
            boundsBehavior: Flickable.StopAtBounds

            M3SegmentedBar {
                id: sectionBar
                barHeight: 36
                currentKey: page.currentSection
                items: [
                    { key: "env", label: "环境与更新" },
                    { key: "download", label: "下载与压制" },
                    { key: "common", label: "常用设置" },
                    { key: "styles", label: "字幕样式" },
                    { key: "appearance", label: "外观与桌面" },
                    { key: "advanced", label: "高级配置" }
                ]
                onSelectionChanged: function(k) { page.selectSection(k) }
            }
        }

        // ── ANIMATED SECTION STAGE (165Hz GPU slide + 1-quad surface dissolve veil) ──
        Item {
            id: secStage
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true

            property real veilOpacity: 0.0
            property real sOffsetX: 0

            ParallelAnimation {
                id: secAnim
                NumberAnimation { target: secStage; property: "veilOpacity"; from: 0.68; to: 0.0; duration: 140; easing.type: Easing.OutCubic }
                NumberAnimation { target: secStage; property: "sOffsetX"; from: page.secDir * 16; to: 0; duration: 215; easing.type: Easing.OutQuint }
            }

            Rectangle {
                z: 10
                anchors.fill: parent
                color: themeBridge.surfaceLow
                opacity: secStage.veilOpacity
                visible: opacity > 0.005
            }

            Item {
                anchors.fill: parent
                x: secStage.sOffsetX

                // ═══════════════════════════════════════════════
                // SECTION 0: 环境与更新 (CONCURRENT TELEMETRY + TOOL UPDATER)
                // ═══════════════════════════════════════════════
                M3ScrollView {
                    id: envSec
                    visible: page.currentSection === "env"
                    width: 1000; height: 600
                    Binding on width { when: envSec.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: envSec.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    maxContentWidth: 1060
                    centerContent: false
                    paddingTop: 6; paddingHorizontal: 0

                    Text { text: "工作目录"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                    M3Card {
                        width: parent.width
                        implicitHeight: dirCol.implicitHeight + 8
                        Column {
                            id: dirCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
                            M3SettingRow {
                                iconGlyph: Icons.folder; title: "输出工作区目录"; description: workbench.workspaceDir
                                M3Button { iconGlyph: Icons.folder; variant: "subtle"; buttonHeight: 32; onClicked: workbench.openPathInExplorer(workbench.workspaceDir) }
                                M3Button { text: "更改工作区"; variant: "outlined"; buttonHeight: 32; onClicked: workbench.pickWorkspaceDir() }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.tools; title: "配置根目录 (--project-dir)"; description: workbench.projectDir; showDivider: false
                                M3Button { iconGlyph: Icons.folder; variant: "subtle"; buttonHeight: 32; onClicked: workbench.openPathInExplorer(workbench.projectDir) }
                                M3Button { text: "更改配置目录"; variant: "outlined"; buttonHeight: 32; onClicked: workbench.pickProjectDir() }
                            }
                        }
                    }

                    Text { text: "语音识别与声学对轴"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                    M3Card {
                        width: parent.width
                        implicitHeight: asrCol.implicitHeight + 8
                        Column {
                            id: asrCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
                            M3SettingRow {
                                iconGlyph: Icons.mic; title: "ASR 语音识别"
                                description: (workbench.healthInfo.parakeet && workbench.healthInfo.parakeet.detail) || "正在探测…"
                                M3Pill {
                                    text: (workbench.healthInfo.parakeet && workbench.healthInfo.parakeet.status) || "探测中"
                                    tone: (workbench.healthInfo.parakeet && workbench.healthInfo.parakeet.tone) || "neutral"
                                    showDot: true
                                }
                                M3Button {
                                    text: "安装 / 修复 Parakeet"; variant: "outlined"; buttonHeight: 32
                                    onClicked: workbench.submitToolJob("setup-asr", JSON.stringify({provider:"parakeet",device:"cuda"}), "{}")
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.globe; title: "多语种识别（日/中/韩）"
                                M3Button {
                                    text: "安装 Qwen3-ASR"; variant: "outlined"; buttonHeight: 32
                                    onClicked: workbench.submitToolJob("setup-asr", JSON.stringify({provider:"qwen_asr",device:"cuda"}), "{}")
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.align; title: "MFA 声学对轴"; showDivider: false
                                description: (workbench.healthInfo.mfa && workbench.healthInfo.mfa.detail) || "正在探测…"
                                M3Pill {
                                    text: (workbench.healthInfo.mfa && workbench.healthInfo.mfa.status) || "探测中"
                                    tone: (workbench.healthInfo.mfa && workbench.healthInfo.mfa.tone) || "neutral"
                                    showDot: true
                                }
                                M3Button {
                                    text: "安装 / 修复 MFA"; variant: "outlined"; buttonHeight: 32
                                    onClicked: workbench.submitToolJob("setup-mfa", "{}", "{}")
                                }
                            }
                        }
                    }

                    Text { text: "翻译引擎与硬件工具"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                    M3Card {
                        width: parent.width
                        implicitHeight: sysCol.implicitHeight + 8
                        Column {
                            id: sysCol; anchors.left: parent.left; anchors.right: parent.right; y: 4
                            M3SettingRow {
                                iconGlyph: Icons.code; title: "AI Harness 与翻译模型"
                                description: (workbench.healthInfo.harness && workbench.healthInfo.harness.detail) || "正在探测…"
                                showDivider: Boolean(workbench.healthInfo.harness && workbench.healthInfo.harness.backend === "api") || !(page.harnessHelpOpen || Boolean(workbench.healthInfo.harness && workbench.healthInfo.harness.needsHelp))
                                M3Pill {
                                    text: (workbench.healthInfo.harness && workbench.healthInfo.harness.status) || "探测中"
                                    tone: (workbench.healthInfo.harness && workbench.healthInfo.harness.tone) || "neutral"
                                    showDot: true
                                }
                                M3ComboBox {
                                    comboHeight: 32
                                    Layout.preferredWidth: 168
                                    enabled: !workbench.healthLoading && !workbench.cliInstalling
                                    model: [
                                        { value: "harness:antigravity", label: "Antigravity (agy)" },
                                        { value: "harness:codex", label: "OpenAI Codex" },
                                        { value: "harness:deepseek", label: "DeepSeek (dsh)" },
                                        { value: "api", label: "LLM API 直连" }
                                    ]
                                    currentValue: (workbench.healthInfo.harness && workbench.healthInfo.harness.engineKey) || "harness:antigravity"
                                    onActivated: function(v) {
                                        page.customModelMode = false
                                        if (workbench.switchSemanticEngine(v)) {
                                            page.commonLoaded = false
                                            page.envLoaded = false
                                        }
                                    }
                                }
                                M3ComboBox {
                                    visible: Boolean(
                                        workbench.healthInfo.harness
                                        && workbench.healthInfo.harness.backend === "api"
                                        && workbench.healthInfo.harness.apiProviders
                                        && workbench.healthInfo.harness.apiProviders.length > 0
                                    )
                                    comboHeight: 32
                                    Layout.preferredWidth: 148
                                    enabled: !workbench.healthLoading
                                    model: (workbench.healthInfo.harness && workbench.healthInfo.harness.apiProviders) || []
                                    currentValue: (workbench.healthInfo.harness && workbench.healthInfo.harness.apiProvider) || ""
                                    onActivated: function(v) {
                                        page.customModelMode = false
                                        if (workbench.switchApiProvider(v)) {
                                            page.commonLoaded = false
                                            page.envLoaded = false
                                        }
                                    }
                                }
                                M3Button {
                                    property bool needAction: Boolean(workbench.healthInfo.harness && workbench.healthInfo.harness.needsHelp)
                                    text: needAction ? "安装 / 配置" : (page.harnessHelpOpen ? "收起指引" : "帮助")
                                    iconGlyph: needAction ? Icons.download : Icons.info
                                    variant: needAction ? "tonal" : "subtle"
                                    buttonHeight: 32
                                    onClicked: page.harnessHelpOpen = !page.harnessHelpOpen
                                }
                            }

                            M3SettingRow {
                                id: apiModelRow
                                readonly property var hInfo: workbench.healthInfo.harness || ({})
                                readonly property string activeProv: String(hInfo.apiProvider || "")
                                readonly property string activeModel: String(hInfo.apiModel || "")
                                visible: String(hInfo.backend || "") === "api"
                                iconGlyph: Icons.sparkle
                                title: "当前翻译模型"
                                description: workbench.apiModelsLoading
                                    ? "正在从提供商读取最新可用模型…"
                                    : (workbench.apiModelsDetail.length > 0 ? workbench.apiModelsDetail : "自动从提供商实时接口或公开目录拉取最新模型")
                                showDivider: !(page.harnessHelpOpen || Boolean(hInfo.needsHelp) || workbench.cliInstalling)

                                M3Pill {
                                    visible: !workbench.apiModelsLoading && workbench.apiModelsSourceLabel.length > 0
                                    text: workbench.apiModelsSourceLabel
                                    tone: workbench.apiModelsSource === "live" ? "ok" : (workbench.apiModelsSource === "catalog" ? "primary" : "neutral")
                                    showDot: workbench.apiModelsSource === "live"
                                }

                                M3ComboBox {
                                    visible: !page.customModelMode
                                    comboHeight: 32
                                    Layout.preferredWidth: 264
                                    enabled: !workbench.apiModelsLoading && workbench.apiModelsList.length > 0
                                    model: workbench.apiModelsList.length > 0
                                        ? workbench.apiModelsList
                                        : [{ value: apiModelRow.activeModel, label: workbench.apiModelsLoading ? "正在读取模型列表…" : (apiModelRow.activeModel || "未选择模型") }]
                                    currentValue: apiModelRow.activeModel
                                    onActivated: function(v) {
                                        if (workbench.switchApiModel(apiModelRow.activeProv, v, page.apiModelContextLength(v))) {
                                            page.commonLoaded = false
                                            page.envLoaded = false
                                        }
                                    }
                                }

                                M3TextField {
                                    id: customModelField
                                    visible: page.customModelMode
                                    Layout.preferredWidth: 204
                                    fieldHeight: 32
                                    mono: true
                                    placeholderText: "输入任意模型 ID…"
                                    onAccepted: {
                                        var mid = text.trim()
                                        if (mid && workbench.switchApiModel(apiModelRow.activeProv, mid, page.apiModelContextLength(mid))) {
                                            page.customModelMode = false
                                            page.commonLoaded = false
                                            page.envLoaded = false
                                        }
                                    }
                                }

                                M3Button {
                                    visible: page.customModelMode
                                    text: "应用"
                                    variant: "primary"
                                    buttonHeight: 32
                                    enabled: customModelField.text.trim().length > 0
                                    onClicked: {
                                        var mid = customModelField.text.trim()
                                        if (mid && workbench.switchApiModel(apiModelRow.activeProv, mid, page.apiModelContextLength(mid))) {
                                            page.customModelMode = false
                                            page.commonLoaded = false
                                            page.envLoaded = false
                                        }
                                    }
                                }

                                M3Button {
                                    iconGlyph: Icons.sync
                                    variant: "outlined"
                                    buttonHeight: 32
                                    enabled: !workbench.apiModelsLoading && apiModelRow.activeProv.length > 0
                                    tooltipDelay: 320
                                    tooltipText: "从提供商实时刷新最新模型列表"
                                    onClicked: workbench.refreshProviderModels(apiModelRow.activeProv, true)
                                }

                                M3Button {
                                    iconGlyph: page.customModelMode ? Icons.close : Icons.edit
                                    variant: page.customModelMode ? "subtle" : "outlined"
                                    buttonHeight: 32
                                    tooltipDelay: 320
                                    tooltipText: page.customModelMode ? "返回模型下拉列表" : "手动输入自定义模型 ID"
                                    onClicked: {
                                        page.customModelMode = !page.customModelMode
                                        if (page.customModelMode) {
                                            customModelField.text = apiModelRow.activeModel
                                            Qt.callLater(function() { customModelField.focusAndSelect() })
                                        }
                                    }
                                }
                            }

                            // Collapsible inline CLI install / login / API key helper bar
                            Item {
                                id: harnessHelpWrap
                                readonly property var hInfo: workbench.healthInfo.harness || ({})
                                readonly property var hHelp: hInfo.help || ({})
                                readonly property bool expanded: page.harnessHelpOpen || Boolean(hInfo.needsHelp) || workbench.cliInstalling
                                width: parent.width
                                clip: true
                                height: expanded ? (harnessHelpCard.implicitHeight + 18) : 0
                                opacity: expanded ? 1.0 : 0.0
                                visible: height > 1
                                Behavior on height { NumberAnimation { duration: 185; easing.type: Easing.OutCubic } }
                                Behavior on opacity { NumberAnimation { duration: 150 } }

                                Rectangle {
                                    id: harnessHelpCard
                                    anchors.left: parent.left; anchors.right: parent.right
                                    anchors.leftMargin: 18; anchors.rightMargin: 18
                                    anchors.top: parent.top; anchors.topMargin: 4
                                    implicitHeight: helpCol.implicitHeight + 24
                                    radius: 10
                                    color: themeBridge.surfaceLow
                                    border.width: 1
                                    border.color: Boolean(harnessHelpWrap.hInfo.needsHelp) ? themeBridge.warn : themeBridge.outlineVariant

                                    ColumnLayout {
                                        id: helpCol
                                        anchors.left: parent.left; anchors.right: parent.right
                                        anchors.top: parent.top; anchors.margins: 12
                                        spacing: 8

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 8
                                            Text {
                                                text: String(harnessHelpWrap.hHelp.title || "翻译引擎配置指引")
                                                font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.DemiBold
                                                color: themeBridge.onSurface
                                            }
                                            Item { Layout.fillWidth: true }
                                            Text {
                                                visible: String(harnessHelpWrap.hHelp.cliPath || "").length > 0
                                                text: "路径：" + String(harnessHelpWrap.hHelp.cliPath || "")
                                                elide: Text.ElideMiddle
                                                Layout.maximumWidth: 380
                                                font.family: Icons.monoFont; font.pixelSize: 11
                                                color: themeBridge.onSurfaceVariant
                                            }
                                        }

                                        Text {
                                            Layout.fillWidth: true
                                            wrapMode: Text.Wrap
                                            text: String(harnessHelpWrap.hHelp.hint || "")
                                            font.family: Icons.uiFont; font.pixelSize: 12
                                            color: themeBridge.onSurfaceVariant
                                        }

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 8
                                            visible: String(harnessHelpWrap.hHelp.installCmd || "").length > 0 || String(harnessHelpWrap.hHelp.loginCmd || "").length > 0

                                            Rectangle {
                                                visible: String(harnessHelpWrap.hHelp.installCmd || "").length > 0
                                                radius: 7
                                                color: themeBridge.consoleBg
                                                border.width: 1; border.color: themeBridge.outlineVariant
                                                implicitHeight: 28
                                                implicitWidth: installCmdTxt.implicitWidth + 18
                                                Text {
                                                    id: installCmdTxt
                                                    anchors.centerIn: parent
                                                    text: String(harnessHelpWrap.hHelp.installCmd || "")
                                                    font.family: Icons.monoFont; font.pixelSize: 12
                                                    color: themeBridge.consoleFg
                                                }
                                            }

                                            Rectangle {
                                                visible: String(harnessHelpWrap.hHelp.loginCmd || "").length > 0
                                                radius: 7
                                                color: themeBridge.consoleBg
                                                border.width: 1; border.color: themeBridge.outlineVariant
                                                implicitHeight: 28
                                                implicitWidth: loginCmdTxt.implicitWidth + 18
                                                Text {
                                                    id: loginCmdTxt
                                                    anchors.centerIn: parent
                                                    text: String(harnessHelpWrap.hHelp.loginCmd || "")
                                                    font.family: Icons.monoFont; font.pixelSize: 12
                                                    color: themeBridge.consoleFg
                                                }
                                            }

                                            Item { Layout.fillWidth: true }
                                        }

                                        Text {
                                            visible: workbench.cliInstalling || workbench.cliInstallStatus.length > 0
                                            Layout.fillWidth: true
                                            wrapMode: Text.Wrap
                                            text: workbench.cliInstallStatus
                                            font.family: Icons.monoFont; font.pixelSize: 12
                                            color: workbench.cliInstalling ? themeBridge.primary : themeBridge.onSurfaceVariant
                                        }

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 8

                                            M3Button {
                                                visible: Boolean(harnessHelpWrap.hHelp.canOneClickInstall)
                                                text: workbench.cliInstalling ? "正在通过 npm 安装…" : "一键安装 CLI"
                                                iconGlyph: Icons.download
                                                variant: "primary"
                                                buttonHeight: 30
                                                enabled: !workbench.cliInstalling
                                                onClicked: workbench.installHarnessCli(String(harnessHelpWrap.hHelp.provider || ""))
                                            }

                                            M3Button {
                                                visible: String(harnessHelpWrap.hHelp.installCmd || harnessHelpWrap.hHelp.loginCmd || "").length > 0
                                                text: String(harnessHelpWrap.hHelp.installCmd || "").length > 0 ? "复制安装命令" : "复制登录命令"
                                                iconGlyph: Icons.copy
                                                variant: "outlined"
                                                buttonHeight: 30
                                                onClicked: workbench.copyText(String(harnessHelpWrap.hHelp.installCmd || harnessHelpWrap.hHelp.loginCmd || ""))
                                            }

                                            M3Button {
                                                visible: String(harnessHelpWrap.hHelp.docsUrl || "").length > 0
                                                text: String(harnessHelpWrap.hHelp.docsLabel || "打开官网")
                                                iconGlyph: Icons.globe
                                                variant: "outlined"
                                                buttonHeight: 30
                                                onClicked: workbench.openExternalUrl(String(harnessHelpWrap.hHelp.docsUrl || ""))
                                            }

                                            M3Button {
                                                visible: String(harnessHelpWrap.hInfo.backend || "") === "api"
                                                text: "编辑 providers.json"
                                                iconGlyph: Icons.edit
                                                variant: "tonal"
                                                buttonHeight: 30
                                                onClicked: page.openProvidersEditor()
                                            }

                                            M3Button {
                                                text: String(harnessHelpWrap.hInfo.backend || "") === "api" ? "配置 API Key (.env)" : "配置路径 / 密钥"
                                                iconGlyph: Icons.settings
                                                variant: "subtle"
                                                buttonHeight: 30
                                                onClicked: page.openEnvKeySearch(String(harnessHelpWrap.hInfo.backend || "") === "api" ? "API_KEY" : String(harnessHelpWrap.hHelp.envKey || "HARNESS"))
                                            }

                                            Item { Layout.fillWidth: true }
                                        }
                                    }
                                }

                                Rectangle {
                                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                                    anchors.leftMargin: 18; anchors.rightMargin: 18
                                    height: 1; color: themeBridge.outlineVariant; opacity: 0.65
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.video; title: "GPU 与视频编码"; showDivider: false
                                description: (workbench.healthInfo.gpu && workbench.healthInfo.gpu.detail) || "正在探测…"
                                M3Pill {
                                    text: (workbench.healthInfo.gpu && workbench.healthInfo.gpu.status) || "探测中"
                                    tone: (workbench.healthInfo.gpu && workbench.healthInfo.gpu.tone) || "neutral"
                                    showDot: true
                                }
                            }
                        }
                    }

                    ToolUpdaterSection {
                        id: toolUpdaterSection
                        width: parent.width
                    }
                }

                // ═══════════════════════════════════════════════
                // SECTION 1: 下载与压制 (LAZY LOADER — ZERO STARTUP OVERHEAD)
                // ═══════════════════════════════════════════════
                Loader {
                    id: downloadLoader
                    active: false
                    visible: page.currentSection === "download"
                    width: 1000; height: 600
                    Binding on width { when: downloadLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: downloadLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: M3ScrollView {
                        property alias loaded: downloadBurnSection.loaded
                        function ensureLoaded() { downloadBurnSection.ensureLoaded() }
                        function saveAll() { return downloadBurnSection.saveAll() }
                        maxContentWidth: 1060
                        centerContent: false
                        paddingTop: 6; paddingHorizontal: 0

                        DownloadBurnSection {
                            id: downloadBurnSection
                            width: parent.width
                            onOpenCookiesEditorRequested: page.openCookiesEditor()
                        }
                    }
                }

                // ═══════════════════════════════════════════════
                // SECTION 2: 外观与桌面 (LAZY LOADER)
                // ═══════════════════════════════════════════════
                Loader {
                    id: appearanceLoader
                    active: false
                    visible: page.currentSection === "appearance"
                    width: 1000; height: 600
                    Binding on width { when: appearanceLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: appearanceLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: M3ScrollView {
                    maxContentWidth: 1060
                    centerContent: false
                    paddingTop: 6; paddingHorizontal: 0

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

                                    // Mini visual theme preview window
                                    Rectangle {
                                        Layout.fillWidth: true; Layout.fillHeight: true; radius: 8; clip: true
                                        color: modelData.dark ? "#16191e" : "#f3f5f8"
                                        border.width: 1; border.color: modelData.dark ? "#2f3540" : "#dce0e8"

                                        // Split right half dark for "auto"
                                        Rectangle {
                                            visible: modelData.split
                                            anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom
                                            width: parent.width / 2
                                            color: "#16191e"
                                        }

                                        // Fake mini sidebar + card lines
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

                                        // Active checkmark badge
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
                                    Layout.preferredWidth: page.width < 880 ? 156 : 186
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
                                M3Pill { text: "窗口 " + Math.round(win.width) + "×" + Math.round(win.height); tone: "neutral"; mono: true }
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
                                    Layout.preferredWidth: page.width < 880 ? 220 : 310
                                    model: themeBridge.uiFontChoices
                                    currentValue: themeBridge.uiFontSetting
                                    onActivated: function(v) { themeBridge.applyFonts(v, themeBridge.monoFontSetting) }
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.code; title: "等宽字体"; showDivider: false
                                M3ComboBox {
                                    Layout.preferredWidth: page.width < 880 ? 220 : 310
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
                }

                // ═══════════════════════════════════════════════
                // SECTION 3: 常用设置 (LAZY LOADER)
                // ═══════════════════════════════════════════════
                Loader {
                    id: commonLoader
                    active: false
                    visible: page.currentSection === "common"
                    width: 1000; height: 600
                    Binding on width { when: commonLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: commonLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: M3ScrollView {
                    maxContentWidth: 1060
                    centerContent: false
                    paddingTop: 6; paddingHorizontal: 0

                    Text { text: "语音识别与声学对轴"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                    M3Card {
                        width: parent.width; implicitHeight: c1Col.implicitHeight + 8
                        Column {
                            id: c1Col; anchors.left: parent.left; anchors.right: parent.right; y: 4
                            M3SettingRow {
                                iconGlyph: Icons.mic; title: "默认语音识别引擎"
                                M3ComboBox {
                                    Layout.preferredWidth: 220
                                    model: [
                                        { value: "parakeet", label: "Parakeet TDT（推荐）" },
                                        { value: "auto", label: "Auto 智能回退" },
                                        { value: "qwen_asr", label: "Qwen3-ASR（多语种）" },
                                        { value: "whisperx", label: "WhisperX" }
                                    ]
                                    currentValue: String(page.commonVals["ASR_ENGINE"] || "parakeet")
                                    onActivated: function(v) { page.setCommonVal("ASR_ENGINE", v) }
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.tools; title: "Parakeet 运行后端"
                                M3ComboBox {
                                    Layout.preferredWidth: 220
                                    model: [
                                        { value: "onnx", label: "ONNX 原生 GPU（推荐）" },
                                        { value: "wsl", label: "WSL NeMo 后端" },
                                        { value: "auto", label: "自动选择" }
                                    ]
                                    currentValue: String(page.commonVals["PARAKEET_BACKEND"] || "onnx")
                                    onActivated: function(v) { page.setCommonVal("PARAKEET_BACKEND", v) }
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.globe; title: "Parakeet 模型路由"
                                M3ComboBox {
                                    Layout.preferredWidth: 220
                                    model: [
                                        { value: "auto", label: "自动路由（英 v2 / 欧 v3）" },
                                        { value: "v2", label: "Parakeet v2（英语专精）" },
                                        { value: "v3", label: "Parakeet v3（25 语种）" }
                                    ]
                                    currentValue: String(page.commonVals["PARAKEET_MODEL"] || "auto")
                                    onActivated: function(v) { page.setCommonVal("PARAKEET_MODEL", v) }
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.align; title: "启用 MFA 声学对轴"
                                M3Switch { checked: ["1","true","yes","on"].indexOf(String(page.commonVals["MFA_ENABLED"] || "0").toLowerCase()) >= 0; onText: "开"; offText: "关"; onToggled: function(c) { page.setCommonVal("MFA_ENABLED", c ? "1" : "0") } }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.edit; title: "最大切窗时长（秒）"; description: "推荐 42，上限 55"; showDivider: false
                                M3TextField { Layout.preferredWidth: 110; fieldHeight: 34; mono: true; clearable: false; text: String(page.commonVals["PARAKEET_MAX_CHUNK_SECONDS"] || "42"); onTextEdited: function(t) { page.setCommonVal("PARAKEET_MAX_CHUNK_SECONDS", t) } }
                            }
                        }
                    }

                    Text { text: "AI 翻译与成片输出"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                    M3Card {
                        width: parent.width; implicitHeight: c2Col.implicitHeight + 8
                        Column {
                            id: c2Col; anchors.left: parent.left; anchors.right: parent.right; y: 4
                            M3SettingRow {
                                iconGlyph: Icons.code; title: "语义翻译模式"
                                M3ComboBox {
                                    Layout.preferredWidth: 220
                                    model: [
                                        { value: "harness", label: "AI Harness 代理（推荐）" },
                                        { value: "api", label: "LLM API 直连" }
                                    ]
                                    currentValue: String(page.commonVals["SEMANTIC_BACKEND"] || "harness")
                                    onActivated: function(v) { page.setCommonVal("SEMANTIC_BACKEND", v) }
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.apps; title: "Harness CLI 厂商"
                                M3ComboBox {
                                    Layout.preferredWidth: 220
                                    model: [
                                        { value: "antigravity", label: "Antigravity (agy)" },
                                        { value: "codex", label: "OpenAI Codex" },
                                        { value: "deepseek", label: "DeepSeek (dsh)" }
                                    ]
                                    currentValue: String(page.commonVals["HARNESS_PROVIDER"] || "antigravity")
                                    onActivated: function(v) { page.setCommonVal("HARNESS_PROVIDER", v) }
                                }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.document; title: "Harness 单批句数"; description: "推荐 40"
                                M3TextField { Layout.preferredWidth: 110; fieldHeight: 34; mono: true; clearable: false; text: String(page.commonVals["HARNESS_SENTENCE_PART_SIZE"] || "40"); onTextEdited: function(t) { page.setCommonVal("HARNESS_SENTENCE_PART_SIZE", t) } }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.video; title: "跳过视频硬压（仅出字幕）"
                                M3Switch { checked: ["1","true","yes","on"].indexOf(String(page.commonVals["PIPELINE_SKIP_BURN"] || "0").toLowerCase()) >= 0; onText: "开"; offText: "关"; onToggled: function(c) { page.setCommonVal("PIPELINE_SKIP_BURN", c ? "1" : "0") } }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.sparkle; title: "自动执行独立校对"
                                M3Switch { checked: ["1","true","yes","on"].indexOf(String(page.commonVals["PROOFREAD"] || "0").toLowerCase()) >= 0; onText: "开"; offText: "关"; onToggled: function(c) { page.setCommonVal("PROOFREAD", c ? "1" : "0") } }
                            }
                            M3SettingRow {
                                iconGlyph: Icons.edit; title: "导出中文字幕标点清洗"; description: "自动去句末句号并将停顿逗号转空格（保留数字/网址）"; showDivider: false
                                M3Switch { checked: ["1","true","yes","on"].indexOf(String(page.commonVals["ZH_PUNCTUATION_NORMALIZE"] || "0").toLowerCase()) >= 0; onText: "开"; offText: "关"; onToggled: function(c) { page.setCommonVal("ZH_PUNCTUATION_NORMALIZE", c ? "1" : "0") } }
                            }
                        }
                    }

                    RowLayout {
                        width: parent.width
                        Item { Layout.fillWidth: true }
                        M3Button { text: "重新加载"; iconGlyph: Icons.sync; variant: "outlined"; buttonHeight: 36; onClicked: page.loadCommon() }
                        M3Button { text: "保存常用设置"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 36; horizontalPadding: 18; onClicked: page.saveCommon() }
                    }
                }
                }

                // ═══════════════════════════════════════════════
                // SECTION 4: 字幕样式 (LAZY LOADER — SIDE-BY-SIDE GPU ASS STUDIO)
                // ═══════════════════════════════════════════════
                Loader {
                    id: stylesLoader
                    active: false
                    visible: page.currentSection === "styles"
                    width: 1000; height: 600
                    Binding on width { when: stylesLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: stylesLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: AssStudioSection {}
                }

                // ═══════════════════════════════════════════════
                // SECTION 5: 高级配置 (LAZY LOADER — .env GROUPS + CODE EDITOR)
                // ═══════════════════════════════════════════════
                Loader {
                    id: advancedLoader
                    active: false
                    visible: page.currentSection === "advanced"
                    width: 1000; height: 600
                    Binding on width { when: advancedLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: advancedLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: ColumnLayout {
                    spacing: 12

                    function setCfgTexts(txt, exTxt) {
                        cfgEditor.text = txt
                        cfgExampleViewer.text = exTxt
                    }
                    function getCfgText() { return cfgEditor.text }
                    function getRawEnvText() { return envRawEditor.text }
                    function focusSearch() {
                        if (page.advSubTab === "all_env") {
                            if (page.envRawMode) envRawEditor.openFind()
                            else envSearchField.focusAndSelect()
                        } else {
                            cfgEditor.openFind()
                        }
                    }
                    Component.onCompleted: {
                        if (page.currentCfgText.length > 0 || page.currentCfgExampleText.length > 0) {
                            setCfgTexts(page.currentCfgText, page.currentCfgExampleText)
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        M3SegmentedBar {
                            barHeight: 32
                            currentKey: page.advSubTab
                            items: [{ key: "all_env", label: "全部 .env 参数" }, { key: "prompts", label: "提示词与配置文件" }]
                            onSelectionChanged: function(k) {
                                page.advSubTab = k
                                if (k === "all_env" && !page.envLoaded) page.loadAllEnv()
                                if (k === "prompts" && !page.cfgLoaded) page.loadCfgFiles()
                            }
                        }
                        Item { Layout.fillWidth: true }
                    }

                    // ── SUB-VIEW A: ALL .env PARAMETERS ──
                    ColumnLayout {
                        visible: page.advSubTab === "all_env"
                        Layout.fillWidth: true; Layout.fillHeight: true
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            M3TextField {
                                id: envSearchField
                                Layout.fillWidth: true; fieldHeight: 34; leadingIcon: Icons.search
                                placeholderText: "搜索 .env 配置键或说明…"
                                enabled: !page.envRawMode
                                onTextEdited: function(t) { page.envSearchText = t }
                            }
                            M3Button {
                                text: page.envRawMode ? "返回表单视图" : "原始文本"; iconGlyph: Icons.code; buttonHeight: 34
                                onClicked: page.envRawMode = !page.envRawMode
                            }
                            M3Button {
                                text: "补齐缺失键"; iconGlyph: Icons.sync; buttonHeight: 34
                                onClicked: { if (workbench.syncMissingEnv()) page.loadAllEnv() }
                            }
                            M3Button {
                                text: "保存 .env"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 34
                                onClicked: page.saveAllEnv()
                            }
                        }

                        M3ScrollView {
                            visible: !page.envRawMode
                            Layout.fillWidth: true; Layout.fillHeight: true
                            maxContentWidth: 99999; centerContent: false; paddingTop: 4; paddingHorizontal: 0; paddingBottom: 16

                            Repeater {
                                model: page.envGroups
                                delegate: M3Card {
                                    id: gCard
                                    required property var modelData
                                    required property int index
                                    property var visFields: page.filteredFields(modelData.fields || [])
                                    property bool expanded: page.isGroupExpanded(index)

                                    visible: visFields.length > 0
                                    width: parent.width
                                    clip: true
                                    implicitHeight: 54 + (expanded ? gBody.implicitHeight + 12 : 0)
                                    Behavior on implicitHeight { NumberAnimation { duration: 240; easing.type: Easing.OutQuint } }

                                    Item {
                                        id: gHead
                                        width: parent.width; height: 54
                                        Rectangle {
                                            anchors.fill: parent
                                            anchors.leftMargin: 6; anchors.rightMargin: 6; anchors.topMargin: 4; anchors.bottomMargin: 4
                                            radius: 10
                                            color: themeBridge.surfaceHigh
                                            opacity: ghMa.containsMouse ? (themeBridge.isDark ? 0.42 : 0.36) : 0.0
                                            Behavior on opacity { NumberAnimation { duration: 110 } }
                                        }
                                        RowLayout {
                                            anchors.fill: parent; anchors.leftMargin: 18; anchors.rightMargin: 18; spacing: 12
                                            Text { text: Icons.settings; font.family: Icons.iconFont; font.pixelSize: 14; color: themeBridge.primary }
                                            Text { Layout.fillWidth: true; text: modelData.title || "配置组"; font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface }
                                            M3Pill { text: gCard.visFields.length + " 项"; tone: "neutral" }
                                            Text {
                                                text: Icons.chevronDown; font.family: Icons.iconFont; font.pixelSize: 11; color: themeBridge.onSurfaceVariant
                                                rotation: gCard.expanded ? 180 : 0
                                                Behavior on rotation { NumberAnimation { duration: 210; easing.type: Easing.OutQuint } }
                                            }
                                        }
                                        MouseArea {
                                            id: ghMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                            onClicked: page.toggleGroupExpanded(gCard.index)
                                        }
                                    }

                                    Column {
                                        id: gBody
                                        anchors.top: gHead.bottom; anchors.left: parent.left; anchors.right: parent.right
                                        visible: gCard.expanded

                                        Repeater {
                                            model: gCard.expanded ? gCard.visFields : []
                                            delegate: Item {
                                                required property var modelData
                                                required property int index
                                                property string fKey: String(modelData.key || "")
                                                property string fType: String(modelData.type || "text")
                                                property string curVal: String(page.envValues[fKey] !== undefined ? page.envValues[fKey] : (modelData.default || ""))

                                                width: gBody.width
                                                height: Math.max(54, fRow.implicitHeight + 16)

                                                Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.leftMargin: 18; anchors.rightMargin: 18; height: 1; color: themeBridge.outlineVariant; opacity: 0.45 }

                                                RowLayout {
                                                    id: fRow
                                                    anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                                                    anchors.leftMargin: 18; anchors.rightMargin: 18; spacing: 14

                                                    ColumnLayout {
                                                        Layout.fillWidth: true
                                                        Layout.minimumWidth: 240
                                                        spacing: 2
                                                        RowLayout {
                                                            Layout.fillWidth: true
                                                            spacing: 8
                                                            Text {
                                                                text: modelData.label || fKey
                                                                font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.Medium
                                                                color: themeBridge.onSurface
                                                            }
                                                            Text {
                                                                visible: Boolean(modelData.label) && String(modelData.label) !== fKey
                                                                Layout.fillWidth: true
                                                                elide: Text.ElideRight
                                                                text: fKey
                                                                font.family: Icons.monoFont; font.pixelSize: 11
                                                                color: themeBridge.onSurfaceVariant; opacity: 0.78
                                                            }
                                                        }
                                                        Text {
                                                            visible: String(modelData.description || "").length > 0
                                                            Layout.fillWidth: true; wrapMode: Text.Wrap
                                                            text: String(modelData.description || "")
                                                            font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant
                                                        }
                                                    }

                                                    // Crisp fixed-width right control column for razor-sharp alignment
                                                    Item {
                                                        Layout.preferredWidth: page.width < 920 ? 230 : 320
                                                        Layout.preferredHeight: 34
                                                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter

                                                        M3Switch {
                                                            visible: fType === "boolean"
                                                            anchors.right: parent.right
                                                            anchors.verticalCenter: parent.verticalCenter
                                                            checked: ["1","true","yes","on"].indexOf(curVal.toLowerCase()) >= 0
                                                            onText: "开"; offText: "关"
                                                            onToggled: function(c) { page.setEnvVal(fKey, c ? "1" : "0") }
                                                        }

                                                        M3ComboBox {
                                                            visible: fType === "select"
                                                            anchors.fill: parent
                                                            comboHeight: 34
                                                            model: modelData.options || []
                                                            currentValue: curVal
                                                            onActivated: function(v) { page.setEnvVal(fKey, v) }
                                                        }

                                                        RowLayout {
                                                            visible: fType !== "boolean" && fType !== "select"
                                                            anchors.fill: parent
                                                            spacing: 6
                                                            M3TextField {
                                                                id: envTf
                                                                Layout.fillWidth: true
                                                                fieldHeight: 34
                                                                secret: fType === "secret"
                                                                mono: fType === "number" || fType === "path"
                                                                text: curVal
                                                                onTextEdited: function(t) { page.setEnvVal(fKey, t) }
                                                            }
                                                            M3Button {
                                                                visible: fType === "path"
                                                                buttonHeight: 34; iconGlyph: Icons.folder
                                                                onClicked: {
                                                                    var p = workbench.pickFile("选择路径", "所有文件 (*.*)", workbench.projectDir)
                                                                    if (p) { envTf.text = p; page.setEnvVal(fKey, p) }
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        M3CodeEditor {
                            id: envRawEditor
                            visible: page.envRawMode
                            Layout.fillWidth: true; Layout.fillHeight: true
                            text: page.envRawText
                        }
                    }

                    // ── SUB-VIEW B: PROMPTS & CONFIG FILES SPLIT EDITOR ──
                    RowLayout {
                        visible: page.advSubTab === "prompts"
                        Layout.fillWidth: true; Layout.fillHeight: true
                        spacing: 14

                        M3Card {
                            Layout.fillHeight: true; Layout.preferredWidth: page.width < 920 ? 204 : 256
                            cardRadius: 14

                            ListView {
                                id: cfgListView
                                anchors.fill: parent; anchors.margins: 10
                                clip: true; spacing: 4
                                model: page.cfgFiles
                                boundsBehavior: Flickable.StopAtBounds

                                delegate: Rectangle {
                                    required property var modelData
                                    property bool active: modelData.key === page.currentCfgKey
                                    width: cfgListView.width; height: 50; radius: 9
                                    color: active ? themeBridge.primaryContainer : (cfMa.containsMouse ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0))
                                    Behavior on color { ColorAnimation { duration: 110 } }

                                    ColumnLayout {
                                        anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 10; anchors.topMargin: 6; anchors.bottomMargin: 6
                                        spacing: 2
                                        Text {
                                            Layout.fillWidth: true; elide: Text.ElideRight
                                            text: (modelData.exists ? "● " : "○ ") + modelData.filename
                                            font.family: Icons.monoFont; font.pixelSize: 12
                                            font.weight: parent.parent.active ? Font.DemiBold : Font.Normal
                                            color: parent.parent.active ? themeBridge.onPrimaryContainer : themeBridge.onSurface
                                        }
                                        Text {
                                            Layout.fillWidth: true; elide: Text.ElideRight
                                            text: modelData.label || ""
                                            font.family: Icons.uiFont; font.pixelSize: 12
                                            color: parent.parent.active ? themeBridge.onPrimaryContainer : themeBridge.onSurfaceVariant
                                        }
                                    }
                                    MouseArea {
                                        id: cfMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onClicked: page.openCfgFile(modelData.key)
                                    }
                                }
                            }
                        }

                        M3Card {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            cardRadius: 14

                            ColumnLayout {
                                anchors.fill: parent; anchors.margins: 16; spacing: 10

                                RowLayout {
                                    Layout.fillWidth: true; spacing: 8
                                    ColumnLayout {
                                        Layout.fillWidth: true; spacing: 2
                                        Text {
                                            Layout.fillWidth: true; elide: Text.ElideRight
                                            text: (page.currentCfgMeta.filename || "选择左侧文件") + (page.currentCfgMeta.label ? (" · " + page.currentCfgMeta.label) : "")
                                            font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface
                                        }
                                        Text {
                                            Layout.fillWidth: true; elide: Text.ElideRight
                                            text: String(page.currentCfgMeta.path || "")
                                            font.family: Icons.monoFont; font.pixelSize: 11; color: themeBridge.onSurfaceVariant
                                        }
                                    }
                                    M3Button {
                                        text: page.width < 920 ? "" : "打开目录"
                                        iconGlyph: Icons.folder; variant: "subtle"; buttonHeight: 32
                                        tooltipDelay: 360; tooltipText: "在资源管理器中打开目录"
                                        onClicked: workbench.openPathInExplorer(String(page.currentCfgMeta.path || ""))
                                    }
                                    M3Button {
                                        text: "对照示例"; variant: "outlined"; buttonHeight: 32
                                        checked: page.showExampleDiff
                                        enabled: String(page.currentCfgMeta.example_content || "").length > 0
                                        onClicked: page.showExampleDiff = !page.showExampleDiff
                                    }
                                    M3Button {
                                        text: "恢复默认"; variant: "outlined"; buttonHeight: 32
                                        enabled: !!page.currentCfgMeta.can_reset
                                        onClicked: {
                                            var r = workbench.resetConfigFile(page.currentCfgKey)
                                            if (r && r.content !== undefined) cfgEditor.text = String(r.content)
                                        }
                                    }
                                    M3Button {
                                        text: "保存文件"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 32
                                        onClicked: page.saveCurrentCfg()
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true; Layout.fillHeight: true; spacing: 10
                                    M3CodeEditor { id: cfgEditor; Layout.fillWidth: true; Layout.fillHeight: true }
                                    M3CodeEditor {
                                        id: cfgExampleViewer
                                        visible: page.showExampleDiff
                                        Layout.fillWidth: true; Layout.fillHeight: true
                                        readOnly: true
                                    }
                                }
                            }
                        }
                    }
                }
                }
            }
        }
    }
}
