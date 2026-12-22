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

    spacing: 6

    function openFind() {
        findVisible = true
        findInput.focusAndSelect()
    }

    function findNext(forward) {
        var needle = findInput.text.toLowerCase()
        if (!needle) return
        var hay = area.text.toLowerCase()
        var pos = forward ? hay.indexOf(needle, area.selectionEnd) : hay.lastIndexOf(needle, Math.max(0, area.selectionStart - 1))
        if (pos < 0) pos = forward ? hay.indexOf(needle, 0) : hay.lastIndexOf(needle)
        if (pos >= 0) {
            area.select(pos, pos + needle.length)
            area.forceActiveFocus()
        }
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
        radius: 10
        color: themeBridge.consoleBg
        border.width: 1
        border.color: area.activeFocus ? themeBridge.primary : themeBridge.outlineVariant
        clip: true
        Behavior on color { ColorAnimation { duration: 150 } }
        Behavior on border.color { ColorAnimation { duration: 130 } }

        Flickable {
            id: edFlick
            anchors.fill: parent
            anchors.margins: 2
            contentWidth: root.softWrap ? width : Math.max(width, area.implicitWidth + (root.showLineNumbers ? 56 : 16))
            contentHeight: Math.max(height, area.implicitHeight + 16)
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            WheelHandler {
                onWheel: function(e) {
                    var maxY = Math.max(0, edFlick.contentHeight - edFlick.height)
                    if (maxY <= 0) return
                    var d = e.pixelDelta.y !== 0 ? -e.pixelDelta.y : -(e.angleDelta.y / 120.0) * 72
                    edFlick.contentY = Math.max(0, Math.min(maxY, edFlick.contentY + d))
                    e.accepted = true
                }
            }

            // Crisp line-number gutter
            Rectangle {
                id: gutter
                visible: root.showLineNumbers
                x: 0; y: 0
                width: root.showLineNumbers ? 44 : 0
                height: Math.max(edFlick.height, area.height + 16)
                color: themeBridge.surfaceLow
                border.width: 0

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
                    anchors.topMargin: 8
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    horizontalAlignment: Text.AlignRight
                    font.family: Icons.monoFont
                    font.pixelSize: 12
                    renderType: Text.QtRendering
                    lineHeightMode: Text.ProportionalHeight
                    color: themeBridge.onSurfaceVariant
                    opacity: 0.65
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
                x: root.showLineNumbers ? 46 : 0
                y: 0
                width: root.softWrap
                    ? Math.max(200, edFlick.width - (root.showLineNumbers ? 48 : 4))
                    : Math.max(edFlick.width - (root.showLineNumbers ? 48 : 4), implicitWidth)
                height: Math.max(edFlick.height, implicitHeight)
                readOnly: root.readOnly
                selectByMouse: true
                wrapMode: root.softWrap ? TextEdit.Wrap : TextEdit.NoWrap
                leftPadding: root.showLineNumbers ? 8 : 16
                rightPadding: root.showLineNumbers ? 12 : 16
                topPadding: root.showLineNumbers ? 8 : 12
                bottomPadding: 14
                font.family: root.proseFont ? Icons.uiFont : Icons.monoFont
                font.pixelSize: root.proseFont ? 13 : 12
                renderType: Text.QtRendering
                color: themeBridge.consoleFg
                selectionColor: themeBridge.primaryContainer
                selectedTextColor: themeBridge.onPrimaryContainer
                placeholderText: root.placeholderText
                placeholderTextColor: themeBridge.onSurfaceVariant
                background: Item {}
            }

            ScrollBar.vertical: ScrollBar {
                id: edVBar
                policy: ScrollBar.AsNeeded
                width: hovered || pressed ? 9 : 6
                Behavior on width { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
                contentItem: Rectangle {
                    radius: width / 2
                    color: edVBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                    opacity: edVBar.pressed ? 0.85 : (edVBar.hovered ? 0.58 : (edVBar.active ? 0.34 : 0.0))
                    Behavior on opacity { NumberAnimation { duration: 150 } }
                }
                background: Item {}
            }
            ScrollBar.horizontal: ScrollBar {
                id: edHBar
                policy: ScrollBar.AsNeeded
                height: hovered || pressed ? 9 : 6
                Behavior on height { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
                contentItem: Rectangle {
                    radius: height / 2
                    color: edHBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                    opacity: edHBar.pressed ? 0.85 : (edHBar.hovered ? 0.58 : (edHBar.active ? 0.34 : 0.0))
                    Behavior on opacity { NumberAnimation { duration: 150 } }
                }
                background: Item {}
            }
        }
    }
}
