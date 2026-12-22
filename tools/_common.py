"""Chemins et utilitaires partagés par les outils de dev (Python système, hors Painter/Krita)."""
import glob
import json
import os
import socket
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAINTER_PKG = os.path.join(ROOT, "painter_plugin", "krita_bridge")
KRITA_PKG = os.path.join(ROOT, "krita_plugin", "krita_bridge")

DEFAULT_PORT = 52817
PORT_RANGE = 20

DOCS = os.path.expanduser("~/Documents")
PAINTER_PLUGINS = os.path.join(DOCS, "Adobe", "Adobe Substance 3D Painter", "python", "plugins")
PAINTER_LOG = os.path.expandvars(r"%LOCALAPPDATA%\Adobe\Adobe Substance 3D Painter\log.txt")
KRITA_PYKRITA = os.path.expandvars(r"%APPDATA%\krita\pykrita")
KRITA_LOG = os.path.expandvars(r"%LOCALAPPDATA%\krita.log")
KRITARC = os.path.expandvars(r"%LOCALAPPDATA%\kritarc")


def use_pure_modules():
    """Rend importables ``obj_uv``, ``ora``, ``reproject`` sans passer par le package
    (dont ``__init__`` importe ``substance_painter``)."""
    if PAINTER_PKG not in sys.path:
        sys.path.insert(0, PAINTER_PKG)


def utf8_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass


use_pure_modules()
import storage  # noqa: E402

SESSIONS_ROOT = storage.SESSIONS_ROOT
list_sessions, session_dir = storage.list_sessions, storage.session_dir


def load_session(session_id=None):
    """Charge ``session.json`` (la plus récente si ``session_id`` est None). Renvoie (dict, dossier)."""
    if session_id is None:
        sessions = list_sessions()
        if not sessions:
            raise SystemExit("Aucune session dans {}".format(SESSIONS_ROOT))
        session_id = sessions[-1]
    folder = session_dir(session_id)
    with open(os.path.join(folder, "session.json"), "r", encoding="utf-8") as f:
        return json.load(f), folder


def find_ora(folder):
    found = sorted(glob.glob(os.path.join(folder, "*.ora")))
    return found[-1] if found else None


def send_message(port, message, timeout=10.0):
    """Même protocole que le plugin Krita : une ligne JSON, réponse sur une ligne."""
    with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout) as sock:
        sock.sendall((json.dumps(message) + "\n").encode("utf-8"))
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    if not data:
        return None
    return json.loads(data.split(b"\n", 1)[0].decode("utf-8"))


def find_bridge_port(timeout=1.0):
    """Renvoie (port, réponse) du premier port qui répond au ping, ou (None, None)."""
    ports = list(range(DEFAULT_PORT, DEFAULT_PORT + PORT_RANGE))
    try:
        ports.append(int(load_session()[0]["port"]))  # port choisi par Windows si toute la plage est réservée
    except (SystemExit, OSError, ValueError, KeyError, TypeError):
        pass
    for port in dict.fromkeys(ports):
        try:
            reply = send_message(port, {"action": "ping"}, timeout=timeout)
        except OSError:
            continue
        except ValueError:
            continue
        if reply is not None:
            return port, reply
    return None, None
