"""Diagnostic rapide de Krita Bridge : installation, serveur Painter, logs, sessions.

    python tools/bridge_doctor.py            # tout
    python tools/bridge_doctor.py --logs 40  # plus de lignes de log
    python tools/bridge_doctor.py --clean-older 3   # supprime les sessions de plus de 3 jours
"""
import argparse
import os
import re
import shutil
import time

import _common as c

OK, WARN, BAD = "[ OK ]", "[WARN]", "[FAIL]"


def _check_link(path, expected_target):
    if not os.path.exists(path):
        return BAD, "{} absent (lance Install.bat)".format(path)
    real = os.path.realpath(path)
    if os.path.normcase(real) != os.path.normcase(os.path.realpath(expected_target)):
        return WARN, "{} pointe vers {} (attendu {})".format(path, real, expected_target)
    return OK, "{} -> {}".format(path, real)


def check_install():
    print("== Installation")
    for status, text in (
        _check_link(os.path.join(c.PAINTER_PLUGINS, "krita_bridge"), c.PAINTER_PKG),
        _check_link(os.path.join(c.KRITA_PYKRITA, "krita_bridge"), c.KRITA_PKG),
    ):
        print(status, text)
    desktop = os.path.join(c.KRITA_PYKRITA, "krita_bridge.desktop")
    print(OK if os.path.isfile(desktop) else BAD, desktop)
    if os.path.isfile(c.KRITARC):
        with open(c.KRITARC, "r", encoding="utf-8", errors="replace") as f:
            rc = f.read()
        m = re.search(r"^enable_krita_bridge=(\w+)", rc, re.M)
        if m and m.group(1) == "true":
            print(OK, "Plugin activé dans Krita (kritarc)")
        else:
            print(WARN, "Plugin non activé dans Krita : Python Plugin Manager > Krita Bridge")


def check_server():
    print("== Serveur Painter")
    port, reply = c.find_bridge_port()
    if port is None:
        print(WARN, "Aucune réponse sur 127.0.0.1:{}-{} (Painter fermé ou plugin désactivé)".format(
            c.DEFAULT_PORT, c.DEFAULT_PORT + c.PORT_RANGE - 1))
    else:
        print(OK if reply.get("ok") else WARN, "Port {} : {}".format(port, reply.get("message")))


def _tail(path, pattern, count):
    if not os.path.isfile(path):
        print(WARN, "{} introuvable".format(path))
        return
    rx = re.compile(pattern)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [l.rstrip() for l in f if rx.search(l)]
    print("-- {} ({} lignes pertinentes)".format(path, len(lines)))
    for line in lines[-count:]:
        print("   ", line)


def check_logs(count):
    print("== Logs")
    _tail(c.PAINTER_LOG, r"Krita Bridge|krita_bridge|Traceback|Error.*Python|<Python>.*(ERR|WARN)", count)
    _tail(c.KRITA_LOG, r"krita_bridge|Krita Bridge|Traceback|Error.*[Pp]ython", count)


def check_sessions(clean_days):
    print("== Sessions ({})".format(c.SESSIONS_ROOT))
    sessions = c.list_sessions()
    total = 0
    for sid in sessions:
        folder = c.session_dir(sid)
        size = sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder))
        total += size
    print("   {} session(s), {:.1f} Mo".format(len(sessions), total / 1e6))
    if sessions:
        session, folder = c.load_session(sessions[-1])
        returns = [f for f in os.listdir(folder) if re.fullmatch(r"krita_return_\d+\.png", f)]  # un par envoi
        if session.get("mode") == "view":
            what = "vue 3D {}x{} -> {}".format(session["camera"]["width"], session["camera"]["height"],
                                              ", ".join(t["texture_set"] for t in session.get("targets", [])))
        else:
            what = "UV {} {}x{}".format(session.get("texture_set"), session.get("width"), session.get("height"))
        print("   Dernière : {} | {} | port {} | {} retour(s) Krita".format(
            session.get("session_id", "?"), what, session.get("port"), len(returns)))
    if clean_days is not None:
        limit = time.time() - clean_days * 86400
        removed = 0
        for sid in sessions:
            folder = c.session_dir(sid)
            if os.path.getmtime(folder) < limit:
                marker = os.path.join(folder, "krita_open.txt")
                try:
                    if os.path.exists(marker):
                        os.remove(marker)  # refusé tant que le document est ouvert dans Krita
                except OSError:
                    print("   {} : ouverte dans Krita, gardée".format(sid))
                    continue
                shutil.rmtree(folder)
                removed += 1
        print("   {} session(s) de plus de {} jour(s) supprimée(s)".format(removed, clean_days))


def main():
    c.utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--logs", type=int, default=15, help="lignes de log à afficher par fichier")
    ap.add_argument("--clean-older", type=float, metavar="JOURS", help="supprime les sessions plus anciennes")
    args = ap.parse_args()
    check_install()
    check_server()
    check_logs(args.logs)
    check_sessions(args.clean_older)


if __name__ == "__main__":
    main()
