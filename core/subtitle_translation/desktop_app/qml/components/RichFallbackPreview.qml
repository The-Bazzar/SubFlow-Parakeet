import QtQuick
import QtQuick.Controls

Item {
    id: root
    property color surfaceBg: themeBridge.surfaceContainer
    property string htmlText: ""

    function setPayload(payload, resetScroll) {
        htmlText = String((payload && payload.fallback_html) || "")
        if (resetScroll) {
            previewWheelAnim.stop()
            previewFlick.contentY = 0
            previewFlick.targetY = 0
        }
    }

    function applyTheme(_cssVars, _isDark) {}

    function scrollToRatio(ratio) {
        var maxY = Math.max(0, previewFlick.contentHeight - previewFlick.height)
        if (maxY <= 0) return
        previewWheelAnim.stop()
        previewFlick.contentY = Math.round(maxY * Math.max(0.0, Math.min(1.0, Number(ratio) || 0.0)))
        previewFlick.targetY = previewFlick.contentY
    }

    Flickable {
        id: previewFlick
        anchors.fill: parent
        contentWidth: width
        contentHeight: Math.max(height, richDoc.implicitHeight + 40)
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        property real targetY: 0
        NumberAnimation {
            id: previewWheelAnim
            target: previewFlick; property: "contentY"
            duration: 155; easing.type: Easing.OutCubic
        }

        WheelHandler {
            onWheel: function(e) {
                var maxY = Math.max(0, previewFlick.contentHeight - previewFlick.height)
                if (maxY <= 0) return
                var d = e.pixelDelta.y !== 0 ? -e.pixelDelta.y : -(e.angleDelta.y / 120.0) * 110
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
            x: 24
            y: 18
            width: Math.max(200, previewFlick.width - 54)
            readOnly: true
            selectByMouse: true
            wrapMode: TextEdit.Wrap
            textFormat: TextEdit.RichText
            renderType: Text.QtRendering
            selectionColor: themeBridge.primaryContainer
            selectedTextColor: themeBridge.onPrimaryContainer
            text: root.htmlText
            onLinkActivated: function(link) { workbench.handleRichPreviewUrl(link) }
        }

        ScrollBar.vertical: ScrollBar {
            id: prevVBar
            visible: previewFlick.contentHeight > previewFlick.height + 2
            policy: ScrollBar.AlwaysOn
            width: 11
            padding: 2
            contentItem: Rectangle {
                implicitWidth: prevVBar.hovered || prevVBar.pressed ? 7 : 5
                radius: width / 2
                color: prevVBar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                opacity: prevVBar.pressed ? 0.88 : (prevVBar.hovered ? 0.62 : 0.34)
                Behavior on opacity { NumberAnimation { duration: 140 } }
                Behavior on implicitWidth { NumberAnimation { duration: 120 } }
            }
            background: Rectangle {
                color: themeBridge.surfaceHigh
                opacity: prevVBar.hovered || prevVBar.pressed ? 0.45 : 0.0
                radius: 5
                Behavior on opacity { NumberAnimation { duration: 140 } }
            }
        }
    }
}
