"""Extract a reproducible inventory from a non-password-protected FME workspace."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def inspect(path: Path) -> dict:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    xml = "\n".join(line[3:] for line in text.splitlines() if line.startswith("#! "))
    end = xml.find("</WORKSPACE>")
    if end < 0:
        raise ValueError("Keine lesbare WORKSPACE-Definition gefunden.")
    root = ET.fromstring(xml[:end + len("</WORKSPACE>")])

    def cleaned(value):
        # Reference inventory is safe to publish; machine-specific home paths
        # are unnecessary to reproduce the processing.
        if isinstance(value, str) and re.search(r"[A-Za-z]:\\", value):
            return "<LOCAL_PATH>/" + re.split(r"[\\/]", value)[-1]
        return value

    transformers = []
    for item in root.findall("./TRANSFORMERS/TRANSFORMER"):
        parameters = {
            p.get("PARM_NAME"): cleaned(p.get("PARM_VALUE", ""))
            for p in item.findall("XFORM_PARM")
            if not p.get("PARM_NAME", "").endswith("_GROUP")
        }
        transformers.append({
            "id": item.get("IDENTIFIER"), "type": item.get("TYPE"),
            "version": item.get("VERSION"), "enabled": item.get("ENABLED"),
            "name": parameters.get("XFORMER_NAME"), "parameters": parameters,
            "output_ports": [p.get("NAME") for p in item.findall("OUTPUT_FEAT")],
        })
    return {
        "source_filename": path.name, "source_sha256": hashlib.sha256(raw).hexdigest(),
        "last_save_build": root.get("LAST_SAVE_BUILD"),
        "last_save_date": root.get("LAST_SAVE_DATE"),
        "transformer_count": len(transformers),
        "transformer_types": dict(Counter(t["type"] for t in transformers)),
        "datasets": [
            {k.lower(): cleaned(item.get(k)) for k in ("ROLE", "FORMAT", "KEYWORD", "DATASET", "COORDSYS")}
            for item in root.findall("./DATASETS/DATASET")
        ],
        "bookmarks": [b.get("NAME") for b in root.findall("./BOOKMARKS/BOOKMARK")],
        "user_parameters": [
            {k.lower(): cleaned(p.get(k)) for k in ("NAME", "DEFAULT_VALUE")}
            for p in root.findall("./USER_PARAMETERS/PARAMETER_INFO/INFO")
        ],
        "transformers": transformers,
        "connections": [dict(link.attrib) for link in root.findall("./FEAT_LINKS/*")],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(inspect(args.workspace), indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Inventory saved: {args.output}")
