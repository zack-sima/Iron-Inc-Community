#!/usr/bin/env python3
"""Copy Iron Inc's community assets from the game repository into this one.

    python3 tools/sync_from_game.py             # copy new and changed files, drop removed ones
    python3 tools/sync_from_game.py --dry-run   # only report what would change

Only committed files (git HEAD) are copied, so another thread's unfinished work in
the game checkout never leaks out. Every file this script writes is recorded in
tools/synced_files.json; files that aren't listed there (README, LICENSE, anything
added by hand) are never touched. A file over MAX_FILE_BYTES is skipped and
reported, which keeps the repository on plain git with no LFS or outside hosting.

To publish another kind of asset, add a Rule below. Never add a path from DENY:
those are bought or third-party assets that can't be redistributed.
"""

from __future__ import annotations

import argparse
import fnmatch
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INDEX_PATH = REPO / "tools" / "synced_files.json"

# GitHub warns above 50 MB and refuses files above 100 MB without LFS.
MAX_FILE_BYTES = 50 * 1024 * 1024
# GitHub asks repositories to stay well under 5 GB; warn long before that.
WARN_TOTAL_BYTES = 2 * 1024 ** 3

# Source repositories. Each can be overridden with an environment variable.
SOURCES = {
    "game": os.environ.get("IRON_INC_GAME", str(REPO.parent / "Iron-Inc")),
    # The model artist's repository: palette textures the older .blend files link to
    # as //../Texture/<name>.png. Only the textures a published model uses are copied.
    "models": os.environ.get(
        "IRON_INC_MODELS", str(Path.home() / "Coding/Unity/Prototypes/Models")
    ),
}

# Never publish these: Asset Store packs, bought fonts and icon packs, CC BY planet
# maps, and audio (the owner keeps music and sound effects out of the kit).
DENY = [
    "Assets/Imported/*",
    "Assets/FlatKit/*",
    "Assets/Plugins/*",
    "Assets/ProceduralUIImage/*",
    "Assets/Sprites/128px/*",
    "Assets/Graphics/Sprites/Tex/*",
    "Assets/Resources/Fonts/*",
    "Assets/Resources/Pixel Font/*",
    "Assets/SFX/*",
    "*.ttf",
    "*.otf",
    "*.meta",
    "*.cs",
    "*.dll",
]


@dataclass
class Rule:
    source: str  # key in SOURCES
    src: str  # folder inside that repository
    dest: str  # folder inside this repository
    include: list[str]  # patterns; one without "/" matches the file name
    exclude: list[str] = field(default_factory=list)
    recursive: bool = True


MODEL_FILES = ["*.blend", "*.fbx"]
PICTURES = ["*.png", "*.jpg", "*.jpeg", "*.webp"]

RULES = [
    # --- 3D models (Blender sources) ---
    Rule("game", "Assets/Graphics/Models/Buildings", "Models/Buildings", MODEL_FILES),
    Rule("game", "Assets/Graphics/Models/Entities", "Models/Entities", MODEL_FILES),
    Rule("game", "Assets/Graphics/Models/Items", "Models/Items", MODEL_FILES),
    Rule("game", "Assets/Graphics/Models/Space", "Models/Space", MODEL_FILES),
    Rule("game", "Assets/Graphics/Models/Prototypes", "Models/Prototypes", MODEL_FILES),
    Rule(
        "game",
        "Assets/Graphics/Models/Other",
        "Models/Other",
        MODEL_FILES,
        # Engine helper meshes and the grass that the game no longer shows.
        exclude=[
            "BuildingGrid.blend",
            "HighPolyCylinder.blend",
            "SelectionMesh.blend",
            "SkyMesh.blend",
            "UnitCube.blend",
            "WaterMesh.blend",
            "Grass_Leaf.fbx",
            "Tree_Leaf.fbx",
            "tall_grass_leaf.blend",
        ],
    ),
    Rule("game", "Assets/Graphics/Models/Terrain", "Models/Terrain", MODEL_FILES + PICTURES),
    Rule("game", "Assets/Graphics/VFX", "Models/VFX", MODEL_FILES + PICTURES),
    # --- Animations (Unity clips and state machines; see Animations/README.md) ---
    Rule("game", "Assets/Graphics/Animators", "Animations", ["*.anim", "*.controller"]),
    Rule("game", "Assets/Graphics/Prefabs/Entities", "Animations/Units", ["*.anim", "*.controller"]),
    # --- Icons ---
    Rule("game", "Assets/Graphics/Sprites/Icons/NewBuildings", "Icons/Buildings", PICTURES),
    Rule("game", "Assets/Graphics/Sprites/Icons/NewItems", "Icons/Items", PICTURES),
    Rule("game", "Assets/Graphics/Sprites/Icons/Fluids", "Icons/Fluids", PICTURES),
    Rule("game", "Assets/Graphics/Sprites/Icons/ShipIcons", "Icons/Ships", PICTURES, recursive=False),
    Rule("game", "Assets/Resources/Space/SystemIcons", "Icons/Space/Stars", PICTURES),
    Rule("game", "Assets/Resources/Space/SectorIcons", "Icons/Space/Sectors", PICTURES),
    Rule("game", "Assets/Resources/Space/Motherships", "Icons/Space/Motherships", PICTURES),
    Rule(
        "game",
        "Steamworks/Achievements/icons-flat",
        "Icons/Achievements",
        PICTURES,
        exclude=["preview.png"],
    ),
    # --- Logo, key art and store art ---
    Rule("game", "Metadata/Steam/Art/Source", "Branding/Source", PICTURES),
    Rule("game", "Metadata/Steam/Art/PNG", "Branding/Steam", PICTURES),
    # --- Screenshots and short clips ---
    Rule("game", "Metadata/Steam/Screenshots", "Screenshots/Store", PICTURES),
    Rule("game", "Assets/Resources/Scriptables/Almanac/Shots", "Screenshots/Almanac", PICTURES + ["*.mp4"]),
    Rule("game", "Assets/Resources/Scriptables/Almanac/B-Others", "Screenshots/Almanac/Other", PICTURES),
    Rule("game", "Assets/Resources/Scriptables/Tutorial/Shots", "Screenshots/Tutorial", PICTURES),
    Rule("game", "Assets/Resources/Almanac/Campaign", "Screenshots/Campaign", PICTURES),
]

# Palette textures for the published .blend files (only the ones they link to).
TEXTURE_SOURCE = ("models", "IronInc/Texture")
TEXTURE_DEST = "Models/Texture"
IMAGE_NAME = re.compile(rb"[/\\]([^\x00/\\]{1,200}\.(?:png|jpe?g|tga|exr|tiff?|webp))\x00", re.I)


# ---------------------------------------------------------------------------


def match(rel: str, patterns: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(rel if "/" in p else name, p) for p in patterns)


class GitRepo:
    """Reads committed files (HEAD) from a repository without touching its index."""

    def __init__(self, root: str):
        self.root = root
        self._cat = None

    def available(self) -> bool:
        return (Path(self.root) / ".git").exists()

    def tree(self, folder: str) -> dict[str, tuple[str, int]]:
        """path -> (blob sha, size) for every committed file under folder."""
        out = subprocess.run(
            ["git", "-C", self.root, "ls-tree", "-r", "-l", "-z", "HEAD", "--", folder],
            check=True,
            capture_output=True,
        ).stdout
        files = {}
        for entry in out.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, kind, sha, size = meta.split()
            if kind != b"blob" or mode == b"120000":  # skip submodules and symlinks
                continue
            files[path.decode()] = (sha.decode(), int(size))
        return files

    def read(self, sha: str) -> bytes:
        if self._cat is None:
            self._cat = subprocess.Popen(
                ["git", "-C", self.root, "cat-file", "--batch"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        self._cat.stdin.write(sha.encode() + b"\n")
        self._cat.stdin.flush()
        header = self._cat.stdout.readline().split()
        if len(header) < 3 or header[1] != b"blob":
            raise RuntimeError(f"git cat-file failed for {sha}: {header}")
        data = self._cat.stdout.read(int(header[2]))
        self._cat.stdout.read(1)  # trailing newline
        return data

    def close(self):
        if self._cat:
            self._cat.stdin.close()
            self._cat.wait()


def blend_image_names(data: bytes) -> set[str]:
    """File names of the images a .blend links to (handles gzip and zstd saves)."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    elif data[:4] == b"\x28\xb5\x2f\xfd":
        try:
            from compression import zstd  # Python 3.14+

            data = zstd.decompress(data)
        except ImportError:
            zstd_cli = shutil.which("zstd") or "/opt/homebrew/bin/zstd"
            if not Path(zstd_cli).exists():
                raise RuntimeError("zstd is needed to read compressed .blend files (brew install zstd)")
            data = subprocess.run([zstd_cli, "-dc"], input=data, check=True, capture_output=True).stdout
    return {m.decode("utf-8", "replace") for m in IMAGE_NAME.findall(data)}


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return str(n)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="report changes without writing")
    args = parser.parse_args()

    repos = {key: GitRepo(path) for key, path in SOURCES.items()}
    if not repos["game"].available():
        print(f"Game repository not found at {SOURCES['game']} (set IRON_INC_GAME).", file=sys.stderr)
        return 1
    missing_sources = {k for k, r in repos.items() if not r.available()}
    for key in sorted(missing_sources):
        print(f"warning: {key} repository not found at {SOURCES[key]}; its files are left as they are")

    old_index = json.loads(INDEX_PATH.read_text()) if INDEX_PATH.exists() else {"files": {}, "blend_images": {}}
    old_files: dict = old_index.get("files", {})
    image_cache: dict = old_index.get("blend_images", {})

    want: dict[str, dict] = {}  # dest -> {source, path, sha, size}
    too_big: list[tuple[str, int]] = []
    denied: list[str] = []

    def add(dest: str, source: str, path: str, sha: str, size: int):
        if match(path, DENY):
            denied.append(f"{source}:{path}")
            return
        if size > MAX_FILE_BYTES:
            too_big.append((f"{source}:{path}", size))
            return
        if dest in want and want[dest]["sha"] != sha:
            print(f"warning: two sources map to {dest}; keeping {want[dest]['path']}")
            return
        want[dest] = {"source": source, "path": path, "sha": sha, "size": size}

    for rule in RULES:
        if rule.source in missing_sources:
            continue
        prefix = rule.src.rstrip("/") + "/"
        for path, (sha, size) in repos[rule.source].tree(rule.src).items():
            rel = path[len(prefix):]
            if not rule.recursive and "/" in rel:
                continue
            if not match(rel, rule.include) or match(rel, rule.exclude):
                continue
            add(f"{rule.dest}/{rel}", rule.source, path, sha, size)

    # Palette textures that the published .blend files link to.
    tex_source, tex_folder = TEXTURE_SOURCE
    if tex_source not in missing_sources:
        wanted_names: set[str] = set()
        for dest, entry in want.items():
            if not dest.endswith(".blend"):
                continue
            if entry["sha"] not in image_cache:
                data = repos[entry["source"]].read(entry["sha"])
                image_cache[entry["sha"]] = sorted(blend_image_names(data))
            wanted_names.update(image_cache[entry["sha"]])
        textures = repos[tex_source].tree(tex_folder)
        by_name = {p.rsplit("/", 1)[-1]: (p, sha, size) for p, (sha, size) in textures.items()}
        for name in sorted(wanted_names):
            if name in by_name:
                path, sha, size = by_name[name]
                add(f"{TEXTURE_DEST}/{name}", tex_source, path, sha, size)
    image_cache = {sha: names for sha, names in image_cache.items() if any(e["sha"] == sha for e in want.values())}

    # Keep files from a source that is missing this run (e.g. on another machine).
    for dest, entry in old_files.items():
        if entry["source"] in missing_sources and dest not in want:
            want[dest] = entry

    added, updated, removed = [], [], []
    for dest, entry in sorted(want.items()):
        target = REPO / dest
        old = old_files.get(dest)
        if old and old["sha"] == entry["sha"] and target.exists() and target.stat().st_size == entry["size"]:
            continue
        (updated if target.exists() else added).append(dest)
        if not args.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(repos[entry["source"]].read(entry["sha"]))
    for dest in sorted(set(old_files) - set(want)):
        removed.append(dest)
        target = REPO / dest
        if not args.dry_run and target.exists():
            target.unlink()
            parent = target.parent
            while parent != REPO and parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent

    for repo in repos.values():
        repo.close()

    if not args.dry_run:
        INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
        INDEX_PATH.write_text(
            json.dumps({"files": dict(sorted(want.items())), "blend_images": dict(sorted(image_cache.items()))}, indent=1)
            + "\n"
        )

    total = sum(e["size"] for e in want.values())
    verb = "Would copy" if args.dry_run else "Copied"
    print(f"{verb}: {len(added)} new, {len(updated)} changed, {len(removed)} removed")
    for label, items in (("new", added), ("changed", updated), ("removed", removed)):
        for dest in items[:40]:
            print(f"  {label:8} {dest}")
        if len(items) > 40:
            print(f"  ... and {len(items) - 40} more {label}")
    if too_big:
        print(f"Skipped {len(too_big)} file(s) over {human(MAX_FILE_BYTES)}:")
        for path, size in too_big:
            print(f"  {human(size):>9}  {path}")
    if denied:
        print(f"Refused {len(denied)} third-party file(s) matched by a rule (fix the rule):")
        for path in denied[:20]:
            print(f"  {path}")
    print(f"Published set: {len(want)} files, {human(total)}")
    largest = max(want.items(), key=lambda kv: kv[1]["size"], default=None)
    if largest:
        print(f"Largest file: {largest[0]} ({human(largest[1]['size'])})")
    if total > WARN_TOTAL_BYTES:
        print(f"warning: the published set is over {human(WARN_TOTAL_BYTES)}; prune before pushing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
