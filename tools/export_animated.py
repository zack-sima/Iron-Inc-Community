#!/usr/bin/env python3
"""Bake Iron Inc's animated machines, ships and units into .glb files for creators.

    python3 tools/export_animated.py               # rebuild new and changed exports
    python3 tools/export_animated.py SteamEngine   # rebuild only the named exports
    python3 tools/export_animated.py --all         # rebuild every export, changed or not
    python3 tools/export_animated.py --list        # list the exports and their sources

Each .glb holds one model, its looping animation and its in-game colours, and opens in
Blender (File > Import > glTF), game engines, three.js viewers and most 3D tools.

The source is the game's own render data (Assets/Resources/DirectData), not the .blend files
or the prefabs: the meshes the game draws, the materials after the 2026-11 repaint (see
Assets/Scripts/Rendering/BuildingPaint.cs) and the per-part matrices the game plays back,
baked from each machine's working clip at 120 frames a second. So an export looks and moves
like the machine in game, including the pivot objects that exist only in the prefabs, and
needs neither Unity nor the source .blend files. Like sync_from_game.py, only committed files
(git HEAD) of the game repository are read.

Every file this script writes is recorded in tools/exported_files.json. Exports that drop out
of EXPORTS are deleted on the next run; nothing else in the repository is touched.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync_from_game import MAX_FILE_BYTES, REPO, SOURCES, GitRepo, human  # noqa: E402

INDEX_PATH = REPO / "tools" / "exported_files.json"
DIRECT_DATA = "Assets/Resources/DirectData"
# Bump when the output changes for the same source, so every export is rebuilt.
EXPORTER_VERSION = 1
# DirectBakerUtils.StandardBake samples each clip at this rate.
BAKE_FPS = 120.0
# A part that stretches as it turns is baked into morph targets, one every this many frames (30 a second).
MORPH_STEP = 4


@dataclass(frozen=True)
class Part:
    """One DirectData asset placed in an export, the way the game's renderer places it."""

    source: str  # DirectData asset, relative to DIRECT_DATA
    name: str = ""  # group node for this part ("" puts its pieces straight under the root)
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)  # Unity space, metres
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)  # Unity Euler angles, degrees
    scale: float = 1.0
    # Baked frames to play, first and last inclusive: a range loops back to its first frame, and
    # (n, n) holds frame n. None plays the whole baked clip.
    frames: tuple[int, int] | None = None
    # Y the part rises to over the clip (the game lifts turret guns as they activate).
    rise_to: float | None = None


@dataclass(frozen=True)
class Export:
    name: str  # output file name without .glb
    folder: str  # Exports/<folder>
    parts: tuple[Part, ...]
    clip: str = "Loop"  # the glTF animation's name


def one(name: str, folder: str, source: str) -> Export:
    return Export(name, folder, (Part(source),))


def ship(name: str, hull: str, turret: str, offsets: list[tuple[float, float, float]]) -> Export:
    """A hull and its turrets at ShipAnimations' offsets, aimed straight ahead."""
    turrets = tuple(Part(turret, f"Turret {i + 1}", position=o) for i, o in enumerate(offsets))
    return Export(name, "Space", (Part(hull, "Hull"),) + turrets)


B, E, S = "Buildings", "Entities", "Space"
# Turret offsets on the hulls (ShipAnimations.battleshipTurretOffsets, cruiserTurretOffsets).
BATTLESHIP_TURRETS = [(0.0, -0.405, 13.71), (0.0, 0.673, 8.269), (0.0, 1.72, 2.9), (0.0, 2.77, -2.55)]
CRUISER_TURRETS = [(0.0, -2.028, 7.029), (0.0, -0.728, 3.144), (0.0, 0.541, -0.722)]

# Multi-part units are assembled as SimpleDirectHandler (the game's own picture renderer) does,
# with every turret and gun aimed straight ahead.
# fmt: off
EXPORTS = [
    # --- Buildings ---
    one("SmallDrill",          B, "Buildings/104 Drill_DS.asset"),
    one("Furnace",             B, "Buildings/105 Furnace_DS.asset"),
    one("Loader",              B, "Buildings/106 Loader_DS.asset"),
    one("Unloader",            B, "Buildings/107 Unloader_DS.asset"),
    one("BlastFurnace",        B, "Buildings/108 BlastFurnace_DS.asset"),
    one("Assembler",           B, "Buildings/109 Assembler_DS.asset"),
    one("AssemblerT2",         B, "Buildings/217 AssemblerT2_DS.asset"),
    one("Constructor",         B, "Buildings/110 Constructor_DS.asset"),
    one("ConstructorT2",       B, "Buildings/218 ConstructorT2_DS.asset"),
    one("Launchpad",           B, "Buildings/111 Launchpad_DS.asset"),
    one("RobotHub",            B, "Buildings/113 Hub_DS.asset"),
    one("Lab",                 B, "Lab/Lab 0.asset"),
    one("Pump",                B, "Buildings/116 Pump0_DS.asset"),
    one("CombustionGenerator", B, "Buildings/117 CGen_DS.asset"),
    one("SteamEngine",         B, "Buildings/119 SteamEngine_DS.asset"),
    one("SteamCondenser",      B, "Buildings/213 SteamCondenser_DS.asset"),
    one("WindTurbine",         B, "Buildings/208 WindTurbine_DS.asset"),
    one("SolarPanel",          B, "Buildings/606 SolarPanel_DS.asset"),
    one("Substation",          B, "Buildings/209 Substation.asset"),
    one("ElectricFurnace",     B, "Buildings/211 ElectricFurnace_DS.asset"),
    one("PolymerPlant",        B, "Buildings/225 PolymerPlant_DS.asset"),
    one("Foundry",             B, "Buildings/400 Foundry.asset"),
    one("Caster",              B, "Buildings/401 CasterAnimated.asset"),
    one("SilicaForge",         B, "Buildings/455 SilicaForge.asset"),
    one("GasCollector",        B, "Buildings/475 GasCollector.asset"),
    one("MegaDrill",           B, "123 MegaDrill.asset"),
    one("ResearchReactor",     B, "Buildings/431 ResearchReactor.asset"),
    one("Reactor",             B, "Buildings/432 Reactor.asset"),
    one("MatterCreator",       B, "Buildings/555 MatterCreator.asset"),
    one("Shipyard",            B, "Buildings/500 Shipyard.asset"),
    one("Barracks",            B, "Buildings/288 Barracks.asset"),
    one("Hopper",              B, "Buildings/165 Hopper.asset"),
    one("FluidHopper",         B, "Buildings/166 FluidHopper.asset"),
    one("FluidElevator",       B, "Buildings/245 FluidElevator 0.asset"),
    one("Splitter",            B, "Belts/101 SplitterT1.asset"),
    one("SplitterT2",          B, "Belts/216 SplitterT2.asset"),
    one("FeederT1",            B, "Belts/170 Feeder T1.asset"),
    one("FeederT2",            B, "Belts/171 Feeder T2.asset"),
    one("UnfeederT1",          B, "Belts/175 Unfeeder T1.asset"),
    one("UnfeederT2",          B, "Belts/176 Unfeeder T2.asset"),
    # --- Defences ---
    Export("MGTurret", B, (
        Part("Entity/252 turret0.asset", "Base"),
        Part("Entity/252 turret1.asset", "Turret", position=(0.0, 1.573, 0.0), frames=(119, 119)),
        Part("Entity/252 turret2.asset", "Gun", position=(0.0, 2.123, 0.0), frames=(120, 179)),
    )),
    Export("OrbitalCannon", B, (
        Part("Entity/601 OrbitalCannon 0.asset", "Base"),
        Part("Entity/601 OrbitalCannon 1.asset", "Turret"),
        Part("Entity/601 OrbitalCannon 2.asset", "Gun", position=(0.0, 7.179, 0.0), rotation=(90.0, 0.0, 0.0)),
    ), clip="Activate"),
    # --- Units ---
    one("ConstructionBot",     E, "Entity/251 ConstructionBot.asset"),
    Export("GatlingBot", E, (
        Part("Entity/253 GatlingBot 0.asset", "Body"),
        Part("Entity/253 GatlingBot 1.asset", "Ring", position=(0.0, -0.205, 0.0)),
        Part("Entity/253 GatlingBot 2.asset", "Gun", position=(-0.09, -0.595, 0.0)),
    )),
    Export("LaserDrone", E, (
        Part("Entity/289 LaserDrone 0.asset", "Body"),
        Part("Entity/289 LaserDrone 1.asset", "Ring", position=(0.0, -0.205, 0.0)),
        Part("Entity/289 LaserDrone 2.asset", "Gun", position=(-0.09, -0.595, 0.0)),
    )),
    Export("Tank", E, (
        Part("Entity/275 Tank 0.asset", "Body"),
        Part("Entity/275 Tank 1.asset", "Turret", position=(-0.735, 0.0, 0.0)),
        Part("Entity/275 Tank 2.asset", "Gun", position=(0.0, 0.649, 0.0)),
        Part("Entity/275 Tank 3.asset", "Second turret", position=(-1.115, 1.256, -0.342)),
        Part("Entity/275 Tank 4.asset", "Second gun", position=(-1.115, 1.636, -0.342)),
    )),
    Export("EnemyBot", E, (
        Part("Entity/255 EnemyBot 0.asset", "Body"),
        Part("Entity/255 EnemyBot 1.asset", "Ring"),
        Part("Entity/255 EnemyBot 2.asset", "Gun", position=(-0.0179, -0.474, 0.0)),
    )),
    Export("EnemyTurret", E, (
        Part("Entity/256 EnemyTurret 0.asset", "Base"),
        Part("Entity/256 EnemyTurret 1.asset", "Gun", position=(0.0, 1.33, 0.0), rise_to=1.83),
    ), clip="Activate"),
    one("EnemyNest",           E, "Entity/257 EnemyNest.asset"),
    one("EnemyNestT2",         E, "Entity/266 EnemyNestT2.asset"),
    one("EnemyNestT3",         E, "Entity/268 EnemyNestT3.asset"),
    # --- Ships ---
    Export("Frigate", S, (
        Part("Ships/1100 Frigate 1.asset", "Hull", scale=2.0),
        Part("Ships/1100 Frigate 2.asset", "Turret", scale=2.0),
    )),
    ship("Cruiser",    "Ships/Cruiser 0.asset",    "Ships/Cruiser 1.asset",    CRUISER_TURRETS),
    ship("Battleship", "Ships/Battleship 0.asset", "Ships/Battleship 1.asset", BATTLESHIP_TURRETS),
    one("BattleshipTurret",    S, "Ships/Battleship 1.asset"),
    # Planets are left out: their surfaces are textures (the CC BY maps the kit may not publish).
]
# fmt: on


# ---------------------------------------------------------------------------
# Unity YAML (the subset Unity writes: block maps, "- " lists, one-line {flow} maps)

DOC_HEADER = re.compile(r"^--- !u!(\d+) &(-?\d+)")


def split_documents(text: str) -> dict[int, tuple[int, list[str]]]:
    """fileID -> (class id, raw lines) for every object in a Unity YAML file."""
    docs: dict[int, tuple[int, list[str]]] = {}
    lines: list[str] | None = None
    for line in text.split("\n"):
        if line.startswith("--- "):
            m = DOC_HEADER.match(line)
            lines = []
            if m:
                docs[int(m.group(2))] = (int(m.group(1)), lines)
        elif lines is not None:
            lines.append(line)
    return docs


def parse_scalar(s: str):
    s = s.strip()
    if s.startswith("{") and s.endswith("}"):
        out = {}
        body = s[1:-1].strip()
        if body:
            for part in body.split(","):
                key, _, value = part.partition(":")
                out[key.strip()] = parse_scalar(value)
        return out
    if s == "[]":
        return []
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1]
    return s


def parse_block(lines: list[str]):
    """Parse one document's lines into nested dicts and lists of strings."""
    lines = [ln for ln in lines if ln.strip()]
    pos = 0

    def indent_of(s: str) -> int:
        return len(s) - len(s.lstrip(" "))

    def is_item(s: str) -> bool:
        return s == "-" or s.startswith("- ")

    def parse_node(indent: int):
        return parse_seq(indent) if is_item(lines[pos][indent:]) else parse_map(indent)

    def parse_map(indent: int) -> dict:
        nonlocal pos
        out: dict = {}
        last = None
        while pos < len(lines):
            line = lines[pos]
            ind = indent_of(line)
            if ind < indent:
                break
            body = line[ind:]
            if ind > indent:  # a plain scalar that Unity wrapped onto the next line
                if last is not None and isinstance(out[last], str):
                    out[last] += " " + body.strip()
                pos += 1
                continue
            if is_item(body):
                break
            key, _, rest = body.partition(":")
            pos += 1
            last = key
            if rest.strip():
                out[key] = parse_scalar(rest)
            elif pos < len(lines):
                nxt = lines[pos]
                ni = indent_of(nxt)
                if ni > indent:
                    out[key] = parse_node(ni)
                elif ni == indent and is_item(nxt[ni:]):
                    out[key] = parse_seq(indent)
                else:
                    out[key] = ""
            else:
                out[key] = ""
        return out

    def parse_seq(indent: int) -> list:
        nonlocal pos
        out: list = []
        while pos < len(lines):
            line = lines[pos]
            if indent_of(line) != indent or not is_item(line[indent:]):
                break
            rest = line[indent + 2 :]
            key, colon, _ = rest.partition(":")
            if rest.startswith(("{", "'", '"')) or not colon or " " in key:
                out.append(parse_scalar(rest))
                pos += 1
            else:  # a map item: re-read this line as its first key
                lines[pos] = " " * (indent + 2) + rest
                out.append(parse_map(indent + 2))
        return out

    return parse_map(0) if lines else {}


class UnityFile:
    def __init__(self, text: str):
        self.docs = split_documents(text)
        self._parsed: dict[int, dict] = {}

    def get(self, file_id: int) -> tuple[int, dict]:
        cls, lines = self.docs[file_id]
        if file_id not in self._parsed:
            body = parse_block(lines)
            self._parsed[file_id] = next(iter(body.values())) if body else {}
        return cls, self._parsed[file_id]

    def root(self) -> dict:
        """The DirectScriptable (the only MonoBehaviour in a DirectData asset)."""
        for fid, (cls, _) in self.docs.items():
            if cls == 114:
                return self.get(fid)[1]
        raise ValueError("no MonoBehaviour in file")


def ints(hex_text: str) -> list[int]:
    data = bytes.fromhex(hex_text or "")
    return list(struct.unpack(f"<{len(data) // 4}i", data))


def ref(value) -> tuple[int, str | None]:
    return int(value["fileID"]), value.get("guid")


# ---------------------------------------------------------------------------
# Meshes, animation textures and materials

# VertexAttributeFormat -> (struct code, bytes, divisor for normalised formats)
VERTEX_FORMATS = {
    0: ("f", 4, None), 1: ("e", 2, None), 2: ("B", 1, 255.0), 3: ("b", 1, 127.0),
    4: ("H", 2, 65535.0), 5: ("h", 2, 32767.0), 6: ("B", 1, None), 7: ("b", 1, None),
    8: ("H", 2, None), 9: ("h", 2, None), 10: ("I", 4, None), 11: ("i", 4, None),
}  # fmt: skip
POSITION, NORMAL, TEXCOORD0 = 0, 1, 4


class MeshData:
    """A Unity Mesh as plain lists, in Unity's left-handed space."""

    def __init__(self, mesh: dict, label: str):
        self.name = mesh.get("m_Name", "")
        if str(mesh.get("m_MeshCompression", "0")) != "0":
            raise ValueError(f"{label}: compressed meshes are not supported")
        vd = mesh["m_VertexData"]
        self.count = int(vd["m_VertexCount"])
        data = bytes.fromhex(vd.get("_typelessdata", "") or "")
        if len(data) < int(vd.get("m_DataSize", 0) or 0):
            raise ValueError(f"{label}: vertex data is stored outside the asset")
        channels = vd["m_Channels"]
        stream_end: dict[int, int] = {}
        for ch in channels:
            dim = int(ch["dimension"]) & 0xF
            if dim:
                size = VERTEX_FORMATS[int(ch["format"])][1] * dim
                stream = int(ch["stream"])
                stream_end[stream] = max(stream_end.get(stream, 0), int(ch["offset"]) + size)
        strides = {s: (end + 3) // 4 * 4 for s, end in stream_end.items()}
        starts, offset = {}, 0
        for s in sorted(strides):
            starts[s] = offset
            offset = (offset + strides[s] * self.count + 15) // 16 * 16

        def read(index: int) -> list[tuple] | None:
            if index >= len(channels):
                return None
            ch = channels[index]
            dim = int(ch["dimension"]) & 0xF
            if not dim:
                return None
            code, _, norm = VERTEX_FORMATS[int(ch["format"])]
            stream = int(ch["stream"])
            fmt = struct.Struct("<" + code * dim)
            base, stride = starts[stream] + int(ch["offset"]), strides[stream]
            values = [fmt.unpack_from(data, base + i * stride) for i in range(self.count)]
            if norm:
                values = [tuple(v / norm for v in row) for row in values]
            return values

        self.positions = read(POSITION)
        self.normals = read(NORMAL)
        self.uvs = read(TEXCOORD0)
        index_code = "I" if str(mesh.get("m_IndexFormat", "0")) == "1" else "H"
        raw = bytes.fromhex(mesh.get("m_IndexBuffer", "") or "")
        self.index_size = struct.calcsize(index_code)
        self.indices = list(struct.unpack(f"<{len(raw) // self.index_size}{index_code}", raw))
        self.submeshes = mesh["m_SubMeshes"]

    def triangles(self, submesh: int) -> list[int]:
        sm = self.submeshes[min(submesh, len(self.submeshes) - 1)]
        if str(sm.get("topology", "0")) != "0":  # lines and points are not drawn as solids
            return []
        first = int(sm["firstByte"]) // self.index_size
        count = int(sm["indexCount"])
        base = int(sm.get("baseVertex", 0) or 0)
        return [i + base for i in self.indices[first : first + count]]


def load_frames(tex: dict, frames: int) -> list[list[tuple[float, ...]]]:
    """Per-frame 3x4 part-to-root matrices (rows), as DirectBakerUtils.CookAnimTex packs them."""
    width, height = int(tex["m_Width"]), int(tex["m_Height"])
    if int(tex["m_TextureFormat"]) != 20 or height != 3:
        raise ValueError(f"unexpected animation texture {tex.get('m_Name')}: format {tex['m_TextureFormat']}, {width}x{height}")
    data = bytes.fromhex(tex.get("_typelessdata", "") or "")
    values = struct.unpack(f"<{width * height * 4}f", data[: width * height * 16])
    out = []
    for f in range(min(max(frames, 1), width)):
        out.append([values[(r * width + f) * 4 : (r * width + f) * 4 + 4] for r in range(3)])
    return out


# Building colours (BuildingPaint.cs): bare metal shines, paint is flat.
METALS = {0x4C5259: "Grey metal", 0x23272B: "Dark grey metal"}
PAINTS = {
    0xD8DADA: "White paint", 0x0F1113: "Black paint", 0xC67E1A: "Yellow paint",
    0xA81012: "Red paint", 0x20703C: "Green paint", 0x2058B0: "Blue paint",
}  # fmt: skip


def colour_key(c: tuple[float, float, float]) -> int:
    if max(c) > 1.001:
        return -1
    ch = [int(math.floor(min(max(v, 0.0), 1.0) * 255.0 + 0.5)) for v in c]
    return ch[0] << 16 | ch[1] << 8 | ch[2]


def rgba(value) -> tuple[float, float, float, float]:
    return tuple(float(value.get(k, 0)) for k in "rgba")  # type: ignore[return-value]


class ShaderInfo:
    """Which shader properties exist, so a material is read like Material.HasProperty does."""

    def __init__(self, repo: GitRepo):
        self.repo = repo
        self.cache: dict[str, str] = {}

    def text(self, guid: str | None) -> str:
        if not guid:
            return ""
        if guid not in self.cache:
            text = ""
            out = subprocess.run(
                ["git", "-C", self.repo.root, "grep", "-l", f"^guid: {guid}", "HEAD", "--", "*.meta"],
                capture_output=True,
                text=True,
            ).stdout.split("\n")
            meta = next((ln for ln in out if ln), "")
            if meta:
                path = meta.split(":", 1)[1][: -len(".meta")]
                text = subprocess.run(
                    ["git", "-C", self.repo.root, "show", f"HEAD:{path}"], capture_output=True, text=True, errors="replace"
                ).stdout
            self.cache[guid] = text
        return self.cache[guid]

    def has(self, guid: str | None, prop: str) -> bool:
        return f'"{prop}"' in self.text(guid) or f"{prop} (" in self.text(guid) or f"{prop}(" in self.text(guid)


def material_spec(mat: dict, shaders: ShaderInfo) -> dict:
    """A glTF material for a DirectData material, read the way PrimitiveIndirectHelpers reads it."""
    props = mat.get("m_SavedProperties", {})
    colours = {k: rgba(v) for item in props.get("m_Colors", []) for k, v in item.items()}
    floats = {k: float(v) for item in props.get("m_Floats", []) for k, v in item.items()}
    shader = ref(mat["m_Shader"])[1] if isinstance(mat.get("m_Shader"), dict) else None
    name = re.sub(r"^Mat_\d+_", "", mat.get("m_Name", "Material"))
    spec: dict = {"name": name, "doubleSided": floats.get("_Cull", 2) == 0}

    if shaders.has(shader, "_HDRColor") and "_HDRColor" in colours:
        # Glowing parts: an HDR colour drawn unlit (molten metal, reactor cores).
        r, g, b, _ = colours["_HDRColor"]
        peak = max(r, g, b, 1e-6)
        spec["pbrMetallicRoughness"] = {
            "baseColorFactor": [r / peak, g / peak, b / peak, 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 1.0,
        }
        spec["emissiveFactor"] = [r / peak, g / peak, b / peak]
        if peak > 1.0:
            spec["extensions"] = {"KHR_materials_emissive_strength": {"emissiveStrength": round(peak, 4)}}
        return spec

    if shaders.has(shader, "_Fresnel_Color") and "_Fresnel_Color" in colours:
        r, g, b, a = colours["_Fresnel_Color"]
    else:
        r, g, b, a = colours.get("_DiffuseColor", (1.0, 0.0, 1.0, 1.0))
    key = colour_key((r, g, b))
    if key in METALS:
        spec["name"] = METALS[key]
        metallic, roughness = 0.0, 0.32  # DaySmoothness .68
    elif key in PAINTS:
        spec["name"] = PAINTS[key]
        metallic, roughness = 0.0, 0.75  # BeltDaySmoothness .25
    else:
        metallic, roughness = 0.0, 0.5
    alpha = 1.0
    if floats.get("_Surface", 0) == 1:
        alpha = min(max(a, 0.0), 1.0)
        spec["alphaMode"] = "BLEND"
    # The game uploads these raw values into a linear texture (megaPartColorLut) and shades with them
    # unconverted, so they are written as they are: converting them from sRGB renders far darker than the game.
    spec["pbrMetallicRoughness"] = {
        "baseColorFactor": [round(min(max(v, 0.0), 1.0), 6) for v in (r, g, b)] + [alpha],
        "metallicFactor": metallic,
        "roughnessFactor": roughness,
    }
    return spec


# ---------------------------------------------------------------------------
# Unity (left-handed, Y up) to glTF (right-handed, Y up): mirror X.


def to_gltf_matrix(rows) -> list[list[float]]:
    s = (-1.0, 1.0, 1.0)
    return [[rows[i][j] * s[i] * s[j] for j in range(3)] + [rows[i][3] * s[i]] for i in range(3)]


def decompose(m: list[list[float]]):
    """3x4 matrix -> (translation, rotation xyzw, scale, shear error)."""
    t = [m[0][3], m[1][3], m[2][3]]
    cols = [[m[0][j], m[1][j], m[2][j]] for j in range(3)]
    scale = [math.sqrt(sum(v * v for v in c)) for c in cols]
    det = (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )
    if det < 0:
        scale[0] = -scale[0]
    if min(abs(s) for s in scale) < 1e-9:
        return t, None, scale, 0.0
    r = [[cols[j][i] / scale[j] for j in range(3)] for i in range(3)]
    shear = max(
        abs(sum(r[k][a] * r[k][b] for k in range(3))) for a, b in ((0, 1), (0, 2), (1, 2))
    )
    trace = r[0][0] + r[1][1] + r[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        q = [(r[2][1] - r[1][2]) / s, (r[0][2] - r[2][0]) / s, (r[1][0] - r[0][1]) / s, 0.25 * s]
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        s = math.sqrt(1.0 + r[0][0] - r[1][1] - r[2][2]) * 2
        q = [0.25 * s, (r[0][1] + r[1][0]) / s, (r[0][2] + r[2][0]) / s, (r[2][1] - r[1][2]) / s]
    elif r[1][1] > r[2][2]:
        s = math.sqrt(1.0 + r[1][1] - r[0][0] - r[2][2]) * 2
        q = [(r[0][1] + r[1][0]) / s, 0.25 * s, (r[1][2] + r[2][1]) / s, (r[0][2] - r[2][0]) / s]
    else:
        s = math.sqrt(1.0 + r[2][2] - r[0][0] - r[1][1]) * 2
        q = [(r[0][2] + r[2][0]) / s, (r[1][2] + r[2][1]) / s, 0.25 * s, (r[1][0] - r[0][1]) / s]
    n = math.sqrt(sum(v * v for v in q))
    return t, [v / n for v in q], scale, shear


def split_shear(mats: list[list[list[float]]]):
    """Matrices that shear (a part turning under a parent scaled unevenly) as a fixed parent L and rigid
    children N_f with M_f = L N_f, which glTF can hold. None if the parent's stretch changes over the clip."""

    def lin(m):
        return [row[:3] for row in m]

    def gram(m):
        a = lin(m)
        return [[sum(a[i][k] * a[j][k] for k in range(3)) for j in range(3)] for i in range(3)]

    g0 = gram(mats[0])
    size = max(abs(v) for row in g0 for v in row) or 1.0
    if any(max(abs(a - b) for ra, rb in zip(gram(m), g0) for a, b in zip(ra, rb)) > 1e-3 * size for m in mats):
        return None
    # Jacobi eigen-decomposition of the symmetric G = M M^T = V D V^T.
    a = [row[:] for row in g0]
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(60):
        if sum(a[i][j] ** 2 for i, j in ((0, 1), (0, 2), (1, 2))) < 1e-24:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if abs(a[p][q]) < 1e-18:
                continue
            theta = (a[q][q] - a[p][p]) / (2 * a[p][q])
            t = math.copysign(1.0, theta) / (abs(theta) + math.sqrt(theta * theta + 1))
            c = 1 / math.sqrt(t * t + 1)
            sn = t * c
            for k in range(3):
                a[k][p], a[k][q] = c * a[k][p] - sn * a[k][q], sn * a[k][p] + c * a[k][q]
            for k in range(3):
                a[p][k], a[q][k] = c * a[p][k] - sn * a[q][k], sn * a[p][k] + c * a[q][k]
            for k in range(3):
                v[k][p], v[k][q] = c * v[k][p] - sn * v[k][q], sn * v[k][p] + c * v[k][q]
    stretch = [math.sqrt(max(a[i][i], 0.0)) for i in range(3)]
    if min(stretch) < 1e-9:
        return None
    det = (
        v[0][0] * (v[1][1] * v[2][2] - v[1][2] * v[2][1])
        - v[0][1] * (v[1][0] * v[2][2] - v[1][2] * v[2][0])
        + v[0][2] * (v[1][0] * v[2][1] - v[1][1] * v[2][0])
    )
    if det < 0:
        for k in range(3):
            v[k][0] = -v[k][0]
    parent = [[v[i][j] * stretch[j] for j in range(3)] + [0.0] for i in range(3)]
    inv = [[v[j][i] / stretch[i] for j in range(3)] for i in range(3)]  # L^-1 = S^-1 V^T
    children = [[[sum(inv[i][k] * m[k][j] for k in range(3)) for j in range(4)] for i in range(3)] for m in mats]
    return parent, children


# ---------------------------------------------------------------------------
# glTF writer


class Gltf:
    def __init__(self):
        self.bin = bytearray()
        self.doc: dict = {
            "asset": {"version": "2.0", "generator": "Iron Inc community kit (tools/export_animated.py)"},
            "scene": 0,
            "scenes": [{"nodes": []}],
            "nodes": [],
            "meshes": [],
            "materials": [],
            "accessors": [],
            "bufferViews": [],
        }

    def accessor(self, values: list, kind: str, component: int = 5126, target: int | None = None, minmax: bool = False) -> int:
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[kind]
        code = {5126: "f", 5123: "H", 5125: "I"}[component]
        flat = values if width == 1 else [v for row in values for v in row]
        data = struct.pack(f"<{len(flat)}{code}", *flat)
        while len(self.bin) % 4:
            self.bin.append(0)
        view = {"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(data)}
        if target:
            view["target"] = target
        self.bin += data
        self.doc["bufferViews"].append(view)
        acc = {"bufferView": len(self.doc["bufferViews"]) - 1, "componentType": component, "count": len(values), "type": kind}
        if minmax:
            rows = values if width > 1 else [(v,) for v in values]
            acc["min"] = [min(r[i] for r in rows) for i in range(width)]
            acc["max"] = [max(r[i] for r in rows) for i in range(width)]
        self.doc["accessors"].append(acc)
        return len(self.doc["accessors"]) - 1

    def glb(self) -> bytes:
        doc = {k: v for k, v in self.doc.items() if v != []}
        doc["buffers"] = [{"byteLength": len(self.bin)}]
        js = json.dumps(doc, separators=(",", ":")).encode()
        js += b" " * (-len(js) % 4)
        bin_ = bytes(self.bin) + b"\0" * (-len(self.bin) % 4)
        total = 12 + 8 + len(js) + 8 + len(bin_)
        return (
            struct.pack("<4sII", b"glTF", 2, total)
            + struct.pack("<I4s", len(js), b"JSON")
            + js
            + struct.pack("<I4s", len(bin_), b"BIN\0")
            + bin_
        )


def r6(v: float) -> float:
    return float(f"{v:.6g}") if abs(v) > 1e-12 else 0.0


def unity_euler_to_quat(e: tuple[float, float, float]) -> list[float]:
    """Unity Euler angles (degrees, applied Z, X, Y) to a quaternion (x, y, z, w)."""

    def axis(i: int, deg: float) -> list[float]:
        q = [0.0, 0.0, 0.0, math.cos(math.radians(deg) / 2)]
        q[i] = math.sin(math.radians(deg) / 2)
        return q

    def mul(a: list[float], b: list[float]) -> list[float]:
        ax, ay, az, aw = a
        bx, by, bz, bw = b
        return [
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz,
        ]

    return mul(mul(axis(1, e[1]), axis(0, e[0])), axis(2, e[2]))


class Sources:
    """DirectData files read from the game repository, parsed once per run."""

    def __init__(self, repo: GitRepo, tree: dict):
        self.repo, self.tree = repo, tree
        self.files: dict[str, UnityFile] = {}

    def sha(self, source: str) -> str:
        return self.tree[f"{DIRECT_DATA}/{source}"][0]

    def get(self, source: str) -> UnityFile:
        if source not in self.files:
            self.files[source] = UnityFile(self.repo.read(self.sha(source)).decode("utf-8", "replace"))
        return self.files[source]


def frame_sequence(frames: list, part: Part) -> tuple[list, bool]:
    """The frames a part plays, and whether they loop."""
    if part.frames is None:
        return frames, True
    first, last = (min(f, len(frames) - 1) for f in part.frames)
    if first == last:
        return [frames[first]], False
    return frames[first : last + 1] + [frames[first]], True


def geometry(md: MeshData, sub: int):
    """(positions, normals, uvs, indices) of one submesh in glTF space, unused vertices dropped."""
    tris = md.triangles(sub)
    if not tris:
        return None
    remap: dict[int, int] = {}
    order: list[int] = []
    for v in tris:
        if v not in remap:
            remap[v] = len(order)
            order.append(v)
    idx = [remap[v] for v in tris]
    for t in range(0, len(idx) - 2, 3):  # mirroring X flips the winding
        idx[t + 1], idx[t + 2] = idx[t + 2], idx[t + 1]
    pos = [(-md.positions[v][0], md.positions[v][1], md.positions[v][2]) for v in order]
    nrm = None
    if md.normals:
        nrm = []
        for v in order:
            x, y, z = -md.normals[v][0], md.normals[v][1], md.normals[v][2]
            n = math.sqrt(x * x + y * y + z * z) or 1.0
            nrm.append((x / n, y / n, z / n))
    uv = [(md.uvs[v][0], 1.0 - md.uvs[v][1]) for v in order] if md.uvs else None
    return pos, nrm, uv, idx


def transform_geometry(geom, m):
    """The geometry with a 3x4 matrix baked into it."""
    pos, nrm, uv, idx = geom
    out_pos = [tuple(sum(m[i][k] * p[k] for k in range(3)) + m[i][3] for i in range(3)) for p in pos]
    out_nrm = None
    if nrm:
        a = [row[:3] for row in m]
        cof = [[a[(i + 1) % 3][(j + 1) % 3] * a[(i + 2) % 3][(j + 2) % 3] - a[(i + 1) % 3][(j + 2) % 3] * a[(i + 2) % 3][(j + 1) % 3] for j in range(3)] for i in range(3)]
        out_nrm = []
        for n in nrm:  # the cofactor matrix carries normals (the inverse transpose, up to scale)
            v = [sum(cof[i][k] * n[k] for k in range(3)) for i in range(3)]
            length = math.sqrt(sum(x * x for x in v)) or 1.0
            out_nrm.append(tuple(x / length for x in v))
    return out_pos, out_nrm, uv, idx


def add_mesh(g: "Gltf", name: str, geom, material: int, targets=None) -> int:
    pos, nrm, uv, idx = geom
    attrs = {"POSITION": g.accessor(pos, "VEC3", target=34962, minmax=True)}
    if nrm:
        attrs["NORMAL"] = g.accessor(nrm, "VEC3", target=34962)
    if uv:
        attrs["TEXCOORD_0"] = g.accessor(uv, "VEC2", target=34962)
    comp = 5125 if len(pos) > 0xFFFF else 5123
    prim = {"attributes": attrs, "indices": g.accessor(idx, "SCALAR", comp, target=34963), "material": material}
    mesh = {"name": name, "primitives": [prim]}
    if targets:
        prim["targets"] = []
        for tpos, tnrm, _, _ in targets:
            target = {"POSITION": g.accessor([tuple(a - b for a, b in zip(p, q)) for p, q in zip(tpos, pos)], "VEC3", minmax=True)}
            if nrm and tnrm:
                target["NORMAL"] = g.accessor([tuple(a - b for a, b in zip(p, q)) for p, q in zip(tnrm, nrm)], "VEC3")
            prim["targets"].append(target)
        mesh["weights"] = [0.0] * len(targets)
    g.doc["meshes"].append(mesh)
    return len(g.doc["meshes"]) - 1


def export_one(exp: Export, sources: Sources, shaders: ShaderInfo) -> tuple[bytes, list[str]]:
    notes: list[str] = []
    g = Gltf()
    root_node = {"name": exp.name, "children": []}
    g.doc["nodes"].append(root_node)
    g.doc["scenes"][0]["nodes"].append(0)
    g.doc["asset"]["extras"] = {
        "sources": [f"{DIRECT_DATA}/{src}" for src in dict.fromkeys(p.source for p in exp.parts)],
        "frames_per_second": BAKE_FPS,
    }

    meshes: dict[tuple, MeshData] = {}
    geometries: dict[tuple, tuple | None] = {}
    gltf_meshes: dict[tuple, int] = {}
    baked: list[tuple] = []  # parts whose matrices shear: (node, geometry, name, material, matrices)
    materials: dict[str, int] = {}
    animated: list[tuple[int, list]] = []  # (node, per-frame (t, q, s))
    rising: list[tuple[int, list[float], float]] = []  # (group node, start translation, end y)
    used_extensions: set[str] = set()

    for part in exp.parts:
        uf = sources.get(part.source)
        root = uf.root()
        mesh_refs = root.get("meshes", []) or []
        mat_refs = root.get("materials", []) or []
        tex_refs = root.get("animationTextures", []) or []
        max_frames = ints(root.get("maxFrames", ""))
        submeshes = ints(root.get("submeshIndices", ""))
        count = min(len(mesh_refs), len(mat_refs), len(tex_refs), len(max_frames))

        parent = root_node
        if part.name:
            group = {"name": part.name, "children": []}
            x, y, z = part.position
            if any(part.position):
                group["translation"] = [r6(-x), r6(y), r6(z)]
            if any(part.rotation):
                qx, qy, qz, qw = unity_euler_to_quat(part.rotation)
                group["rotation"] = [r6(qx), r6(-qy), r6(-qz), r6(qw)]
            if part.scale != 1.0:
                group["scale"] = [part.scale] * 3
            g.doc["nodes"].append(group)
            root_node["children"].append(len(g.doc["nodes"]) - 1)
            parent = group
            if part.rise_to is not None:
                rising.append((len(g.doc["nodes"]) - 1, [-x, y, z], part.rise_to))
        elif any(part.position) or any(part.rotation) or part.scale != 1.0:
            raise ValueError(f"{part.source}: a placed part needs a name")
        names: dict[str, int] = {}

        for i in range(count):
            mesh_id, mesh_guid = ref(mesh_refs[i])
            mat_id, mat_guid = ref(mat_refs[i])
            tex_id, tex_guid = ref(tex_refs[i])
            if mesh_guid or mat_guid or tex_guid or mesh_id == 0:
                notes.append(f"{part.source} part {i}: refers to another asset; skipped")
                continue
            if (part.source, mesh_id) not in meshes:
                meshes[part.source, mesh_id] = MeshData(uf.get(mesh_id)[1], f"{part.source} mesh {mesh_id}")
            md = meshes[part.source, mesh_id]
            sub = submeshes[i] if i < len(submeshes) else 0

            spec = material_spec(uf.get(mat_id)[1], shaders)
            spec_key = json.dumps(spec, sort_keys=True)
            if spec_key not in materials:
                g.doc["materials"].append(spec)
                materials[spec_key] = len(g.doc["materials"]) - 1
                used_extensions.update(spec.get("extensions", {}))

            gkey = (part.source, mesh_id, sub)
            if gkey not in geometries:
                geometries[gkey] = geometry(md, sub)
            if geometries[gkey] is None:
                notes.append(f"{part.source} part {i}: no triangles; skipped")
                continue
            mesh_name = re.sub(r"^Mesh_\d+_", "", md.name) or f"Part {i}"
            material = materials[spec_key]

            frames, _ = frame_sequence(load_frames(uf.get(tex_id)[1], max_frames[i]), part)
            mats = [to_gltf_matrix(f) for f in frames]
            trs = [decompose(m) for m in mats]
            base = re.sub(r"^Mesh_\d+_", "", md.name).replace("Merged_", "") or f"Part {i}"
            names[base] = names.get(base, 0) + 1
            node = {"name": base if names[base] == 1 else f"{base} {names[base]}"}
            holder = parent
            if max(t[3] for t in trs) > 1e-3:
                split = split_shear(mats)
                if split:  # a fixed uneven stretch above a rigid part: a parent node holds it
                    _, pq, ps, _ = decompose(split[0])
                    pivot = {"name": f"{node['name']} stretch", "children": [], "rotation": [r6(x) for x in pq], "scale": [r6(x) for x in ps]}
                    g.doc["nodes"].append(pivot)
                    holder["children"].append(len(g.doc["nodes"]) - 1)
                    holder = pivot
                    trs = [decompose(m) for m in split[1]]
                else:  # no node hierarchy holds it: bake the matrices into the vertices
                    g.doc["nodes"].append(node)
                    holder["children"].append(len(g.doc["nodes"]) - 1)
                    baked.append((len(g.doc["nodes"]) - 1, geometries[gkey], mesh_name, material, mats))
                    continue

            key = (gkey, material)
            if key not in gltf_meshes:
                gltf_meshes[key] = add_mesh(g, mesh_name, geometries[gkey], material)
            node["mesh"] = gltf_meshes[key]
            t0, q0, s0, _ = trs[0]
            q0 = q0 or [0.0, 0.0, 0.0, 1.0]
            if any(abs(v) > 1e-9 for v in t0):
                node["translation"] = [r6(v) for v in t0]
            if abs(q0[3]) < 1 - 1e-9:
                node["rotation"] = [r6(v) for v in q0]
            if any(abs(v - 1) > 1e-9 for v in s0):
                node["scale"] = [r6(v) for v in s0]
            g.doc["nodes"].append(node)
            node_index = len(g.doc["nodes"]) - 1
            holder["children"].append(node_index)
            if len(trs) > 1:
                animated.append((node_index, trs))

    frame_count = max([len(trs) for _, trs in animated] + [len(m) for *_, m in baked] + [1])

    def wrap(seq: list, f: int):
        """Frame f of a clip that repeats when it is shorter than the export's (the game wraps each part)."""
        return seq[f] if f < len(seq) else seq[f % (len(seq) - 1)]

    samplers, channels = [], []
    time_acc = None

    def add_track(node_index: int, path: str, values: list, kind: str, times: list[float] | None = None):
        nonlocal time_acc
        first = values[0]
        if times is None and all(max(abs(a - b) for a, b in zip(v, first)) < 1e-6 for v in values):
            return  # constant: the node's rest pose already holds it
        if times is None:
            if time_acc is None:
                time_acc = g.accessor([f / BAKE_FPS for f in range(frame_count)], "SCALAR", minmax=True)
            inp = time_acc
        else:
            inp = g.accessor(times, "SCALAR", minmax=True)
        out = g.accessor([r6(x) for v in values for x in v] if kind == "SCALAR" else [[r6(x) for x in v] for v in values], kind)
        samplers.append({"input": inp, "output": out, "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node_index, "path": path}})

    for node_index, trs in animated:
        seq = [wrap(trs, f) for f in range(frame_count)]
        rots, last = [], [0.0, 0.0, 0.0, 1.0]
        for _, q, _, _ in seq:
            q = q or last  # hold the rotation through frames where a part is scaled to nothing
            if sum(a * b for a, b in zip(q, last)) < 0:
                q = [-v for v in q]
            rots.append(q)
            last = q
        add_track(node_index, "translation", [t for t, _, _, _ in seq], "VEC3")
        add_track(node_index, "rotation", rots, "VEC4")
        add_track(node_index, "scale", [s for _, _, s, _ in seq], "VEC3")
    for node_index, start, end_y in rising:
        steps = [start[:1] + [start[1] + (end_y - start[1]) * f / max(frame_count - 1, 1)] + start[2:] for f in range(frame_count)]
        add_track(node_index, "translation", steps, "VEC3")
    for node_index, geom, mesh_name, material, mats in baked:
        # Morph targets sampled every MORPH_STEP frames, cross-faded in turn by the weights.
        picks = sorted({*range(0, frame_count, MORPH_STEP), frame_count - 1}) if len(mats) > 1 else [0]
        shapes = [transform_geometry(geom, wrap(mats, f)) for f in picks]
        node = g.doc["nodes"][node_index]
        node["mesh"] = add_mesh(g, mesh_name, shapes[0], material, shapes[1:] if len(shapes) > 1 else None)
        if len(shapes) > 1:
            n = len(shapes) - 1
            weights = [[1.0 if t == k - 1 else 0.0 for t in range(n)] for k in range(len(shapes))]
            add_track(node_index, "weights", weights, "SCALAR", times=[f / BAKE_FPS for f in picks])
            notes.append(f"{mesh_name}: stretches as it turns; baked as {n} morph targets")
    if channels:
        g.doc["animations"] = [{"name": exp.clip, "samplers": samplers, "channels": channels}]
    else:
        notes.append("no animated parts")

    if used_extensions:
        g.doc["extensionsUsed"] = sorted(used_extensions)
    return g.glb(), notes


# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help="only rebuild these exports")
    parser.add_argument("--all", action="store_true", help="rebuild every export even if its sources are unchanged")
    parser.add_argument("--list", action="store_true", help="list the exports and exit")
    args = parser.parse_args()

    if args.list:
        for exp in EXPORTS:
            srcs = ", ".join(dict.fromkeys(p.source for p in exp.parts))
            print(f"Exports/{exp.folder}/{exp.name}.glb  <-  {srcs}")
        return 0

    game = GitRepo(SOURCES["game"])
    if not game.available():
        print(f"Game repository not found at {SOURCES['game']} (set IRON_INC_GAME).", file=sys.stderr)
        return 1
    unknown = set(args.names) - {e.name for e in EXPORTS}
    if unknown:
        print(f"Unknown export(s): {', '.join(sorted(unknown))} (see --list)", file=sys.stderr)
        return 1

    sources = Sources(game, game.tree(DIRECT_DATA))
    shaders = ShaderInfo(game)
    old = json.loads(INDEX_PATH.read_text()) if INDEX_PATH.exists() else {"version": 0, "files": {}}
    old_files = old.get("files", {})
    rebuild_all = args.all or old.get("version") != EXPORTER_VERSION
    files: dict = {}
    written, unchanged, failed = [], [], []

    for exp in EXPORTS:
        dest = f"Exports/{exp.folder}/{exp.name}.glb"
        target = REPO / dest
        prev = old_files.get(dest)
        if args.names and exp.name not in args.names:
            if prev:
                files[dest] = prev
            continue
        missing = [p.source for p in exp.parts if f"{DIRECT_DATA}/{p.source}" not in sources.tree]
        if missing:
            failed.append(f"{dest}: {', '.join(missing)} not committed in the game repository")
            continue
        shas = {f"{DIRECT_DATA}/{src}": sources.sha(src) for src in dict.fromkeys(p.source for p in exp.parts)}
        if not rebuild_all and not args.names and prev and prev.get("sources") == shas and target.exists():
            files[dest] = prev
            unchanged.append(dest)
            continue
        try:
            data, notes = export_one(exp, sources, shaders)
        except Exception as e:  # report and carry on with the rest
            failed.append(f"{dest}: {type(e).__name__}: {e}")
            continue
        if len(data) > MAX_FILE_BYTES:
            failed.append(f"{dest}: {human(len(data))} is over the {human(MAX_FILE_BYTES)} limit")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        files[dest] = {"sources": shas, "size": len(data)}
        written.append((dest, len(data), notes))

    removed = []
    for dest in sorted(set(old_files) - set(files)):
        if any(f"Exports/{e.folder}/{e.name}.glb" == dest for e in EXPORTS):
            files[dest] = old_files[dest]  # failed this run: keep the last good export
            continue
        target = REPO / dest
        if target.exists():
            target.unlink()
        removed.append(dest)
    game.close()

    INDEX_PATH.write_text(json.dumps({"version": EXPORTER_VERSION, "files": dict(sorted(files.items()))}, indent=1) + "\n")
    total = sum(f["size"] for f in files.values())
    print(f"Wrote {len(written)}, unchanged {len(unchanged)}, removed {len(removed)}, failed {len(failed)}; {len(files)} exports, {human(total)}")
    for dest, size, notes in written:
        print(f"  {human(size):>9}  {dest}")
        for note in notes:
            print(f"             {note}")
    for dest in removed:
        print(f"  removed    {dest}")
    for line in failed:
        print(f"  FAILED     {line}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
