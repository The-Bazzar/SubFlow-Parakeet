import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Column {
    id: root
    spacing: 14

    signal openCookiesEditorRequested()

    property var vals: ({})
    property bool loaded: false

    readonly property var sbCatalog: [
        { key: "sponsor", label: "恰饭赞助" },
        { key: "selfpromo", label: "自我推广" },
        { key: "interaction", label: "点赞催更" },
        { key: "intro", label: "片头过场" },
        { key: "outro", label: "片尾鸣谢" },
        { key: "preview", label: "内容预告" },
        { key: "music_offtopic", label: "非音乐片段" }
    ]

    function ensureLoaded() {
        if (!loaded) reload()
    }

    function reload() {
        vals = workbench.loadDownloadBurnEnv()
        loaded = true
    }

    function setVal(k, v) {
        var copy = Object.assign({}, vals)
        copy[k] = String(v)
        vals = copy
    }

    function isBoolOn(k) {
        var s = String(vals[k] || "0").toLowerCase()
        return s === "1" || s === "true" || s === "yes" || s === "on"
    }

    function hasSbCategory(catKey) {
        var raw = String(vals["YTDLP_SPONSORBLOCK_CATEGORIES"] || "sponsor,selfpromo")
        var parts = raw.split(",")
        for (var i = 0; i < parts.length; ++i) {
            if (parts[i].trim() === catKey) return true
        }
        return false
    }

    function toggleSbCategory(catKey) {
        var raw = String(vals["YTDLP_SPONSORBLOCK_CATEGORIES"] || "")
        var parts = raw.split(",")
        var next = []
        var existed = false
        for (var i = 0; i < parts.length; ++i) {
            var p = parts[i].trim()
            if (!p) continue
            if (p === catKey) existed = true
            else next.push(p)
        }
        if (!existed) next.push(catKey)
        setVal("YTDLP_SPONSORBLOCK_CATEGORIES", next.join(","))
    }

    function saveAll() {
        var keys = [
            "YTDLP_PROXY_ENABLED", "YTDLP_PROXY",
            "YTDLP_COOKIES_MODE", "YTDLP_COOKIES_FILE", "YTDLP_COOKIES_BROWSER",
            "YTDLP_CONCURRENT_FRAGMENTS", "YTDLP_MAX_RESOLUTION", "YTDLP_PREFERRED_VCODEC",
            "YTDLP_JS_RUNTIME", "YTDLP_SPONSORBLOCK_MODE", "YTDLP_SPONSORBLOCK_CATEGORIES",
            "YTDLP_RATE_LIMIT", "YTDLP_EXTRA_ARGS_JSON",
            "BURN_BACKEND", "BURN_OVC", "BURN_OVCOPTS", "BURN_OAC", "BURN_RES", "BURN_EXTRA_ARGS_JSON",
            "PREPARE_VIDEO_ENCODER", "PREPARE_VIDEO_CQ", "PREPARE_AUDIO_CODEC"
        ]
        var out = {}
        for (var i = 0; i < keys.length; ++i) {
            var k = keys[i]
            if (vals[k] !== undefined) out[k] = String(vals[k])
        }
        return workbench.saveDownloadBurnEnv(JSON.stringify(out))
    }

    // ── 1. NETWORK PROXY & CONNECTIVITY ──
    Text { text: "网络代理"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: proxyCol.implicitHeight + 8
        Column {
            id: proxyCol; anchors.left: parent.left; anchors.right: parent.right; y: 4

            M3SettingRow {
                iconGlyph: Icons.globe
                title: "启用网络代理"
                M3Switch {
                    checked: root.isBoolOn("YTDLP_PROXY_ENABLED")
                    onText: "开"; offText: "关"
                    onToggled: function(c) { root.setVal("YTDLP_PROXY_ENABLED", c ? "1" : "0") }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.sync
                title: "代理地址"
                description: "HTTP / SOCKS5"
                showDivider: Boolean(workbench.proxyTestResult && workbench.proxyTestResult.summary)

                M3TextField {
                    Layout.preferredWidth: 240
                    fieldHeight: 34
                    mono: true
                    placeholderText: "http://127.0.0.1:7890"
                    text: String(root.vals["YTDLP_PROXY"] || "")
                    onTextEdited: function(t) { root.setVal("YTDLP_PROXY", t) }
                }

                M3Button {
                    text: workbench.proxyTesting ? "测试中…" : "测一下通不通"
                    variant: "tonal"
                    buttonHeight: 34
                    enabled: !workbench.proxyTesting
                    onClicked: workbench.testProxy(String(root.vals["YTDLP_PROXY"] || ""), root.isBoolOn("YTDLP_PROXY_ENABLED"))
                }
            }

            // Live connectivity result strip
            Item {
                visible: Boolean(workbench.proxyTestResult && workbench.proxyTestResult.summary)
                width: parent.width
                height: visible ? 46 : 0

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    spacing: 10

                    M3Pill {
                        text: workbench.proxyTesting
                            ? "探测中"
                            : (workbench.proxyTestResult.ok ? "连通正常" : (workbench.proxyTestResult.partial ? "部分连通" : "连接失败"))
                        tone: workbench.proxyTesting
                            ? "neutral"
                            : (workbench.proxyTestResult.ok ? "ok" : (workbench.proxyTestResult.partial ? "warn" : "danger"))
                        showDot: true
                    }

                    Text {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        text: String((workbench.proxyTestResult && workbench.proxyTestResult.summary) || "")
                        font.family: Icons.monoFont
                        font.pixelSize: 12
                        color: themeBridge.onSurfaceVariant
                    }
                }
            }
        }
    }

    // ── 2. COOKIES AUTHENTICATION ──
    Text { text: "Cookies 登录认证"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: ckCol.implicitHeight + 8
        Column {
            id: ckCol; anchors.left: parent.left; anchors.right: parent.right; y: 4

            M3SettingRow {
                iconGlyph: Icons.document
                title: "Cookies 来源"
                showDivider: String(root.vals["YTDLP_COOKIES_MODE"] || "auto") !== "none"

                M3SegmentedBar {
                    barHeight: 32
                    currentKey: String(root.vals["YTDLP_COOKIES_MODE"] || "auto")
                    items: [
                        { key: "auto", label: "工作区自动" },
                        { key: "file", label: "指定文件" },
                        { key: "browser", label: "直读浏览器" },
                        { key: "none", label: "关闭" }
                    ]
                    onSelectionChanged: function(k) { root.setVal("YTDLP_COOKIES_MODE", k) }
                }
            }

            M3SettingRow {
                visible: String(root.vals["YTDLP_COOKIES_MODE"] || "auto") === "auto"
                iconGlyph: Icons.edit
                title: "当前工作区 cookies.txt"
                description: String(workbench.workspaceDir || "").replace(/[\\/]+$/, "") + "\\cookies.txt"
                showDivider: false
                M3Button {
                    text: "打开编辑 cookies.txt"
                    variant: "outlined"
                    buttonHeight: 32
                    onClicked: root.openCookiesEditorRequested()
                }
            }

            M3SettingRow {
                visible: String(root.vals["YTDLP_COOKIES_MODE"] || "auto") === "file"
                iconGlyph: Icons.folder
                title: "Cookies 文件路径"
                showDivider: false
                M3TextField {
                    Layout.preferredWidth: 280
                    fieldHeight: 34
                    mono: true
                    placeholderText: "选择或粘贴 cookies.txt 路径…"
                    text: String(root.vals["YTDLP_COOKIES_FILE"] || "")
                    onTextEdited: function(t) { root.setVal("YTDLP_COOKIES_FILE", t) }
                }
                M3Button {
                    iconGlyph: Icons.folder
                    buttonHeight: 34
                    tooltipText: "选择 cookies.txt 文件"
                    onClicked: {
                        var f = workbench.pickFile("选择 cookies.txt", "Cookies 文件 (*.txt);;所有文件 (*.*)", workbench.workspaceDir)
                        if (f) root.setVal("YTDLP_COOKIES_FILE", f)
                    }
                }
            }

            M3SettingRow {
                visible: String(root.vals["YTDLP_COOKIES_MODE"] || "auto") === "browser"
                iconGlyph: Icons.globe
                title: "浏览器登录态"
                description: "Chrome / Edge 运行时可能锁定文件，报错请改用 cookies.txt"
                showDivider: false
                M3ComboBox {
                    Layout.preferredWidth: 190
                    model: [
                        { value: "chrome", label: "Google Chrome" },
                        { value: "edge", label: "Microsoft Edge" },
                        { value: "firefox", label: "Firefox（最稳定）" },
                        { value: "brave", label: "Brave" },
                        { value: "opera", label: "Opera" },
                        { value: "vivaldi", label: "Vivaldi" }
                    ]
                    currentValue: String(root.vals["YTDLP_COOKIES_BROWSER"] || "chrome")
                    onActivated: function(v) { root.setVal("YTDLP_COOKIES_BROWSER", v) }
                }
            }
        }
    }

    // ── 3. YT-DLP DOWNLOAD PERFORMANCE, QUALITY & SPONSORBLOCK ──
    Text { text: "yt-dlp 下载加速、画质与去广告"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: dlCol.implicitHeight + 8
        Column {
            id: dlCol; anchors.left: parent.left; anchors.right: parent.right; y: 4

            M3SettingRow {
                iconGlyph: Icons.download
                title: "分片并发 (-N)"
                M3ComboBox {
                    Layout.preferredWidth: 200
                    model: [
                        { value: "", label: "默认单线程" },
                        { value: "4", label: "4 线程（均衡推荐）" },
                        { value: "8", label: "8 线程（高速下载）" },
                        { value: "12", label: "12 线程（极速）" }
                    ]
                    currentValue: String(root.vals["YTDLP_CONCURRENT_FRAGMENTS"] || "")
                    onActivated: function(v) { root.setVal("YTDLP_CONCURRENT_FRAGMENTS", v) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.video
                title: "最高画质限制"
                M3ComboBox {
                    Layout.preferredWidth: 200
                    model: [
                        { value: "", label: "不限（最高画质）" },
                        { value: "2160", label: "4K (2160p)" },
                        { value: "1440", label: "2K (1440p)" },
                        { value: "1080", label: "1080p Full HD" },
                        { value: "720", label: "720p HD" }
                    ]
                    currentValue: String(root.vals["YTDLP_MAX_RESOLUTION"] || "")
                    onActivated: function(v) { root.setVal("YTDLP_MAX_RESOLUTION", v) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.apps
                title: "偏好视频编码"
                M3ComboBox {
                    Layout.preferredWidth: 200
                    model: [
                        { value: "", label: "自动（yt-dlp 默认）" },
                        { value: "h264", label: "H.264 (AVC 兼容性最佳)" },
                        { value: "vp9", label: "VP9" },
                        { value: "av1", label: "AV1（体积最小）" }
                    ]
                    currentValue: String(root.vals["YTDLP_PREFERRED_VCODEC"] || "")
                    onActivated: function(v) { root.setVal("YTDLP_PREFERRED_VCODEC", v) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.code
                title: "JS 运行时"
                M3ComboBox {
                    Layout.preferredWidth: 200
                    model: [
                        { value: "auto", label: "自动（优先 Deno）" },
                        { value: "deno", label: "强制 Deno" },
                        { value: "node", label: "使用 Node.js" },
                        { value: "none", label: "关闭" }
                    ]
                    currentValue: String(root.vals["YTDLP_JS_RUNTIME"] || "auto")
                    onActivated: function(v) { root.setVal("YTDLP_JS_RUNTIME", v) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.sparkle
                title: "SponsorBlock 广告跳过"
                showDivider: String(root.vals["YTDLP_SPONSORBLOCK_MODE"] || "remove") === "off"
                M3SegmentedBar {
                    barHeight: 32
                    currentKey: String(root.vals["YTDLP_SPONSORBLOCK_MODE"] || "remove")
                    items: [
                        { key: "remove", label: "自动切除" },
                        { key: "mark", label: "仅标记章节" },
                        { key: "off", label: "关闭" }
                    ]
                    onSelectionChanged: function(k) { root.setVal("YTDLP_SPONSORBLOCK_MODE", k) }
                }
            }

            // Interactive SponsorBlock Category Chips
            Item {
                visible: String(root.vals["YTDLP_SPONSORBLOCK_MODE"] || "remove") !== "off"
                width: parent.width
                height: visible ? (sbCol.implicitHeight + 20) : 0

                ColumnLayout {
                    id: sbCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.leftMargin: 68; anchors.rightMargin: 18
                    anchors.topMargin: 2
                    spacing: 8

                    Flow {
                        id: sbFlow
                        Layout.fillWidth: true
                        spacing: 8

                        Repeater {
                            model: root.sbCatalog
                            delegate: Rectangle {
                                required property var modelData
                                property bool active: root.hasSbCategory(modelData.key)
                                height: 30
                                width: chipRow.implicitWidth + 20
                                radius: 15
                                color: active ? themeBridge.primaryContainer : (cMa.containsMouse ? themeBridge.surfaceHigh : themeBridge.surfaceLow)
                                border.width: 1
                                border.color: active ? themeBridge.primary : themeBridge.outlineVariant
                                scale: cMa.pressed ? 0.95 : 1.0
                                Behavior on scale { SpringAnimation { spring: 6.0; damping: 0.45 } }
                                Behavior on color { ColorAnimation { duration: 120 } }

                                RowLayout {
                                    id: chipRow
                                    anchors.centerIn: parent
                                    spacing: 5
                                    Text {
                                        visible: parent.parent.active
                                        text: Icons.check
                                        font.family: Icons.iconFont; font.pixelSize: 11
                                        color: themeBridge.primary
                                    }
                                    Text {
                                        text: modelData.label
                                        font.family: Icons.uiFont; font.pixelSize: 12
                                        font.weight: parent.parent.active ? Font.DemiBold : Font.Normal
                                        color: parent.parent.active ? themeBridge.onPrimaryContainer : themeBridge.onSurfaceVariant
                                    }
                                }

                                MouseArea {
                                    id: cMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                    onClicked: root.toggleSbCategory(modelData.key)
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    anchors.leftMargin: 18; anchors.rightMargin: 18
                    height: 1; color: themeBridge.outlineVariant; opacity: 0.55
                }
            }

            M3SettingRow {
                iconGlyph: Icons.tools
                title: "限速与额外参数"
                description: "如 10M 与 JSON 数组"
                showDivider: false
                M3TextField {
                    Layout.preferredWidth: 100
                    fieldHeight: 34; mono: true; clearable: false
                    placeholderText: "限速(留空)"
                    text: String(root.vals["YTDLP_RATE_LIMIT"] || "")
                    onTextEdited: function(t) { root.setVal("YTDLP_RATE_LIMIT", t) }
                }
                M3TextField {
                    Layout.preferredWidth: 210
                    fieldHeight: 34; mono: true
                    placeholderText: "[]"
                    text: String(root.vals["YTDLP_EXTRA_ARGS_JSON"] || "[]")
                    onTextEdited: function(t) { root.setVal("YTDLP_EXTRA_ARGS_JSON", t) }
                }
            }
        }
    }

    // ── 4. FFMPEG HARD-BURN & PREPARE-VIDEO TRANSCODING ──
    Text { text: "FFmpeg 字幕硬压与稳轴转码"; font.family: Icons.uiFont; font.pixelSize: 15; font.weight: Font.DemiBold; color: themeBridge.onSurface }
    M3Card {
        width: parent.width
        implicitHeight: ffCol.implicitHeight + 8
        Column {
            id: ffCol; anchors.left: parent.left; anchors.right: parent.right; y: 4

            M3SettingRow {
                iconGlyph: Icons.video
                title: "硬压视频编码器"
                M3ComboBox {
                    Layout.preferredWidth: 220
                    model: [
                        { value: "hevc_nvenc", label: "hevc_nvenc (显卡 HEVC)" },
                        { value: "h264_nvenc", label: "h264_nvenc (显卡 H.264)" },
                        { value: "libx265", label: "libx265 (CPU HEVC)" },
                        { value: "libx264", label: "libx264 (CPU H.264)" }
                    ]
                    currentValue: String(root.vals["BURN_OVC"] || "hevc_nvenc")
                    onActivated: function(v) { root.setVal("BURN_OVC", v) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.palette
                title: "硬压画质 / 码率"
                description: "qp / crf 越小越清晰"
                M3ComboBox {
                    Layout.preferredWidth: 160
                    model: [
                        { value: "source-bitrate", label: "匹配源码率" },
                        { value: "qp=18", label: "高画质 qp=18" },
                        { value: "qp=20", label: "均衡 qp=20" },
                        { value: "qp=24", label: "小体积 qp=24" },
                        { value: "crf=19", label: "CPU 高质 crf=19" }
                    ]
                    currentValue: String(root.vals["BURN_OVCOPTS"] || "source-bitrate")
                    onActivated: function(v) { root.setVal("BURN_OVCOPTS", v) }
                }
                M3TextField {
                    Layout.preferredWidth: 140
                    fieldHeight: 34; mono: true; clearable: false
                    text: String(root.vals["BURN_OVCOPTS"] || "source-bitrate")
                    onTextEdited: function(t) { root.setVal("BURN_OVCOPTS", t) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.align
                title: "硬压音频与分辨率"
                M3ComboBox {
                    Layout.preferredWidth: 110
                    model: ["aac", "copy", "flac"]
                    currentValue: String(root.vals["BURN_OAC"] || "aac")
                    onActivated: function(v) { root.setVal("BURN_OAC", v) }
                }
                M3ComboBox {
                    Layout.preferredWidth: 165
                    model: [
                        { value: "", label: "保持原画分辨率" },
                        { value: "1920x1080", label: "1920x1080 (1080p)" },
                        { value: "2560x1440", label: "2560x1440 (2K)" },
                        { value: "3840x2160", label: "3840x2160 (4K)" }
                    ]
                    currentValue: String(root.vals["BURN_RES"] || "")
                    onActivated: function(v) { root.setVal("BURN_RES", v) }
                }
            }

            M3SettingRow {
                iconGlyph: Icons.tools
                title: "稳轴转码 (prepare-video)"
                description: "CQ / CRF 默认 12"
                showDivider: false
                M3ComboBox {
                    Layout.preferredWidth: 175
                    model: [
                        { value: "auto", label: "自动 (优先 NVENC)" },
                        { value: "h264_nvenc", label: "h264_nvenc" },
                        { value: "hevc_nvenc", label: "hevc_nvenc" },
                        { value: "libx264", label: "libx264 (CPU)" },
                        { value: "libx265", label: "libx265 (CPU)" }
                    ]
                    currentValue: String(root.vals["PREPARE_VIDEO_ENCODER"] || "auto")
                    onActivated: function(v) { root.setVal("PREPARE_VIDEO_ENCODER", v) }
                }
                M3TextField {
                    Layout.preferredWidth: 72
                    fieldHeight: 34; mono: true; clearable: false
                    placeholderText: "12"
                    text: String(root.vals["PREPARE_VIDEO_CQ"] || "12")
                    onTextEdited: function(t) { root.setVal("PREPARE_VIDEO_CQ", t) }
                }
                M3ComboBox {
                    Layout.preferredWidth: 92
                    model: ["flac", "aac", "copy"]
                    currentValue: String(root.vals["PREPARE_AUDIO_CODEC"] || "flac")
                    onActivated: function(v) { root.setVal("PREPARE_AUDIO_CODEC", v) }
                }
            }
        }
    }

    RowLayout {
        width: parent.width
        Item { Layout.fillWidth: true }
        M3Button { text: "重新加载"; iconGlyph: Icons.sync; variant: "outlined"; buttonHeight: 38; onClicked: root.reload() }
        M3Button { text: "保存下载与压制设置"; iconGlyph: Icons.save; variant: "primary"; buttonHeight: 38; horizontalPadding: 20; onClicked: root.saveAll() }
    }
}
