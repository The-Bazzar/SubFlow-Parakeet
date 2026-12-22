import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

ColumnLayout {
    id: root
    spacing: 12

    property string advSubTab: "all_env" // all_env | prompts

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
    property bool showExampleDiff: false
    property bool cfgLoaded: false

    signal envSaved()

    function ensureLoaded() {
        if (advSubTab === "all_env" && !envLoaded) loadAllEnv()
        if (advSubTab === "prompts" && !cfgLoaded) loadCfgFiles()
    }

    function invalidateEnv() {
        envLoaded = false
    }

    function openPromptsTab() {
        advSubTab = "prompts"
        if (!cfgLoaded) loadCfgFiles()
    }

    function openConfigKey(key) {
        currentCfgKey = key
        advSubTab = "prompts"
        if (cfgLoaded) openCfgFile(key)
        else loadCfgFiles()
    }

    function openEnvKeySearch(keyword) {
        advSubTab = "all_env"
        envRawMode = false
        envSearchText = keyword || ""
        envSearchField.text = envSearchText
        if (!envLoaded) loadAllEnv()
    }

    function triggerSave() {
        if (advSubTab === "all_env") saveAllEnv()
        else saveCurrentCfg()
    }

    function focusSearch() {
        if (advSubTab === "all_env") {
            if (envRawMode) envRawEditor.openFind()
            else envSearchField.focusAndSelect()
        } else {
            cfgEditor.openFind()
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
        var rawTxt = envRawEditor.text
        var ok = envRawMode ? workbench.saveRawEnv(rawTxt) : workbench.saveFullEnv(JSON.stringify(envValues))
        if (ok) {
            envSaved()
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
        cfgEditor.text = String(currentCfgMeta.content || "")
        cfgExampleViewer.text = String(currentCfgMeta.example_content || "")
        if (!currentCfgMeta.example_content) showExampleDiff = false
    }

    function saveCurrentCfg() {
        if (!currentCfgKey) return
        if (workbench.saveConfigFile(currentCfgKey, cfgEditor.text)) {
            cfgFiles = workbench.listConfigFiles()
        }
    }

    RowLayout {
        Layout.fillWidth: true; spacing: 10
        M3SegmentedBar {
            barHeight: 32
            currentKey: root.advSubTab
            items: [{ key: "all_env", label: "全部 .env 参数" }, { key: "prompts", label: "提示词与配置文件" }]
            onSelectionChanged: function(k) {
                root.advSubTab = k
                if (k === "all_env" && !root.envLoaded) root.loadAllEnv()
                if (k === "prompts" && !root.cfgLoaded) root.loadCfgFiles()
            }
        }
        Item { Layout.fillWidth: true }
    }

    // ── SUB-VIEW A: ALL .env PARAMETERS ──
    ColumnLayout {
        visible: root.advSubTab === "all_env"
        Layout.fillWidth: true; Layout.fillHeight: true
        spacing: 10

        RowLayout {
            Layout.fillWidth: true; spacing: 8
            M3TextField {
                id: envSearchField
                Layout.fillWidth: true; fieldHeight: 34; leadingIcon: Icons.search
                placeholderText: "搜索 .env 配置键或说明…"
                enabled: !root.envRawMode
                onTextEdited: function(t) { root.envSearchText = t }
            }
            M3Button {
                text: root.envRawMode ? "返回表单视图" : "原始文本"; iconGlyph: Icons.code; buttonHeight: 34
                onClicked: root.envRawMode = !root.envRawMode
            }
            M3Button {
                text: "补齐缺失键"; iconGlyph: Icons.sync; buttonHeight: 34
                onClicked: { if (workbench.syncMissingEnv()) root.loadAllEnv() }
            }
            M3Button {
                text: "保存 .env"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 34
                onClicked: root.saveAllEnv()
            }
        }

        M3ScrollView {
            visible: !root.envRawMode
            Layout.fillWidth: true; Layout.fillHeight: true
            maxContentWidth: 99999; centerContent: false; paddingTop: 4; paddingHorizontal: 0; paddingBottom: 16

            Repeater {
                model: root.envGroups
                delegate: M3Card {
                    id: gCard
                    required property var modelData
                    required property int index
                    property var visFields: root.filteredFields(modelData.fields || [])
                    property bool expanded: root.isGroupExpanded(index)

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
                            onClicked: root.toggleGroupExpanded(gCard.index)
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
                                property string curVal: String(root.envValues[fKey] !== undefined ? root.envValues[fKey] : (modelData.default || ""))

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

                                    Item {
                                        Layout.preferredWidth: root.width < 880 ? 230 : 320
                                        Layout.preferredHeight: 34
                                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter

                                        M3Switch {
                                            visible: fType === "boolean"
                                            anchors.right: parent.right
                                            anchors.verticalCenter: parent.verticalCenter
                                            checked: ["1","true","yes","on"].indexOf(curVal.toLowerCase()) >= 0
                                            onText: "开"; offText: "关"
                                            onToggled: function(c) { root.setEnvVal(fKey, c ? "1" : "0") }
                                        }

                                        M3ComboBox {
                                            visible: fType === "select"
                                            anchors.fill: parent
                                            comboHeight: 34
                                            model: modelData.options || []
                                            currentValue: curVal
                                            onActivated: function(v) { root.setEnvVal(fKey, v) }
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
                                                onTextEdited: function(t) { root.setEnvVal(fKey, t) }
                                            }
                                            M3Button {
                                                visible: fType === "path"
                                                buttonHeight: 34; iconGlyph: Icons.folder
                                                onClicked: {
                                                    var p = workbench.pickFile("选择路径", "所有文件 (*.*)", workbench.projectDir)
                                                    if (p) { envTf.text = p; root.setEnvVal(fKey, p) }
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
            visible: root.envRawMode
            Layout.fillWidth: true; Layout.fillHeight: true
            text: root.envRawText
        }
    }

    // ── SUB-VIEW B: PROMPTS & CONFIG FILES SPLIT EDITOR ──
    RowLayout {
        visible: root.advSubTab === "prompts"
        Layout.fillWidth: true; Layout.fillHeight: true
        spacing: 14

        M3Card {
            Layout.fillHeight: true; Layout.preferredWidth: root.width < 880 ? 204 : 256
            cardRadius: 14

            ListView {
                id: cfgListView
                anchors.fill: parent; anchors.margins: 10
                clip: true; spacing: 4
                model: root.cfgFiles
                boundsBehavior: Flickable.StopAtBounds

                delegate: Rectangle {
                    required property var modelData
                    property bool active: modelData.key === root.currentCfgKey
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
                        onClicked: root.openCfgFile(modelData.key)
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
                            text: (root.currentCfgMeta.filename || "选择左侧文件") + (root.currentCfgMeta.label ? (" · " + root.currentCfgMeta.label) : "")
                            font.family: Icons.uiFont; font.pixelSize: 14; font.weight: Font.DemiBold; color: themeBridge.onSurface
                        }
                        Text {
                            Layout.fillWidth: true; elide: Text.ElideRight
                            text: String(root.currentCfgMeta.path || "")
                            font.family: Icons.monoFont; font.pixelSize: 11; color: themeBridge.onSurfaceVariant
                        }
                    }
                    M3Button {
                        text: root.width < 880 ? "" : "打开目录"
                        iconGlyph: Icons.folder; variant: "subtle"; buttonHeight: 32
                        tooltipDelay: 360; tooltipText: "在资源管理器中打开目录"
                        onClicked: workbench.openPathInExplorer(String(root.currentCfgMeta.path || ""))
                    }
                    M3Button {
                        text: "对照示例"; variant: "outlined"; buttonHeight: 32
                        checked: root.showExampleDiff
                        enabled: String(root.currentCfgMeta.example_content || "").length > 0
                        onClicked: root.showExampleDiff = !root.showExampleDiff
                    }
                    M3Button {
                        text: "恢复默认"; variant: "outlined"; buttonHeight: 32
                        enabled: !!root.currentCfgMeta.can_reset
                        onClicked: {
                            var r = workbench.resetConfigFile(root.currentCfgKey)
                            if (r && r.content !== undefined) cfgEditor.text = String(r.content)
                        }
                    }
                    M3Button {
                        text: "保存文件"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 32
                        onClicked: root.saveCurrentCfg()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true; Layout.fillHeight: true; spacing: 10
                    M3CodeEditor { id: cfgEditor; Layout.fillWidth: true; Layout.fillHeight: true }
                    M3CodeEditor {
                        id: cfgExampleViewer
                        visible: root.showExampleDiff
                        Layout.fillWidth: true; Layout.fillHeight: true
                        readOnly: true
                    }
                }
            }
        }
    }
}
