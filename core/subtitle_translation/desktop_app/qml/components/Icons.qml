pragma Singleton
import QtQuick

QtObject {
    property string uiFont: "MiSans"
    property string monoFont: "JetBrains Maple Mono"
    property bool useFluent: true
    readonly property string iconFont: useFluent ? "Segoe Fluent Icons" : uiFont

    // Native Windows 11 Segoe Fluent Icons glyphs with crisp cross-platform Unicode fallbacks (Linux / macOS)
    readonly property string home: useFluent ? "\uE80F" : "⌂"
    readonly property string edit: useFluent ? "\uE70F" : "✎"
    readonly property string apps: useFluent ? "\uE74C" : "⊞"
    readonly property string settings: useFluent ? "\uE713" : "⚙"
    readonly property string folder: useFluent ? "\uE8B7" : "▤"
    readonly property string contrast: useFluent ? "\uE793" : "◐"
    readonly property string play: useFluent ? "\uE768" : "▶"
    readonly property string stop: useFluent ? "\uE71A" : "■"
    readonly property string save: useFluent ? "\uE74E" : "✓"
    readonly property string sync: useFluent ? "\uE895" : "↻"
    readonly property string search: useFluent ? "\uE721" : "⌕"
    readonly property string undo: useFluent ? "\uE7A7" : "↶"
    readonly property string redo: useFluent ? "\uE7A6" : "↷"
    readonly property string video: useFluent ? "\uE714" : "▣"
    readonly property string check: useFluent ? "\uE73E" : "✓"
    readonly property string chevronRight: useFluent ? "\uE76C" : "›"
    readonly property string chevronDown: useFluent ? "\uE70D" : "⌄"
    readonly property string chevronUp: useFluent ? "\uE70E" : "⌃"
    readonly property string close: useFluent ? "\uE711" : "✕"
    readonly property string more: useFluent ? "\uE712" : "⋯"
    readonly property string trash: useFluent ? "\uE74D" : "⌫"
    readonly property string copy: useFluent ? "\uE8C8" : "❐"
    readonly property string eye: useFluent ? "\uE7B3" : "◉"
    readonly property string mic: useFluent ? "\uE720" : "♪"
    readonly property string align: useFluent ? "\uE8E4" : "≡"
    readonly property string code: useFluent ? "\uE943" : "{}"
    readonly property string download: useFluent ? "\uE896" : "↓"
    readonly property string document: useFluent ? "\uE8A5" : "☰"
    readonly property string menu: useFluent ? "\uE700" : "☰"
    readonly property string tools: useFluent ? "\uE90F" : "⚒"
    readonly property string globe: useFluent ? "\uE774" : "◎"
    readonly property string palette: useFluent ? "\uE790" : "◈"
    readonly property string sparkle: useFluent ? "\uE734" : "✦"
    readonly property string up: useFluent ? "\uE74A" : "↑"
    readonly property string down: useFluent ? "\uE74B" : "↓"
    readonly property string info: useFluent ? "\uE946" : "ⓘ"
    readonly property string warning: useFluent ? "\uE7BA" : "⚠"
    readonly property string minimize: useFluent ? "\uE921" : "—"
}
