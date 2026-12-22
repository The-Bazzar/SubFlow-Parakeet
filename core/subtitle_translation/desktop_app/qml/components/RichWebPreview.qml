import QtQuick
import QtWebEngine

Item {
    id: root
    property color surfaceBg: themeBridge.surfaceContainer
    readonly property real uiScale: Math.max(0.5, themeBridge.uiZoom)
    property bool _shellReady: false
    property bool _shellLoading: false
    property bool _needsPatchAfterLoad: false
    property var _queuedPayload: null
    property bool _queuedReset: false
    clip: true

    function setPayload(payload, resetScroll) {
        if (!payload || !payload.full_html) return
        if (!_shellReady) {
            if (!_shellLoading) {
                _shellLoading = true
                _needsPatchAfterLoad = false
                _queuedPayload = null
                wv.loadHtml(String(payload.full_html), "file:///")
            } else {
                _queuedPayload = payload
                _queuedReset = !!resetScroll
                _needsPatchAfterLoad = true
            }
            return
        }
        var body = String(payload.body_html || "")
        var toc = payload.toc || []
        var vars = payload.css_vars || ({})
        var dark = !!payload.is_dark
        wv.runJavaScript(
            "if(window.__subflowApplyTheme)window.__subflowApplyTheme(" + JSON.stringify(vars) + "," + (dark ? "true" : "false") + ");" +
            "if(window.__subflowPatch)window.__subflowPatch(" + JSON.stringify(body) + "," + JSON.stringify(toc) + "," + (resetScroll ? "true" : "false") + ");"
        )
    }

    function applyTheme(cssVars, isDark) {
        if (!_shellReady) return
        wv.runJavaScript(
            "if(window.__subflowApplyTheme)window.__subflowApplyTheme(" + JSON.stringify(cssVars || ({})) + "," + (isDark ? "true" : "false") + ");"
        )
    }

    function scrollToRatio(ratio) {
        if (!_shellReady) return
        var clamped = Math.max(0.0, Math.min(1.0, Number(ratio) || 0.0))
        wv.runJavaScript("if(window.__subflowSetScrollRatio)window.__subflowSetScrollRatio(" + clamped.toFixed(4) + ");")
    }

    // Counter-scale parent zoomRoot.scale so Chromium blits 1:1 physical pixels
    // and renders native DirectWrite vector glyphs via zoomFactor (zero bitmap blur).
    WebEngineView {
        id: wv
        x: 0; y: 0
        width: Math.max(1, Math.round(root.width * root.uiScale))
        height: Math.max(1, Math.round(root.height * root.uiScale))
        transformOrigin: Item.TopLeft
        scale: 1.0 / root.uiScale
        backgroundColor: root.surfaceBg
        zoomFactor: Math.max(0.75, Math.min(1.5, root.uiScale))
        settings.localContentCanAccessRemoteUrls: false
        settings.localContentCanAccessFileUrls: false
        settings.javascriptCanOpenWindows: false
        settings.pluginsEnabled: false
        settings.focusOnNavigationEnabled: false

        onLoadingChanged: function(loadRequest) {
            if (loadRequest.status === WebEngineView.LoadSucceededStatus) {
                root._shellReady = true
                root._shellLoading = false
                if (root._needsPatchAfterLoad && root._queuedPayload) {
                    var p = root._queuedPayload
                    var r = root._queuedReset
                    root._queuedPayload = null
                    root._needsPatchAfterLoad = false
                    root.setPayload(p, r)
                }
            } else if (loadRequest.status === WebEngineView.LoadFailedStatus) {
                root._shellLoading = false
            }
        }

        onNavigationRequested: function(request) {
            var u = String(request.url || "")
            if (u.indexOf("subflow://") === 0 || u.indexOf("http://") === 0 || u.indexOf("https://") === 0 || u.indexOf("mailto:") === 0) {
                request.reject()
                workbench.handleRichPreviewUrl(u)
                return
            }
            if (u === "file:///" || u === "about:blank" || u.indexOf("data:") === 0) {
                request.accept()
                return
            }
            request.reject()
        }

        onNewWindowRequested: function(request) {
            var u = String(request.requestedUrl || "")
            if (u) workbench.handleRichPreviewUrl(u)
        }
    }

    Text {
        visible: !root._shellReady
        anchors.centerIn: parent
        text: "正在渲染富文本视图…"
        font.family: Icons.uiFont
        font.pixelSize: 13
        color: themeBridge.onSurfaceVariant
    }
}
