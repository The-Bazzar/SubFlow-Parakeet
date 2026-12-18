import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property alias text: input.text
    property string placeholderText: ""
    property bool secret: false
    property bool clearable: true
    property bool readOnly: false
    property bool mono: false
    property string leadingIcon: ""
    property int fieldHeight: 38

    signal accepted()
    signal textEdited(string text)

    property bool _revealSecret: false

    implicitHeight: fieldHeight
    implicitWidth: 220
    radius: 9
    color: input.activeFocus ? themeBridge.surfaceContainer : themeBridge.surfaceLow
    border.width: 1
    border.color: input.activeFocus ? themeBridge.primary : (hoverMa.containsMouse ? themeBridge.outline : themeBridge.outlineVariant)

    Behavior on color { ColorAnimation { duration: 130 } }
    Behavior on border.color { ColorAnimation { duration: 130 } }

    // Crisp outer focus halo (avoids fractional 1.8px border blur at 150% DPI)
    Rectangle {
        z: -1
        anchors.fill: parent
        anchors.margins: -2
        radius: root.radius + 2
        color: "transparent"
        border.width: 2
        border.color: Qt.alpha(themeBridge.primary, themeBridge.isDark ? 0.34 : 0.22)
        opacity: input.activeFocus ? 1.0 : 0.0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
    }

    function focusAndSelect() {
        input.forceActiveFocus()
        input.selectAll()
    }

    MouseArea {
        id: hoverMa
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
    }

    Text {
        id: leadIcon
        visible: root.leadingIcon.length > 0
        anchors.left: parent.left
        anchors.leftMargin: 11
        anchors.verticalCenter: parent.verticalCenter
        text: root.leadingIcon
        font.family: Icons.iconFont
        font.pixelSize: 13
        color: input.activeFocus ? themeBridge.primary : themeBridge.onSurfaceVariant
    }

    TextInput {
        id: input
        anchors.left: leadIcon.visible ? leadIcon.right : parent.left
        anchors.leftMargin: leadIcon.visible ? 8 : 12
        anchors.right: actionRow.left
        anchors.rightMargin: 6
        anchors.verticalCenter: parent.verticalCenter
        clip: true
        selectByMouse: true
        readOnly: root.readOnly
        echoMode: (root.secret && !root._revealSecret) ? TextInput.Password : TextInput.Normal
        font.family: root.mono ? Icons.monoFont : Icons.uiFont
        font.pixelSize: root.mono ? 13 : 13
        color: themeBridge.onSurface
        selectionColor: themeBridge.primaryContainer
        selectedTextColor: themeBridge.onPrimaryContainer
        onAccepted: root.accepted()
        onTextEdited: root.textEdited(text)

        Text {
            visible: input.text.length === 0 && !input.preeditText
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.right: parent.right
            elide: Text.ElideRight
            text: root.placeholderText
            font: input.font
            color: themeBridge.onSurfaceVariant
            opacity: 0.72
        }
    }

    Row {
        id: actionRow
        anchors.right: parent.right
        anchors.rightMargin: 6
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2

        Item {
            visible: root.secret
            width: 24; height: 24
            Rectangle {
                anchors.fill: parent
                radius: 12
                color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                opacity: eyeMa.pressed ? 0.14 : (eyeMa.containsMouse ? 0.08 : 0.0)
                Behavior on opacity { NumberAnimation { duration: 100 } }
            }
            Text {
                anchors.centerIn: parent
                text: Icons.eye
                font.family: Icons.iconFont
                font.pixelSize: 12
                color: root._revealSecret ? themeBridge.primary : (eyeMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant)
                Behavior on color { ColorAnimation { duration: 110 } }
            }
            MouseArea {
                id: eyeMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root._revealSecret = !root._revealSecret
            }
            M3ToolTip {
                visible: eyeMa.containsMouse
                delay: 420
                text: root._revealSecret ? "隐藏内容" : "显示内容"
            }
        }

        Item {
            visible: root.clearable && !root.readOnly && input.text.length > 0
            width: 24; height: 24
            Rectangle {
                anchors.fill: parent
                radius: 12
                color: themeBridge.isDark ? "#ffffff" : "#0f172a"
                opacity: clrMa.pressed ? 0.14 : (clrMa.containsMouse ? 0.08 : 0.0)
                Behavior on opacity { NumberAnimation { duration: 100 } }
            }
            Text {
                anchors.centerIn: parent
                text: Icons.close
                font.family: Icons.iconFont
                font.pixelSize: 10
                color: clrMa.containsMouse ? themeBridge.onSurface : themeBridge.onSurfaceVariant
                Behavior on color { ColorAnimation { duration: 110 } }
            }
            MouseArea {
                id: clrMa
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    input.text = ""
                    root.textEdited("")
                }
            }
            M3ToolTip {
                visible: clrMa.containsMouse
                delay: 420
                text: "清空输入"
            }
        }
    }
}
