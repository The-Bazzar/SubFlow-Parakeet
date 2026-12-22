import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: root
    property alias text: area.text
    property bool readOnly: false
    property string placeholderText: ""
    property bool findVisible: false
    property bool softWrap: false
    property bool showLineNumbers: true
    property bool proseFont: false
    property bool markdownTools: false
    property bool showStatusBar: true

    signal scrollRatioChanged(real ratio)

    spacing: 6

    function openFind() {
        findVisible = true
        findInput.focusAndSelect()
    }

    function ensureCursorVisible() {
        var r = area.cursorRectangle
        if (!r || edFlick.height <= 0) return
        var padY = 28
        var curTop = r.y
        var curBot = r.y + Math.max(18, r.height)
        var maxY = Math.max(0, edFlick.contentHeight - edFlick.height)
        if (curTop < edFlick.contentY + padY) {
            edWheelAnim.stop()
            edFlick.contentY = Math.max(0, curTop - padY)
            edFlick.targetY = edFlick.contentY
        } else if (curBot > edFlick.contentY + edFlick.height - padY) {
            edWheelAnim.stop()
            edFlick.contentY = Math.min(maxY, curBot - edFlick.height + padY)
            edFlick.targetY = edFlick.contentY
        }
        if (!root.softWrap && edFlick.width > 0) {
            var maxX = Math.max(0, edFlick.contentWidth - edFlick.width)
            var leftOffset = root.showLineNumbers ? 48 : 0
            var curX = r.x + leftOffset
            if (curX < edFlick.contentX + 24) {
                edFlick.contentX = Math.max(0, curX - 24)
            } else if (curX > edFlick.contentX + edFlick.width - 36) {
                edFlick.contentX = Math.min(maxX, curX - edFlick.width + 36)
            }
        }
    }

    function findNext(forward) {
        var needle = findInput.text.toLowerCase()
        if (!needle) return
        var hay = area.text.toLowerCase()
        var pos = forward
            ? hay.indexOf(needle, area.selectionEnd)
            : hay.lastIndexOf(needle, Math.max(0, area.selectionStart - 1))
        if (pos < 0) pos = forward ? hay.indexOf(needle, 0) : hay.lastIndexOf(needle)
        if (pos >= 0) {
            area.select(pos, pos + needle.length)
            area.forceActiveFocus()
            Qt.callLater(ensureCursorVisible)
        }
    }

    function wrapSelection(before, after, fallbackText) {
        if (root.readOnly) return
        var s = area.selectionStart
        var e = area.selectionEnd
        var selected = e > s ? area.text.substring(s, e) : (fallbackText || "")
        area.remove(s, e)
        area.insert(s, before + selected + after)
        area.select(s + before.length, s + before.length + selected.length)
        area.forceActiveFocus()
    }

    function prefixCurrentLine(prefix) {
        if (root.readOnly) return
        var pos = area.cursorPosition
        var before = area.text.substring(0, pos)
        var lineStart = before.lastIndexOf("\n") + 1
        area.insert(lineStart, prefix)
        area.cursorPosition = pos + prefix.length
        area.forceActiveFocus()
    }

    function insertBlock(snippet) {
        if (root.readOnly) return
        var pos = area.selectionEnd
        var needLead = pos > 0 && area.text.charAt(pos - 1) !== "\n"
        var payload = (needLead ? "\n\n" : "") + snippet
        area.insert(pos, payload)
        area.cursorPosition = pos + payload.length
        area.forceActiveFocus()
        Qt.callLater(ensureCursorVisible)
    }

    function cursorLineCol(pos, txt) {
        var s = String(txt || "")
        var p = Math.max(0, Math.min(Number(pos) || 0, s.length))
        var prefix = s.substring(0, p)
        var lines = prefix.split("\n")
        return { line: lines.length, col: lines[lines.length - 1].length + 1 }
    }

    Shortcut {
        enabled: root.findVisible
        sequence: "Escape"
        onActivated: root.findVisible = false
    }

    RowLayout {
        visible: root.findVisible
        Layout.fillWidth: true
        spacing: 6

        M3TextField {
            id: findInput
            Layout.fillWidth: true
            fieldHeight: 32
            leadingIcon: Icons.search
            placeholderText: "在当前文件查找… (Enter 下一个 / Esc 关闭)"
            onAccepted: root.findNext(true)
        }

        M3Button {
            buttonHeight: 32; iconGlyph: Icons.up; variant: "subtle"
            tooltipText: "上一个匹配"
            onClicked: root.findNext(false)
        }
        M3Button {
            buttonHeight: 32; iconGlyph: Icons.down; variant: "subtle"
            tooltipText: "下一个匹配"
            onClicked: root.findNext(true)
        }
        M3Button {
            buttonHeight: 32; iconGlyph: Icons.close; variant: "subtle"
            tooltipText: "关闭查找 (Esc)"
            onClicked: root.findVisible = false
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        radius: 11
        color: themeBridge.consoleBg
        border.width: 1
        border.color: area.activeFocus ? themeBridge.primary : themeBridge.outlineVariant
        clip: true
        Behavior on color { ColorAnimation { duration: 150 } }
        Behavior on border.color { ColorAnimation { duration: 130 } }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 1
            spacing: 0

            // Compact Markdown formatting toolbar (Typora / Obsidian inspired)
            Rectangle {
                visible: root.markdownTools && !root.readOnly
                Layout.fillWidth: true
                Layout.preferredHeight: 34
                color: themeBridge.surfaceLow

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    anchors.rightMargin: 8
                    spacing: 3

                    Repeater {
                        model: [
                            { label: "H2", tip: "二级标题", act: "h2" },
                            { label: "H3", tip: "三级标题", act: "h3" },
                            { label: "B", tip: "加粗", act: "bold", bold: true },
                            { label: "I", tip: "斜体", act: "italic", italic: true },
                            { label: "</>", tip: "行内代码", act: "code", mono: true },
                            { label: "引用", tip: "插入引用块", act: "quote" },
                            { label: "表格", tip: "插入术语表格", act: "table" },
                            { label: "---", tip: "插入分割线", act: "hr", mono: true }
                        ]
                        delegate: Rectangle {
                            id: tbBtn
                            required property var modelData
                            implicitHeight: 24
                            implicitWidth: Math.max(26, tbTxt.implicitWidth + 12)
                            radius: 6
                            color: tbMa.pressed
                                ? themeBridge.surfaceHighest
                                : (tbMa.containsMouse ? themeBridge.surfaceHigh : "transparent")
                            Behavior on color { ColorAnimation { duration: 90 } }

                            Text {
                                id: tbTxt
                                anchors.centerIn: parent
                                text: tbBtn.modelData.label
                                font.family: tbBtn.modelData.mono ? Icons.monoFont : Icons.uiFont
                                font.pixelSize: 12
                                font.weight: tbBtn.modelData.bold ? Font.Bold : Font.Medium
                                font.italic: !!tbBtn.modelData.italic
                                color: tbMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                            }

                            MouseArea {
                                id: tbMa
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    var a = tbBtn.modelData.act
                                    if (a === "h2") root.prefixCurrentLine("## ")
                                    else if (a === "h3") root.prefixCurrentLine("### ")
                                    else if (a === "bold") root.wrapSelection("**", "**", "重点术语")
                                    else if (a === "italic") root.wrapSelection("*", "*", "强调文本")
                                    else if (a === "code") root.wrapSelection("`", "`", "code")
                                    else if (a === "quote") root.prefixCurrentLine("> ")
                                    else if (a === "table") root.insertBlock("| 原文术语 | 推荐译名 | 说明 |\n| --- | --- | --- |\n|  |  |  |\n")
                                    else if (a === "hr") root.insertBlock("---\n\n")
                                }
                            }

                            M3ToolTip {
                                visible: tbMa.containsMouse
                                text: tbBtn.modelData.tip
                            }
                        }
                    }

                    Item { Layout.fillWidth: true }

                    Rectangle {
                        implicitHeight: 24
                        implicitWidth: findTbRow.implicitWidth + 12
                        radius: 6
                        color: findTbMa.containsMouse ? themeBridge.surfaceHigh : "transparent"
                        Row {
                            id: findTbRow
                            anchors.centerIn: parent
                            spacing: 4
                            Text { text: Icons.search; font.family: Icons.iconFont; font.pixelSize: 11; color: themeBridge.onSurfaceVariant }
                            Text { text: "查找"; font.family: Icons.uiFont; font.pixelSize: 12; color: themeBridge.onSurfaceVariant }
                        }
                        MouseArea {
                            id: findTbMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.openFind()
                        }
                    }
                }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.6
                }
            }

            // Main scrollable editor viewport
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                Flickable {
                    id: edFlick
                    anchors.fill: parent
                    contentWidth: root.softWrap ? width : Math.max(width, area.implicitWidth + (root.showLineNumbers ? 66 : 28))
                    contentHeight: Math.max(height, area.implicitHeight + 24)
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    property real targetY: 0
                    NumberAnimation {
                        id: edWheelAnim
                        target: edFlick
                        property: "contentY"
                        duration: 145
                        easing.type: Easing.OutCubic
                    }

                    onContentYChanged: {
                        var maxY = Math.max(0, contentHeight - height)
                        if (maxY > 0) root.scrollRatioChanged(Math.max(0.0, Math.min(1.0, contentY / maxY)))
                    }

                    WheelHandler {
                        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                        onWheel: function(e) {
                            if ((e.modifiers & Qt.ShiftModifier) && !root.softWrap) {
                                var maxX = Math.max(0, edFlick.contentWidth - edFlick.width)
                                if (maxX > 0) {
                                    var dx = e.pixelDelta.x !== 0 ? -e.pixelDelta.x : -(e.angleDelta.y / 120.0) * 90
                                    edFlick.contentX = Math.max(0, Math.min(maxX, edFlick.contentX + dx))
                                    e.accepted = true
                                    return
                                }
                            }
                            var maxY = Math.max(0, edFlick.contentHeight - edFlick.height)
                            if (maxY <= 0) {
                                e.accepted = false
                                return
                            }
                            if (e.pixelDelta.y !== 0) {
                                edWheelAnim.stop()
                                edFlick.contentY = Math.max(0, Math.min(maxY, edFlick.contentY - e.pixelDelta.y))
                                edFlick.targetY = edFlick.contentY
                                e.accepted = true
                                return
                            }
                            var base = edWheelAnim.running ? edFlick.targetY : edFlick.contentY
                            var nxt = Math.max(0, Math.min(maxY, base - (e.angleDelta.y / 120.0) * 108))
                            edFlick.targetY = nxt
                            edWheelAnim.stop()
                            edWheelAnim.from = edFlick.contentY
                            edWheelAnim.to = nxt
                            edWheelAnim.start()
                            e.accepted = true
                        }
                    }

                    // Active cursor line subtle highlight band (VS Code / Obsidian style)
                    Rectangle {
                        visible: area.activeFocus && !root.readOnly && area.cursorRectangle.height > 0
                        x: root.showLineNumbers ? 46 : 0
                        y: area.cursorRectangle.y
                        width: Math.max(edFlick.width, edFlick.contentWidth) - x
                        height: Math.max(20, area.cursorRectangle.height)
                        color: themeBridge.primary
                        opacity: themeBridge.isDark ? 0.11 : 0.06
                    }

                    // Crisp line-number gutter
                    Rectangle {
                        id: gutter
                        visible: root.showLineNumbers
                        x: edFlick.contentX
                        y: 0
                        z: 2
                        width: root.showLineNumbers ? 46 : 0
                        height: Math.max(edFlick.height, area.height + 24)
                        color: themeBridge.surfaceLow

                        Rectangle {
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 1
                            color: themeBridge.outlineVariant
                            opacity: 0.6
                        }

                        Text {
                            anchors.top: parent.top
                            anchors.topMargin: 10
                            anchors.right: parent.right
                            anchors.rightMargin: 8
                            horizontalAlignment: Text.AlignRight
                            font.family: Icons.monoFont
                            font.pixelSize: area.font.pixelSize
                            renderType: Text.QtRendering
                            lineHeightMode: Text.ProportionalHeight
                            color: themeBridge.onSurfaceVariant
                            opacity: 0.62
                            text: {
                                var n = Math.min(4000, Math.max(1, area.lineCount))
                                var arr = []
                                for (var i = 1; i <= n; ++i) arr.push(i)
                                return arr.join("\n")
                            }
                        }
                    }

                    TextArea {
                        id: area
                        x: root.showLineNumbers ? 48 : 0
                        y: 0
                        width: root.softWrap
                            ? Math.max(200, edFlick.width - (root.showLineNumbers ? 62 : 16))
                            : Math.max(edFlick.width - (root.showLineNumbers ? 62 : 16), implicitWidth + 16)
                        height: Math.max(edFlick.height, implicitHeight + 16)
                        readOnly: root.readOnly
                        selectByMouse: true
                        wrapMode: root.softWrap ? TextEdit.Wrap : TextEdit.NoWrap
                        leftPadding: root.showLineNumbers ? 10 : 18
                        rightPadding: 18
                        topPadding: 10
                        bottomPadding: 20
                        font.family: root.proseFont ? Icons.uiFont : Icons.monoFont
                        font.pixelSize: root.proseFont ? 14 : 12
                        renderType: Text.QtRendering
                        color: themeBridge.consoleFg
                        selectionColor: themeBridge.primaryContainer
                        selectedTextColor: themeBridge.onPrimaryContainer
                        placeholderText: root.placeholderText
                        placeholderTextColor: themeBridge.onSurfaceVariant
                        background: Item {}
                        onCursorRectangleChanged: {
                            if (activeFocus) Qt.callLater(root.ensureCursorVisible)
                        }
                    }

                    // Always-visible, grab-friendly Fluent vertical scrollbar (hidden when no vertical overflow)
                    ScrollBar.vertical: ScrollBar {
                        id: edVBar
                        visible: edFlick.contentHeight > edFlick.height + 2
                        policy: ScrollBar.AlwaysOn
                        width: 12
                        padding: 2
                        contentItem: Rectangle {
                            implicitWidth: edVBar.hovered || edVBar.pressed ? 8 : 6
                            radius: width / 2
                            color: edVBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                            opacity: edVBar.pressed ? 0.90 : (edVBar.hovered ? 0.68 : 0.38)
                            Behavior on opacity { NumberAnimation { duration: 130 } }
                            Behavior on implicitWidth { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
                        }
                        background: Rectangle {
                            color: themeBridge.surfaceHigh
                            opacity: edVBar.hovered || edVBar.pressed ? 0.48 : 0.14
                            radius: 6
                            Behavior on opacity { NumberAnimation { duration: 130 } }
                        }
                    }

                    // Always-visible horizontal scrollbar only when softWrap is off and lines overflow
                    ScrollBar.horizontal: ScrollBar {
                        id: edHBar
                        visible: !root.softWrap && edFlick.contentWidth > edFlick.width + 2
                        policy: ScrollBar.AlwaysOn
                        height: 12
                        padding: 2
                        contentItem: Rectangle {
                            implicitHeight: edHBar.hovered || edHBar.pressed ? 8 : 6
                            radius: height / 2
                            color: edHBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                            opacity: edHBar.pressed ? 0.90 : (edHBar.hovered ? 0.68 : 0.38)
                            Behavior on opacity { NumberAnimation { duration: 130 } }
                            Behavior on implicitHeight { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
                        }
                        background: Rectangle {
                            color: themeBridge.surfaceHigh
                            opacity: edHBar.hovered || edHBar.pressed ? 0.48 : 0.14
                            radius: 6
                            Behavior on opacity { NumberAnimation { duration: 130 } }
                        }
                    }
                }
            }

            // Slim VS Code / Obsidian bottom status bar
            Rectangle {
                visible: root.showStatusBar
                Layout.fillWidth: true
                Layout.preferredHeight: 26
                color: themeBridge.surfaceLow

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.55
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 10
                    spacing: 12

                    Text {
                        property var lc: root.cursorLineCol(area.cursorPosition, area.text)
                        text: "行 " + lc.line + ", 列 " + lc.col + "  ·  共 " + Math.max(1, area.lineCount) + " 行 · " + area.text.length + " 字符"
                        font.family: Icons.monoFont
                        font.pixelSize: 11
                        color: themeBridge.onSurfaceVariant
                    }

                    Item { Layout.fillWidth: true }

                    Text {
                        visible: root.readOnly
                        text: "只读"
                        font.family: Icons.uiFont
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: themeBridge.warn
                    }

                    Rectangle {
                        implicitHeight: 20
                        implicitWidth: wrapToggleTxt.implicitWidth + 10
                        radius: 5
                        color: wrapToggleMa.containsMouse ? themeBridge.surfaceHigh : "transparent"
                        Text {
                            id: wrapToggleTxt
                            anchors.centerIn: parent
                            text: root.softWrap ? "自动换行: 开" : "自动换行: 关"
                            font.family: Icons.uiFont
                            font.pixelSize: 11
                            color: root.softWrap ? themeBridge.primary : themeBridge.onSurfaceVariant
                        }
                        MouseArea {
                            id: wrapToggleMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.softWrap = !root.softWrap
                        }
                    }

                    Rectangle {
                        visible: !root.markdownTools || root.readOnly
                        implicitHeight: 20
                        implicitWidth: findStatTxt.implicitWidth + 10
                        radius: 5
                        color: findStatMa.containsMouse ? themeBridge.surfaceHigh : "transparent"
                        Text {
                            id: findStatTxt
                            anchors.centerIn: parent
                            text: "查找 Ctrl+F"
                            font.family: Icons.uiFont
                            font.pixelSize: 11
                            color: themeBridge.onSurfaceVariant
                        }
                        MouseArea {
                            id: findStatMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.openFind()
                        }
                    }
                }
            }
        }
    }
}
