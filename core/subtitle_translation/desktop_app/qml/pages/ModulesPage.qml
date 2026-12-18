import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page

    property bool inDetail: false
    property string activeCmd: "translate"
    property string activeTitle: ""
    property string activeDesc: ""
    property var activeFields: []
    property var fieldValues: ({})

    property string ovRebuild: ""
    property string ovGlossary: ""
    property string ovDryrun: ""

    readonly property var toolGroups: [
        {
            group: "字幕与语义处理",
            items: [
                { cmd: "translate", title: "翻译与对轴", desc: "听录 JSON 翻译、断句与对轴", icon: Icons.globe, fields: [
                    { key: "json", label: "听录 JSON（必填）", kind: "file", filter: "JSON (*.json);;所有文件 (*.*)", placeholder: "选择听录 JSON" },
                    { key: "video", label: "视频路径（可选）", kind: "file", filter: "视频 (*.mp4 *.mkv *.webm *.mov);;所有文件 (*.*)", placeholder: "场景检测与 MFA 音频" },
                    { key: "template", label: "template.ass（可选）", kind: "file", filter: "ASS (*.ass);;所有文件 (*.*)", placeholder: "留空使用默认模板" },
                    { key: "source_lang", label: "源语言（可选）", kind: "text", placeholder: "如 en" },
                    { key: "target_lang", label: "目标语言（可选）", kind: "text", placeholder: "如 zh" }
                ]},
                { cmd: "proofread", title: "独立校对润色", desc: "润色译文并重导字幕", icon: Icons.edit, fields: [
                    { key: "json", label: ".beautified.json（必填）", kind: "file", filter: "JSON (*.json);;所有文件 (*.*)", placeholder: "选择 .beautified.json" },
                    { key: "glossary", label: "词表文件（可选）", kind: "file", filter: "Markdown/JSON (*.md *.json);;所有文件 (*.*)", placeholder: "glossary.md" }
                ]},
                { cmd: "merge-ass", title: "合并双语 ASS", desc: "合并源语与目标语 ASS", icon: Icons.align, fields: [
                    { key: "en_ass", label: "源语 ASS（必填）", kind: "file", filter: "ASS (*.ass);;所有文件 (*.*)", placeholder: "选择源语 ASS" },
                    { key: "zh_ass", label: "目标语 ASS（必填）", kind: "file", filter: "ASS (*.ass);;所有文件 (*.*)", placeholder: "选择目标语 ASS" },
                    { key: "output", label: "输出 ASS（可选）", kind: "save", filter: "ASS (*.ass);;所有文件 (*.*)", placeholder: "留空自动命名" }
                ]}
            ]
        },
        {
            group: "媒体下载与识别",
            items: [
                { cmd: "transcribe", title: "语音识别 (ASR)", desc: "Parakeet / Qwen3-ASR / WhisperX", icon: Icons.mic, fields: [
                    { key: "video", label: "音视频文件（必填）", kind: "file", filter: "音视频 (*.mp4 *.mkv *.webm *.mov *.mp3 *.wav);;所有文件 (*.*)", placeholder: "选择音视频文件" },
                    { key: "source_lang", label: "源语言（可选）", kind: "text", placeholder: "如 en / ja" }
                ]},
                { cmd: "download", title: "原片下载", desc: "yt-dlp 下载视频与元数据", icon: Icons.download, fields: [
                    { key: "url", label: "视频链接（必填）", kind: "text", placeholder: "粘贴视频 URL" },
                    { key: "output_dir", label: "输出目录（可选）", kind: "dir", placeholder: "留空保存到当前工作区" }
                ]},
                { cmd: "prepare-video", title: "转码稳轴编辑片", desc: "生成时间轴稳定的剪辑 MKV", icon: Icons.video, fields: [
                    { key: "video", label: "输入视频（必填）", kind: "file", filter: "视频 (*.mp4 *.mkv *.webm *.mov);;所有文件 (*.*)", placeholder: "选择原片视频" }
                ]},
                { cmd: "burn", title: "字幕硬压成片", desc: "将双语 ASS 压制进视频", icon: Icons.video, fields: [
                    { key: "video", label: "视频文件（必填）", kind: "file", filter: "视频 (*.mp4 *.mkv *.webm *.mov);;所有文件 (*.*)", placeholder: "选择视频文件" },
                    { key: "ass", label: "双语 ASS（必填）", kind: "file", filter: "ASS (*.ass);;所有文件 (*.*)", placeholder: "选择 ASS 字幕" },
                    { key: "output", label: "输出路径（可选）", kind: "save", filter: "视频 (*.mp4 *.mkv);;所有文件 (*.*)", placeholder: "留空同目录输出" }
                ]}
            ]
        },
        {
            group: "环境与模板维护",
            items: [
                { cmd: "setup-asr", title: "安装隔离 ASR 环境", desc: "Parakeet / Qwen3-ASR 独立环境", icon: Icons.download, fields: [
                    { key: "provider", label: "ASR 引擎", kind: "select", options: [{value:"parakeet",label:"Parakeet (ONNX GPU)"},{value:"qwen_asr",label:"Qwen3-ASR (多语种)"}], defaultVal: "parakeet" },
                    { key: "device", label: "计算设备", kind: "select", options: [{value:"cuda",label:"NVIDIA CUDA GPU"},{value:"cpu",label:"CPU"}], defaultVal: "cuda" }
                ]},
                { cmd: "setup-mfa", title: "安装 MFA 声学对轴", desc: "安装 MFA 环境与对齐模型", icon: Icons.tools, fields: [] },
                { cmd: "init", title: "初始化缺失配置", desc: "补齐 .env、providers 与提示词", icon: Icons.document, fields: [] }
            ]
        }
    ]

    function openTool(item) {
        activeCmd = item.cmd
        activeTitle = item.title
        activeDesc = item.desc
        activeFields = item.fields || []
        var fv = {}
        for (var i = 0; i < activeFields.length; ++i) {
            var f = activeFields[i]
            fv[f.key] = f.defaultVal !== undefined ? f.defaultVal : ""
        }
        fieldValues = fv
        ovRebuild = ""; ovGlossary = ""; ovDryrun = ""
        inDetail = true
    }

    function setFieldVal(key, val) {
        var copy = Object.assign({}, fieldValues)
        copy[key] = val
        fieldValues = copy
    }

    function submitTool() {
        var ov = {}
        if (ovRebuild) ov["FORCE_REBUILD"] = ovRebuild
        if (ovGlossary) ov["REUSE_GLOSSARY"] = ovGlossary
        if (ovDryrun) ov["DRY_RUN"] = ovDryrun
        workbench.submitToolJob(activeCmd, JSON.stringify(fieldValues), JSON.stringify(ov))
    }

    property real veilOpacity: 0.0
    property real viewOffsetX: 0.0

    ParallelAnimation {
        id: drillAnim
        NumberAnimation { target: page; property: "veilOpacity"; from: 0.65; to: 0.0; duration: 135; easing.type: Easing.OutCubic }
        NumberAnimation { target: page; property: "viewOffsetX"; from: page.inDetail ? 16 : -16; to: 0; duration: 210; easing.type: Easing.OutQuint }
    }

    onInDetailChanged: drillAnim.restart()

    Rectangle {
        z: 10
        anchors.fill: parent
        color: themeBridge.surfaceLow
        opacity: page.veilOpacity
        visible: opacity > 0.005
    }

    // ── VIEW 0: 165Hz GPU TOOL GALLERY ──
    M3ScrollView {
        id: galleryView
        anchors.fill: parent
        maxContentWidth: 1080
        visible: !page.inDetail
        transform: Translate { x: page.viewOffsetX }

        Text { text: "工具箱"; font.family: Icons.uiFont; font.pixelSize: 22; font.weight: Font.Bold; color: themeBridge.onSurface }

        Repeater {
            model: page.toolGroups
            delegate: Column {
                required property var modelData
                width: parent.width
                spacing: 10

                RowLayout {
                    width: parent.width
                    spacing: 8
                    Text {
                        text: modelData.group
                        font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold
                        color: themeBridge.onSurface
                    }
                    M3Pill { text: modelData.items.length + " 项"; tone: "neutral" }
                    Item { Layout.fillWidth: true }
                }

                GridLayout {
                    width: parent.width
                    columns: parent.width < 560 ? 1 : ((modelData.items.length === 4 || parent.width < 820) ? 2 : 3)
                    columnSpacing: 14
                    rowSpacing: 12

                    Repeater {
                        model: modelData.items
                        delegate: M3Card {
                            id: tCard
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.preferredHeight: 82
                            interactive: true
                            hovered: tcMa.containsMouse
                            cardRadius: 14
                            scale: tcMa.pressed ? 0.975 : 1.0
                            Behavior on scale { SpringAnimation { spring: 8.5; damping: 0.58; epsilon: 0.002 } }
                            transform: Translate {
                                y: tcMa.containsMouse && !tcMa.pressed ? -1.5 : 0
                                Behavior on y { NumberAnimation { duration: 170; easing.type: Easing.OutQuint } }
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 16; anchors.rightMargin: 14
                                spacing: 13

                                Rectangle {
                                    width: 42; height: 42; radius: 11
                                    color: tcMa.containsMouse ? themeBridge.primaryContainer : themeBridge.surfaceHigh
                                    scale: tcMa.containsMouse ? 1.05 : 1.0
                                    Behavior on color { ColorAnimation { duration: 150 } }
                                    Behavior on scale { NumberAnimation { duration: 170; easing.type: Easing.OutQuint } }
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.icon
                                        font.family: Icons.iconFont; font.pixelSize: 18
                                        color: themeBridge.primary
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 3
                                    Text {
                                        Layout.fillWidth: true; elide: Text.ElideRight
                                        text: modelData.title
                                        font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold
                                        color: themeBridge.onSurface
                                    }
                                    Text {
                                        Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                                        text: modelData.desc
                                        font.family: Icons.uiFont; font.pixelSize: 12
                                        color: themeBridge.onSurfaceVariant
                                    }
                                }

                                Text {
                                    text: Icons.chevronRight
                                    font.family: Icons.iconFont; font.pixelSize: 12
                                    color: tcMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                                    Behavior on color { ColorAnimation { duration: 130 } }
                                    transform: Translate {
                                        x: tcMa.containsMouse ? 4 : 0
                                        Behavior on x { NumberAnimation { duration: 175; easing.type: Easing.OutQuint } }
                                    }
                                }
                            }

                            MouseArea {
                                id: tcMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: page.openTool(modelData)
                            }
                        }
                    }
                }
            }
        }
    }

    // ── VIEW 1: 165Hz GPU HORIZONTAL DRILL-IN TOOL RUNNER ──
    M3ScrollView {
        id: detailView
        anchors.fill: parent
        maxContentWidth: 880
        visible: page.inDetail
        transform: Translate { x: page.viewOffsetX }

        // Breadcrumb bar (tight left-aligned back chip + active title)
        RowLayout {
            width: parent.width
            spacing: 8
            M3Button {
                text: "工具箱"; iconGlyph: Icons.apps; variant: "outlined"; buttonHeight: 32; horizontalPadding: 12
                onClicked: page.inDetail = false
            }
            Text { text: "›"; font.family: Icons.uiFont; font.pixelSize: 15; color: themeBridge.onSurfaceVariant }
            Text { text: page.activeTitle; font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface }
            Item { Layout.fillWidth: true }
        }

        Column {
            width: parent.width; spacing: 4
            Text { text: page.activeTitle; font.family: Icons.uiFont; font.pixelSize: 22; font.weight: Font.Bold; color: themeBridge.onSurface }
            Text { text: page.activeDesc; font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurfaceVariant }
        }

        // Dynamic Parameter Form Card
        M3Card {
            width: parent.width
            implicitHeight: formCol.implicitHeight + 36
            visible: page.activeFields.length > 0

            ColumnLayout {
                id: formCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.margins: 20
                spacing: 12

                Repeater {
                    model: page.activeFields
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 5

                        Text {
                            text: modelData.label
                            font.family: Icons.uiFont; font.pixelSize: 13; font.weight: Font.Medium
                            color: themeBridge.onSurface
                        }

                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            visible: modelData.kind !== "select"

                            M3TextField {
                                id: fInput
                                Layout.fillWidth: true
                                placeholderText: modelData.placeholder || ""
                                text: page.fieldValues[modelData.key] || ""
                                onTextEdited: function(t) { page.setFieldVal(modelData.key, t) }
                            }

                            M3Button {
                                visible: modelData.kind === "file" || modelData.kind === "save" || modelData.kind === "dir"
                                iconGlyph: Icons.folder; text: "浏览"; buttonHeight: 38
                                onClicked: {
                                    var picked = ""
                                    if (modelData.kind === "dir") picked = workbench.pickDirectory(modelData.label, workbench.workspaceDir)
                                    else if (modelData.kind === "save") picked = workbench.pickSaveFile(modelData.label, modelData.filter || "所有文件 (*.*)", workbench.workspaceDir)
                                    else picked = workbench.pickFile(modelData.label, modelData.filter || "所有文件 (*.*)", workbench.workspaceDir)
                                    if (picked) {
                                        fInput.text = picked
                                        page.setFieldVal(modelData.key, picked)
                                    }
                                }
                            }
                        }

                        M3ComboBox {
                            visible: modelData.kind === "select"
                            Layout.preferredWidth: 260
                            model: modelData.options || []
                            currentValue: page.fieldValues[modelData.key] || (modelData.defaultVal || "")
                            onActivated: function(v) { page.setFieldVal(modelData.key, v) }
                        }
                    }
                }
            }
        }

        // Optional Execution Overrides Card
        M3Card {
            width: parent.width
            implicitHeight: ovCol.implicitHeight + 36

            ColumnLayout {
                id: ovCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.margins: 20
                spacing: 14

                Text { text: "运行覆盖"; font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface }

                GridLayout {
                    Layout.fillWidth: true; columns: 3; columnSpacing: 14
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "强制重建"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox { Layout.fillWidth: true; currentValue: page.ovRebuild; model: [{value:"",label:"沿用默认"},{value:"1",label:"开启 (1)"},{value:"0",label:"关闭 (0)"}]; onActivated: function(v) { page.ovRebuild = v } }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "复用词表"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox { Layout.fillWidth: true; currentValue: page.ovGlossary; model: [{value:"",label:"沿用默认"},{value:"1",label:"开启 (1)"},{value:"0",label:"关闭 (0)"}]; onActivated: function(v) { page.ovGlossary = v } }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text { text: "演练模式"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        M3ComboBox { Layout.fillWidth: true; currentValue: page.ovDryrun; model: [{value:"",label:"沿用默认"},{value:"1",label:"开启 (1)"},{value:"0",label:"关闭 (0)"}]; onActivated: function(v) { page.ovDryrun = v } }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    M3Button {
                        text: "返回工具箱"; variant: "outlined"; buttonHeight: 38
                        onClicked: page.inDetail = false
                    }
                    M3Button {
                        text: "加入队列并执行"; iconGlyph: Icons.play; variant: "primary"; buttonHeight: 38; horizontalPadding: 20
                        onClicked: page.submitTool()
                    }
                }
            }
        }
    }
}
