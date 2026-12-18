"""Single-instance guard via QLocalServer/QLocalSocket to activate an already-running window."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


DEFAULT_SERVER_NAME = "SubFlowParakeetWorkbench_v1"


class SingleInstanceGuard(QObject):
    """Ensure only one desktop workbench process runs per user; wake existing window on re-launch."""

    activate_requested = Signal()

    def __init__(self, server_name: str = DEFAULT_SERVER_NAME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.server_name = server_name
        self._server: QLocalServer | None = None

    def try_acquire(self) -> bool:
        """Return True if this process owns the lock, or False after signaling an existing instance."""
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
            return True

        probe = QLocalSocket(self)
        probe.connectToServer(self.server_name)
        if probe.waitForConnected(220):
            probe.write(b"ACTIVATE\n")
            probe.flush()
            probe.waitForBytesWritten(220)
            probe.disconnectFromServer()
            probe.deleteLater()
            return False
        probe.abort()
        probe.deleteLater()

        # Recover from stale socket left behind after a crash / force-kill
        QLocalServer.removeServer(self.server_name)
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self.server_name):
            server.deleteLater()
            return True

        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            client.waitForReadyRead(150)
            payload = bytes(client.readAll()).decode("utf-8", errors="ignore").strip().upper()
            client.disconnectFromServer()
            client.deleteLater()
            if not payload or "ACTIVATE" in payload:
                self.activate_requested.emit()

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server.deleteLater()
            self._server = None
            QLocalServer.removeServer(self.server_name)
