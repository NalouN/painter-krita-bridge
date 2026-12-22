"""Petit serveur TCP local (127.0.0.1) qui reçoit les messages du plugin Krita.

Protocole : une connexion = une ligne JSON terminée par ``\\n``.
Painter répond une ligne JSON ``{"ok": bool, "message": str}`` puis ferme.
Tout tourne dans le thread principal de Qt (signaux QTcpServer), donc on peut
appeler l'API Painter directement depuis le callback.
"""
import json

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QHostAddress, QTcpServer

from .texts import tr

DEFAULT_PORT = 52817
PORT_RANGE = 20
MAX_MESSAGE = 64 * 1024


class BridgeServer(QObject):
    def __init__(self, handler, parent=None):
        """``handler(message: dict) -> (ok: bool, text: str)`` est appelé pour chaque message valide."""
        super().__init__(parent)
        self._handler = handler
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._on_new_connection)
        self._buffers = {}

    @property
    def port(self):
        return self._server.serverPort() if self._server.isListening() else None

    def start(self):
        for port in range(DEFAULT_PORT, DEFAULT_PORT + PORT_RANGE):
            if self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), port):
                return port
        # Hyper-V, WSL ou Docker peuvent réserver toute la plage : Windows choisit alors un port libre.
        if self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0):
            return self._server.serverPort()
        raise RuntimeError(tr("No free port: {}").format(self._server.errorString()))

    def stop(self):
        self._server.close()

    def _on_new_connection(self):
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            self._buffers[sock] = b""
            sock.readyRead.connect(lambda s=sock: self._on_ready_read(s))
            sock.disconnected.connect(lambda s=sock: self._on_disconnected(s))

    def _on_disconnected(self, sock):
        self._buffers.pop(sock, None)
        sock.deleteLater()

    def _reply(self, sock, ok, text):
        sock.write((json.dumps({"ok": ok, "message": text}) + "\n").encode("utf-8"))
        sock.flush()
        sock.disconnectFromHost()

    def _on_ready_read(self, sock):
        if sock not in self._buffers:
            return  # une connexion = une requête : la suite est ignorée
        self._buffers[sock] += bytes(sock.readAll().data())
        data = self._buffers[sock]
        if len(data) > MAX_MESSAGE:
            del self._buffers[sock]
            self._reply(sock, False, tr("Message too long"))
            return
        if b"\n" not in data:
            return
        del self._buffers[sock]
        line = data.split(b"\n", 1)[0]
        try:
            message = json.loads(line.decode("utf-8"))
            if not isinstance(message, dict):
                raise ValueError(tr("JSON object expected"))
        except Exception as exc:  # pylint: disable=broad-except
            self._reply(sock, False, tr("Invalid message: {}").format(exc))
            return
        try:
            ok, text = self._handler(message)
        except Exception as exc:  # pylint: disable=broad-except
            ok, text = False, tr("Painter error: {}").format(exc)
        self._reply(sock, ok, text)
