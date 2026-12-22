import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

M3ScrollView {
    id: root
    property var commonVals: ({})
    property bool loaded: false

    signal envSaved()

    maxContentWidth: 1060
    centerContent: false
    paddingTop: 6
    paddingHorizontal: 0

    function ensureLoaded() {
        if (!loaded) loadCommon()
    }

    function loadCommon() {
        commonVals = workbench.loadCommonEnv()
        loaded = true
    }

    function setCommonVal(k, v) {
        var copy = Object.assign({}, commonVals)
        copy[k] = v
        commonVals = copy
    }

    function saveCommon() {
        var keys = [
            "ASR_ENGINE", "PARAKEET_BACKEND", "PARAKEET_MODEL", "MFA_ENABLED", "PARAKEET_MAX_CHUNK_SECONDS",
            "SEMANTIC_BACKEND", "HARNESS_PROVIDER", "HARNESS_SENTENCE_PART_SIZE", "PIPELINE_SKIP_BURN",
            "PROOFREAD", "ZH_PUNCTUATION_NORMALIZE"
        ]
        var out = {}
        for (var i = 0; i < keys.length; ++i) {
            var k = keys[i]
            if (commonVals[k] !== undefined) out[k] = String(commonVals[k])
        }
        if (workbench.saveCommonEnv(JSON.stringify(out))) {
            envSaved()
            return true
        }
        return false
    }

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
                    currentValue: String(root.commonVals["ASR_ENGINE"] || "parakeet")
                    onActivated: function(v) { root.setCommonVal("ASR_ENGINE", v) }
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
                    currentValue: String(root.commonVals["PARAKEET_BACKEND"] || "onnx")
                    onActivated: function(v) { root.setCommonVal("PARAKEET_BACKEND", v) }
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
                    currentValue: String(root.commonVals["PARAKEET_MODEL"] || "auto")
                    onActivated: function(v) { root.setCommonVal("PARAKEET_MODEL", v) }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.align; title: "启用 MFA 声学对轴"
                M3Switch {
                    checked: ["1","true","yes","on"].indexOf(String(root.commonVals["MFA_ENABLED"] || "0").toLowerCase()) >= 0
                    onText: "开"; offText: "关"
                    onToggled: function(c) { root.setCommonVal("MFA_ENABLED", c ? "1" : "0") }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.edit; title: "最大切窗时长（秒）"; description: "推荐 42，上限 55"; showDivider: false
                M3TextField {
                    Layout.preferredWidth: 110; fieldHeight: 34; mono: true; clearable: false
                    text: String(root.commonVals["PARAKEET_MAX_CHUNK_SECONDS"] || "42")
                    onTextEdited: function(t) { root.setCommonVal("PARAKEET_MAX_CHUNK_SECONDS", t) }
                }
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
                    currentValue: String(root.commonVals["SEMANTIC_BACKEND"] || "harness")
                    onActivated: function(v) { root.setCommonVal("SEMANTIC_BACKEND", v) }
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
                    currentValue: String(root.commonVals["HARNESS_PROVIDER"] || "antigravity")
                    onActivated: function(v) { root.setCommonVal("HARNESS_PROVIDER", v) }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.document; title: "Harness 单批句数"; description: "推荐 40"
                M3TextField {
                    Layout.preferredWidth: 110; fieldHeight: 34; mono: true; clearable: false
                    text: String(root.commonVals["HARNESS_SENTENCE_PART_SIZE"] || "40")
                    onTextEdited: function(t) { root.setCommonVal("HARNESS_SENTENCE_PART_SIZE", t) }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.video; title: "跳过视频硬压（仅出字幕）"
                M3Switch {
                    checked: ["1","true","yes","on"].indexOf(String(root.commonVals["PIPELINE_SKIP_BURN"] || "0").toLowerCase()) >= 0
                    onText: "开"; offText: "关"
                    onToggled: function(c) { root.setCommonVal("PIPELINE_SKIP_BURN", c ? "1" : "0") }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.sparkle; title: "自动执行独立校对"
                M3Switch {
                    checked: ["1","true","yes","on"].indexOf(String(root.commonVals["PROOFREAD"] || "0").toLowerCase()) >= 0
                    onText: "开"; offText: "关"
                    onToggled: function(c) { root.setCommonVal("PROOFREAD", c ? "1" : "0") }
                }
            }
            M3SettingRow {
                iconGlyph: Icons.edit; title: "导出中文字幕标点清洗"; description: "自动去句末句号并将停顿逗号转空格（保留数字/网址）"; showDivider: false
                M3Switch {
                    checked: ["1","true","yes","on"].indexOf(String(root.commonVals["ZH_PUNCTUATION_NORMALIZE"] || "0").toLowerCase()) >= 0
                    onText: "开"; offText: "关"
                    onToggled: function(c) { root.setCommonVal("ZH_PUNCTUATION_NORMALIZE", c ? "1" : "0") }
                }
            }
        }
    }

    RowLayout {
        width: parent.width
        Item { Layout.fillWidth: true }
        M3Button { text: "重新加载"; iconGlyph: Icons.sync; variant: "outlined"; buttonHeight: 36; onClicked: root.loadCommon() }
        M3Button { text: "保存常用设置"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 36; horizontalPadding: 18; onClicked: root.saveCommon() }
    }
}
