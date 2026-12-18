import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"
import "pages"

ApplicationWindow {
    id: win
    title: workbench.windowTitle
    minimumWidth: 860
    minimumHeight: 580
    width: 1360
    height: 860
    visible: false
    color: themeBridge.surface
    Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }

    onActiveChanged: workbench.setWindowActive(win.active)

    property int currentTab: 0
    property int animDir: 1
    property bool navExpanded: true
    property bool userNavExpanded: true
    property bool navAutoCollapsed: false
    property bool navAnimating: navWidthAnim.running
    property real navCurrentWidth: navRail.width
    property bool forceQuit: false
    property bool trayAvailable: false
    property string pendingSettingsSection: "env"

    function syncResponsiveNav(instant) {
        var effW = zoomRoot.width
        if (effW <= 1) return
        if (effW < 1020 && !win.navAutoCollapsed) {
            win.navAutoCollapsed = true
            if (instant) {
                win.navExpanded = false
                navWidthAnim.stop()
                navRail.width = 64
            } else {
                win.navExpanded = false
            }
        } else if (effW >= 1080 && win.navAutoCollapsed) {
            win.navAutoCollapsed = false
            win.navExpanded = win.userNavExpanded
        }
    }

    function triggerZoomIn() {
        var prev = themeBridge.uiZoomPercent
        var next = themeBridge.zoomIn()
        toastHost.showToast(next === prev ? "已达到最大缩放 " + next + "%" : "界面缩放：" + next + "%（Ctrl+0 恢复默认）", "info")
    }

    function triggerZoomOut() {
        var prev = themeBridge.uiZoomPercent
        var next = themeBridge.zoomOut()
        toastHost.showToast(next === prev ? "已达到最小缩放 " + next + "%" : "界面缩放：" + next + "%（Ctrl+0 恢复默认）", "info")
    }

    function triggerZoomReset() {
        var next = themeBridge.resetZoom()
        toastHost.showToast("界面缩放已恢复默认 " + next + "%", "info")
    }

    signal requestHideToTray()

    function switchTab(idx) {
        if (idx < 0 || idx > 3) return
        if (idx === 1 && !monitorLoader.active) { monitorLoader.asynchronous = false; monitorLoader.active = true }
        if (idx === 2 && !modulesLoader.active) { modulesLoader.asynchronous = false; modulesLoader.active = true }
        if (idx === 3 && !rackLoader.active) { rackLoader.asynchronous = false; rackLoader.active = true }
        if (currentTab === idx) return
        animDir = idx > currentTab ? 1 : -1
        currentTab = idx
        Qt.callLater(function() { pageEnterAnim.restart() })
    }

    function openSettingsSection(sec) {
        pendingSettingsSection = sec
        switchTab(3)
        if (rackLoader.item && rackLoader.item.selectSection) {
            rackLoader.item.selectSection(sec)
        }
    }

    function performForceQuit() {
        forceQuit = true
        win.close()
    }

    function bringToFront() {
        if (win.visibility === Window.Minimized) {
            win.showNormal()
        } else {
            win.show()
        }
        win.raise()
        win.requestActivate()
    }

    Component.onCompleted: {
        Icons.uiFont = themeBridge.uiFont
        Icons.monoFont = themeBridge.monoFont
        Icons.useFluent = themeBridge.useFluentIcons
        var r = workbench.initialWindowRect()
        win.x = r.x
        win.y = r.y
        win.width = r.width
        win.height = r.height
        if (r.maximized) {
            win.showMaximized()
        } else {
            win.show()
        }
        win.syncResponsiveNav(true)
        themeBridge.syncWindowDisplay()
        prewarmTimer.start()
    }

    onScreenChanged: themeBridge.syncWindowDisplay()

    // Staggered asynchronous background page pre-warming (0ms freeze when user clicks tabs!)
    property int prewarmStep: 0
    Timer {
        id: prewarmTimer
        interval: 380
        repeat: true
        onTriggered: {
            if (win.navAnimating) return
            if (win.prewarmStep === 0) {
                if (!monitorLoader.active) { monitorLoader.asynchronous = true; monitorLoader.active = true }
            } else if (win.prewarmStep === 1) {
                if (!modulesLoader.active) { modulesLoader.asynchronous = true; modulesLoader.active = true }
            } else if (win.prewarmStep === 2) {
                if (!rackLoader.active) { rackLoader.asynchronous = true; rackLoader.active = true }
            } else {
                stop()
                return
            }
            win.prewarmStep++
        }
    }

    onClosing: function(closeEvent) {
        if (!forceQuit && workbench.minimizeToTray && trayAvailable) {
            closeEvent.accepted = false
            win.hide()
            win.requestHideToTray()
            return
        }
        if (!forceQuit && workbench.hasRunningJob()) {
            closeEvent.accepted = false
            quitConfirmDialog.open()
            return
        }
        workbench.saveWindowState(win.x, win.y, win.width, win.height, win.visibility === Window.Maximized)
        workbench.shutdownAndQuit()
    }

    Connections {
        target: themeBridge
        function onFontsChanged() {
            Icons.uiFont = themeBridge.uiFont
            Icons.monoFont = themeBridge.monoFont
        }
    }

    Connections {
        target: workbench
        function onToastEmitted(msg, tone) { toastHost.showToast(msg, tone) }
        function onNavigateRequested(idx) { win.switchTab(idx) }
        function onNavigateSettingsSection(sec) { win.openSettingsSection(sec) }
        function onWindowResetRequested(r) {
            themeBridge.resetZoom()
            if (win.visibility === Window.Maximized) {
                win.showNormal()
            }
            if (r && r.width && r.height) {
                win.x = r.x
                win.y = r.y
                win.width = r.width
                win.height = r.height
            }
            win.syncResponsiveNav(true)
            themeBridge.syncWindowDisplay()
        }
    }

    // Global Keyboard Shortcuts
    Shortcut { sequence: "Ctrl+1"; onActivated: win.switchTab(0) }
    Shortcut { sequence: "Ctrl+2"; onActivated: win.switchTab(1) }
    Shortcut { sequence: "Ctrl+3"; onActivated: win.switchTab(2) }
    Shortcut { sequence: "Ctrl+4"; onActivated: win.switchTab(3) }
    Shortcut {
        sequence: "Ctrl+S"
        onActivated: {
            if (currentTab === 1 && monitorLoader.item && monitorLoader.item.triggerSave)
                monitorLoader.item.triggerSave()
            else if (currentTab === 3 && rackLoader.item && rackLoader.item.triggerSave)
                rackLoader.item.triggerSave()
        }
    }
    Shortcut {
        sequence: "Ctrl+F"
        onActivated: {
            if (currentTab === 0 && deckPage.focusSearch) deckPage.focusSearch()
            else if (currentTab === 1 && monitorLoader.item && monitorLoader.item.focusSearch) monitorLoader.item.focusSearch()
            else if (currentTab === 3 && rackLoader.item && rackLoader.item.focusSearch) rackLoader.item.focusSearch()
        }
    }
    Shortcut {
        sequence: "Ctrl+Z"
        onActivated: {
            if (currentTab === 1 && subtitleModel.canUndo) subtitleModel.undo()
        }
    }
    Shortcut {
        sequence: "Ctrl+Y"
        onActivated: {
            if (currentTab === 1 && subtitleModel.canRedo) subtitleModel.redo()
        }
    }
    Shortcut {
        sequence: "Ctrl+H"
        onActivated: {
            if (currentTab === 1 && monitorLoader.item && monitorLoader.item.toggleReplace)
                monitorLoader.item.toggleReplace()
        }
    }
    Shortcut { sequence: "Ctrl+="; onActivated: win.triggerZoomIn() }
    Shortcut { sequence: "Ctrl++"; onActivated: win.triggerZoomIn() }
    Shortcut { sequence: "Ctrl+-"; onActivated: win.triggerZoomOut() }
    Shortcut { sequence: "Ctrl+0"; onActivated: win.triggerZoomReset() }
    Shortcut { sequence: "Ctrl+/"; onActivated: shortcutsDialog.visible ? shortcutsDialog.close() : shortcutsDialog.open() }
    Shortcut { sequence: "F1"; onActivated: shortcutsDialog.visible ? shortcutsDialog.close() : shortcutsDialog.open() }

    // Global 165Hz Vector Zoom Surface (CurveTextRendering stays 100% razor-sharp at 75%-150%)
    Item {
        id: zoomRoot
        x: 0
        y: 0
        width: win.width / Math.max(0.5, themeBridge.uiZoom)
        height: win.height / Math.max(0.5, themeBridge.uiZoom)
        transformOrigin: Item.TopLeft
        scale: themeBridge.uiZoom
        onWidthChanged: win.syncResponsiveNav(false)

        // ── LEFT M3 NAVIGATION RAIL (PURE 165Hz GPU WIDTH SLIDE, ZERO INTERNAL LAYOUT THRASH) ──
        Rectangle {
            id: navRail
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: 196
            color: themeBridge.surface
            clip: true
            Behavior on color { ColorAnimation { duration: 180 } }

            NumberAnimation {
                id: navWidthAnim
                target: navRail
                property: "width"
                duration: 215
                easing.type: Easing.OutQuint
            }

            Connections {
                target: win
                function onNavExpandedChanged() {
                    navWidthAnim.stop()
                    navWidthAnim.from = navRail.width
                    navWidthAnim.to = win.navExpanded ? 196 : 64
                    navWidthAnim.start()
                }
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
                        onClicked: {
                            win.navExpanded = !win.navExpanded
                            win.userNavExpanded = win.navExpanded
                            win.navAutoCollapsed = false
                        }
                    }
                    M3ToolTip {
                        visible: hamMa.containsMouse
                        delay: 420
                        text: win.navExpanded ? "收起导航栏" : "展开导航栏"
                    }
                }

                Row {
                    x: 50
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    opacity: win.navExpanded ? 1.0 : 0.0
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

                // Soft floating micro-shadow behind active sidebar pill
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

                // Crisp 165Hz OutQuint elevated active nav pill (for tabs 0, 1, 2)
                Rectangle {
                    id: topActivePill
                    visible: win.currentTab < 3
                    x: 0
                    width: parent.width
                    height: 40
                    radius: 10
                    y: Math.min(2, win.currentTab) * 44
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
                            property bool selected: win.currentTab === modelData.idx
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
                                opacity: win.navExpanded ? 1.0 : 0.0
                                Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                text: modelData.label
                                font.family: Icons.uiFont
                                font.pixelSize: 14
                                font.weight: navItem.selected ? Font.DemiBold : Font.Normal
                                color: navItem.selected ? themeBridge.onSurface : (nMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
                                Behavior on color { ColorAnimation { duration: 140 } }
                            }

                            // Smart zero-hiding count badge (full pill when expanded)
                            Rectangle {
                                visible: modelData.badge > 0
                                opacity: win.navExpanded ? 1.0 : 0.0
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

                            // Compact corner dot when collapsed
                            Rectangle {
                                visible: modelData.badge > 0 && !win.navExpanded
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
                                onClicked: win.switchTab(modelData.idx)
                            }
                            M3ToolTip {
                                visible: !win.navExpanded && nMa.containsMouse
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
                property bool selected: win.currentTab === 3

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
                    opacity: win.navExpanded ? 1.0 : 0.0
                    Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                    text: "设置"
                    font.family: Icons.uiFont; font.pixelSize: 14
                    font.weight: settingsBtn.selected ? Font.DemiBold : Font.Normal
                    color: settingsBtn.selected ? themeBridge.onSurface : (stMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
                }
                Rectangle {
                    visible: workbench.toolUpdatesCount > 0
                    opacity: win.navExpanded ? 1.0 : 0.0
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
                    visible: workbench.toolUpdatesCount > 0 && !win.navExpanded
                    width: 7; height: 7; radius: 3.5
                    anchors.right: parent.right; anchors.rightMargin: 7
                    anchors.top: parent.top; anchors.topMargin: 7
                    color: themeBridge.primary
                }
                MouseArea {
                    id: stMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: win.switchTab(3)
                }
                M3ToolTip {
                    visible: !win.navExpanded && stMa.containsMouse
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
                    opacity: win.navExpanded ? 1.0 : 0.0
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
                    opacity: win.navExpanded ? 1.0 : 0.0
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

            // Subtle separator above bottom utility items
            Rectangle {
                anchors.left: parent.left; anchors.right: parent.right
                anchors.bottom: wsBtn.top
                anchors.leftMargin: 16; anchors.rightMargin: 16; anchors.bottomMargin: 8
                height: 1
                color: themeBridge.outlineVariant
                opacity: 0.55
            }
        }

        // ── RIGHT MAIN CONTENT + 28px HARDWARE TELEMETRY STRIP ──
        Item {
            id: rightPane
            anchors.left: navRail.right
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom

            // Rounded M3 Elevated Content Canvas
            Rectangle {
                id: contentShell
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: bottomStrip.top
                color: themeBridge.surfaceLow
                clip: true
                Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }

                // Crisp left & top hairline separator
                Rectangle { anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom; width: 1; color: themeBridge.outlineVariant; opacity: 0.65 }
                Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; height: 1; color: themeBridge.outlineVariant; opacity: 0.65 }

                // 165Hz GPU Directional Page Transition Host (zero CurveTextRendering opacity rebuild)
                Item {
                    id: pageStage
                    anchors.fill: parent
                    anchors.leftMargin: 1
                    anchors.topMargin: 1

                    property real veilOpacity: 0.0
                    property real animOffset: 0

                    ParallelAnimation {
                        id: pageEnterAnim
                        NumberAnimation { target: pageStage; property: "veilOpacity"; from: 0.62; to: 0.0; duration: 135; easing.type: Easing.OutCubic }
                        NumberAnimation { target: pageStage; property: "animOffset"; from: win.animDir * 14; to: 0; duration: 215; easing.type: Easing.OutQuint }
                    }

                    Rectangle {
                        z: 10
                        anchors.fill: parent
                        color: themeBridge.surfaceLow
                        opacity: pageStage.veilOpacity
                        visible: opacity > 0.005
                    }

                    Item {
                        anchors.fill: parent
                        y: pageStage.animOffset

                        DeckPage {
                            id: deckPage
                            visible: win.currentTab === 0
                            width: 1160; height: 800
                            Binding on width { when: deckPage.visible; value: pageStage.width; restoreMode: Binding.RestoreNone }
                            Binding on height { when: deckPage.visible; value: pageStage.height; restoreMode: Binding.RestoreNone }
                        }

                        Loader {
                            id: monitorLoader
                            active: false
                            visible: win.currentTab === 1
                            width: 1160; height: 800
                            Binding on width { when: monitorLoader.visible; value: pageStage.width; restoreMode: Binding.RestoreNone }
                            Binding on height { when: monitorLoader.visible; value: pageStage.height; restoreMode: Binding.RestoreNone }
                            source: "pages/MonitorPage.qml"
                        }

                        Loader {
                            id: modulesLoader
                            active: false
                            visible: win.currentTab === 2
                            width: 1160; height: 800
                            Binding on width { when: modulesLoader.visible; value: pageStage.width; restoreMode: Binding.RestoreNone }
                            Binding on height { when: modulesLoader.visible; value: pageStage.height; restoreMode: Binding.RestoreNone }
                            source: "pages/ModulesPage.qml"
                        }

                        Loader {
                            id: rackLoader
                            active: false
                            visible: win.currentTab === 3
                            width: 1160; height: 800
                            Binding on width { when: rackLoader.visible; value: pageStage.width; restoreMode: Binding.RestoreNone }
                            Binding on height { when: rackLoader.visible; value: pageStage.height; restoreMode: Binding.RestoreNone }
                            source: "pages/RackPage.qml"
                            onLoaded: {
                                if (item && item.selectSection) {
                                    item.selectSection(win.pendingSettingsSection)
                                }
                            }
                        }
                    }
                }
            }

            // 28px Hardware Telemetry & Queue Micro-Bar
            Rectangle {
                id: bottomStrip
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 28
                color: themeBridge.surface
                Behavior on color { ColorAnimation { duration: 180 } }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.7
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    spacing: bottomStrip.width < 840 ? 8 : 12

                    Repeater {
                        model: ["parakeet", "mfa", "harness", "gpu"]
                        delegate: Item {
                            required property string modelData
                            required property int index
                            property var info: workbench.healthInfo[modelData] || ({ "short": modelData, "dot": "neutral" })
                            visible: index < 2 || bottomStrip.width >= 760
                            implicitWidth: dotRow.implicitWidth + 4
                            implicitHeight: 22

                            RowLayout {
                                id: dotRow
                                anchors.centerIn: parent
                                spacing: 5

                                Rectangle {
                                    width: 7; height: 7; radius: 3.5
                                    color: {
                                        var d = info.dot || "neutral"
                                        if (d === "ok") return themeBridge.ok
                                        if (d === "warn") return themeBridge.warn
                                        if (d === "danger") return themeBridge.danger
                                        return themeBridge.onSurfaceVariant
                                    }
                                    Behavior on color { ColorAnimation { duration: 200 } }
                                }

                                Text {
                                    text: info.short || modelData
                                    Layout.maximumWidth: 108
                                    elide: Text.ElideRight
                                    font.family: Icons.uiFont
                                    font.pixelSize: 12
                                    color: dotMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                                    Behavior on color { ColorAnimation { duration: 120 } }
                                }
                            }

                            MouseArea {
                                id: dotMa
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: win.openSettingsSection("env")
                            }
                        }
                    }

                    Item { Layout.fillWidth: true; Layout.minimumWidth: 4 }

                    // Clickable active job telemetry pill (jumps to Deck)
                    Item {
                        Layout.preferredHeight: 20
                        Layout.preferredWidth: Math.min(bottomStrip.width < 880 ? 150 : 216, activeJobTxt.implicitWidth + 12)
                        Layout.maximumWidth: bottomStrip.width < 880 ? 150 : 216
                        clip: true
                        Rectangle {
                            anchors.fill: parent
                            radius: 5
                            color: workbench.hasActiveJob
                                ? Qt.alpha(themeBridge.primaryContainer, jobStripMa.containsMouse ? 0.95 : 0.65)
                                : themeBridge.surfaceHigh
                            opacity: (workbench.hasActiveJob || jobStripMa.containsMouse) ? 1.0 : 0.0
                            Behavior on opacity { NumberAnimation { duration: 110 } }
                            Behavior on color { ColorAnimation { duration: 120 } }
                        }
                        Text {
                            id: activeJobTxt
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.left: parent.left; anchors.right: parent.right
                            anchors.leftMargin: 6; anchors.rightMargin: 6
                            text: workbench.activeJobSummary
                            elide: Text.ElideRight
                            font.family: Icons.uiFont
                            font.pixelSize: 12
                            font.weight: workbench.hasActiveJob ? Font.DemiBold : Font.Normal
                            color: workbench.hasActiveJob ? themeBridge.primary : (jobStripMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
                        }
                        MouseArea {
                            id: jobStripMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: win.switchTab(0)
                        }
                        M3ToolTip {
                            visible: jobStripMa.containsMouse
                            delay: 420
                            text: workbench.hasActiveJob
                                ? (workbench.activeJobSummary + "\n点击跳转至「开始制作」查看各环节进度")
                                : "当前无运行中任务 · 点击回到「开始制作」"
                        }
                    }

                    Rectangle {
                        visible: bottomStrip.width >= 960
                        width: 1; height: 12; color: themeBridge.outlineVariant
                    }

                    // Clickable workspace indicator (opens Explorer)
                    Item {
                        visible: bottomStrip.width >= 960
                        Layout.preferredHeight: 20
                        Layout.preferredWidth: Math.min(bottomStrip.width < 1120 ? 140 : 196, wsStripTxt.implicitWidth + 10)
                        Layout.maximumWidth: bottomStrip.width < 1120 ? 140 : 196
                        clip: true
                        Rectangle {
                            anchors.fill: parent
                            radius: 5
                            color: themeBridge.surfaceHigh
                            opacity: wsStripMa.containsMouse ? 1.0 : 0.0
                            Behavior on opacity { NumberAnimation { duration: 110 } }
                        }
                        Text {
                            id: wsStripTxt
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.left: parent.left; anchors.right: parent.right
                            anchors.leftMargin: 5; anchors.rightMargin: 5
                            text: "工作区：" + workbench.workspaceDir
                            elide: Text.ElideMiddle
                            font.family: Icons.uiFont
                            font.pixelSize: 12
                            color: wsStripMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                            Behavior on color { ColorAnimation { duration: 110 } }
                        }
                        MouseArea {
                            id: wsStripMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: workbench.openPathInExplorer(workbench.workspaceDir)
                        }
                        M3ToolTip {
                            visible: wsStripMa.containsMouse
                            delay: 420
                            text: "在资源管理器中打开工作区\n" + workbench.workspaceDir
                        }
                    }

                    Rectangle { width: 1; height: 12; color: themeBridge.outlineVariant }

                    // Compact keyboard shortcuts trigger (?)
                    Item {
                        Layout.preferredWidth: 20; Layout.preferredHeight: 20
                        Rectangle {
                            anchors.fill: parent; radius: 5
                            color: themeBridge.surfaceHigh
                            opacity: keyHelpMa.containsMouse ? 1.0 : 0.0
                            Behavior on opacity { NumberAnimation { duration: 110 } }
                        }
                        Text {
                            anchors.centerIn: parent
                            text: "?"
                            font.family: Icons.monoFont
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                            color: keyHelpMa.containsMouse ? themeBridge.primary : themeBridge.onSurfaceVariant
                            Behavior on color { ColorAnimation { duration: 110 } }
                        }
                        MouseArea {
                            id: keyHelpMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: shortcutsDialog.open()
                        }
                        M3ToolTip {
                            visible: keyHelpMa.containsMouse
                            delay: 380
                            text: "键盘快捷键一览 (Ctrl+/)"
                        }
                    }

                    // Compact inline UI Zoom control (- 100% +)
                    Rectangle {
                        id: zoomPill
                        implicitHeight: 20
                        implicitWidth: zoomPillRow.implicitWidth + 4
                        radius: 6
                        color: themeBridge.uiZoomPercent !== 100
                            ? Qt.alpha(themeBridge.primaryContainer, 0.72)
                            : (zoomPillHover.hovered ? themeBridge.surfaceHigh : Qt.alpha(themeBridge.surfaceHigh, 0.0))
                        border.width: themeBridge.uiZoomPercent !== 100 ? 1 : 0
                        border.color: Qt.alpha(themeBridge.primary, 0.35)
                        Behavior on color { ColorAnimation { duration: 120 } }

                        HoverHandler { id: zoomPillHover }

                        Row {
                            id: zoomPillRow
                            anchors.centerIn: parent
                            spacing: 1

                            Item {
                                width: 18; height: 18
                                opacity: themeBridge.canZoomOut ? 1.0 : 0.35
                                Rectangle {
                                    anchors.fill: parent; radius: 5
                                    color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                                    opacity: zOutMa.pressed ? 0.14 : (zOutMa.containsMouse && themeBridge.canZoomOut ? 0.08 : 0.0)
                                }
                                Text {
                                    anchors.centerIn: parent
                                    text: "−"
                                    font.family: Icons.monoFont; font.pixelSize: 12; font.weight: Font.Medium
                                    color: zOutMa.containsMouse && themeBridge.canZoomOut ? themeBridge.primary : themeBridge.onSurfaceVariant
                                }
                                MouseArea {
                                    id: zOutMa; anchors.fill: parent; hoverEnabled: true
                                    enabled: themeBridge.canZoomOut
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: themeBridge.zoomOut()
                                }
                                M3ToolTip { visible: zOutMa.containsMouse; delay: 420; text: "缩小界面（Ctrl + -）" }
                            }

                            Item {
                                width: Math.max(38, zPctTxt.implicitWidth + 8); height: 18
                                Rectangle {
                                    anchors.fill: parent; radius: 5
                                    color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                                    opacity: zResetMa.pressed ? 0.14 : (zResetMa.containsMouse ? 0.08 : 0.0)
                                }
                                Text {
                                    id: zPctTxt
                                    anchors.centerIn: parent
                                    text: themeBridge.uiZoomPercent + "%"
                                    font.family: Icons.monoFont
                                    font.pixelSize: 11
                                    font.weight: themeBridge.uiZoomPercent !== 100 ? Font.DemiBold : Font.Normal
                                    color: themeBridge.uiZoomPercent !== 100 ? themeBridge.primary : themeBridge.onSurfaceVariant
                                }
                                MouseArea {
                                    id: zResetMa; anchors.fill: parent; hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        if (themeBridge.uiZoomPercent !== 100) {
                                            win.triggerZoomReset()
                                        } else {
                                            win.openSettingsSection("appearance")
                                        }
                                    }
                                }
                                M3ToolTip {
                                    visible: zResetMa.containsMouse
                                    delay: 420
                                    text: themeBridge.uiZoomPercent !== 100
                                        ? "当前缩放 " + themeBridge.uiZoomPercent + "% · 点击恢复默认 100%（Ctrl+0）"
                                        : "界面缩放 100% · 点击打开外观缩放设置\n快捷键：Ctrl++ 放大 / Ctrl+- 缩小 / Ctrl+0 复位"
                                }
                            }

                            Item {
                                width: 18; height: 18
                                opacity: themeBridge.canZoomIn ? 1.0 : 0.35
                                Rectangle {
                                    anchors.fill: parent; radius: 5
                                    color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                                    opacity: zInMa.pressed ? 0.14 : (zInMa.containsMouse && themeBridge.canZoomIn ? 0.08 : 0.0)
                                }
                                Text {
                                    anchors.centerIn: parent
                                    text: "+"
                                    font.family: Icons.monoFont; font.pixelSize: 12; font.weight: Font.Medium
                                    color: zInMa.containsMouse && themeBridge.canZoomIn ? themeBridge.primary : themeBridge.onSurfaceVariant
                                }
                                MouseArea {
                                    id: zInMa; anchors.fill: parent; hoverEnabled: true
                                    enabled: themeBridge.canZoomIn
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: themeBridge.zoomIn()
                                }
                                M3ToolTip { visible: zInMa.containsMouse; delay: 420; text: "放大界面（Ctrl + =）" }
                            }
                        }
                    }
                }
            }
        }

        // Window-wide Drag-and-Drop Host (works across every tab cleanly)
        DropArea {
            id: globalDropArea
            anchors.fill: parent
            z: 940
            onDropped: function(drop) {
                if (drop.hasUrls) {
                    var arr = []
                    for (var i = 0; i < drop.urls.length; ++i) arr.push(String(drop.urls[i]))
                    if (arr.length > 0) {
                        win.switchTab(0)
                        workbench.handleDroppedPaths(arr)
                    }
                }
            }
        }

        // Frosted Global Drag Overlay Veil
        Rectangle {
            id: globalDropVeil
            z: 950
            anchors.fill: parent
            color: themeBridge.isDark ? Qt.rgba(17 / 255, 19 / 255, 22 / 255, 0.72) : Qt.rgba(248 / 255, 249 / 255, 251 / 255, 0.78)
            opacity: globalDropArea.containsDrag ? 1.0 : 0.0
            visible: opacity > 0.01
            Behavior on opacity { NumberAnimation { duration: 145; easing.type: Easing.OutCubic } }

            Rectangle {
                anchors.centerIn: parent
                width: Math.min(420, parent.width - 64)
                height: 148
                radius: 18
                color: themeBridge.isDark ? "#232833" : "#ffffff"
                border.width: 2
                border.color: themeBridge.primary
                scale: globalDropArea.containsDrag ? 1.0 : 0.94
                Behavior on scale { NumberAnimation { duration: 185; easing.type: Easing.OutQuint } }

                ColumnLayout {
                    anchors.centerIn: parent
                    spacing: 10
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        width: 44; height: 44; radius: 12
                        color: themeBridge.primaryContainer
                        Text {
                            anchors.centerIn: parent
                            text: Icons.download
                            font.family: Icons.iconFont; font.pixelSize: 18
                            color: themeBridge.primary
                        }
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "松手导入至「开始制作」"
                        font.family: Icons.uiFont; font.pixelSize: 16; font.weight: Font.DemiBold
                        color: themeBridge.onSurface
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "支持本地视频（单/多选）、听录 JSON 与双语 ASS"
                        font.family: Icons.uiFont; font.pixelSize: 12
                        color: themeBridge.onSurfaceVariant
                    }
                }
            }
        }

        // Floating GPU-Animated Toast Banner (scales cleanly with zoomRoot)
        M3ToastHost { id: toastHost }
    }

    // Keyboard Shortcuts Cheat-Sheet Modal (Ctrl+/ or F1)
    Popup {
        id: shortcutsDialog
        objectName: "shortcutsDialog"
        property real animScale: 1.0
        anchors.centerIn: Overlay.overlay
        width: Math.min(500, Math.max(360, win.width - 48))
        modal: true
        focus: true
        padding: 22
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        transformOrigin: Item.Center
        scale: themeBridge.uiZoom * animScale

        Overlay.modal: Rectangle {
            color: themeBridge.isDark ? Qt.rgba(0, 0, 0, 0.56) : Qt.rgba(0.06, 0.09, 0.16, 0.28)
            Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        }

        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 175; easing.type: Easing.OutCubic }
                NumberAnimation { target: shortcutsDialog; property: "animScale"; from: 0.94; to: 1.0; duration: 225; easing.type: Easing.OutQuint }
            }
        }
        exit: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 130; easing.type: Easing.OutCubic }
                NumberAnimation { target: shortcutsDialog; property: "animScale"; from: 1.0; to: 0.96; duration: 130; easing.type: Easing.OutCubic }
            }
        }

        background: Item {
            M3ElevationShadow {
                anchors.fill: scCard
                shadowRadius: scCard.radius
                blur: 0.92
                blurMax: 64
                verticalOffset: 14
                shadowScale: 0.985
                fillColor: scCard.color
                lightOpacity: 0.20
                darkOpacity: 0.68
            }

            Rectangle {
                id: scCard
                anchors.fill: parent
                radius: 16
                color: themeBridge.isDark ? "#252a34" : "#ffffff"
                border.width: 1
                border.color: themeBridge.isDark
                    ? Qt.rgba(1, 1, 1, 0.11)
                    : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.08)
            }
        }

        contentItem: ColumnLayout {
            spacing: 14

            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: "键盘快捷键"
                    font.family: Icons.uiFont; font.pixelSize: 16; font.weight: Font.DemiBold
                    color: themeBridge.onSurface
                }
                M3Button {
                    iconGlyph: Icons.close; variant: "subtle"; buttonHeight: 28
                    onClicked: shortcutsDialog.close()
                }
            }

            Column {
                Layout.fillWidth: true
                spacing: 4

                Repeater {
                    model: [
                        { keys: "Ctrl + 1 ~ 4", desc: "切换 开始制作 / 审校 / 工具箱 / 设置" },
                        { keys: "Ctrl + S", desc: "保存当前字幕或配置" },
                        { keys: "Ctrl + F", desc: "聚焦当前页搜索框" },
                        { keys: "Ctrl + H", desc: "字幕审校查找与批量替换" },
                        { keys: "Ctrl + Z / Y", desc: "撤销 / 重做字幕编辑" },
                        { keys: "Ctrl + = / - / 0", desc: "放大 / 缩小 / 复位 100% 缩放" },
                        { keys: "Tab / 方向键", desc: "键盘导航控件与下拉选项" },
                        { keys: "Ctrl + / · F1", desc: "打开或关闭此快捷键面板" }
                    ]
                    delegate: Item {
                        required property var modelData
                        required property int index
                        width: parent.width
                        height: 34

                        RowLayout {
                            anchors.fill: parent
                            spacing: 16

                            Text {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                text: modelData.desc
                                font.family: Icons.uiFont; font.pixelSize: 13
                                color: themeBridge.onSurface
                            }

                            Rectangle {
                                Layout.preferredWidth: kTxt.implicitWidth + 16
                                Layout.preferredHeight: 24
                                radius: 6
                                color: themeBridge.surfaceHigh
                                border.width: 1
                                border.color: themeBridge.outlineVariant
                                Text {
                                    id: kTxt
                                    anchors.centerIn: parent
                                    text: modelData.keys
                                    font.family: Icons.monoFont; font.pixelSize: 11; font.weight: Font.Medium
                                    color: themeBridge.onSurfaceVariant
                                }
                            }
                        }

                        Rectangle {
                            visible: index < 7
                            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                            height: 1; color: themeBridge.outlineVariant; opacity: 0.45
                        }
                    }
                }
            }
        }
    }

    // Running-Job Quit Confirmation Modal
    Popup {
        id: quitConfirmDialog
        property real animScale: 1.0
        anchors.centerIn: Overlay.overlay
        width: 428
        modal: true
        focus: true
        padding: 24
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        transformOrigin: Item.Center
        scale: themeBridge.uiZoom * animScale

        Overlay.modal: Rectangle {
            color: themeBridge.isDark ? Qt.rgba(0, 0, 0, 0.56) : Qt.rgba(0.06, 0.09, 0.16, 0.28)
            Behavior on opacity { NumberAnimation { duration: 190; easing.type: Easing.OutCubic } }
        }

        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 185; easing.type: Easing.OutCubic }
                NumberAnimation { target: quitConfirmDialog; property: "animScale"; from: 0.93; to: 1.0; duration: 240; easing.type: Easing.OutQuint }
            }
        }
        exit: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 145; easing.type: Easing.OutCubic }
                NumberAnimation { target: quitConfirmDialog; property: "animScale"; from: 1.0; to: 0.96; duration: 145; easing.type: Easing.OutCubic }
            }
        }

        background: Item {
            M3ElevationShadow {
                anchors.fill: modalCard
                shadowRadius: modalCard.radius
                blur: 0.92
                blurMax: 64
                verticalOffset: 14
                shadowScale: 0.985
                fillColor: modalCard.color
                lightOpacity: 0.20
                darkOpacity: 0.68
            }

            Rectangle {
                id: modalCard
                anchors.fill: parent
                radius: 16
                color: themeBridge.isDark ? "#252a34" : "#ffffff"
                border.width: 1
                border.color: themeBridge.isDark
                    ? Qt.rgba(1, 1, 1, 0.11)
                    : Qt.rgba(15 / 255, 23 / 255, 42 / 255, 0.08)
            }
        }

        contentItem: ColumnLayout {
            spacing: 16
            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                Rectangle {
                    width: 36; height: 36; radius: 18
                    color: themeBridge.dangerContainer
                    Text {
                        anchors.centerIn: parent
                        text: Icons.warning
                        font.family: Icons.iconFont; font.pixelSize: 15
                        color: themeBridge.danger
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: "确认退出烤肉工作台"
                    font.family: Icons.uiFont; font.pixelSize: 16; font.weight: Font.DemiBold
                    color: themeBridge.onSurface
                }
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap
                lineHeight: 1.4
                text: "当前仍有任务正在运行，退出将立即终止正在运行的任务进程树。确定要关闭吗？"
                font.family: Icons.uiFont; font.pixelSize: 13
                color: themeBridge.onSurfaceVariant
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                M3Button {
                    text: "继续运行"; variant: "outlined"; buttonHeight: 36
                    onClicked: quitConfirmDialog.close()
                }
                M3Button {
                    text: "终止并退出"; variant: "danger"; buttonHeight: 36
                    onClicked: {
                        quitConfirmDialog.close()
                        win.performForceQuit()
                    }
                }
            }
        }
    }
}
