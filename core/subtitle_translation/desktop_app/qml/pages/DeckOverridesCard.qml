import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

M3Card {
    id: root
    clip: true

    property bool expanded: false
    property alias jsonPath: jsonPathField.text
    property alias assPath: assPathField.text
    property alias srcLang: srcLangField.text
    property alias tgtLang: tgtLangField.text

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

    signal changed()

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

    function resetOverrides() {
        jsonPathField.text = ""
        assPathField.text = ""
        srcLangField.text = ""
        tgtLangField.text = ""
        ovAsr = ""
        ovPkBackend = ""
        ovSem = ""
        ovHarness = ""
        ovMfa = ""
        ovBurn = ""
        ovProofread = false
        ovRebuild = false
        ovDryrun = false
        changed()
    }

    implicitHeight: advHeader.height + (root.expanded ? advBody.implicitHeight + 16 : 0)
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
                width: 32; height: 32; radius: 8; color: root.expanded ? themeBridge.primaryContainer : themeBridge.surfaceHigh
                Behavior on color { ColorAnimation { duration: 150 } }
                Text { anchors.centerIn: parent; text: Icons.tools; font.family: Icons.iconFont; font.pixelSize: 14; color: themeBridge.primary }
            }
            Text {
                Layout.fillWidth: true
                text: "高级参数覆盖（仅本次）"
                font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.Medium; color: themeBridge.onSurface
            }
            M3Pill {
                visible: root.activeOverrideCount > 0
                text: "已覆写 " + root.activeOverrideCount + " 项"
                tone: "primary"
            }
            Text {
                text: Icons.chevronDown
                font.family: Icons.iconFont; font.pixelSize: 12
                color: root.expanded ? themeBridge.primary : themeBridge.onSurfaceVariant
                rotation: root.expanded ? 180 : 0
                Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutQuint } }
                Behavior on color { ColorAnimation { duration: 140 } }
            }
        }

        MouseArea {
            id: advHMa
            anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
            onClicked: root.expanded = !root.expanded
        }
    }

    ColumnLayout {
        id: advBody
        anchors.top: advHeader.bottom
        anchors.left: parent.left; anchors.right: parent.right
        anchors.leftMargin: 20; anchors.rightMargin: 20
        spacing: 12
        opacity: root.expanded ? 1.0 : 0.0
        transform: Translate {
            y: root.expanded ? 0 : -8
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
                    M3TextField { id: jsonPathField; Layout.fillWidth: true; fieldHeight: 34; placeholderText: "跳过识别（可选）"; onTextEdited: root.changed() }
                    M3Button { buttonHeight: 34; iconGlyph: Icons.folder; onClicked: { var f = workbench.pickFile("选择 JSON", "JSON (*.json);;所有文件 (*.*)", workbench.workspaceDir); if (f) { jsonPathField.text = f; root.changed() } } }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text { text: "已有双语 ASS"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                RowLayout {
                    Layout.fillWidth: true; spacing: 6
                    M3TextField { id: assPathField; Layout.fillWidth: true; fieldHeight: 34; placeholderText: "直接压制（可选）"; onTextEdited: root.changed() }
                    M3Button { buttonHeight: 34; iconGlyph: Icons.folder; onClicked: { var f = workbench.pickFile("选择 ASS", "ASS (*.ass);;所有文件 (*.*)", workbench.workspaceDir); if (f) { assPathField.text = f; root.changed() } } }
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
                    Layout.fillWidth: true; currentValue: root.ovAsr
                    model: [{value:"",label:"沿用默认"},{value:"parakeet",label:"Parakeet TDT"},{value:"auto",label:"Auto 智能路由"},{value:"qwen_asr",label:"Qwen3-ASR"},{value:"whisperx",label:"WhisperX"}]
                    onActivated: function(v) { root.ovAsr = v; root.changed() }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text { text: "Parakeet 后端"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                M3ComboBox {
                    Layout.fillWidth: true; currentValue: root.ovPkBackend
                    model: [{value:"",label:"沿用默认"},{value:"onnx",label:"ONNX 原生 GPU"},{value:"wsl",label:"WSL NeMo"},{value:"auto",label:"Auto 自动"}]
                    onActivated: function(v) { root.ovPkBackend = v; root.changed() }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text { text: "翻译模式"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                M3ComboBox {
                    Layout.fillWidth: true; currentValue: root.ovSem
                    model: [{value:"",label:"沿用默认"},{value:"harness",label:"AI Harness"},{value:"api",label:"OpenAI 兼容 API"}]
                    onActivated: function(v) { root.ovSem = v; root.changed() }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text { text: "Harness 厂商"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                M3ComboBox {
                    Layout.fillWidth: true; currentValue: root.ovHarness
                    model: [{value:"",label:"沿用默认"},{value:"antigravity",label:"Antigravity (agy)"},{value:"codex",label:"Codex"},{value:"deepseek",label:"DeepSeek (dsh)"}]
                    onActivated: function(v) { root.ovHarness = v; root.changed() }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text { text: "MFA 对轴"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                M3ComboBox {
                    Layout.fillWidth: true; currentValue: root.ovMfa
                    model: [{value:"",label:"沿用默认"},{value:"1",label:"强制开启"},{value:"0",label:"本次关闭"}]
                    onActivated: function(v) { root.ovMfa = v; root.changed() }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 4
                Text { text: "视频硬压"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                M3ComboBox {
                    Layout.fillWidth: true; currentValue: root.ovBurn
                    model: [{value:"",label:"沿用默认"},{value:"0",label:"本次硬压成片"},{value:"1",label:"仅出字幕不硬压"}]
                    onActivated: function(v) { root.ovBurn = v; root.changed() }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 18
            RowLayout { spacing: 8; M3Switch { checked: root.ovProofread; onToggled: function(c) { root.ovProofread = c; root.changed() } } Text { text: "开启校对"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
            RowLayout { spacing: 8; M3Switch { checked: root.ovRebuild; onToggled: function(c) { root.ovRebuild = c; root.changed() } } Text { text: "强制重建"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
            RowLayout { spacing: 8; M3Switch { checked: root.ovDryrun; onToggled: function(c) { root.ovDryrun = c; root.changed() } } Text { text: "演练预览"; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurface } }
            Item { Layout.fillWidth: true }
            M3Button {
                text: "重置覆盖"; iconGlyph: Icons.sync; variant: "subtle"; buttonHeight: 32
                onClicked: root.resetOverrides()
            }
        }
    }
}
