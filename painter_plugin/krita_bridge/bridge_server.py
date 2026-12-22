"""Petit serveur TCP local (127.0.0.1) qui reçoit les messages du plugin Krita.

Protocole : une connexion = une ligne JSON terminée par ``\\n``.
Painter répond une ligne JSON ``{"ok": bool, "message": str}`` puis ferme.
Tout tourne dans le thread principal de Qt (signaux QTcpServer), donc on peut
appeler l'API Painter directement depuis le callback. Il peut répondre plus tard, une fois
des images préparées dans un autre thread.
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
        """``handler(message: dict, reply)`` est appelé pour chaque message valide. Il appelle ``reply(ok, text)`` une
        fois, tout de suite ou plus tard, dans le thread principal."""
        super().__init__(parent)
        self._handler = handler
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._on_new_connection)
        self._buffers = {}
        self._waiting = set()  # connexions dont la réponse n'est pas encore partie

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
        # Copies : la déconnexion modifie ces collections. Sans réponse, Krita attendrait plusieurs minutes.
        for sock in list(self._waiting):
            self._waiting.discard(sock)
            self._reply(sock, False, tr("The Krita Bridge plugin was stopped in Painter. Send again."))
        for sock in list(self._buffers):
            sock.abort()

    def _on_new_connection(self):
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            self._buffers[sock] = b""
            sock.readyRead.connect(lambda s=sock: self._on_ready_read(s))
            sock.disconnected.connect(lambda s=sock: self._on_disconnected(s))

    def _on_disconnected(self, sock):
        self._buffers.pop(sock, None)
        self._waiting.discard(sock)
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
        self._waiting.add(sock)

        def reply(ok, text):
            if sock in self._waiting:  # sinon : déjà répondu, ou Krita n'attend plus
                self._waiting.discard(sock)
                self._reply(sock, ok, text)

        try:
            self._handler(message, reply)
        except Exception as exc:  # pylint: disable=broad-except
            reply(False, tr("Painter error: {}").format(exc))
