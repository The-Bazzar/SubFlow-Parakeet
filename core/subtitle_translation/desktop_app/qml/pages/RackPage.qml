import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page

    property string currentSection: "env" // env | download | common | styles | appearance | advanced
    property int secDir: 1
    readonly property var sectionOrder: ["env", "download", "common", "styles", "appearance", "advanced"]
    property string pendingAdvAction: ""
    property string pendingAdvArg: ""

    function invalidateAdvancedEnv() {
        if (advancedLoader.item) advancedLoader.item.invalidateEnv()
    }

    function applyPendingAdvAction() {
        if (!advancedLoader.item) return
        var act = pendingAdvAction
        var arg = pendingAdvArg
        pendingAdvAction = ""
        pendingAdvArg = ""
        if (act === "config" && arg) {
            advancedLoader.item.openConfigKey(arg)
        } else if (act === "env_search") {
            advancedLoader.item.openEnvKeySearch(arg)
        } else if (act === "prompts") {
            advancedLoader.item.openPromptsTab()
        } else {
            advancedLoader.item.ensureLoaded()
        }
    }

    function selectSection(key) {
        if (key === "prompts") {
            pendingAdvAction = "prompts"
            pendingAdvArg = ""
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
            if (key === "common" && commonLoader.item) commonLoader.item.ensureLoaded()
            if (key === "styles" && stylesLoader.item) stylesLoader.item.ensureLoaded()
            if (key === "advanced") applyPendingAdvAction()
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
        pendingAdvAction = "config"
        pendingAdvArg = "cookies"
        selectSection("advanced")
    }

    function openProvidersEditor() {
        pendingAdvAction = "config"
        pendingAdvArg = "providers"
        selectSection("advanced")
    }

    function openEnvKeySearch(keyword) {
        pendingAdvAction = "env_search"
        pendingAdvArg = keyword || ""
        selectSection("advanced")
    }

    function triggerSave() {
        if (currentSection === "download") {
            if (downloadLoader.item && downloadLoader.item.saveAll()) invalidateAdvancedEnv()
        } else if (currentSection === "common") {
            if (commonLoader.item) commonLoader.item.saveCommon()
        } else if (currentSection === "styles") {
            if (stylesLoader.item) stylesLoader.item.saveTemplate()
        } else if (currentSection === "advanced") {
            if (advancedLoader.item) advancedLoader.item.triggerSave()
        }
    }

    function focusSearch() {
        if (currentSection === "advanced" && advancedLoader.item && advancedLoader.item.focusSearch) {
            advancedLoader.item.focusSearch()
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
                onClicked: { if (downloadLoader.item && downloadLoader.item.saveAll()) page.invalidateAdvancedEnv() }
            }
            M3Button {
                visible: page.currentSection === "common"
                text: "保存常用设置"
                iconGlyph: Icons.save; variant: "primary"; buttonHeight: 34
                onClicked: { if (commonLoader.item) commonLoader.item.saveCommon() }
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

                // SECTION 0: 环境与更新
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
                            HarnessEngineSection {
                                width: parent.width
                                onEnvInvalidated: {
                                    if (commonLoader.item) commonLoader.item.loaded = false
                                    page.invalidateAdvancedEnv()
                                }
                                onOpenProvidersRequested: page.openProvidersEditor()
                                onOpenEnvSearchRequested: function(kw) { page.openEnvKeySearch(kw) }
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

                // SECTION 1: 下载与压制 (LAZY LOADER)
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

                // SECTION 2: 外观与桌面 (LAZY LOADER)
                Loader {
                    id: appearanceLoader
                    active: false
                    visible: page.currentSection === "appearance"
                    width: 1000; height: 600
                    Binding on width { when: appearanceLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: appearanceLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: AppearanceSection {
                        windowWidth: Math.round(win.width)
                        windowHeight: Math.round(win.height)
                    }
                }

                // SECTION 3: 常用设置 (LAZY LOADER)
                Loader {
                    id: commonLoader
                    active: false
                    visible: page.currentSection === "common"
                    width: 1000; height: 600
                    Binding on width { when: commonLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: commonLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: CommonSettingsSection {
                        onEnvSaved: page.invalidateAdvancedEnv()
                    }
                }

                // SECTION 4: 字幕样式 (LAZY LOADER)
                Loader {
                    id: stylesLoader
                    active: false
                    visible: page.currentSection === "styles"
                    width: 1000; height: 600
                    Binding on width { when: stylesLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: stylesLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: AssStudioSection {}
                }

                // SECTION 5: 高级配置 (LAZY LOADER)
                Loader {
                    id: advancedLoader
                    active: false
                    visible: page.currentSection === "advanced"
                    width: 1000; height: 600
                    Binding on width { when: advancedLoader.visible && secStage.width > 0; value: secStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: advancedLoader.visible && secStage.height > 0; value: secStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: AdvancedSettingsSection {
                        onEnvSaved: {
                            if (commonLoader.item) commonLoader.item.loaded = false
                            if (downloadLoader.item) downloadLoader.item.loaded = false
                        }
                    }
                    onLoaded: page.applyPendingAdvAction()
                }
            }
        }
    }
}
