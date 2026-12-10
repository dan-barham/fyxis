#!/usr/bin/env python3
"""Export the FYXIS enclosure in common 3D formats, for editing in other tools.

Every part is rendered from bigsix_enclosure.scad in its assembled position (camera frame: X toward
the lens, Y up, Z out of the camera, Z = 0 on the side plate, millimetres), so the files line up
with each other and with the board. The print-ready files are still made by make_3mf.py.

    python3 export_models.py           # writes models/...

    models/fyxis_enclosure.step        assembly: one named, coloured solid body per part (Fusion,
                                       SolidWorks, Onshape, FreeCAD, Inventor, Rhino...). Needs
                                       OpenCascade: pip install cadquery-ocp  (skipped with a note if not)
    models/stl/<part>.stl              one mesh per file (binary STL)
    models/fyxis_enclosure.obj + .mtl  all parts as named, coloured groups (Blender, Maya, SketchUp...)
    models/fyxis_enclosure.3mf         all parts as named, coloured objects
    models/fyxis_enclosure.glb         glTF binary, coloured (Blender, web viewers, three.js, AR)
    models/fyxis_enclosure.ply         all parts, colour per vertex (MeshLab, CloudCompare)

The board and switch are included as reference bodies (not printed), so edits can be checked against
them. The STEP solids are built from the rendered mesh: flat faces come out as single planar faces,
curved ones (corner radii, screw holes, lettering) as fine facets.
"""
import json
import os
import struct
import subprocess
import sys
import zipfile
from xml.sax.saxutils import escape

from make_3mf import SCAD, OPENSCAD, read_stl

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "models")
NAME = "fyxis_enclosure"

# scad part -> (file / object name, colour); ref_* are not printed
PARTS = [
    ("tray", "tray", "#4a4d52"),
    ("cap", "cap", "#2d2f33"),
    ("cap_inlay_white", "cap_inlay_white", "#f2f2f2"),
    ("cap_inlay_red", "cap_inlay_red", "#d0261c"),
    ("keycap", "keycap", "#d0261c"),
    ("keycap_inlay", "keycap_inlay", "#f2f2f2"),
    ("board_ref", "ref_board", "#1f5fa8"),
    ("switch_ref", "ref_switch", "#8a5a2b"),
]


def rgb(hexcol):
    return tuple(int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5))


def render(part, path):
    # assembled pose; the cap's sides as one smooth draft (roof) instead of the 0.2 mm print slices
    cmd = [OPENSCAD, "--backend=manifold", "--enable=roof", "--export-format=binstl",
           "-D", f'part="{part}"', "-D", 'pose="assembled"', "-D", 'cap_draft="roof"', "-o", path, SCAD]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(path):
        sys.exit(f"OpenSCAD failed on {part}:\n{r.stderr}")


# ---------------------------------------------------------------- mesh formats
def write_obj(path, parts):
    mtl = os.path.splitext(path)[0] + ".mtl"
    with open(mtl, "w") as f:
        for name, col, _, _ in parts:
            r, g, b = rgb(col)
            f.write(f"newmtl {name}\nKd {r:.4f} {g:.4f} {b:.4f}\nKa 0 0 0\nKs 0.1 0.1 0.1\nNs 20\nd 1\nillum 2\n\n")
    with open(path, "w") as f:
        f.write(f"# FYXIS enclosure, units: mm. Camera frame: X toward the lens, Y up, Z out of the camera.\n")
        f.write(f"mtllib {os.path.basename(mtl)}\n")
        base = 1
        for name, _, verts, tris in parts:
            f.write(f"o {name}\ng {name}\nusemtl {name}\n")
            f.writelines(f"v {x:.5f} {y:.5f} {z:.5f}\n" for x, y, z in verts)
            f.writelines(f"f {a + base} {b + base} {c + base}\n" for a, b, c in tris)
            base += len(verts)


def write_3mf(path, parts):
    mats = "".join(f'<base name="{escape(n)}" displaycolor="{c.upper()}FF"/>' for n, c, _, _ in parts)
    objs, items = [], []
    for i, (name, _, verts, tris) in enumerate(parts):
        v = "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in verts)
        t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
        oid = i + 2
        objs.append(f'<object id="{oid}" name="{escape(name)}" type="model" pid="1" pindex="{i}">'
                    f"<mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>")
        items.append(f'<item objectid="{oid}"/>')
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<metadata name="Title">FYXIS enclosure (assembled)</metadata>'
             '<metadata name="LicenseTerms">CC BY 4.0</metadata>'
             f'<resources><basematerials id="1">{mats}</basematerials>{"".join(objs)}</resources>'
             f'<build>{"".join(items)}</build></model>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
                   '</Relationships>')
        z.writestr("3D/3dmodel.model", model)


def write_ply(path, parts):
    nv = sum(len(p[2]) for p in parts)
    nf = sum(len(p[3]) for p in parts)
    head = ("ply\nformat binary_little_endian 1.0\ncomment FYXIS enclosure, units: mm\n"
            f"element vertex {nv}\nproperty float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\n"
            f"element face {nf}\nproperty list uchar int vertex_indices\nend_header\n")
    with open(path, "wb") as f:
        f.write(head.encode())
        for _, col, verts, _ in parts:
            c = bytes(int(col[i:i + 2], 16) for i in (1, 3, 5))
            f.write(b"".join(struct.pack("<fff", *v) + c for v in verts))
        base = 0
        for _, _, verts, tris in parts:
            f.write(b"".join(struct.pack("<Biii", 3, a + base, b + base, c + base) for a, b, c in tris))
            base += len(verts)


def write_glb(path, parts):
    """glTF 2.0 binary. glTF is metres and Y-up, so the camera frame (mm, Y up) only needs scaling."""
    buf = bytearray()
    views, accessors, meshes, nodes, materials = [], [], [], [], []

    def add_view(data, target):
        while len(buf) % 4:
            buf.append(0)
        views.append({"buffer": 0, "byteOffset": len(buf), "byteLength": len(data), "target": target})
        buf.extend(data)
        return len(views) - 1

    for i, (name, col, verts, tris) in enumerate(parts):
        pos = b"".join(struct.pack("<fff", x / 1000, y / 1000, z / 1000) for x, y, z in verts)
        idx = b"".join(struct.pack("<III", *t) for t in tris)
        lo = [min(v[k] for v in verts) / 1000 for k in range(3)]
        hi = [max(v[k] for v in verts) / 1000 for k in range(3)]
        accessors.append({"bufferView": add_view(pos, 34962), "componentType": 5126, "count": len(verts),
                          "type": "VEC3", "min": lo, "max": hi})
        accessors.append({"bufferView": add_view(idx, 34963), "componentType": 5125, "count": 3 * len(tris),
                          "type": "SCALAR"})
        materials.append({"name": name, "pbrMetallicRoughness": {"baseColorFactor": [*rgb(col), 1.0],
                                                                  "metallicFactor": 0.0, "roughnessFactor": 0.6}})
        meshes.append({"name": name, "primitives": [{"attributes": {"POSITION": 2 * i}, "indices": 2 * i + 1,
                                                     "material": i}]})
        nodes.append({"name": name, "mesh": i})
    while len(buf) % 4:
        buf.append(0)
    gltf = {"asset": {"version": "2.0", "generator": "FYXIS export_models.py", "copyright": "CC BY 4.0"},
            "scene": 0, "scenes": [{"name": NAME, "nodes": [len(nodes)]}],
            "nodes": nodes + [{"name": NAME, "children": list(range(len(nodes)))}],
            "meshes": meshes, "materials": materials, "accessors": accessors, "bufferViews": views,
            "buffers": [{"byteLength": len(buf)}]}
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(buf)))
        f.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        f.write(struct.pack("<II", len(buf), 0x004E4942) + bytes(buf))


# ---------------------------------------------------------------- STEP (OpenCascade)
def write_step(path, parts):
    try:
        from OCP.BRep import BRep_Builder
        from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon,
                                        BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing)
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.Interface import Interface_Static
        from OCP.Message import Message
        from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB
        from OCP.ShapeFix import ShapeFix_Face
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDocStd import TDocStd_Document
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopLoc import TopLoc_Location
        from OCP.TopoDS import TopoDS, TopoDS_Compound
        from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorSurf
    except ImportError:
        print("STEP skipped: OpenCascade not found (pip install cadquery-ocp)")
        return False

    def planar_regions(verts, tris):
        """Group triangles into connected flat regions: [(normal, [triangle indices])]."""
        def sub(p, q):
            return (p[0] - q[0], p[1] - q[1], p[2] - q[2])

        def cross(u, w):
            return (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])

        def dot(u, w):
            return u[0] * w[0] + u[1] * w[1] + u[2] * w[2]

        normals, areas = [], []
        for a, b, c in tris:
            n = cross(sub(verts[b], verts[a]), sub(verts[c], verts[a]))
            m = dot(n, n) ** 0.5
            normals.append(tuple(x / m for x in n) if m else (0, 0, 0))
            areas.append(m)
        by_edge = {}
        for i, (a, b, c) in enumerate(tris):
            for e in ((a, b), (b, c), (c, a)):
                by_edge[e] = i
        region = [-1] * len(tris)
        out = []
        for seed in sorted(range(len(tris)), key=lambda i: -areas[i]):   # big, accurate normals first
            if region[seed] >= 0:
                continue
            n0, p0 = normals[seed], verts[tris[seed][0]]
            region[seed] = len(out)
            members, stack = [seed], [seed]
            while stack:
                a, b, c = tris[stack.pop()]
                for e in ((b, a), (c, b), (a, c)):           # the neighbour across each edge
                    j = by_edge.get(e)
                    if j is None or region[j] >= 0 or dot(normals[j], n0) < 1 - 1e-9:
                        continue
                    if any(abs(dot(sub(verts[k], p0), n0)) > 1e-4 for k in tris[j]):
                        continue
                    region[j] = len(out)
                    members.append(j)
                    stack.append(j)
            out.append((n0, members))
        return out

    def tri_face(verts, t):
        poly = BRepBuilderAPI_MakePolygon(*(gp_Pnt(*verts[k]) for k in t), True)
        return BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()

    def region_face(verts, tris, normal, members):
        """One planar face (outer loop + holes) for a flat region, or None if it won't build cleanly."""
        nxt = {}
        edges = {e for i in members for e in zip(tris[i], tris[i][1:] + tris[i][:1])}
        for a, b in edges:
            if (b, a) not in edges:
                if a in nxt:
                    return None                              # boundary touches itself at a vertex
                nxt[a] = b
        loops = []
        while nxt:
            start = next(iter(nxt))
            loop, v = [start], nxt.pop(start)
            while v != start:
                if v not in nxt:
                    return None
                loop.append(v)
                v = nxt.pop(v)
            loops.append(loop)

        def signed_area(loop):                               # about the region's normal
            s = [0.0, 0.0, 0.0]
            for p, q in zip(loop, loop[1:] + loop[:1]):
                P, Q = verts[p], verts[q]
                s[0] += P[1] * Q[2] - P[2] * Q[1]
                s[1] += P[2] * Q[0] - P[0] * Q[2]
                s[2] += P[0] * Q[1] - P[1] * Q[0]
            return (s[0] * normal[0] + s[1] * normal[1] + s[2] * normal[2]) / 2

        outer = [l for l in loops if signed_area(l) > 0]
        if len(outer) != 1:
            return None

        def poly(loop):
            mp = BRepBuilderAPI_MakePolygon()
            for k in loop:
                mp.Add(gp_Pnt(*verts[k]))
            mp.Close()
            return mp.Wire() if mp.IsDone() else None

        ow = poly(outer[0])
        if ow is None:
            return None
        plane = gp_Pln(gp_Pnt(*verts[outer[0][0]]), gp_Dir(*normal))
        mf = BRepBuilderAPI_MakeFace(plane, ow, True)
        for l in loops:
            if l is not outer[0]:
                w = poly(l)
                if w is None:
                    return None
                mf.Add(w)
        if not mf.IsDone():
            return None
        fix = ShapeFix_Face(mf.Face())
        fix.FixOrientation()
        f = fix.Face()
        return f if BRepCheck_Analyzer(f).IsValid() else None

    def sew_solid(faces):
        """Sew faces into closed shells: one solid per shell (a compound if there are several, e.g. letters).
        No part has an internal void, so every shell is an outside."""
        sew = BRepBuilderAPI_Sewing(1e-4)
        for f in faces:
            sew.Add(f)
        sew.Perform()
        solids, total = [], 0.0
        ex = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)
        while ex.More():
            s = BRepBuilderAPI_MakeSolid(TopoDS.Shell(ex.Current())).Solid()
            g = GProp_GProps()
            BRepGProp.VolumeProperties_s(s, g)
            solids.append(s.Reversed() if g.Mass() < 0 else s)
            total += abs(g.Mass())
            ex.Next()
        if len(solids) == 1:
            return solids[0], total
        comp = TopoDS_Compound()
        bb = BRep_Builder()
        bb.MakeCompound(comp)
        for s in solids:
            bb.Add(comp, s)
        return comp, total

    def solid(name, verts, tris):
        """B-rep solid from a closed mesh: each flat region becomes one planar face; curved areas stay facets."""
        faces = []
        for normal, members in planar_regions(verts, tris):
            f = region_face(verts, tris, normal, members) if len(members) > 1 else None
            if f is not None:
                faces.append(f)
            else:
                faces.extend(tri_face(verts, tris[i]) for i in members)
        s, vol = sew_solid(faces)
        if not BRepCheck_Analyzer(s).IsValid():              # fall back to plain triangles
            s, vol = sew_solid([tri_face(verts, t) for t in tris])
            print(f"  {name}: merged faces failed the check, written as {len(tris)} triangles")
        n, ns = 0, 0
        ex = TopExp_Explorer(s, TopAbs_FACE)
        while ex.More():
            n += 1
            ex.Next()
        ex = TopExp_Explorer(s, TopAbs_SOLID)
        while ex.More():
            ns += 1
            ex.Next()
        print(f"  {name}: {len(tris)} triangles -> {n} faces in {ns} solid{'s' if ns > 1 else ''}, {vol:.0f} mm3, "
              f"valid {BRepCheck_Analyzer(s).IsValid()}")
        return s

    def save(path, shapes):
        """An assembly with one component per part, each with its name and colour."""
        doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
        asm = st.NewShape()
        TDataStd_Name.Set_s(asm, TCollection_ExtendedString(NAME))
        for name, col, s in shapes:
            lab = st.AddShape(s, False)
            TDataStd_Name.Set_s(lab, TCollection_ExtendedString(name))
            ct.SetColor(lab, Quantity_Color(*rgb(col), Quantity_TOC_sRGB), XCAFDoc_ColorSurf)
            c = st.AddComponent(asm, lab, TopLoc_Location())
            TDataStd_Name.Set_s(c, TCollection_ExtendedString(name))
        st.UpdateAssemblies()
        w = STEPCAFControl_Writer()                          # registers the STEP settings below
        Interface_Static.SetCVal_s("write.step.schema", "AP214")
        Interface_Static.SetCVal_s("write.step.unit", "MM")
        Interface_Static.SetIVal_s("write.surfacecurve.mode", 0)   # no pcurves: plane faces don't need them
        w.SetNameMode(True)
        w.SetColorMode(True)
        w.Transfer(doc, STEPControl_AsIs)
        if w.Write(path) != IFSelect_RetDone:
            sys.exit(f"STEP write failed: {path}")

    Message.DefaultMessenger_s().ChangePrinters().Clear()   # no transfer statistics on the console
    shapes = [(name, col, solid(name, verts, tris)) for name, col, verts, tris in parts]
    save(path, shapes)
    print(f"models/{os.path.basename(path)}  (assembly, one named body per part)")
    return True


def main():
    os.makedirs(os.path.join(OUT, "stl"), exist_ok=True)
    parts = []
    for scad_part, name, col in PARTS:
        stl = os.path.join(OUT, "stl", name + ".stl")
        render(scad_part, stl)
        print(f"models/stl/{name}.stl")
        v, t = read_stl(stl)
        parts.append((name, col, v, t))
    write_obj(os.path.join(OUT, NAME + ".obj"), parts)
    print(f"models/{NAME}.obj + .mtl")
    write_3mf(os.path.join(OUT, NAME + ".3mf"), parts)
    print(f"models/{NAME}.3mf")
    write_glb(os.path.join(OUT, NAME + ".glb"), parts)
    print(f"models/{NAME}.glb")
    write_ply(os.path.join(OUT, NAME + ".ply"), parts)
    print(f"models/{NAME}.ply")
    write_step(os.path.join(OUT, NAME + ".step"), parts)


if __name__ == "__main__":
    main()
