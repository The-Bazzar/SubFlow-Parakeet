import QtQuick
import QtQuick.Controls

Item {
    id: root
    property var model: [] // Array of strings OR [{ value: "...", label: "..." }]
    property string currentValue: ""
    property int comboHeight: 36

    signal activated(string value)

    activeFocusOnTab: enabled
    implicitHeight: comboHeight
    implicitWidth: 168
    opacity: enabled ? 1.0 : 0.45

    Keys.onPressed: function(event) {
        if (!root.enabled) return
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Down || event.key === Qt.Key_Up) {
            if (!popup.visible) root.openPopup()
            event.accepted = true
        }
    }

    function itemValue(item) {
        return (typeof item === "string") ? item : (item && item.value !== undefined ? String(item.value) : (item && item.key !== undefined ? String(item.key) : ""))
    }
    function itemLabel(item) {
        return (typeof item === "string") ? item : (item && item.label !== undefined ? String(item.label) : itemValue(item))
    }

    function selectedIndex() {
        for (var i = 0; i < model.length; ++i) {
            if (itemValue(model[i]) === currentValue) return i
        }
        return 0
    }

    function openPopup() {
        var win = root.Window.window
        var estH = popup.popupH
        var openAbove = false
        var z = Math.max(0.5, themeBridge.uiZoom)
        if (win) {
            var bottomPos = root.mapToItem(null, 0, root.height)
            var spaceBelow = (win.height - bottomPos.y) / z - 38
            var spaceAbove = (bottomPos.y / z) - root.height - 16
            if (spaceBelow < estH && spaceAbove > spaceBelow) {
                openAbove = true
            }
            var topLeft = root.mapToItem(null, 0, 0)
            var popupVisW = popup.width * z
            if (topLeft.x + popupVisW > win.width - 10) {
                popup.x = Math.min(0, (win.width - 10 - topLeft.x) / z - popup.width)
            } else {
                popup.x = 0
            }
        } else {
            popup.x = 0
        }
        popup.openUpward = openAbove
        popup.y = openAbove ? (-estH - 5) : (root.height + 5)
        popup.open()
    }

    property string currentLabel: {
        for (var i = 0; i < model.length; ++i) {
            if (itemValue(model[i]) === currentValue) return itemLabel(model[i])
        }
        return model.length > 0 ? itemLabel(model[0]) : currentValue
    }

    // Crisp outer focus halo when open or keyboard-focused
    Rectangle {
        anchors.fill: box
        anchors.margins: -2
        radius: box.radius + 2
        color: "transparent"
        border.width: 2
        border.color: Qt.alpha(themeBridge.primary, popup.visible ? (themeBridge.isDark ? 0.36 : 0.24) : (themeBridge.isDark ? 0.68 : 0.52))
        opacity: (popup.visible || root.activeFocus) && root.enabled ? 1.0 : 0.0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    }

    Rectangle {
        id: box
        anchors.fill: parent
        radius: 9
        color: {
            if (popup.visible) return themeBridge.surfaceContainer
            if (ma.pressed && root.enabled) return themeBridge.surfaceHighest
            if (ma.containsMouse) return themeBridge.surfaceHigh
            return themeBridge.surfaceLow
        }
        border.width: 1
        border.color: (popup.visible || root.activeFocus) ? themeBridge.primary : (ma.containsMouse ? themeBridge.outline : themeBridge.outlineVariant)
        Behavior on color { ColorAnimation { duration: 120 } }
        Behavior on border.color { ColorAnimation { duration: 120 } }

        Text {
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.right: chev.left
            anchors.rightMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            text: root.currentLabel
            font.family: Icons.uiFont
            font.pixelSize: 13
            color: themeBridge.onSurface
        }

        // Standard Fluent 2 chevron nudge on press + crisp 180° rotation on open
        Text {
            id: chev
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: (ma.pressed && root.enabled) ? 1.5 : 0
            text: Icons.chevronDown
            font.family: Icons.iconFont
            font.pixelSize: 10
            color: popup.visible ? themeBridge.primary : themeBridge.onSurfaceVariant
            rotation: popup.visible ? 180 : 0
            Behavior on rotation { NumberAnimation { duration: 190; easing.type: Easing.OutQuint } }
            Behavior on anchors.verticalCenterOffset { NumberAnimation { duration: 90; easing.type: Easing.OutCubic } }
            Behavior on color { ColorAnimation { duration: 120 } }
        }

        MouseArea {
            id: ma
            anchors.fill: parent
            enabled: root.enabled
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onPressed: if (root.activeFocus) root.focus = false
            onClicked: {
                if (popup.visible) popup.close()
                else root.openPopup()
            }
        }
    }

    Popup {
        id: popup
        property bool openUpward: false
        property real openProgress: 0.0
        property int highlightedIndex: -1
        readonly property real popupH: Math.min(288, Math.max(44, root.model.length * 35 + 12))
        readonly property real revealedH: Math.max(24, popupH * (0.48 + 0.52 * openProgress))

        y: openUpward ? (-popupH - 5) : (root.height + 5)
        width: Math.max(root.width, 168)
        implicitHeight: popupH
        padding: 0
        margins: 10
        focus: true
        transformOrigin: Item.TopLeft
        scale: themeBridge.uiZoom

        function commitIndex(idx) {
            if (idx < 0 || idx >= root.model.length) return
            var v = root.itemValue(root.model[idx])
            root.currentValue = v
            root.activated(v)
            popup.close()
        }

        onAboutToShow: {
            highlightedIndex = root.selectedIndex()
            Qt.callLater(function() {
                var idx = popup.highlightedIndex
                if (idx >= 0 && idx < listView.count) {
                    listView.positionViewAtIndex(idx, ListView.Contain)
                }
            })
        }

        // Standard vertical curtain unroll (1:1 crisp width & text, zero squish/sink)
        enter: Transition {
            ParallelAnimation {
                NumberAnimation { target: popup; property: "openProgress"; from: 0.0; to: 1.0; duration: 205; easing.type: Easing.OutQuint }
                NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 130; easing.type: Easing.OutCubic }
            }
        }
        exit: Transition {
            ParallelAnimation {
                NumberAnimation { target: popup; property: "openProgress"; to: 0.55; duration: 115; easing.type: Easing.OutCubic }
                NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 110; easing.type: Easing.OutCubic }
            }
        }

        background: Item {
            M3ElevationShadow {
                anchors.fill: menuCard
                shadowRadius: menuCard.radius
                blur: 0.88
                blurMax: 52
                verticalOffset: popup.openUpward ? -5 : 8
                shadowScale: 0.985
                fillColor: menuCard.color
                lightOpacity: 0.13
                darkOpacity: 0.56
            }

            Rectangle {
                id: menuCard
                anchors.left: parent.left
                anchors.right: parent.right
                y: popup.openUpward ? (parent.height - height) : 0
                height: popup.revealedH
                radius: 11
                color: themeBridge.isDark ? "#252a34" : "#ffffff"
                border.width: 1
                border.color: themeBridge.isDark
                    ? Qt.rgba(1, 1, 1, 0.11)
                    : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.08)
            }
        }

        contentItem: Item {
            implicitWidth: popup.width
            implicitHeight: popup.popupH
            focus: popup.visible

            Keys.onPressed: function(event) {
                var count = root.model ? root.model.length : 0
                if (count <= 0) return
                if (event.key === Qt.Key_Down) {
                    popup.highlightedIndex = (popup.highlightedIndex + 1) % count
                    listView.positionViewAtIndex(popup.highlightedIndex, ListView.Contain)
                    event.accepted = true
                } else if (event.key === Qt.Key_Up) {
                    popup.highlightedIndex = (popup.highlightedIndex - 1 + count) % count
                    listView.positionViewAtIndex(popup.highlightedIndex, ListView.Contain)
                    event.accepted = true
                } else if (event.key === Qt.Key_Home) {
                    popup.highlightedIndex = 0
                    listView.positionViewAtIndex(0, ListView.Contain)
                    event.accepted = true
                } else if (event.key === Qt.Key_End) {
                    popup.highlightedIndex = count - 1
                    listView.positionViewAtIndex(count - 1, ListView.Contain)
                    event.accepted = true
                } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                    popup.commitIndex(popup.highlightedIndex)
                    event.accepted = true
                } else if (event.key === Qt.Key_Escape) {
                    popup.close()
                    event.accepted = true
                }
            }

            Item {
                id: listClip
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: 6
                anchors.rightMargin: 6
                y: popup.openUpward ? (parent.height - popup.revealedH + 6) : 6
                height: Math.max(0, popup.revealedH - 12)
                clip: true

                ListView {
                    id: listView
                    width: parent.width
                    height: Math.max(0, popup.popupH - 12)
                    y: (1.0 - popup.openProgress) * (popup.openUpward ? 10 : -10)
                    model: popup.visible ? root.model : []
                    reuseItems: true
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: 2
                    ScrollBar.vertical: ScrollBar {
                        id: cBar
                        policy: ScrollBar.AsNeeded
                        width: 6
                        contentItem: Rectangle {
                            implicitWidth: 4
                            radius: 2
                            color: themeBridge.onSurfaceVariant
                            opacity: cBar.pressed ? 0.72 : (cBar.hovered ? 0.48 : (cBar.active ? 0.28 : 0.0))
                            Behavior on opacity { NumberAnimation { duration: 140 } }
                        }
                        background: Item {}
                    }

                    delegate: Rectangle {
                        required property var modelData
                        required property int index
                        property string val: root.itemValue(modelData)
                        property bool selected: val === root.currentValue
                        property bool highlighted: index === popup.highlightedIndex
                        width: listView.width
                        height: 33
                        radius: 7
                        color: {
                            if (selected) return themeBridge.primaryContainer
                            if (dMa.pressed) return themeBridge.surfaceHighest
                            if (dMa.containsMouse || highlighted) return themeBridge.surfaceHigh
                            return Qt.alpha(themeBridge.surfaceHigh, 0.0)
                        }
                        Behavior on color { ColorAnimation { duration: 95 } }

                        // Fluent 2 left accent indicator pill for the selected option
                        Rectangle {
                            visible: parent.selected
                            width: 3
                            height: 15
                            radius: 1.5
                            anchors.left: parent.left
                            anchors.leftMargin: 4
                            anchors.verticalCenter: parent.verticalCenter
                            color: themeBridge.primary
                        }

                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 12
                            anchors.right: chk.visible ? chk.left : parent.right
                            anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            elide: Text.ElideRight
                            text: root.itemLabel(modelData)
                            font.family: Icons.uiFont
                            font.pixelSize: 13
                            font.weight: parent.selected ? Font.DemiBold : Font.Normal
                            color: parent.selected ? themeBridge.onPrimaryContainer : themeBridge.onSurface
                        }

                        Text {
                            id: chk
                            visible: parent.selected
                            anchors.right: parent.right
                            anchors.rightMargin: 10
                            anchors.verticalCenter: parent.verticalCenter
                            text: Icons.check
                            font.family: Icons.iconFont
                            font.pixelSize: 11
                            color: themeBridge.primary
                        }

                        MouseArea {
                            id: dMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onEntered: popup.highlightedIndex = index
                            onClicked: {
                                root.currentValue = parent.val
                                root.activated(parent.val)
                                popup.close()
                            }
                        }
                    }
                }
            }
        }
    }
}
