"""Teste la reprojection 3D -> UV hors de Painter (préparation du mode "3D View Paint Over").

    python tools/reproject_preview.py --obj mesh.obj --camera cam.json --paint paint.png --out uv.png
    python tools/reproject_preview.py ... --euler-order ZYX --fov-axis horizontal   # essayer d'autres conventions
    python tools/reproject_preview.py --session 20261221-180351-6eac55 --out test.png   # rejoue une session vue 3D

Avec ``--session``, le mesh, la caméra et l'alignement viennent de la session ; le paint over est le dernier
``krita_return_*.png`` (ou ``--paint``).

``cam.json`` : {"position": [x,y,z], "rotation": [rx,ry,rz], "field_of_view": deg,
"orthographic_height": h, "perspective": true, "width": W, "height": H}
(+ optionnel "scene_center"/"scene_dimensions" pour aligner l'OBJ sur la scène Painter).

Écrit aussi ``<out>_silhouette.png`` : les silhouettes du mesh tracées sur le paint over.
Si elles ne collent pas à la capture, la convention caméra (euler, fov) est fausse.
"""
import argparse
import glob
import json
import os
import time

import _common as c


def main():
    c.utf8_console()
    c.use_pure_modules()
    import numpy as np
    from PIL import Image, ImageDraw
    import obj_uv
    import reproject

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", help="id ou dossier d'une session vue 3D")
    ap.add_argument("--obj")
    ap.add_argument("--camera")
    ap.add_argument("--paint", help="capture peinte (RGBA), même taille que la caméra")
    ap.add_argument("--out", required=True)
    ap.add_argument("--material", action="append", help="matériau(x) OBJ à cibler (défaut : tous)")
    ap.add_argument("--size", type=int, default=2048, help="résolution de la texture UV")
    ap.add_argument("--euler-order")
    ap.add_argument("--fov-axis", choices=["vertical", "horizontal"])
    ap.add_argument("--padding", type=int, default=2)
    args = ap.parse_args()

    alignment = None
    if args.session:
        folder = args.session if os.path.isdir(args.session) else os.path.join(c.SESSIONS_ROOT, args.session)
        with open(os.path.join(folder, "session.json"), "r", encoding="utf-8") as f:
            session = json.load(f)
        if session.get("mode") != "view":
            raise SystemExit("Ce n'est pas une session vue 3D.")
        cam_d = session["camera"]
        alignment = session.get("alignment")
        args.obj = args.obj or os.path.join(folder, "mesh.obj")
        if not args.paint:
            returns = sorted(glob.glob(os.path.join(folder, "krita_return_*.png")))
            if not returns:
                raise SystemExit("Aucun retour Krita dans la session : précise --paint.")
            args.paint = returns[-1]
    else:
        if not (args.obj and args.camera and args.paint):
            raise SystemExit("--obj, --camera et --paint sont requis sans --session.")
        with open(args.camera, "r", encoding="utf-8") as f:
            cam_d = json.load(f)
    overrides = {}
    if args.euler_order:
        overrides["euler_order"] = args.euler_order
    if args.fov_axis:
        overrides["fov_axis"] = args.fov_axis

    t0 = time.time()
    mesh_d = obj_uv.read_mesh(args.obj)
    scale, offset = 1.0, (0.0, 0.0, 0.0)
    if alignment:
        scale, offset = alignment["scale"], alignment["offset"]
        print("Alignement de la session : échelle {:.4f}, décalage {}".format(scale, offset))
    elif "scene_center" in cam_d and "scene_dimensions" in cam_d:
        scale, offset, mismatch = reproject.scene_alignment(
            mesh_d["positions"], cam_d["scene_center"], cam_d["scene_dimensions"])
        print("Alignement : échelle {:.4f}, décalage {}, écart de proportions {:.1%}".format(scale, offset, mismatch))
    mesh = reproject.Mesh(mesh_d, scale, offset)
    if "orthographic_scale" not in cam_d and alignment and "radius" in alignment:
        overrides.setdefault("orthographic_scale", alignment["radius"])
    cam = reproject.CameraModel.from_dict(cam_d, **overrides)
    paint = np.asarray(Image.open(args.paint).convert("RGBA"))
    if paint.shape[:2] != (cam.height, cam.width):
        raise SystemExit("Paint {}x{} != caméra {}x{}".format(paint.shape[1], paint.shape[0], cam.width, cam.height))

    if args.material:
        mats = {i for i, m in enumerate(mesh.materials) if m in args.material}
        if not mats:
            raise SystemExit("Matériaux inconnus. Disponibles : {}".format(mesh.materials))
    else:
        mats = set(range(len(mesh.materials)))
    print("Mesh : {} sommets, {} triangles, matériaux {}".format(len(mesh.positions), len(mesh.tri_pos), mesh.materials))

    zbuf, pc = reproject.build_zbuffer(mesh, cam)
    t1 = time.time()
    radius = float(np.linalg.norm(reproject.Mesh.bbox(mesh.positions)[1])) * 0.5
    tex = reproject.reproject_to_uv(mesh, cam, zbuf, pc, paint, mats, args.size, args.size, radius, args.padding)
    t2 = time.time()
    Image.fromarray(tex, "RGBA").save(args.out)
    print("Z-buffer {:.2f} s, reprojection {:.2f} s -> {} ({:.1%} des texels peints)".format(
        t1 - t0, t2 - t1, args.out, (tex[..., 3] > 0).mean()))

    overlay = Image.open(args.paint).convert("RGBA")
    draw = ImageDraw.Draw(overlay)
    for x0, y0, x1, y1 in reproject.silhouette_edges(mesh, cam, pc):
        draw.line((x0, y0, x1, y1), fill=(0, 229, 255, 255), width=1)
    sil = os.path.splitext(args.out)[0] + "_silhouette.png"
    overlay.save(sil)
    print("Contrôle caméra :", sil)


if __name__ == "__main__":
    main()
