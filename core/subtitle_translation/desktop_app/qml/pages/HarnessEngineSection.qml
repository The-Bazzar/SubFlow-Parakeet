import QtQuick
import QtQuick.Layouts
import "../components"

Column {
    id: root
    property bool harnessHelpOpen: false
    property bool customModelMode: false

    signal envInvalidated()
    signal openProvidersRequested()
    signal openEnvSearchRequested(string keyword)

    function apiModelContextLength(modelId) {
        var list = workbench.apiModelsList || []
        for (var i = 0; i < list.length; ++i) {
            if (list[i] && String(list[i].value || "") === String(modelId || "")) {
                return Number(list[i].context_length || 0)
            }
        }
        return 0
    }

    M3SettingRow {
        iconGlyph: Icons.code; title: "AI Harness 与翻译模型"
        description: (workbench.healthInfo.harness && workbench.healthInfo.harness.detail) || "正在探测…"
        showDivider: Boolean(workbench.healthInfo.harness && workbench.healthInfo.harness.backend === "api")
            || !(root.harnessHelpOpen || Boolean(workbench.healthInfo.harness && workbench.healthInfo.harness.needsHelp))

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
                root.customModelMode = false
                if (workbench.switchSemanticEngine(v)) root.envInvalidated()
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
                root.customModelMode = false
                if (workbench.switchApiProvider(v)) root.envInvalidated()
            }
        }
        M3Button {
            property bool needAction: Boolean(workbench.healthInfo.harness && workbench.healthInfo.harness.needsHelp)
            text: needAction ? "安装 / 配置" : (root.harnessHelpOpen ? "收起指引" : "帮助")
            iconGlyph: needAction ? Icons.download : Icons.info
            variant: needAction ? "tonal" : "subtle"
            buttonHeight: 32
            onClicked: root.harnessHelpOpen = !root.harnessHelpOpen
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
        showDivider: !(root.harnessHelpOpen || Boolean(hInfo.needsHelp) || workbench.cliInstalling)

        M3Pill {
            visible: !workbench.apiModelsLoading && workbench.apiModelsSourceLabel.length > 0
            text: workbench.apiModelsSourceLabel
            tone: workbench.apiModelsSource === "live" ? "ok" : (workbench.apiModelsSource === "catalog" ? "primary" : "neutral")
            showDot: workbench.apiModelsSource === "live"
        }

        M3ComboBox {
            visible: !root.customModelMode
            comboHeight: 32
            Layout.preferredWidth: 264
            enabled: !workbench.apiModelsLoading && workbench.apiModelsList.length > 0
            model: workbench.apiModelsList.length > 0
                ? workbench.apiModelsList
                : [{ value: apiModelRow.activeModel, label: workbench.apiModelsLoading ? "正在读取模型列表…" : (apiModelRow.activeModel || "未选择模型") }]
            currentValue: apiModelRow.activeModel
            onActivated: function(v) {
                if (workbench.switchApiModel(apiModelRow.activeProv, v, root.apiModelContextLength(v))) {
                    root.envInvalidated()
                }
            }
        }

        M3TextField {
            id: customModelField
            visible: root.customModelMode
            Layout.preferredWidth: 204
            fieldHeight: 32
            mono: true
            placeholderText: "输入任意模型 ID…"
            onAccepted: {
                var mid = text.trim()
                if (mid && workbench.switchApiModel(apiModelRow.activeProv, mid, root.apiModelContextLength(mid))) {
                    root.customModelMode = false
                    root.envInvalidated()
                }
            }
        }

        M3Button {
            visible: root.customModelMode
            text: "应用"
            variant: "primary"
            buttonHeight: 32
            enabled: customModelField.text.trim().length > 0
            onClicked: {
                var mid = customModelField.text.trim()
                if (mid && workbench.switchApiModel(apiModelRow.activeProv, mid, root.apiModelContextLength(mid))) {
                    root.customModelMode = false
                    root.envInvalidated()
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
            iconGlyph: root.customModelMode ? Icons.close : Icons.edit
            variant: root.customModelMode ? "subtle" : "outlined"
            buttonHeight: 32
            tooltipDelay: 320
            tooltipText: root.customModelMode ? "返回模型下拉列表" : "手动输入自定义模型 ID"
            onClicked: {
                root.customModelMode = !root.customModelMode
                if (root.customModelMode) {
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
        readonly property bool expanded: root.harnessHelpOpen || Boolean(hInfo.needsHelp) || workbench.cliInstalling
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
                        onClicked: root.openProvidersRequested()
                    }

                    M3Button {
                        text: String(harnessHelpWrap.hInfo.backend || "") === "api" ? "配置 API Key (.env)" : "配置路径 / 密钥"
                        iconGlyph: Icons.settings
                        variant: "subtle"
                        buttonHeight: 30
                        onClicked: root.openEnvSearchRequested(
                            String(harnessHelpWrap.hInfo.backend || "") === "api"
                                ? "API_KEY"
                                : String(harnessHelpWrap.hHelp.envKey || "HARNESS")
                        )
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
}
