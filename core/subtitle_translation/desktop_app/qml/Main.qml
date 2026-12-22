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
    property bool navAnimating: navRail.animating
    property real navCurrentWidth: navRail.width
    property bool forceQuit: false
    property bool trayAvailable: false
    property string pendingSettingsSection: "env"

    function syncResponsiveNav(instant) {
        var effW = zoomRoot.width
        if (effW <= 1) return
        if (effW < 1020 && !win.navAutoCollapsed) {
            win.navAutoCollapsed = true
            win.navExpanded = false
            if (instant) navRail.snapCollapsed()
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

        // ── LEFT M3 NAVIGATION RAIL ──
        NavRail {
            id: navRail
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            currentTab: win.currentTab
            expanded: win.navExpanded
            onTabSelected: function(idx) { win.switchTab(idx) }
            onToggleExpandedRequested: {
                win.navExpanded = !win.navExpanded
                win.userNavExpanded = win.navExpanded
                win.navAutoCollapsed = false
            }
        }

        // ── RIGHT MAIN CONTENT + 28px HARDWARE TELEMETRY STRIP ──
        Item {
            id: rightPane
            anchors.left: navRail.right
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom

            Rectangle {
                id: contentShell
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: bottomStrip.top
                color: themeBridge.surfaceLow
                clip: true
                Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }

                Rectangle { anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom; width: 1; color: themeBridge.outlineVariant; opacity: 0.65 }
                Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; height: 1; color: themeBridge.outlineVariant; opacity: 0.65 }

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

            StatusTelemetryBar {
                id: bottomStrip
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                onOpenSettingsSectionRequested: function(sec) { win.openSettingsSection(sec) }
                onSwitchTabRequested: function(idx) { win.switchTab(idx) }
                onShortcutsRequested: shortcutsDialog.open()
                onZoomResetRequested: win.triggerZoomReset()
            }
        }

        // Window-wide Drag-and-Drop Host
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

        M3ToastHost { id: toastHost }
    }

    ShortcutsDialog {
        id: shortcutsDialog
        hostWidth: win.width
    }

    QuitConfirmDialog {
        id: quitConfirmDialog
        onConfirmed: win.performForceQuit()
    }
}
