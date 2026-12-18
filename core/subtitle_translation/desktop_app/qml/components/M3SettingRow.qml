import QtQuick
import QtQuick.Layouts

Item {
    id: root
    property string iconGlyph: ""
    property string title: ""
    property string description: ""
    property bool showDivider: true
    property bool stacked: root.width > 0 && trailingSlot.implicitWidth > 220 && (root.width - trailingSlot.implicitWidth) < 330
    default property alias trailing: trailingSlot.data

    implicitHeight: Math.max(root.description.length > 0 ? 62 : 52, rowGrid.implicitHeight + (root.description.length > 0 ? 22 : 16))
    width: parent ? parent.width : 600

    Rectangle {
        anchors.fill: parent
        anchors.leftMargin: 6
        anchors.rightMargin: 6
        anchors.topMargin: 2
        anchors.bottomMargin: 3
        radius: 10
        color: themeBridge.surfaceHigh
        opacity: ma.containsMouse ? (themeBridge.isDark ? 0.42 : 0.34) : 0.0
        Behavior on opacity { NumberAnimation { duration: 120 } }
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
    }

    GridLayout {
        id: rowGrid
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        columns: root.stacked ? 1 : 2
        columnSpacing: 14
        rowSpacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 14

            Rectangle {
                visible: root.iconGlyph.length > 0
                width: 36; height: 36; radius: 10
                color: themeBridge.surfaceHigh
                Behavior on color { ColorAnimation { duration: 150 } }
                Text {
                    anchors.centerIn: parent
                    text: root.iconGlyph
                    font.family: Icons.iconFont
                    font.pixelSize: 15
                    color: themeBridge.primary
                    Behavior on color { ColorAnimation { duration: 150 } }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 160
                spacing: 2

                Text {
                    Layout.fillWidth: true
                    text: root.title
                    elide: Text.ElideRight
                    font.family: Icons.uiFont
                    font.pixelSize: 14
                    font.weight: Font.Medium
                    color: themeBridge.onSurface
                }

                Text {
                    visible: root.description.length > 0
                    Layout.fillWidth: true
                    text: root.description
                    wrapMode: Text.Wrap
                    font.family: Icons.uiFont
                    font.pixelSize: 12
                    color: themeBridge.onSurfaceVariant
                }
            }
        }

        RowLayout {
            id: trailingSlot
            Layout.alignment: root.stacked ? (Qt.AlignVCenter | Qt.AlignLeft) : (Qt.AlignVCenter | Qt.AlignRight)
            Layout.leftMargin: root.stacked && root.iconGlyph.length > 0 ? 50 : 0
            spacing: 10
        }
    }

    Rectangle {
        visible: root.showDivider
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        height: 1
        color: themeBridge.outlineVariant
        opacity: 0.65
    }
}
