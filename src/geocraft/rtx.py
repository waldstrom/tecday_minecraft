"""Optional self-contained Bedrock ray-traced PBR resource pack.

The classic .mcworld is written first and never depends on this experimental
variant. All diffuse/normal/MER maps are generated locally; no proprietary
textures are downloaded or bundled.
"""
from __future__ import annotations

import json
import math
import uuid
import zipfile
from pathlib import Path

PACK_VERSION = [1, 0, 0]
TEXTURES = {
    # Bedrock vanilla terrain texture names, representative PBR colors.
    "stone": ((135, 140, 141), 206, 0),
    "dirt": ((122, 95, 67), 225, 0),
    "grass_top": ((109, 152, 74), 219, 0),
    "sand": ((216, 207, 157), 213, 0),
    "gravel": ((129, 128, 123), 231, 0),
    "cobblestone": ((117, 119, 118), 207, 0),
    "deepslate": ((68, 73, 78), 187, 0),
    "moss_block": ((78, 116, 66), 243, 0),
    "planks_oak": ((159, 127, 79), 183, 0),
    "planks_spruce": ((108, 80, 52), 189, 0),
    "brick": ((155, 88, 67), 215, 0),
    "sea_lantern": ((165, 212, 202), 115, 190),
    "glowstone": ((219, 172, 103), 145, 180),
}


def _write_text(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_rtx_pack(world_dir: Path, seed=7139) -> dict:
    """Embed a valid resource pack and world reference into an existing world."""
    from PIL import Image

    world_dir = Path(world_dir)
    if not (world_dir / "level.dat").is_file():
        raise ValueError("Das RTX-Paket benötigt eine fertige Bedrock-Welt.")
    header_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"geocraft-rtx-pack-{seed}"))
    module_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"geocraft-rtx-module-{seed}"))
    folder = world_dir / "resource_packs" / "GeoCraft-RTX-PBR"
    folder.mkdir(parents=True, exist_ok=False)
    _write_text(folder / "manifest.json", {
        "format_version": 2,
        "header": {
            "name": "GeoCraft Swiss Landscapes RTX",
            "description": "Experimental ray-tracing PBR materials for Swiss geodata worlds.",
            "uuid": header_id, "version": PACK_VERSION,
            "min_engine_version": [1, 20, 50],
        },
        "modules": [{
            "type": "resources", "uuid": module_id, "version": PACK_VERSION,
            "description": "Procedural color, normal and MER maps",
        }],
        "capabilities": ["raytraced", "pbr"],
    })
    texture_dir = folder / "textures" / "blocks"
    texture_dir.mkdir(parents=True, exist_ok=True)
    for index, (name, (rgb, rough, emissive)) in enumerate(TEXTURES.items()):
        color = Image.new("RGBA", (16, 16))
        normal = Image.new("RGB", (16, 16))
        mer = Image.new("RGB", (16, 16), (0, emissive, rough))
        pixels, normals = color.load(), normal.load()
        for y in range(16):
            for x in range(16):
                texture = ((x * 19 + y * 23 + index * 37) ^ (x * y * 13)) & 31
                variation = texture - 16
                pixels[x, y] = (*[max(0, min(255, c + variation)) for c in rgb], 255)
                normals[x, y] = (max(0, min(255, 128 + variation // 2)),
                                 max(0, min(255, 128 - variation // 2)), 250)
        color.save(texture_dir / f"{name}.png")
        normal.save(texture_dir / f"{name}_normal.png")
        mer.save(texture_dir / f"{name}_mer.png")
        _write_text(texture_dir / f"{name}.texture_set.json", {
            "format_version": "1.16.100",
            "minecraft:texture_set": {
                "color": name,
                "normal": f"{name}_normal",
                "metalness_emissive_roughness": f"{name}_mer",
            },
        })
    _write_text(world_dir / "world_resource_packs.json",
                [{"pack_id": header_id, "version": PACK_VERSION}])
    (world_dir / "RTX-EXPERIMENTAL.txt").write_text(
        "GeoCraft RTX (experimentell)\n"
        "Nur für Minecraft Bedrock für Windows mit kompatibler RTX-Hardware.\n"
        "In den Video-Einstellungen Ray Tracing aktivieren; die Welt aktiviert es nicht hardwareseitig.\n"
        "Enthalten: eigenständig generiertes PBR-Resource-Pack, Normal- und MER-Maps.\n"
        "Unveränderte Vanilla-Materialien behalten ihre Standardtextur.\n"
        "Minecraft Education und Java verwenden weiterhin den normalen Export.\n",
        encoding="utf-8",
    )
    return {"pack_id": header_id, "pack_path": str(folder),
            "textures": sorted(TEXTURES), "experimental": True,
            "requires": "Minecraft Bedrock Windows + RTX-fähige GPU; Ray Tracing manuell einschalten"}


def package_mcpack(pack_dir: Path, destination: Path) -> Path:
    """A reusable .mcpack next to the RTX world, if manual activation is needed."""
    destination = Path(destination)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(Path(pack_dir).rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(pack_dir).as_posix())
    return destination
