import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

ColumnLayout {
    id: artRoot
    property alias editorText: artEditor.text
    property string artMode: "preview" // preview | edit | split
    property string lastArtifactPath: ""
    property var currentPayload: ({})
    property real splitRatio: 0.46
    readonly property bool supportsRichPreview: workbench.currentArtifactKind !== "code"
    readonly property string effectiveMode: supportsRichPreview ? artMode : "edit"
    readonly property bool isDirty: workbench.currentArtifactPath.length > 0 && artEditor.text !== workbench.currentArtifactContent

    spacing: 10

    function openFind() {
        if (effectiveMode === "preview") artMode = "edit"
        artEditor.openFind()
    }

    function themePaletteObj() {
        return {
            isDark: themeBridge.isDark,
            surface: themeBridge.surface,
            surfaceLow: themeBridge.surfaceLow,
            surfaceHigh: themeBridge.surfaceHigh,
            surfaceContainer: themeBridge.surfaceContainer,
            onSurface: themeBridge.onSurface,
            onSurfaceVariant: themeBridge.onSurfaceVariant,
            primary: themeBridge.primary,
            primaryContainer: themeBridge.primaryContainer,
            onPrimaryContainer: themeBridge.onPrimaryContainer,
            outlineVariant: themeBridge.outlineVariant,
            consoleBg: themeBridge.consoleBg,
            consoleFg: themeBridge.consoleFg,
            uiFont: Icons.uiFont,
            monoFont: Icons.monoFont
        }
    }

    function refreshPreviewNow(resetScroll) {
        if (!supportsRichPreview) {
            currentPayload = ({})
            return
        }
        var payload = workbench.renderArtifactWebPayload(
            artEditor.text,
            workbench.currentArtifactName,
            themePaletteObj()
        )
        currentPayload = payload || ({})
        if (previewLoader.item && previewLoader.item.setPayload) {
            previewLoader.item.setPayload(currentPayload, !!resetScroll)
        }
    }

    Timer {
        id: previewDebounce
        interval: 150
        repeat: false
        onTriggered: artRoot.refreshPreviewNow(false)
    }

    Connections {
        target: workbench
        function onArtifactStateChanged() {
            var switched = workbench.currentArtifactPath !== artRoot.lastArtifactPath
            if (switched) {
                artRoot.lastArtifactPath = workbench.currentArtifactPath
                artRoot.artMode = workbench.currentArtifactKind !== "code" ? "preview" : "edit"
            }
            artEditor.text = workbench.currentArtifactContent
            artRoot.refreshPreviewNow(switched)
        }
    }

    Connections {
        target: themeBridge
        function onPaletteChanged() { artRoot.refreshPreviewNow(false) }
        function onFontsChanged() { artRoot.refreshPreviewNow(false) }
    }

    Component.onCompleted: {
        lastArtifactPath = workbench.currentArtifactPath
        artMode = workbench.currentArtifactKind !== "code" ? "preview" : "edit"
        artEditor.text = workbench.currentArtifactContent
        refreshPreviewNow(true)
    }

    RowLayout {
        Layout.fillWidth: true; spacing: 8
        M3ComboBox {
            Layout.fillWidth: true; comboHeight: 34
            currentValue: workbench.currentArtifactPath
            model: {
                var arr = []
                for (var i = 0; i < workbench.artifactsList.length; ++i) {
                    var a = workbench.artifactsList[i]
                    arr.push({ value: a.path, label: a.label || a.name })
                }
                return arr
            }
            onActivated: function(v) { workbench.loadArtifact(v) }
        }
        M3SegmentedBar {
            visible: artRoot.supportsRichPreview
            barHeight: 34
            currentKey: artRoot.artMode
            items: [
                { key: "preview", label: "成品预览" },
                { key: "edit", label: "编辑" },
                { key: "split", label: "分屏" }
            ]
            onSelectionChanged: function(k) {
                artRoot.artMode = k
                if (k !== "edit") artRoot.refreshPreviewNow(false)
            }
        }
        M3Button {
            text: "复制"
            iconGlyph: Icons.copy
            variant: "subtle"
            buttonHeight: 34
            enabled: artEditor.text.length > 0
            tooltipText: "复制当前文件全文"
            onClicked: workbench.copyText(artEditor.text)
        }
        M3Button {
            iconGlyph: Icons.sync
            variant: "subtle"
            buttonHeight: 34
            enabled: workbench.currentArtifactPath.length > 0
            tooltipText: "重新加载文件内容"
            onClicked: workbench.loadArtifact(workbench.currentArtifactPath)
        }
        M3Button {
            text: artRoot.isDirty ? "保存 *" : "保存文件"
            iconGlyph: Icons.save
            variant: "primary"
            buttonHeight: 34
            enabled: workbench.currentArtifactPath.length > 0 && workbench.currentArtifactWritable
            onClicked: workbench.saveArtifact(artEditor.text)
        }
    }

    // Resizable Editor + Warm Chromium Rich Preview Workspace
    Item {
        id: splitStage
        Layout.fillWidth: true
        Layout.fillHeight: true

        readonly property bool isSplit: artRoot.effectiveMode === "split"
        readonly property real handleW: isSplit ? 10 : 0
        readonly property real editorW: isSplit
            ? Math.max(240, Math.min(width - 260, Math.round((width - handleW) * artRoot.splitRatio)))
            : (artRoot.effectiveMode === "edit" ? width : 0)

        M3CodeEditor {
            id: artEditor
            visible: artRoot.effectiveMode === "edit" || splitStage.isSplit
            x: 0; y: 0
            width: splitStage.editorW
            height: splitStage.height
            readOnly: !workbench.currentArtifactWritable
            softWrap: artRoot.supportsRichPreview
            showLineNumbers: !artRoot.supportsRichPreview
            proseFont: artRoot.supportsRichPreview
            markdownTools: workbench.currentArtifactKind === "markdown"
            placeholderText: "选择上方附属文件查看或编辑…"
            onTextChanged: {
                if (artRoot.effectiveMode === "split") previewDebounce.restart()
            }
            onScrollRatioChanged: function(r) {
                if (artRoot.effectiveMode === "split" && previewLoader.item && previewLoader.item.scrollToRatio) {
                    previewLoader.item.scrollToRatio(r)
                }
            }
        }

        // Draggable split divider (double-click to reset 48/52)
        Item {
            id: splitHandle
            visible: splitStage.isSplit
            x: splitStage.editorW
            y: 0
            width: splitStage.handleW
            height: splitStage.height

            Rectangle {
                anchors.centerIn: parent
                width: splitMa.containsMouse || splitMa.pressed ? 4 : 2
                height: splitMa.containsMouse || splitMa.pressed ? 54 : 34
                radius: width / 2
                color: splitMa.pressed || splitMa.containsMouse ? themeBridge.primary : themeBridge.outlineVariant
                Behavior on width { NumberAnimation { duration: 110 } }
                Behavior on height { NumberAnimation { duration: 110 } }
                Behavior on color { ColorAnimation { duration: 110 } }
            }

            MouseArea {
                id: splitMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.SplitHCursor
                property real pressLocalX: 0
                onPressed: function(e) { pressLocalX = e.x }
                onPositionChanged: function(e) {
                    if (!pressed || splitStage.width <= 300) return
                    var nextX = splitHandle.x + (e.x - pressLocalX)
                    var r = nextX / Math.max(1, splitStage.width - splitStage.handleW)
                    artRoot.splitRatio = Math.max(0.28, Math.min(0.72, r))
                }
                onDoubleClicked: artRoot.splitRatio = 0.48
            }
        }

        // Keep WebEngineView warm while editing rich files (0ms instant preview/edit/split toggling)
        Rectangle {
            id: previewCard
            visible: artRoot.effectiveMode === "preview" || splitStage.isSplit
            x: splitStage.isSplit ? (splitStage.editorW + splitStage.handleW) : 0
            y: 0
            width: splitStage.isSplit
                ? Math.max(240, splitStage.width - splitStage.editorW - splitStage.handleW)
                : splitStage.width
            height: splitStage.height
            radius: 12
            color: themeBridge.surfaceContainer
            border.width: 1
            border.color: themeBridge.outlineVariant
            clip: true
            Behavior on color { ColorAnimation { duration: 150 } }

            Loader {
                id: previewLoader
                anchors.fill: parent
                anchors.margins: 2
                active: artRoot.supportsRichPreview
                source: workbench.webPreviewAvailable
                    ? "../components/RichWebPreview.qml"
                    : "../components/RichFallbackPreview.qml"
                onLoaded: {
                    if (item && item.setPayload && artRoot.currentPayload && (artRoot.currentPayload.full_html || artRoot.currentPayload.fallback_html)) {
                        item.setPayload(artRoot.currentPayload, true)
                    }
                }
            }
        }
    }
}
