import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root
    property var items: [] // [{ key: "single", label: "单个视频" }, ...]
    property string currentKey: items.length > 0 ? items[0].key : ""
    property int barHeight: 34
    property bool animReady: false
    property bool positioned: false

    signal selectionChanged(string key)

    activeFocusOnTab: enabled

    function _selectIndex(idx) {
        if (!items || idx < 0 || idx >= items.length) return
        var targetKey = items[idx].key
        if (root.currentKey !== targetKey) {
            var prev = root.currentKey
            root.selectionChanged(targetKey)
            if (root.currentKey === prev) root.currentKey = targetKey
        }
    }

    Keys.onLeftPressed: function(event) {
        if (!items || items.length < 2) return
        _selectIndex((root.currentIndex - 1 + items.length) % items.length)
        event.accepted = true
    }
    Keys.onRightPressed: function(event) {
        if (!items || items.length < 2) return
        _selectIndex((root.currentIndex + 1) % items.length)
        event.accepted = true
    }

    Rectangle {
        anchors.fill: parent
        anchors.margins: -3
        radius: root.radius + 3
        color: "transparent"
        border.width: 2
        border.color: Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.72 : 0.55)
        opacity: root.activeFocus && root.enabled ? 1.0 : 0.0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    }

    function syncIndicator(animate) {
        if (rep.count <= 0) {
            indicator.visible = false
            return
        }
        var idx = Math.max(0, Math.min(rep.count - 1, root.currentIndex))
        var item = rep.itemAt(idx)
        if (!item || item.width <= 0) return

        var tx = item.x + 4
        var tw = item.width
        indicator.visible = true

        if (!animate || !root.positioned || !root.animReady || !root.visible) {
            slideAnim.stop()
            indicator.x = tx
            indicator.width = tw
            root.positioned = true
            return
        }

        if (Math.abs(indicator.x - tx) < 0.5 && Math.abs(indicator.width - tw) < 0.5) {
            slideAnim.stop()
            indicator.x = tx
            indicator.width = tw
            return
        }

        slideAnim.stop()
        xAnim.from = indicator.x
        xAnim.to = tx
        wAnim.from = indicator.width
        wAnim.to = tw
        slideAnim.start()
    }

    Component.onCompleted: {
        Qt.callLater(function() {
            root.syncIndicator(false)
            root.animReady = true
        })
    }

    onVisibleChanged: {
        if (visible) {
            Qt.callLater(function() { root.syncIndicator(false) })
        }
    }

    onCurrentIndexChanged: root.syncIndicator(root.positioned && root.animReady && root.visible)

    Connections {
        target: themeBridge
        function onFontsChanged() {
            Qt.callLater(function() { root.syncIndicator(false) })
        }
    }

    implicitHeight: barHeight
    implicitWidth: row.implicitWidth + 8
    radius: 10
    color: themeBridge.isDark ? "#13161c" : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.055)
    border.width: 1
    border.color: themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.06) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.05)
    Behavior on color { ColorAnimation { duration: 150 } }

    property int currentIndex: {
        for (var i = 0; i < items.length; ++i) {
            if (items[i].key === currentKey) return i
        }
        return 0
    }

    ParallelAnimation {
        id: slideAnim
        NumberAnimation { id: xAnim; target: indicator; property: "x"; duration: 215; easing.type: Easing.OutQuint }
        NumberAnimation { id: wAnim; target: indicator; property: "width"; duration: 215; easing.type: Easing.OutQuint }
    }

    // Soft floating micro-shadow directly behind the sliding active capsule
    M3ElevationShadow {
        visible: indicator.visible && indicator.width > 4
        anchors.fill: indicator
        shadowRadius: indicator.radius
        blur: 0.62
        blurMax: 18
        verticalOffset: 1.5
        shadowScale: 0.98
        fillColor: indicator.color
        lightOpacity: 0.13
        darkOpacity: 0.44
        dualLayer: false
    }

    // Crisp 165Hz OutQuint elevated floating capsule (lifts lighter in BOTH light & dark mode)
    Rectangle {
        id: indicator
        y: 3
        x: 4
        width: 0
        height: root.height - 6
        radius: 7.5
        color: themeBridge.isDark ? "#2b313e" : "#ffffff"
        border.width: 1
        border.color: themeBridge.isDark
            ? Qt.rgba(1, 1, 1, 0.12)
            : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.06)
        visible: false
        Behavior on color { ColorAnimation { duration: 150 } }
    }

    Row {
        id: row
        anchors.verticalCenter: parent.verticalCenter
        x: 4
        spacing: 2

        Repeater {
            id: rep
            model: root.items
            onItemAdded: Qt.callLater(function() { root.syncIndicator(false) })
            onItemRemoved: Qt.callLater(function() { root.syncIndicator(false) })
            onCountChanged: Qt.callLater(function() { root.syncIndicator(false) })

            delegate: Item {
                id: segItem
                required property var modelData
                required property int index
                property bool isActive: modelData.key === root.currentKey
                // Measure with bold metrics so clicking never shifts sibling widths or reflows Row
                width: Math.max(66, Math.ceil(boldMetric.implicitWidth) + 24)
                height: root.height - 6

                onXChanged: {
                    if (index === root.currentIndex && !slideAnim.running) root.syncIndicator(false)
                }
                onWidthChanged: {
                    if (index === root.currentIndex && !slideAnim.running) root.syncIndicator(false)
                }

                Text {
                    id: boldMetric
                    visible: false
                    text: modelData.label
                    font.family: Icons.uiFont
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                }

                // Whisper-subtle hover highlight (never a muddy dark box)
                Rectangle {
                    anchors.fill: parent
                    radius: 7.5
                    color: themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.05) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.035)
                    opacity: (!segItem.isActive && sMa.containsMouse) ? 1.0 : 0.0
                    Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                }

                Text {
                    id: lbl
                    anchors.centerIn: parent
                    text: modelData.label
                    font.family: Icons.uiFont
                    font.pixelSize: 13
                    font.weight: segItem.isActive ? Font.DemiBold : Font.Normal
                    color: segItem.isActive
                        ? themeBridge.onSurface
                        : (sMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
                    opacity: segItem.isActive ? 1.0 : (sMa.containsMouse ? 0.94 : 0.84)
                    scale: sMa.pressed ? 0.96 : 1.0
                    Behavior on color { ColorAnimation { duration: 130 } }
                    Behavior on opacity { NumberAnimation { duration: 130 } }
                    Behavior on scale { NumberAnimation { duration: 90; easing.type: Easing.OutQuint } }
                }

                MouseArea {
                    id: sMa
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onPressed: if (root.activeFocus) root.focus = false
                    onClicked: {
                        if (root.currentKey !== modelData.key) {
                            var prev = root.currentKey
                            root.selectionChanged(modelData.key)
                            // Fallback only if parent didn't update a bound currentKey
                            if (root.currentKey === prev) {
                                root.currentKey = modelData.key
                            }
                        }
                    }
                }
            }
        }
    }
}
