import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: navRail
    property int currentTab: 0
    property bool expanded: true
    readonly property bool animating: navWidthAnim.running

    signal tabSelected(int idx)
    signal toggleExpandedRequested()

    width: 196
    color: themeBridge.surface
    clip: true
    Behavior on color { ColorAnimation { duration: 180 } }

    function snapCollapsed() {
        navWidthAnim.stop()
        width = 64
    }

    NumberAnimation {
        id: navWidthAnim
        target: navRail
        property: "width"
        duration: 215
        easing.type: Easing.OutQuint
    }

    onExpandedChanged: {
        navWidthAnim.stop()
        navWidthAnim.from = navRail.width
        navWidthAnim.to = navRail.expanded ? 196 : 64
        navWidthAnim.start()
    }

    // Collapse / Expand hamburger toggle + subtle expanded brand mark
    Item {
        id: hamRow
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: 10; anchors.leftMargin: 8; anchors.rightMargin: 8
        height: 38

        Rectangle {
            id: hamBtn
            width: 40; height: 34; radius: 9
            x: 4
            anchors.verticalCenter: parent.verticalCenter
            color: hamMa.containsMouse ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0)
            Behavior on color { ColorAnimation { duration: 120 } }
            Text {
                anchors.centerIn: parent
                text: Icons.menu
                font.family: Icons.iconFont
                font.pixelSize: 14
                color: hamMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant
                Behavior on color { ColorAnimation { duration: 120 } }
            }
            MouseArea {
                id: hamMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: navRail.toggleExpandedRequested()
            }
            M3ToolTip {
                visible: hamMa.containsMouse
                delay: 420
                text: navRail.expanded ? "收起导航栏" : "展开导航栏"
            }
        }

        Row {
            x: 50
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            opacity: navRail.expanded ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "SubFlow"
                font.family: Icons.uiFont
                font.pixelSize: 14
                font.weight: Font.Bold
                color: themeBridge.onSurface
            }

            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: verTag.implicitWidth + 10
                height: 18
                radius: 5
                color: themeBridge.primaryContainer
                Text {
                    id: verTag
                    anchors.centerIn: parent
                    text: "v" + workbench.appVersion.split(".")[0]
                    font.family: Icons.monoFont
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                    color: themeBridge.onPrimaryContainer
                }
            }
        }
    }

    // Top 3 primary destinations with smooth GPU spring active pill
    Item {
        id: topNavContainer
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: hamRow.bottom
        anchors.topMargin: 4; anchors.leftMargin: 8; anchors.rightMargin: 8
        height: 3 * 42 + 8

        M3ElevationShadow {
            visible: topActivePill.visible
            anchors.fill: topActivePill
            shadowRadius: topActivePill.radius
            blur: 0.58
            blurMax: 16
            verticalOffset: 1.5
            shadowScale: 0.98
            fillColor: topActivePill.color
            lightOpacity: 0.09
            darkOpacity: 0.38
            dualLayer: false
        }

        Rectangle {
            id: topActivePill
            visible: navRail.currentTab < 3
            x: 0
            width: parent.width
            height: 40
            radius: 10
            y: Math.min(2, navRail.currentTab) * 44
            color: themeBridge.isDark ? "#222733" : "#ffffff"
            border.width: 1
            border.color: themeBridge.isDark
                ? Qt.rgba(1, 1, 1, 0.09)
                : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.06)
            Behavior on y { NumberAnimation { duration: 225; easing.type: Easing.OutQuint } }
            Behavior on color { ColorAnimation { duration: 150 } }

            Rectangle {
                width: 3; height: 16; radius: 1.5
                anchors.left: parent.left
                anchors.leftMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                color: themeBridge.primary
            }
        }

        Column {
            anchors.fill: parent
            spacing: 4

            Repeater {
                model: [
                    { idx: 0, glyph: Icons.home, label: "开始制作", badge: workbench.queueBadgeCount, tone: "primary" },
                    { idx: 1, glyph: Icons.edit, label: "字幕审校", badge: workbench.dirtyBadgeCount, tone: "warn" },
                    { idx: 2, glyph: Icons.apps, label: "工具箱", badge: 0, tone: "primary" }
                ]
                delegate: Item {
                    id: navItem
                    required property var modelData
                    property bool selected: navRail.currentTab === modelData.idx
                    width: topNavContainer.width
                    height: 40

                    Rectangle {
                        anchors.fill: parent
                        radius: 10
                        color: themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.055) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.045)
                        opacity: (!navItem.selected && nMa.containsMouse) ? 1.0 : 0.0
                        Behavior on opacity { NumberAnimation { duration: 110 } }
                    }

                    Text {
                        x: 16
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.glyph
                        font.family: Icons.iconFont
                        font.pixelSize: 15
                        color: navItem.selected ? themeBridge.primary : themeBridge.onSurfaceVariant
                        Behavior on color { ColorAnimation { duration: 140 } }
                    }

                    Text {
                        x: 43
                        width: 112
                        anchors.verticalCenter: parent.verticalCenter
                        opacity: navRail.expanded ? 1.0 : 0.0
                        Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                        text: modelData.label
                        font.family: Icons.uiFont
                        font.pixelSize: 14
                        font.weight: navItem.selected ? Font.DemiBold : Font.Normal
                        color: navItem.selected ? themeBridge.onSurface : (nMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
                        Behavior on color { ColorAnimation { duration: 140 } }
                    }

                    Rectangle {
                        visible: modelData.badge > 0
                        opacity: navRail.expanded ? 1.0 : 0.0
                        Behavior on opacity { NumberAnimation { duration: 120 } }
                        anchors.right: parent.right
                        anchors.rightMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(20, bTxt.implicitWidth + 10)
                        height: 19
                        radius: 9.5
                        color: modelData.tone === "warn" ? themeBridge.warn : themeBridge.primary
                        scale: visible ? 1.0 : 0.4
                        Behavior on scale { SpringAnimation { spring: 6.0; damping: 0.42 } }
                        Text {
                            id: bTxt
                            anchors.centerIn: parent
                            text: modelData.badge > 99 ? "99+" : String(modelData.badge)
                            font.family: Icons.monoFont
                            font.pixelSize: 11
                            font.weight: Font.Bold
                            color: themeBridge.onPrimary
                        }
                    }

                    Rectangle {
                        visible: modelData.badge > 0 && !navRail.expanded
                        width: 7; height: 7; radius: 3.5
                        anchors.right: parent.right; anchors.rightMargin: 7
                        anchors.top: parent.top; anchors.topMargin: 7
                        color: modelData.tone === "warn" ? themeBridge.warn : themeBridge.primary
                    }

                    MouseArea {
                        id: nMa
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: navRail.tabSelected(modelData.idx)
                    }
                    M3ToolTip {
                        visible: !navRail.expanded && nMa.containsMouse
                        delay: 320
                        text: modelData.label + " (Ctrl+" + (modelData.idx + 1) + ")"
                    }
                }
            }
        }
    }

    // Bottom Destination: Settings (Tab 3)
    Item {
        id: settingsBtn
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 8; anchors.rightMargin: 8; anchors.bottomMargin: 10
        height: 40
        property bool selected: navRail.currentTab === 3

        M3ElevationShadow {
            visible: settingsBtn.selected
            anchors.fill: settingsActiveBg
            shadowRadius: settingsActiveBg.radius
            blur: 0.58
            blurMax: 16
            verticalOffset: 1.5
            shadowScale: 0.98
            fillColor: settingsActiveBg.color
            lightOpacity: 0.09
            darkOpacity: 0.38
            dualLayer: false
        }

        Rectangle {
            id: settingsActiveBg
            anchors.fill: parent; radius: 10
            color: settingsBtn.selected
                ? (themeBridge.isDark ? "#222733" : "#ffffff")
                : (stMa.containsMouse
                    ? (themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.055) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.045))
                    : Qt.alpha(themeBridge.surfaceHigh, 0.0))
            border.width: settingsBtn.selected ? 1 : 0
            border.color: themeBridge.isDark
                ? Qt.rgba(1, 1, 1, 0.09)
                : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.06)
            Behavior on color { ColorAnimation { duration: 140 } }

            Rectangle {
                visible: settingsBtn.selected
                width: 3; height: 16; radius: 1.5
                anchors.left: parent.left; anchors.leftMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                color: themeBridge.primary
            }
        }

        Text {
            x: 16; anchors.verticalCenter: parent.verticalCenter
            text: Icons.settings; font.family: Icons.iconFont; font.pixelSize: 15
            color: settingsBtn.selected ? themeBridge.primary : themeBridge.onSurfaceVariant
        }
        Text {
            x: 43; width: 112; anchors.verticalCenter: parent.verticalCenter
            opacity: navRail.expanded ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            text: "设置"
            font.family: Icons.uiFont; font.pixelSize: 14
            font.weight: settingsBtn.selected ? Font.DemiBold : Font.Normal
            color: settingsBtn.selected ? themeBridge.onSurface : (stMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
        }
        Rectangle {
            visible: workbench.toolUpdatesCount > 0
            opacity: navRail.expanded ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 120 } }
            anchors.right: parent.right; anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(20, stBadgeTxt.implicitWidth + 10)
            height: 19
            radius: 9.5
            color: themeBridge.primary
            scale: visible ? 1.0 : 0.4
            Behavior on scale { SpringAnimation { spring: 6.0; damping: 0.42 } }
            Text {
                id: stBadgeTxt
                anchors.centerIn: parent
                text: String(workbench.toolUpdatesCount)
                font.family: Icons.monoFont
                font.pixelSize: 11
                font.weight: Font.Bold
                color: themeBridge.onPrimary
            }
        }
        Rectangle {
            visible: workbench.toolUpdatesCount > 0 && !navRail.expanded
            width: 7; height: 7; radius: 3.5
            anchors.right: parent.right; anchors.rightMargin: 7
            anchors.top: parent.top; anchors.topMargin: 7
            color: themeBridge.primary
        }
        MouseArea {
            id: stMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
            onClicked: navRail.tabSelected(3)
        }
        M3ToolTip {
            visible: !navRail.expanded && stMa.containsMouse
            delay: 320
            text: "设置 (Ctrl+4)"
        }
    }

    // Bottom Utility 2: Quick Theme Cycle
    Item {
        id: themeBtn
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: settingsBtn.top
        anchors.leftMargin: 8; anchors.rightMargin: 8; anchors.bottomMargin: 4
        height: 38
        Rectangle {
            anchors.fill: parent; radius: 10
            color: themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.055) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.045)
            opacity: thMa.containsMouse ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 110 } }
        }
        Text {
            x: 16; anchors.verticalCenter: parent.verticalCenter
            text: Icons.contrast; font.family: Icons.iconFont; font.pixelSize: 14; color: themeBridge.onSurfaceVariant
        }
        Text {
            x: 43; width: 124; anchors.verticalCenter: parent.verticalCenter
            opacity: navRail.expanded ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            text: themeBridge.themeNavLabel
            font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurfaceVariant
        }
        MouseArea {
            id: thMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
            onClicked: themeBridge.cycleTheme()
        }
        M3ToolTip {
            visible: thMa.containsMouse
            delay: 420
            text: "点击循环切换：跟随系统 / 浅色 / 深色"
        }
    }

    // Bottom Utility 1: Workspace quick picker
    Item {
        id: wsBtn
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: themeBtn.top
        anchors.leftMargin: 8; anchors.rightMargin: 8; anchors.bottomMargin: 4
        height: 38
        Rectangle {
            anchors.fill: parent; radius: 10
            color: themeBridge.isDark ? Qt.rgba(1, 1, 1, 0.055) : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.045)
            opacity: wsMa.containsMouse ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 110 } }
        }
        Text {
            x: 16; anchors.verticalCenter: parent.verticalCenter
            text: Icons.folder; font.family: Icons.iconFont; font.pixelSize: 14; color: themeBridge.onSurfaceVariant
        }
        Text {
            x: 43; width: 124; anchors.verticalCenter: parent.verticalCenter
            opacity: navRail.expanded ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            elide: Text.ElideRight
            text: workbench.workspaceShortName
            font.family: Icons.uiFont; font.pixelSize: 13; color: themeBridge.onSurfaceVariant
        }
        MouseArea {
            id: wsMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
            onClicked: workbench.pickWorkspaceDir()
        }
        M3ToolTip {
            visible: wsMa.containsMouse
            delay: 420
            text: "当前工作区：" + workbench.workspaceDir + "\n点击切换目录"
        }
    }

    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: wsBtn.top
        anchors.leftMargin: 16; anchors.rightMargin: 16; anchors.bottomMargin: 8
        height: 1
        color: themeBridge.outlineVariant
        opacity: 0.55
    }
}
