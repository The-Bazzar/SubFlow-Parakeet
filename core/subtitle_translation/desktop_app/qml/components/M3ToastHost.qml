import QtQuick
import QtQuick.Layouts

Item {
    id: root
    z: 999
    anchors.fill: parent
    visible: toastModel.count > 0

    property int nextUid: 1

    function showToast(message, tone) {
        var text = String(message || "").trim()
        if (!text) return
        var t = String(tone || "info")

        // Refresh matching newest toast cleanly instead of spamming duplicates
        if (toastModel.count > 0) {
            var lastIdx = toastModel.count - 1
            var last = toastModel.get(lastIdx)
            if (last && !last.dismissing && last.msg === text && last.tone === t) {
                toastModel.setProperty(lastIdx, "rev", (last.rev || 0) + 1)
                return
            }
        }

        var uid = nextUid++
        toastModel.append({ "uid": uid, "msg": text, "tone": t, "dismissing": false, "rev": 1 })

        var activeCount = 0
        for (var i = 0; i < toastModel.count; ++i) {
            if (!toastModel.get(i).dismissing) activeCount++
        }
        for (var j = 0; j < toastModel.count && activeCount > 3; ++j) {
            if (!toastModel.get(j).dismissing) {
                toastModel.setProperty(j, "dismissing", true)
                activeCount--
            }
        }
    }

    function dismissByUid(uid) {
        for (var i = 0; i < toastModel.count; ++i) {
            if (toastModel.get(i).uid === uid) {
                if (!toastModel.get(i).dismissing) {
                    toastModel.setProperty(i, "dismissing", true)
                }
                return
            }
        }
    }

    function removeByUid(uid) {
        for (var i = 0; i < toastModel.count; ++i) {
            if (toastModel.get(i).uid === uid) {
                toastModel.remove(i)
                return
            }
        }
    }

    ListModel { id: toastModel }

    Column {
        id: stackCol
        anchors.bottom: parent.bottom
        anchors.right: parent.right
        anchors.bottomMargin: 42
        anchors.rightMargin: 20
        spacing: 10
        width: Math.min(400, Math.max(260, root.width - 32))

        Repeater {
            model: toastModel
            delegate: Item {
                id: toastWrap
                required property int uid
                required property string msg
                required property string tone
                required property bool dismissing
                required property int rev

                property bool entered: false
                property bool exiting: false
                property bool collapsed: false
                property real slideOffset: 420
                property real cardOpacity: 0.0
                property real targetHeight: Math.max(44, row.implicitHeight + 20)
                property real cardWidth: Math.min(388, Math.max(188, row.implicitWidth + 28))
                readonly property real slideDist: cardWidth + 44

                width: stackCol.width
                height: collapsed ? 0 : (entered ? targetHeight : 0)
                Behavior on height {
                    NumberAnimation { duration: 220; easing.type: Easing.OutQuint }
                }

                property color accentColor: {
                    if (tone === "ok") return themeBridge.isDark ? "#4ade80" : "#16a34a"
                    if (tone === "warn") return themeBridge.isDark ? "#fbbf24" : "#d97706"
                    if (tone === "danger") return themeBridge.isDark ? "#f87171" : "#dc2626"
                    return themeBridge.primary
                }

                onDismissingChanged: {
                    if (dismissing && !exiting) {
                        exiting = true
                        lifeTimer.stop()
                        enterAnim.stop()
                        exitAnim.start()
                    }
                }

                onRevChanged: {
                    if (rev > 1 && !exiting) {
                        lifeTimer.restart()
                        nudgeAnim.restart()
                    }
                }

                Timer {
                    id: enterTimer
                    interval: 1
                    running: true
                    onTriggered: {
                        toastWrap.slideOffset = toastWrap.slideDist
                        toastWrap.entered = true
                        enterAnim.start()
                        lifeTimer.start()
                    }
                }

                Timer {
                    id: lifeTimer
                    interval: 3400
                    running: false
                    onTriggered: {
                        if (cardHover.hovered) {
                            interval = 1200
                            restart()
                        } else if (!toastWrap.exiting) {
                            root.dismissByUid(toastWrap.uid)
                        }
                    }
                }

                Timer {
                    id: removeTimer
                    interval: 230
                    onTriggered: root.removeByUid(toastWrap.uid)
                }

                ParallelAnimation {
                    id: enterAnim
                    NumberAnimation {
                        target: toastWrap
                        property: "slideOffset"
                        from: toastWrap.slideDist
                        to: 0
                        duration: 320
                        easing.type: Easing.OutQuint
                    }
                    NumberAnimation {
                        target: toastWrap
                        property: "cardOpacity"
                        from: 0.0
                        to: 1.0
                        duration: 185
                        easing.type: Easing.OutCubic
                    }
                }

                ParallelAnimation {
                    id: exitAnim
                    NumberAnimation {
                        target: toastWrap
                        property: "slideOffset"
                        to: toastWrap.slideDist
                        duration: 270
                        easing.type: Easing.InCubic
                    }
                    NumberAnimation {
                        target: toastWrap
                        property: "cardOpacity"
                        to: 0.0
                        duration: 250
                        easing.type: Easing.InQuad
                    }
                    onFinished: {
                        toastWrap.collapsed = true
                        removeTimer.start()
                    }
                }

                SequentialAnimation {
                    id: nudgeAnim
                    NumberAnimation { target: nudgeTx; property: "x"; to: -6; duration: 90; easing.type: Easing.OutCubic }
                    NumberAnimation { target: nudgeTx; property: "x"; to: 0; duration: 170; easing.type: Easing.OutQuint }
                }

                Item {
                    id: visual
                    width: toastWrap.cardWidth
                    height: toastWrap.targetHeight
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    opacity: toastWrap.cardOpacity

                    transform: [
                        Translate {
                            id: slideTx
                            x: toastWrap.slideOffset
                        },
                        Translate {
                            id: nudgeTx
                            x: 0
                        }
                    ]

                    M3ElevationShadow {
                        anchors.fill: card
                        shadowRadius: card.radius
                        blur: 0.90
                        blurMax: 58
                        verticalOffset: 9
                        shadowScale: 0.985
                        fillColor: card.color
                        lightOpacity: 0.14
                        darkOpacity: 0.58
                    }

                    Rectangle {
                        id: card
                        anchors.fill: parent
                        radius: 12
                        color: themeBridge.isDark ? "#252a34" : "#ffffff"
                        border.width: 1
                        border.color: {
                            if (themeBridge.isDark) {
                                return cardHover.hovered ? Qt.rgba(1, 1, 1, 0.17) : Qt.rgba(1, 1, 1, 0.10)
                            }
                            return cardHover.hovered
                                ? Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.14)
                                : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.08)
                        }
                        Behavior on border.color { ColorAnimation { duration: 140 } }

                        HoverHandler {
                            id: cardHover
                            onHoveredChanged: {
                                if (!hovered && !toastWrap.exiting && !lifeTimer.running) {
                                    lifeTimer.interval = 1400
                                    lifeTimer.start()
                                }
                            }
                        }

                        RowLayout {
                            id: row
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.leftMargin: 13
                            anchors.rightMargin: 10
                            spacing: 10

                            // Crisp solid-filled semantic vector icon badge
                            Rectangle {
                                Layout.preferredWidth: 20
                                Layout.preferredHeight: 20
                                radius: 10
                                color: toastWrap.accentColor

                                Text {
                                    visible: toastWrap.tone === "ok"
                                    anchors.centerIn: parent
                                    text: Icons.check
                                    font.family: Icons.iconFont
                                    font.pixelSize: 10
                                    font.weight: Font.Bold
                                    color: "#ffffff"
                                }

                                Item {
                                    visible: toastWrap.tone !== "ok" && toastWrap.tone !== "warn" && toastWrap.tone !== "danger"
                                    anchors.centerIn: parent
                                    width: 4; height: 11
                                    Rectangle {
                                        width: 2.2; height: 2.2; radius: 1.1
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        y: 0.5; color: "#ffffff"
                                    }
                                    Rectangle {
                                        width: 2.2; height: 6.2; radius: 1.1
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        y: 4.3; color: "#ffffff"
                                    }
                                }

                                Item {
                                    visible: toastWrap.tone === "warn" || toastWrap.tone === "danger"
                                    anchors.centerIn: parent
                                    width: 4; height: 11
                                    Rectangle {
                                        width: 2.2; height: 6.2; radius: 1.1
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        y: 0.5; color: "#ffffff"
                                    }
                                    Rectangle {
                                        width: 2.2; height: 2.2; radius: 1.1
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        y: 8.3; color: "#ffffff"
                                    }
                                }
                            }

                            Text {
                                Layout.maximumWidth: 292
                                text: toastWrap.msg
                                wrapMode: Text.Wrap
                                font.family: Icons.uiFont
                                font.pixelSize: 13
                                font.weight: Font.Medium
                                color: themeBridge.onSurface
                            }

                            Item { Layout.fillWidth: true; Layout.minimumWidth: 4 }

                            // Subtle circular close button (opacity-only hover, zero transparent ColorAnimation)
                            Item {
                                Layout.preferredWidth: 22
                                Layout.preferredHeight: 22

                                Rectangle {
                                    anchors.fill: parent
                                    radius: 11
                                    color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                                    opacity: cMa.pressed ? (themeBridge.isDark ? 0.14 : 0.10) : (cMa.containsMouse ? (themeBridge.isDark ? 0.09 : 0.06) : 0.0)
                                    scale: cMa.pressed ? 0.90 : 1.0
                                    Behavior on opacity { NumberAnimation { duration: 110 } }
                                    Behavior on scale { NumberAnimation { duration: 90; easing.type: Easing.OutQuint } }
                                }

                                Text {
                                    anchors.centerIn: parent
                                    text: Icons.close
                                    font.family: Icons.iconFont
                                    font.pixelSize: 9
                                    color: cMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant
                                    opacity: cMa.containsMouse ? 0.95 : (cardHover.hovered ? 0.65 : 0.42)
                                    Behavior on opacity { NumberAnimation { duration: 130 } }
                                    Behavior on color { ColorAnimation { duration: 110 } }
                                }

                                MouseArea {
                                    id: cMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.dismissByUid(toastWrap.uid)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
