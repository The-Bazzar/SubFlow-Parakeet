import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root
    property string text: ""
    property string tone: "neutral" // neutral | primary | ok | warn | danger
    property bool showDot: false
    property bool mono: false
    property int horizontalPadding: 9

    radius: height / 2
    implicitHeight: 23
    implicitWidth: row.implicitWidth + horizontalPadding * 2

    color: {
        if (tone === "primary") return themeBridge.primaryContainer
        if (tone === "ok") return themeBridge.okContainer
        if (tone === "warn") return themeBridge.warnContainer
        if (tone === "danger") return themeBridge.dangerContainer
        return themeBridge.secondaryContainer
    }
    Behavior on color { ColorAnimation { duration: 160 } }

    function fg() {
        if (tone === "primary") return themeBridge.onPrimaryContainer
        if (tone === "ok") return themeBridge.ok
        if (tone === "warn") return themeBridge.warn
        if (tone === "danger") return themeBridge.danger
        return themeBridge.onSecondaryContainer
    }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: 5

        Rectangle {
            visible: root.showDot
            width: 6
            height: 6
            radius: 3
            color: root.tone === "primary" ? themeBridge.primary : root.fg()
        }

        Text {
            text: root.text
            font.family: root.mono ? Icons.monoFont : Icons.uiFont
            font.pixelSize: root.mono ? 12 : 12
            font.weight: root.tone === "neutral" ? Font.Medium : Font.DemiBold
            color: root.fg()
            Behavior on color { ColorAnimation { duration: 160 } }
        }
    }
}
