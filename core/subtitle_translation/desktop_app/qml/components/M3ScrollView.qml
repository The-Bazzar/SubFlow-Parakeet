import QtQuick
import QtQuick.Controls

Item {
    id: root
    default property alias content: container.data
    property real maxContentWidth: 1060
    property bool centerContent: true
    property int paddingTop: 18
    property int paddingBottom: 28
    property int paddingHorizontal: 26

    function scrollToTop() {
        wheelAnim.stop()
        flick.contentY = 0
        flick.targetY = 0
    }

    Flickable {
        id: flick
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: container.implicitHeight + root.paddingTop + root.paddingBottom
        boundsBehavior: Flickable.StopAtBounds
        flickDeceleration: 3600
        maximumFlickVelocity: 4400

        property real targetY: 0
        property double lastWheelMs: 0

        NumberAnimation {
            id: wheelAnim
            target: flick
            property: "contentY"
            duration: 165
            easing.type: Easing.OutCubic
        }

        WheelHandler {
            id: wheelHandler
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            onWheel: function(event) {
                var maxY = Math.max(0, flick.contentHeight - flick.height)
                if (maxY <= 0) {
                    event.accepted = false
                    return
                }
                if (event.pixelDelta.y !== 0) {
                    wheelAnim.stop()
                    flick.contentY = Math.max(0, Math.min(maxY, flick.contentY - event.pixelDelta.y))
                    flick.targetY = flick.contentY
                    event.accepted = true
                    return
                }
                var now = Date.now()
                var dt = now - flick.lastWheelMs
                flick.lastWheelMs = now
                // Adaptive momentum boost on rapid consecutive wheel spins
                var boost = (dt > 0 && dt < 90) ? 1.38 : (dt < 160 ? 1.15 : 1.0)
                var base = wheelAnim.running ? flick.targetY : flick.contentY
                var step = -(event.angleDelta.y / 120.0) * 126.0 * boost
                var nxt = Math.max(0, Math.min(maxY, base + step))
                flick.targetY = nxt
                wheelAnim.stop()
                wheelAnim.from = flick.contentY
                wheelAnim.to = nxt
                wheelAnim.start()
                event.accepted = true
            }
        }

        Item {
            id: contentHost
            width: Math.max(200, Math.min(flick.width - root.paddingHorizontal * 2, root.maxContentWidth))
            x: root.centerContent
                ? Math.max(root.paddingHorizontal, (flick.width - width) / 2)
                : root.paddingHorizontal
            y: root.paddingTop
            height: container.implicitHeight

            Column {
                id: container
                width: parent.width
                spacing: 16
            }
        }

        ScrollBar.vertical: ScrollBar {
            id: vbar
            visible: flick.contentHeight > flick.height + 2
            policy: ScrollBar.AlwaysOn
            width: 11
            padding: 2
            contentItem: Rectangle {
                implicitWidth: vbar.hovered || vbar.pressed ? 7 : 5
                radius: width / 2
                color: vbar.pressed ? themeBridge.primary : themeBridge.onSurfaceVariant
                opacity: vbar.pressed ? 0.88 : (vbar.hovered ? 0.62 : 0.28)
                Behavior on opacity { NumberAnimation { duration: 150 } }
                Behavior on implicitWidth { NumberAnimation { duration: 120; easing.type: Easing.OutQuint } }
                Behavior on color { ColorAnimation { duration: 120 } }
            }
            background: Rectangle {
                color: themeBridge.surfaceHigh
                opacity: vbar.hovered || vbar.pressed ? 0.40 : 0.0
                radius: 5
                Behavior on opacity { NumberAnimation { duration: 140 } }
            }
        }
    }
}
