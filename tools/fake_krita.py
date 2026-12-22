"""Simule le plugin Krita : parle au serveur de Painter sans ouvrir Krita.

    python tools/fake_krita.py ping
    python tools/fake_krita.py send                       # mire de test sur la dernière session
    python tools/fake_krita.py send --image paint.png     # image RGBA de ton choix
    python tools/fake_krita.py live --count 10            # mesure le mode Live côté Painter (mode UV)
    python tools/fake_krita.py send --session 20261221-180351-6eac55 --bad-token

L'image est copiée dans le dossier de session (Painter refuse tout autre chemin), sous le
même nom que ce qu'écrit Krita (``krita_return_<ms>.png``).
"""
import argparse
import os
import shutil
import time

import _common as c


def make_test_pattern(path, width, height):
    """Disque rouge + bande verte semi-transparente sur fond transparent."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = min(width, height) // 6
    d.ellipse((width // 2 - r, height // 2 - r, width // 2 + r, height // 2 + r), fill=(255, 30, 30, 255))
    d.rectangle((0, height // 8, width, height // 8 + height // 16), fill=(30, 220, 60, 128))
    img.save(path, "PNG")


def send_live(session, folder, port, count, size):
    """Envoie ``count`` aperçus d'un disque qui se déplace, comme autant de traits."""
    from PIL import Image, ImageDraw
    if session.get("mode") != "uv":
        raise SystemExit("Le mode Live ne concerne que les sessions UV.")
    scale = size / max(session["width"], session["height"])
    dims = int(session["width"] * scale), int(session["height"] * scale)
    radius = min(dims) // 10
    for i in range(count):
        stamp = int(time.time() * 1000)
        paths = [os.path.join(folder, "krita_live_{}{}.png".format(stamp, s)) for s in ("", "_mask")]
        x, y = dims[0] * (i + 1) // (count + 1), dims[1] // 2
        mask = Image.new("L", dims, 0)
        ImageDraw.Draw(mask).ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
        Image.new("RGB", dims, (255, 30, 30)).save(paths[0], compress_level=1)
        mask.save(paths[1], compress_level=1)
        t0 = time.time()
        reply = c.send_message(port, {
            "action": "live_uv_paintover", "session_id": session["session_id"], "token": session["token"],
            "image": paths[0], "mask": paths[1]}, timeout=60)
        print("{:>3} : {:.0f} ms  {}".format(i + 1, (time.time() - t0) * 1000, reply))


def main():
    c.utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["ping", "send", "live"])
    ap.add_argument("--port", type=int, help="port Painter (défaut : celui de la session, ou détection)")
    ap.add_argument("--session", help="id de session (défaut : la plus récente)")
    ap.add_argument("--image", help="PNG RGBA à envoyer (défaut : mire générée)")
    ap.add_argument("--bad-token", action="store_true", help="envoie un jeton faux (doit être refusé)")
    ap.add_argument("--count", type=int, default=10, help="live : nombre d'aperçus (défaut : 10)")
    ap.add_argument("--size", type=int, default=2048, help="live : plus grand côté en pixels (défaut : 2048)")
    args = ap.parse_args()

    if args.command == "ping":
        port = args.port
        if port is None:
            port, reply = c.find_bridge_port()
            if port is None:
                raise SystemExit("Painter ne répond sur aucun port.")
        else:
            reply = c.send_message(port, {"action": "ping"})
        print("Port {} -> {}".format(port, reply))
        return

    session, folder = c.load_session(args.session)
    if args.command == "live":
        send_live(session, folder, args.port or session["port"], args.count, args.size)
        return
    out = os.path.join(folder, "krita_return_{}.png".format(int(time.time() * 1000)))
    if args.image:
        shutil.copyfile(args.image, out)
    else:
        size = session["camera"] if session.get("mode") == "view" else session
        make_test_pattern(out, int(size["width"]), int(size["height"]))
    message = {
        "action": "apply_uv_paintover" if session.get("mode") == "uv" else "apply_view_paintover",
        "session_id": session["session_id"],
        "token": "0" * 32 if args.bad_token else session["token"],
        "image": out,
    }
    port = args.port or session["port"]
    print("Session {} -> port {} ({})".format(session["session_id"], port, message["action"]))
    t0 = time.time()
    reply = c.send_message(port, message, timeout=600)
    print("Réponse en {:.1f} s : {}".format(time.time() - t0, reply))


if __name__ == "__main__":
    main()
