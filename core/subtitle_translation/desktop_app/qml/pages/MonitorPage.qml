import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page

    property string activeView: "subtitles" // subtitles | artifacts
    property bool replaceVisible: false
    property string cueFilterMode: "all"
    property int editingSrcRow: -1

    function triggerSave() {
        if (activeView === "subtitles") workbench.saveSubtitles(true)
        else if (artifactsLoader.item) workbench.saveArtifact(artifactsLoader.item.editorText)
    }

    function focusSearch() {
        if (activeView === "subtitles") cueSearch.focusAndSelect()
        else if (artifactsLoader.item) artifactsLoader.item.openFind()
    }

    function toggleReplace() {
        if (activeView === "subtitles") {
            replaceVisible = !replaceVisible
            if (replaceVisible) repFindField.focusAndSelect()
        }
    }

    Timer {
        id: cueFilterDebounce
        interval: 120
        repeat: false
        onTriggered: subtitleModel.setFilter(page.cueFilterMode, cueSearch.text)
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 14

        // ── LEFT PANE: VIRTUALIZED WORKSPACE PROJECT LIST ──
        M3Card {
            id: projPane
            Layout.fillHeight: true
            Layout.preferredWidth: page.width < 960 ? 222 : 296
            Layout.minimumWidth: 196
            cardRadius: 14

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: "工作区项目"
                        font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold
                        color: themeBridge.onSurface
                    }
                    M3Button {
                        buttonHeight: 30; iconGlyph: Icons.sync; variant: "subtle"
                        enabled: !workbench.projectsLoading
                        tooltipText: "刷新工作区项目列表"
                        onClicked: workbench.refreshProjects()
                    }
                }

                M3TextField {
                    id: projSearch
                    Layout.fillWidth: true; fieldHeight: 34; leadingIcon: Icons.search
                    placeholderText: "搜索视频项目…"
                    onTextEdited: function(t) { projectModel.setFilter(t) }
                }

                Text {
                    text: workbench.projectsLoading ? "正在扫描工作区…" : ("共 " + projectModel.count + " / " + projectModel.totalCount + " 个项目")
                    font.family: Icons.uiFont; font.pixelSize: 12
                    color: themeBridge.onSurfaceVariant
                }

                ListView {
                    id: projList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    reuseItems: true
                    cacheBuffer: 320
                    model: projectModel
                    boundsBehavior: Flickable.StopAtBounds

                    property real targetY: 0
                    NumberAnimation {
                        id: projWheelAnim
                        target: projList; property: "contentY"
                        duration: 165; easing.type: Easing.OutCubic
                    }
                    WheelHandler {
                        onWheel: function(e) {
                            var maxY = Math.max(0, projList.contentHeight - projList.height)
                            if (maxY <= 0) return
                            if (e.pixelDelta.y !== 0) {
                                projWheelAnim.stop()
                                projList.contentY = Math.max(0, Math.min(maxY, projList.contentY - e.pixelDelta.y))
                                projList.targetY = projList.contentY
                                e.accepted = true; return
                            }
                            var base = projWheelAnim.running ? projList.targetY : projList.contentY
                            var nxt = Math.max(0, Math.min(maxY, base - (e.angleDelta.y / 120.0) * 116))
                            projList.targetY = nxt
                            projWheelAnim.stop(); projWheelAnim.from = projList.contentY; projWheelAnim.to = nxt; projWheelAnim.start()
                            e.accepted = true
                        }
                    }

                    ScrollBar.vertical: ScrollBar {
                        id: pBar; policy: ScrollBar.AsNeeded; width: hovered || pressed ? 9 : 6
                        contentItem: Rectangle {
                            radius: width / 2; color: pBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                            opacity: pBar.pressed ? 0.85 : (pBar.hovered ? 0.55 : (pBar.active ? 0.32 : 0.0))
                            Behavior on opacity { NumberAnimation { duration: 150 } }
                        }
                        background: Item {}
                    }

                    delegate: Rectangle {
                        required property string name
                        required property string projectPath
                        required property string dateLabel
                        required property bool hasAss
                        required property bool hasSub
                        required property bool hasVideo
                        required property bool hasGlossary

                        property bool selected: projectPath === workbench.currentProjectPath
                        width: projList.width - 6
                        height: 58
                        radius: 10
                        clip: true
                        color: selected ? themeBridge.primaryContainer : (pmMa.containsMouse ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0))
                        Behavior on color { ColorAnimation { duration: 120 } }

                        Rectangle {
                            visible: parent.selected
                            width: 3.5; height: 34; radius: 2
                            anchors.left: parent.left; anchors.leftMargin: 3
                            anchors.verticalCenter: parent.verticalCenter
                            color: themeBridge.primary
                        }

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 13; anchors.rightMargin: 10; anchors.topMargin: 7; anchors.bottomMargin: 7
                            spacing: 5

                            Text {
                                Layout.fillWidth: true
                                Layout.maximumWidth: Math.max(80, projList.width - 30)
                                elide: Text.ElideRight
                                text: name
                                font.family: Icons.uiFont; font.pixelSize: 13
                                font.weight: parent.parent.selected ? Font.DemiBold : Font.Medium
                                color: parent.parent.selected ? themeBridge.onPrimaryContainer : themeBridge.onSurface
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                Layout.maximumWidth: Math.max(80, projList.width - 30)
                                spacing: projPane.width < 250 ? 3 : 5
                                M3Pill { visible: hasAss; implicitHeight: 18; horizontalPadding: projPane.width < 250 ? 6 : 9; text: "ASS"; tone: "ok" }
                                M3Pill { visible: hasSub; implicitHeight: 18; horizontalPadding: projPane.width < 250 ? 6 : 9; text: "字幕"; tone: "primary" }
                                M3Pill { visible: hasVideo; implicitHeight: 18; horizontalPadding: projPane.width < 250 ? 6 : 9; text: "视频"; tone: "neutral" }
                                M3Pill { visible: hasGlossary; implicitHeight: 18; horizontalPadding: projPane.width < 250 ? 6 : 9; text: "词表"; tone: "neutral" }
                                Item { Layout.fillWidth: true }
                                Text {
                                    visible: projPane.width >= 250
                                    text: dateLabel
                                    font.family: Icons.monoFont; font.pixelSize: 11
                                    color: parent.parent.parent.selected ? themeBridge.onPrimaryContainer : themeBridge.onSurfaceVariant
                                }
                            }
                        }

                        MouseArea {
                            id: pmMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (projectPath === workbench.currentProjectPath) return
                                page.editingSrcRow = -1
                                subWheelAnim.stop()
                                subList.contentY = 0
                                subList.targetY = 0
                                workbench.selectProject(projectPath)
                            }
                        }
                    }
                }
            }
        }

        // ── RIGHT PANE: FOCUSED BILINGUAL REVIEW WORKBENCH ──
        M3Card {
            id: rightCard
            Layout.fillWidth: true
            Layout.fillHeight: true
            cardRadius: 14

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 12

                // Project Header + Primary Save Action
                RowLayout {
                    Layout.fillWidth: true; spacing: 12

                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        Text {
                            Layout.fillWidth: true; elide: Text.ElideRight
                            text: workbench.currentProjectTitle
                            font.family: Icons.uiFont; font.pixelSize: 19; font.weight: Font.Bold
                            color: themeBridge.onSurface
                        }
                        Text {
                            Layout.fillWidth: true; elide: Text.ElideRight
                            text: workbench.currentDocStatus
                            font.family: Icons.uiFont; font.pixelSize: 12
                            color: themeBridge.onSurfaceVariant
                        }
                    }

                    M3Button {
                        text: subtitleModel.dirtyCount > 0 ? ("保存并重导 (" + subtitleModel.dirtyCount + ")") : "保存并重导"
                        iconGlyph: Icons.save; variant: "primary"; buttonHeight: 36
                        enabled: subtitleModel.editable
                        onClicked: workbench.saveSubtitles(true)
                    }
                }

                // Responsive Command Toolbar (single-row on wide screens, graceful wrap on narrow/zoomed viewports)
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        M3Button {
                            text: "播放预览"; iconGlyph: Icons.play; variant: "tonal"; buttonHeight: 32
                            enabled: workbench.currentProjectHasVideo
                            onClicked: workbench.previewInMpv(0)
                        }
                        M3Button {
                            text: "查找替换"; iconGlyph: Icons.search; variant: "outlined"; buttonHeight: 32
                            checked: page.replaceVisible; enabled: subtitleModel.editable
                            onClicked: page.toggleReplace()
                        }
                        M3Button {
                            text: "独立校对"; iconGlyph: Icons.edit; variant: "subtle"; buttonHeight: 32
                            enabled: workbench.currentProjectHasBeautified
                            onClicked: workbench.runProjectProofread()
                        }
                        M3Button {
                            text: "字幕硬压"; iconGlyph: Icons.video; variant: "subtle"; buttonHeight: 32
                            enabled: workbench.currentProjectHasVideo && workbench.currentProjectHasAss
                            onClicked: workbench.runProjectBurn()
                        }

                        Row {
                            spacing: 4

                            Item {
                                visible: rightCard.width >= 660
                                width: 7; height: 32
                                Rectangle { anchors.centerIn: parent; width: 1; height: 20; color: themeBridge.outlineVariant; opacity: 0.7 }
                            }

                            M3Button {
                                iconGlyph: Icons.undo; variant: "subtle"; buttonHeight: 32
                                enabled: subtitleModel.canUndo
                                onClicked: subtitleModel.undo()
                                tooltipDelay: 350; tooltipText: "撤销 (Ctrl+Z)"
                            }
                            M3Button {
                                iconGlyph: Icons.redo; variant: "subtle"; buttonHeight: 32
                                enabled: subtitleModel.canRedo
                                onClicked: subtitleModel.redo()
                                tooltipDelay: 350; tooltipText: "重做 (Ctrl+Y)"
                            }
                            M3Button {
                                iconGlyph: Icons.save; variant: "subtle"; buttonHeight: 32
                                enabled: subtitleModel.dirtyCount > 0
                                onClicked: workbench.saveSubtitles(false)
                                tooltipDelay: 350; tooltipText: "仅保存 JSON（不重导 ASS/SRT）"
                            }
                            M3Button {
                                iconGlyph: Icons.close; variant: "subtle"; buttonHeight: 32
                                enabled: subtitleModel.dirtyCount > 0
                                onClicked: subtitleModel.revertAll()
                                tooltipDelay: 350; tooltipText: "放弃未保存修改"
                            }
                        }
                    }

                    M3Button {
                        Layout.alignment: Qt.AlignTop | Qt.AlignRight
                        text: rightCard.width < 680 ? "" : "打开目录"
                        iconGlyph: Icons.folder; variant: "subtle"; buttonHeight: 32
                        enabled: workbench.hasCurrentProject
                        tooltipDelay: 350; tooltipText: "在资源管理器中打开项目目录"
                        onClicked: workbench.openCurrentProjectDir()
                    }
                }

                // Sub-view Segmented Switch + Stats
                RowLayout {
                    Layout.fillWidth: true
                    M3SegmentedBar {
                        items: [{ key: "subtitles", label: "双语字幕" }, { key: "artifacts", label: "词表与附属文件" }]
                        currentKey: page.activeView
                        onSelectionChanged: function(k) {
                            if (k === "artifacts" && !artifactsLoader.active) {
                                artifactsLoader.asynchronous = false
                                artifactsLoader.active = true
                            }
                            page.activeView = k
                            subViewAnim.restart()
                            if (k === "artifacts") {
                                if (workbench.currentArtifactPath.length > 0) {
                                    artifactLoadDelay.stop()
                                    workbench.setArtifactViewActive(true)
                                } else {
                                    // Let the 215ms 165Hz slide complete cleanly before first-time SDF glyph upload
                                    artifactLoadDelay.restart()
                                }
                            } else {
                                artifactLoadDelay.stop()
                                workbench.setArtifactViewActive(false)
                            }
                        }
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: subtitleModel.count + "/" + subtitleModel.totalCount + " 条 · 已改 " + subtitleModel.dirtyCount + " · 粗轴 " + subtitleModel.coarseCount
                        font.family: Icons.monoFont; font.pixelSize: 12
                        color: themeBridge.onSurfaceVariant
                    }
                }

                // Animated sub-view stage (165Hz GPU slide + 1-quad surface dissolve veil, zero CurveTextRendering opacity rebuild)
                Item {
                    id: monStage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    property real veilOpacity: 0.0
                    property real sOffsetX: 0

                    Timer {
                        id: artifactLoadDelay
                        interval: 225
                        repeat: false
                        onTriggered: {
                            if (page.activeView === "artifacts") {
                                workbench.setArtifactViewActive(true)
                            }
                        }
                    }

                    Timer {
                        id: artifactsPrewarmTimer
                        interval: 420
                        repeat: false
                        running: page.visible && !artifactsLoader.active
                        onTriggered: {
                            if (win.navAnimating) {
                                restart()
                                return
                            }
                            if (!artifactsLoader.active) {
                                artifactsLoader.asynchronous = true
                                artifactsLoader.active = true
                            }
                        }
                    }

                    ParallelAnimation {
                        id: subViewAnim
                        NumberAnimation { target: monStage; property: "veilOpacity"; from: 0.65; to: 0.0; duration: 135; easing.type: Easing.OutCubic }
                        NumberAnimation { target: monStage; property: "sOffsetX"; from: page.activeView === "artifacts" ? 14 : -14; to: 0; duration: 210; easing.type: Easing.OutQuint }
                    }

                    Rectangle {
                        z: 10
                        anchors.fill: parent
                        color: themeBridge.surfaceContainer
                        opacity: monStage.veilOpacity
                        visible: opacity > 0.005
                    }

                    Item {
                        anchors.fill: parent
                        x: monStage.sOffsetX

                // ── VIEW 0: VIRTUALIZED BILINGUAL SUBTITLE TABLE ──
                ColumnLayout {
                    id: subtitlesView
                    visible: page.activeView === "subtitles"
                    width: 800; height: 500
                    Binding on width { when: subtitlesView.visible && monStage.width > 0; value: monStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: subtitlesView.visible && monStage.height > 0; value: monStage.height; restoreMode: Binding.RestoreNone }
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true; spacing: 8

                        M3ComboBox {
                            Layout.preferredWidth: rightCard.width < 620 ? 104 : 124; comboHeight: 34; currentValue: page.cueFilterMode
                            model: [{value:"all",label:"全部字幕"},{value:"dirty",label:"已修改"},{value:"coarse",label:"粗时间轴"},{value:"fallback",label:"整句兜底"}]
                            onActivated: function(v) { page.cueFilterMode = v; cueFilterDebounce.restart() }
                        }

                        M3TextField {
                            id: cueSearch
                            Layout.fillWidth: true; fieldHeight: 34; leadingIcon: Icons.search
                            placeholderText: "搜索原文或译文… (Ctrl+F)"
                            onTextEdited: cueFilterDebounce.restart()
                        }

                        M3ComboBox {
                            Layout.preferredWidth: rightCard.width < 640 ? 160 : 250; comboHeight: 34
                            currentValue: workbench.currentSubFile
                            model: {
                                var arr = []
                                for (var i = 0; i < workbench.subFilesList.length; ++i) {
                                    var it = workbench.subFilesList[i]
                                    arr.push({ value: it.path, label: it.label })
                                }
                                return arr
                            }
                            onActivated: function(v) { workbench.switchSubFile(v) }
                        }
                    }

                    // Smooth Animated Ctrl+H Find & Replace Mini-Bar
                    Rectangle {
                        Layout.fillWidth: true
                        clip: true
                        Layout.preferredHeight: page.replaceVisible ? 44 : 0
                        Behavior on Layout.preferredHeight { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
                        radius: 10
                        color: themeBridge.surfaceHigh

                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 8; spacing: 8
                            M3TextField { id: repFindField; Layout.fillWidth: true; fieldHeight: 32; placeholderText: "查找译文关键词…" }
                            M3TextField { id: repWithField; Layout.fillWidth: true; fieldHeight: 32; placeholderText: "替换为…" }
                            M3Button {
                                text: "全部替换"; variant: "tonal"; buttonHeight: 32
                                onClicked: {
                                    var n = subtitleModel.replaceAll(repFindField.text, repWithField.text)
                                    if (n > 0) toastHost.showToast("已批量替换 " + n + " 条译文（可 Ctrl+Z 一键撤销）", "ok")
                                    else toastHost.showToast("未找到匹配译文", "info")
                                }
                            }
                            M3Button { iconGlyph: Icons.close; variant: "subtle"; buttonHeight: 30; onClicked: page.replaceVisible = false }
                        }
                    }

                    // Bilingual Virtualized Table
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: 10
                        color: themeBridge.surfaceLow
                        border.width: 1
                        border.color: themeBridge.outlineVariant
                        clip: true

                        ColumnLayout {
                            anchors.fill: parent
                            spacing: 0

                            Rectangle {
                                Layout.fillWidth: true; Layout.preferredHeight: 34
                                color: themeBridge.surfaceHigh
                                RowLayout {
                                    anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 14; spacing: 10
                                    Text { Layout.preferredWidth: subList.colIdxW; horizontalAlignment: Text.AlignRight; text: "#"; font.family: Icons.monoFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                    Text { Layout.preferredWidth: subList.colTimeW; elide: Text.ElideRight; text: subList.compactCols ? "时间轴" : "时间轴（双击起播）"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                    Text { Layout.fillWidth: true; Layout.preferredWidth: 160; text: "英文原文"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                    Text { Layout.fillWidth: true; Layout.preferredWidth: 160; elide: Text.ElideRight; text: subList.compactCols ? "中文译文" : "中文译文（单击编辑）"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                    Text { Layout.preferredWidth: subList.colTagW; horizontalAlignment: Text.AlignHCenter; text: "对轴"; font.family: Icons.uiFont; font.pixelSize: 12; font.weight: Font.DemiBold; color: themeBridge.onSurfaceVariant }
                                }
                            }

                            ListView {
                                id: subList
                                Layout.fillWidth: true; Layout.fillHeight: true
                                clip: true
                                model: subtitleModel
                                boundsBehavior: Flickable.StopAtBounds
                                reuseItems: true
                                cacheBuffer: 360

                                // Freeze per-frame wrapped-text column widths during 165Hz sidebar slide
                                property real settledWidth: 800
                                readonly property bool compactCols: settledWidth < 640
                                readonly property real colIdxW: compactCols ? 32 : 44
                                readonly property real colTimeW: compactCols ? 132 : 162
                                readonly property real colTagW: compactCols ? 52 : 66
                                readonly property real colTimeX: 10 + colIdxW + 10
                                readonly property real colEnX: colTimeX + colTimeW + 10
                                Binding on settledWidth {
                                    when: !win.navAnimating && subList.width > 0
                                    value: subList.width
                                    restoreMode: Binding.RestoreNone
                                }
                                Connections {
                                    target: win
                                    function onNavExpandedChanged() {
                                        if (win.navExpanded && subList.width > 460) {
                                            var shrink = Math.max(0, 196 - win.navCurrentWidth)
                                            subList.settledWidth = Math.max(400, subList.width - shrink)
                                        }
                                    }
                                }

                                property real targetY: 0
                                NumberAnimation {
                                    id: subWheelAnim
                                    target: subList; property: "contentY"
                                    duration: 165; easing.type: Easing.OutCubic
                                }
                                WheelHandler {
                                    onWheel: function(e) {
                                        var maxY = Math.max(0, subList.contentHeight - subList.height)
                                        if (maxY <= 0) return
                                        if (e.pixelDelta.y !== 0) {
                                            subWheelAnim.stop()
                                            subList.contentY = Math.max(0, Math.min(maxY, subList.contentY - e.pixelDelta.y))
                                            subList.targetY = subList.contentY
                                            e.accepted = true; return
                                        }
                                        var base = subWheelAnim.running ? subList.targetY : subList.contentY
                                        var nxt = Math.max(0, Math.min(maxY, base - (e.angleDelta.y / 120.0) * 144))
                                        subList.targetY = nxt
                                        subWheelAnim.stop(); subWheelAnim.from = subList.contentY; subWheelAnim.to = nxt; subWheelAnim.start()
                                        e.accepted = true
                                    }
                                }

                                ScrollBar.vertical: ScrollBar {
                                    id: sBar; policy: ScrollBar.AsNeeded; width: hovered || pressed ? 10 : 7
                                    contentItem: Rectangle {
                                        radius: width / 2; color: sBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                                        opacity: sBar.pressed ? 0.85 : (sBar.hovered ? 0.55 : (sBar.active ? 0.34 : 0.0))
                                        Behavior on opacity { NumberAnimation { duration: 150 } }
                                    }
                                    background: Item {}
                                }

                                Text {
                                    visible: subtitleModel.count === 0
                                    anchors.centerIn: parent
                                    text: workbench.hasCurrentProject ? "没有符合筛选条件的字幕条目" : "请在左侧选择一个视频项目"
                                    font.family: Icons.uiFont; font.pixelSize: 13
                                    color: themeBridge.onSurfaceVariant
                                }

                                delegate: Item {
                                    id: cueRow
                                    required property int cueNum
                                    required property real startSec
                                    required property string timeLabel
                                    required property string sourceText
                                    required property string targetText
                                    required property bool isDirty
                                    required property string tagLabel
                                    required property string tagTone
                                    required property int srcRow
                                    required property bool canEditCue

                                    property bool editing: page.editingSrcRow === srcRow
                                    readonly property real colTextW: Math.max(96, (subList.settledWidth - 10 - 14 - subList.colIdxW - subList.colTimeW - subList.colTagW - 40) * 0.5)

                                    width: subList.width
                                    height: Math.max(50, Math.max(enTxt.implicitHeight, cueRow.editing ? 34 : zhDisplay.implicitHeight) + 18)

                                    // Ultra-light GPU background (zero ColorAnimation allocation per scrolled row)
                                    Rectangle {
                                        anchors.fill: parent
                                        color: cueRow.editing
                                            ? themeBridge.primaryContainer
                                            : (cueRow.isDirty ? Qt.alpha(themeBridge.primaryContainer, 0.35) : themeBridge.surfaceHigh)
                                        opacity: (cueRow.editing || cueRow.isDirty || rowHover.hovered) ? 1.0 : 0.0
                                    }

                                    // Crisp left dirty indicator bar
                                    Rectangle {
                                        visible: cueRow.isDirty
                                        width: 3; anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
                                        anchors.topMargin: 4; anchors.bottomMargin: 4; radius: 1.5
                                        color: themeBridge.primary
                                    }

                                    HoverHandler {
                                        id: rowHover
                                    }

                                    // Col 1: Cue index
                                    Text {
                                        x: 10; width: subList.colIdxW
                                        anchors.verticalCenter: parent.verticalCenter
                                        horizontalAlignment: Text.AlignRight
                                        text: String(cueRow.cueNum)
                                        font.family: Icons.monoFont; font.pixelSize: 12
                                        color: cueRow.isDirty ? themeBridge.primary : themeBridge.onSurfaceVariant
                                    }

                                    // Col 2: Timestamp (double-click plays in mpv)
                                    Item {
                                        x: subList.colTimeX; width: subList.colTimeW; height: parent.height
                                        Text {
                                            anchors.verticalCenter: parent.verticalCenter
                                            width: parent.width; elide: Text.ElideRight
                                            text: cueRow.timeLabel
                                            font.family: Icons.monoFont; font.pixelSize: subList.compactCols ? 11 : 12
                                            color: tMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                                        }
                                        MouseArea {
                                            id: tMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                            onDoubleClicked: workbench.previewInMpv(cueRow.startSec)
                                        }
                                        M3ToolTip {
                                            visible: tMa.containsMouse
                                            text: "双击在 mpv 中从此句起播"
                                        }
                                    }

                                    // Col 3: Source English text
                                    Text {
                                        id: enTxt
                                        x: subList.colEnX; width: cueRow.colTextW
                                        anchors.verticalCenter: parent.verticalCenter
                                        wrapMode: Text.Wrap
                                        text: cueRow.sourceText
                                        font.family: Icons.uiFont; font.pixelSize: 13
                                        color: themeBridge.onSurfaceVariant
                                    }

                                    // Col 4: Editable Chinese target text (lazy-loaded TextInput only when editing!)
                                    Item {
                                        x: subList.colEnX + cueRow.colTextW + 10
                                        width: cueRow.colTextW
                                        height: parent.height

                                        Text {
                                            id: zhDisplay
                                            visible: !cueRow.editing
                                            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                                            wrapMode: Text.Wrap
                                            text: cueRow.targetText
                                            font.family: Icons.uiFont; font.pixelSize: 13
                                            font.weight: cueRow.isDirty ? Font.DemiBold : Font.Normal
                                            color: cueRow.isDirty ? themeBridge.primary : themeBridge.onSurface
                                        }

                                        MouseArea {
                                            visible: !cueRow.editing && cueRow.canEditCue
                                            anchors.fill: parent; cursorShape: Qt.IBeamCursor
                                            onClicked: page.editingSrcRow = cueRow.srcRow
                                        }

                                        Loader {
                                            active: cueRow.editing
                                            anchors.left: parent.left; anchors.right: parent.right
                                            anchors.verticalCenter: parent.verticalCenter
                                            height: 34
                                            sourceComponent: Rectangle {
                                                radius: 7
                                                color: themeBridge.surfaceContainer
                                                border.width: 1; border.color: themeBridge.primary

                                                Rectangle {
                                                    anchors.fill: parent; anchors.margins: -2
                                                    radius: 9; color: "transparent"
                                                    border.width: 2; border.color: themeBridge.primary
                                                    opacity: 0.22
                                                }

                                                TextInput {
                                                    id: zhInput
                                                    anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 8
                                                    verticalAlignment: TextInput.AlignVCenter
                                                    selectByMouse: true; clip: true
                                                    font.family: Icons.uiFont; font.pixelSize: 13
                                                    color: themeBridge.onSurface
                                                    selectionColor: themeBridge.primaryContainer
                                                    selectedTextColor: themeBridge.onPrimaryContainer
                                                    Component.onCompleted: {
                                                        text = cueRow.targetText
                                                        forceActiveFocus()
                                                        selectAll()
                                                    }
                                                    onAccepted: {
                                                        subtitleModel.editCue(cueRow.srcRow, text)
                                                        page.editingSrcRow = -1
                                                    }
                                                    Keys.onEscapePressed: page.editingSrcRow = -1
                                                    onActiveFocusChanged: {
                                                        if (!activeFocus && cueRow.editing) {
                                                            subtitleModel.editCue(cueRow.srcRow, text)
                                                            page.editingSrcRow = -1
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    // Col 5: Lightweight inline alignment badge (no nested RowLayout/ColorAnimation)
                                    Item {
                                        anchors.right: parent.right; anchors.rightMargin: 14
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: subList.colTagW; height: 24

                                        Rectangle {
                                            anchors.centerIn: parent
                                            width: tagTxt.implicitWidth + 14; height: 21; radius: 10.5
                                            color: {
                                                if (cueRow.tagTone === "ok") return themeBridge.okContainer
                                                if (cueRow.tagTone === "warn") return themeBridge.warnContainer
                                                if (cueRow.tagTone === "danger") return themeBridge.dangerContainer
                                                if (cueRow.tagTone === "primary") return themeBridge.primaryContainer
                                                return themeBridge.surfaceHigh
                                            }
                                            Text {
                                                id: tagTxt
                                                anchors.centerIn: parent
                                                text: cueRow.tagLabel
                                                font.family: Icons.uiFont; font.pixelSize: 11; font.weight: Font.DemiBold
                                                color: {
                                                    if (cueRow.tagTone === "ok") return themeBridge.ok
                                                    if (cueRow.tagTone === "warn") return themeBridge.warn
                                                    if (cueRow.tagTone === "danger") return themeBridge.danger
                                                    if (cueRow.tagTone === "primary") return themeBridge.primary
                                                    return themeBridge.onSurfaceVariant
                                                }
                                            }
                                        }
                                    }

                                    Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 1; color: themeBridge.outlineVariant; opacity: 0.4 }
                                }
                            }
                        }
                    }
                }

                // ── VIEW 1: ARTIFACTS RICH PREVIEW & EDITOR (LAZY LOADER — ZERO STARTUP OVERHEAD) ──
                Loader {
                    id: artifactsLoader
                    active: false
                    visible: page.activeView === "artifacts"
                    width: 800; height: 500
                    Binding on width { when: artifactsLoader.visible && monStage.width > 0; value: monStage.width; restoreMode: Binding.RestoreNone }
                    Binding on height { when: artifactsLoader.visible && monStage.height > 0; value: monStage.height; restoreMode: Binding.RestoreNone }
                    sourceComponent: ColumnLayout {
                        id: artRoot
                        property alias editorText: artEditor.text
                        property string artMode: "preview" // preview | edit | split
                        property string lastArtifactPath: ""
                        property string renderedHtml: ""
                        readonly property bool supportsRichPreview: workbench.currentArtifactKind !== "code"
                        readonly property string effectiveMode: supportsRichPreview ? artMode : "edit"
                        readonly property bool isDirty: workbench.currentArtifactPath.length > 0 && artEditor.text !== workbench.currentArtifactContent

                        function openFind() {
                            if (effectiveMode === "preview") artMode = "edit"
                            artEditor.openFind()
                        }

                        function themePaletteObj() {
                            return {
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

                        function refreshPreviewNow() {
                            if (!supportsRichPreview) {
                                renderedHtml = ""
                                return
                            }
                            renderedHtml = workbench.renderArtifactPreview(
                                artEditor.text,
                                workbench.currentArtifactName,
                                themePaletteObj()
                            )
                        }

                        Timer {
                            id: previewDebounce
                            interval: 160
                            repeat: false
                            onTriggered: artRoot.refreshPreviewNow()
                        }

                        Connections {
                            target: workbench
                            function onArtifactStateChanged() {
                                if (workbench.currentArtifactPath !== artRoot.lastArtifactPath) {
                                    artRoot.lastArtifactPath = workbench.currentArtifactPath
                                    artRoot.artMode = workbench.currentArtifactKind !== "code" ? "preview" : "edit"
                                }
                                artEditor.text = workbench.currentArtifactContent
                                artRoot.refreshPreviewNow()
                                previewFlick.contentY = 0
                            }
                        }

                        Connections {
                            target: themeBridge
                            function onPaletteChanged() { artRoot.refreshPreviewNow() }
                            function onFontsChanged() { artRoot.refreshPreviewNow() }
                        }

                        Component.onCompleted: {
                            lastArtifactPath = workbench.currentArtifactPath
                            artMode = workbench.currentArtifactKind !== "code" ? "preview" : "edit"
                            artEditor.text = workbench.currentArtifactContent
                            refreshPreviewNow()
                        }

                        spacing: 10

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
                                    if (k !== "edit") artRoot.refreshPreviewNow()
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

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            spacing: 10

                            // Raw / Prose Editor Pane (visible in edit & split modes)
                            M3CodeEditor {
                                id: artEditor
                                visible: artRoot.effectiveMode === "edit" || artRoot.effectiveMode === "split"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                Layout.preferredWidth: artRoot.effectiveMode === "split" ? 1 : 0
                                readOnly: !workbench.currentArtifactWritable
                                softWrap: artRoot.supportsRichPreview
                                showLineNumbers: !artRoot.supportsRichPreview
                                proseFont: artRoot.supportsRichPreview
                                placeholderText: "选择上方附属文件查看或编辑…"
                                onTextChanged: {
                                    if (artRoot.effectiveMode === "split") previewDebounce.restart()
                                }
                            }

                            // Finished Rich Preview Card (visible in preview & split modes)
                            Rectangle {
                                id: previewCard
                                visible: artRoot.effectiveMode === "preview" || artRoot.effectiveMode === "split"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                Layout.preferredWidth: artRoot.effectiveMode === "split" ? 1 : 0
                                radius: 12
                                color: themeBridge.surfaceContainer
                                border.width: 1
                                border.color: themeBridge.outlineVariant
                                clip: true
                                Behavior on color { ColorAnimation { duration: 150 } }

                                Flickable {
                                    id: previewFlick
                                    anchors.fill: parent
                                    anchors.margins: 2
                                    contentWidth: width
                                    contentHeight: Math.max(height, richDoc.implicitHeight + 36)
                                    clip: true
                                    boundsBehavior: Flickable.StopAtBounds

                                    property real targetY: 0
                                    NumberAnimation {
                                        id: previewWheelAnim
                                        target: previewFlick; property: "contentY"
                                        duration: 165; easing.type: Easing.OutCubic
                                    }

                                    WheelHandler {
                                        onWheel: function(e) {
                                            var maxY = Math.max(0, previewFlick.contentHeight - previewFlick.height)
                                            if (maxY <= 0) return
                                            var d = e.pixelDelta.y !== 0 ? -e.pixelDelta.y : -(e.angleDelta.y / 120.0) * 100
                                            var base = previewWheelAnim.running ? previewFlick.targetY : previewFlick.contentY
                                            previewFlick.targetY = Math.max(0, Math.min(maxY, base + d))
                                            previewWheelAnim.stop()
                                            previewWheelAnim.from = previewFlick.contentY
                                            previewWheelAnim.to = previewFlick.targetY
                                            previewWheelAnim.start()
                                            e.accepted = true
                                        }
                                    }

                                    TextEdit {
                                        id: richDoc
                                        x: 22
                                        y: 16
                                        width: Math.max(200, previewFlick.width - 44)
                                        readOnly: true
                                        selectByMouse: true
                                        wrapMode: TextEdit.Wrap
                                        textFormat: TextEdit.RichText
                                        renderType: Text.QtRendering
                                        selectionColor: themeBridge.primaryContainer
                                        selectedTextColor: themeBridge.onPrimaryContainer
                                        text: artRoot.renderedHtml
                                        onLinkActivated: function(link) { workbench.openExternalUrl(link) }
                                    }

                                    ScrollBar.vertical: ScrollBar {
                                        id: prevVBar
                                        policy: ScrollBar.AsNeeded
                                        width: hovered || pressed ? 9 : 6
                                        Behavior on width { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
                                        contentItem: Rectangle {
                                            radius: width / 2
                                            color: prevVBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                                            opacity: prevVBar.pressed ? 0.85 : (prevVBar.hovered ? 0.58 : (prevVBar.active ? 0.34 : 0.0))
                                            Behavior on opacity { NumberAnimation { duration: 150 } }
                                        }
                                        background: Item {}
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
}
