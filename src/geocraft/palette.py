"""Representative sRGB colors for stable, opaque Java 1.20.4 blocks.

These are deliberately approximate texture averages, not exact in-game colors:
lighting, texture packs and the visible block face affect Minecraft rendering.
No Minecraft textures are distributed with this application. Falling blocks,
fluids, leaves, emissive blocks and biome-tinted grass are not photo candidates.
"""
from __future__ import annotations


# Existing entries in minecraft.PALETTE keep their indices for compatibility.
NATURAL_MATERIALS = [
    ("stone", (125, 125, 125)),
    ("cobblestone", (127, 127, 127)),
    ("dirt", (134, 96, 67)),
    ("coarse_dirt", (119, 85, 59)),
    ("rooted_dirt", (144, 103, 76)),
    ("mud", (61, 57, 61)),
    ("packed_mud", (142, 107, 79)),
    ("moss_block", (89, 109, 45)),
    ("mossy_cobblestone", (110, 119, 91)),
    ("mossy_stone_bricks", (114, 119, 106)),
    ("granite", (149, 103, 86)),
    ("andesite", (136, 136, 136)),
    ("diorite", (188, 188, 188)),
    ("calcite", (223, 224, 220)),
    ("tuff", (108, 109, 102)),
    ("deepslate", (80, 80, 82)),
    ("polished_deepslate", (72, 72, 73)),
    ("blackstone", (42, 35, 41)),
    ("smooth_basalt", (72, 72, 79)),
    ("dripstone_block", (134, 107, 92)),
    ("clay", (161, 166, 179)),
    ("sandstone", (216, 203, 155)),
    ("smooth_sandstone", (224, 214, 170)),
    ("red_sandstone", (186, 99, 29)),
    ("terracotta", (152, 94, 67)),
    ("bricks", (150, 97, 83)),
    ("stone_bricks", (122, 121, 122)),
    ("oak_planks", (162, 130, 78)),
    ("spruce_planks", (114, 84, 48)),
    ("birch_planks", (192, 175, 121)),
    ("jungle_planks", (160, 115, 80)),
    ("acacia_planks", (168, 90, 50)),
    ("dark_oak_planks", (66, 43, 20)),
    ("mangrove_planks", (117, 54, 48)),
    ("cherry_planks", (226, 178, 172)),
]

# Concrete gives faithful light/dark tones; terracotta supplies muted earth
# colors; wool fills vegetation colors missing from the opaque natural set.
TERRACOTTA_COLORS = {
    "white": (210, 178, 161), "orange": (161, 83, 37),
    "magenta": (149, 88, 108), "light_blue": (113, 109, 138),
    "yellow": (186, 133, 35), "lime": (103, 117, 53),
    "pink": (161, 78, 78), "gray": (57, 42, 35),
    "light_gray": (135, 107, 98), "cyan": (86, 91, 91),
    "purple": (118, 70, 86), "blue": (74, 59, 91),
    "brown": (77, 51, 35), "green": (76, 83, 42),
    "red": (144, 61, 47), "black": (37, 23, 16),
}
CONCRETE_COLORS = {
    "white": (207, 213, 214), "orange": (224, 97, 0),
    "magenta": (169, 48, 159), "light_blue": (36, 137, 199),
    "yellow": (241, 175, 21), "lime": (94, 168, 24),
    "pink": (214, 101, 143), "gray": (55, 58, 62),
    "light_gray": (125, 125, 115), "cyan": (21, 119, 136),
    "purple": (100, 32, 156), "blue": (44, 46, 143),
    "brown": (96, 59, 31), "green": (73, 91, 36),
    "red": (142, 32, 32), "black": (8, 10, 15),
}
WOOL_COLORS = {
    "white": (234, 236, 237), "orange": (240, 118, 19),
    "magenta": (189, 68, 179), "light_blue": (58, 175, 217),
    "yellow": (248, 198, 39), "lime": (112, 185, 25),
    "pink": (237, 141, 172), "gray": (62, 68, 71),
    "light_gray": (142, 142, 134), "cyan": (21, 137, 145),
    "purple": (121, 42, 172), "blue": (53, 57, 157),
    "brown": (114, 71, 40), "green": (84, 109, 27),
    "red": (160, 39, 34), "black": (20, 21, 25),
}


def register_photo_palettes(palette: list) -> dict[str, tuple[int, ...]]:
    """Append stable block IDs and return candidates without renumbering old IDs."""
    by_name = {entry[0]: i for i, entry in enumerate(palette)}

    def add(name, rgb):
        if name not in by_name:
            by_name[name] = len(palette)
            palette.append((name, {}, rgb))
        return by_name[name]

    natural = [add(name, rgb) for name, rgb in NATURAL_MATERIALS]
    balanced = natural.copy()
    for family, colors in (("terracotta", TERRACOTTA_COLORS),
                           ("concrete", CONCRETE_COLORS), ("wool", WOOL_COLORS)):
        for color, rgb in colors.items():
            index = add(f"{color}_{family}", rgb)
            balanced.append(index)
            if family == "terracotta" and color in (
                    "white", "yellow", "lime", "gray", "light_gray", "brown", "green", "black"):
                natural.append(index)
    if len(palette) > 256:
        raise RuntimeError("Die interne Blockpalette überschreitet den uint8-Bereich.")
    return {"natural": tuple(dict.fromkeys(natural)),
            "balanced": tuple(dict.fromkeys(balanced))}
