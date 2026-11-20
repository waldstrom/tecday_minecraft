"""Deterministic, openly labelled synthetic data for an offline smoke test."""
from __future__ import annotations


def demo_scene(bounds, resolution: float):
    import numpy as np
    from shapely.geometry import LineString, Point, Polygon, box

    xmin, ymin, xmax, ymax = map(float, bounds)
    nx = int(np.ceil((xmax - xmin) / resolution))
    ny = int(np.ceil((ymax - ymin) / resolution))
    u, v = np.meshgrid((np.arange(nx) + .5) / nx, (np.arange(ny) + .5) / ny)
    elevation = (365 + 18 * np.exp(-((u - .2) ** 2 + (v - .24) ** 2) / .04)
                 + 7 * np.sin(u * 4.1) * np.cos(v * 3.8) + 5 * u).astype("float32")

    def xy(a, b):
        return xmin + a * (xmax - xmin), ymax - b * (ymax - ymin)

    def feat(geometry, **properties):
        return {"geometry": geometry, "properties": properties, "layer": "synthetic"}

    forest = Polygon([xy(.02, .02), xy(.42, .02), xy(.37, .4), xy(.05, .56)])
    lake = Point(xy(.78, .8)).buffer(min(xmax - xmin, ymax - ymin) * .10)
    river = LineString([xy(.69 + .035 * np.sin(t * 10), t) for t in np.linspace(0, 1, 40)])
    main_road = LineString([xy(.03, .59), xy(.34, .55), xy(.54, .52), xy(.97, .43)])
    side_road = LineString([xy(.48, .09), xy(.47, .48), xy(.51, .91)])
    paths = LineString([xy(.13, .07), xy(.22, .25), xy(.34, .41), xy(.34, .55)])
    scene = {
        "landcover": [feat(forest, OBJEKTART="Wald"), feat(lake, OBJEKTART="Stehende Gewaesser")],
        "water": [feat(river, OBJEKTART="Fliessgewaesser", width=4)],
        "roads": [feat(main_road, OBJEKTART="6m Strasse"), feat(side_road, OBJEKTART="4m Strasse"),
                  feat(paths, OBJEKTART="1m Weg")],
        "railways": [feat(LineString([xy(.04, .72), xy(.95, .66)]), OBJEKTART="Normalspur")],
        "trees": [feat(Point(xy(a, b)), OBJEKTART="Einzelbaum") for a, b in
                  [(.32,.73),(.36,.72),(.4,.71),(.45,.76),(.56,.33),(.58,.38),(.86,.17)]],
        "buildings": [], "structures": [],
    }
    unit = min(xmax - xmin, ymax - ymin)
    for j, (a, b) in enumerate([(.34,.45),(.39,.42),(.45,.39),(.54,.44),(.58,.42),(.36,.62),
                               (.41,.63),(.56,.6),(.61,.58),(.52,.23),(.53,.3),(.82,.45)]):
        x, y = xy(a, b)
        half = max(2 * resolution, unit * (.014 + .003 * (j % 3)))
        geom = box(x - half, y - half * .8, x + half, y + half * .8)
        scene["buildings"].append(feat(geom, height=5 + j % 4, roof_height=2.5,
                                      OBJEKTART="Gebaeude Einzelhaus", demo=True))
    # Stadium / sports ground adds a clear material reference in the preview.
    x, y = xy(.84, .58)
    scene["structures"].append(feat(box(x-unit*.07,y-unit*.035,x+unit*.07,y+unit*.035),
                                       OBJEKTART="Sportbaute", material="grass_block"))
    return elevation, scene
