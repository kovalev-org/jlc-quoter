"""Write simple 3D shapes, made of boxes or turned around an axis, to upload to JLC3DP's quote form.

    uv run python scripts/make_test_parts.py out/            # STL files, and their volume, surface and size in out/shapes.json
    uv run python scripts/make_test_parts.py out/ cube-20    # only these
"""
from __future__ import annotations

import json
import math
import random
import struct
import sys
from dataclasses import asdict
from pathlib import Path

from jlcq.shape import Point, Triangle, measure


def blocks(boxes: list[tuple[Point, Point]], holes: list[tuple[Point, Point]] = ()) -> list[Triangle]:
    """The skin of the union of `boxes` minus `holes`, each given by two opposite corners."""
    grid = [sorted({c[axis] for box in (*boxes, *holes) for c in box}) for axis in range(3)]
    counts = [len(g) - 1 for g in grid]

    def inside(group, middle):
        return any(all(a[i] < middle[i] < b[i] for i in range(3)) for a, b in group)

    solid = set()
    for i in range(counts[0]):
        for j in range(counts[1]):
            for k in range(counts[2]):
                middle = [(grid[a][n] + grid[a][n + 1]) / 2 for a, n in enumerate((i, j, k))]
                if inside(boxes, middle) and not inside(holes, middle):
                    solid.add((i, j, k))
    out = []
    for cell in solid:
        for axis in range(3):
            for step in (0, 1):
                other = tuple(n + (2 * step - 1 if a == axis else 0) for a, n in enumerate(cell))
                if other in solid:
                    continue
                u, v = (axis + 1) % 3, (axis + 2) % 3
                corners = []
                for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    p = [0.0, 0.0, 0.0]
                    p[axis] = grid[axis][cell[axis] + step]
                    p[u], p[v] = grid[u][cell[u] + du], grid[v][cell[v] + dv]
                    corners.append(tuple(p))
                if not step:
                    corners.reverse()
                a, b, c, d = corners
                out += [(a, b, c), (a, c, d)]
    return out


def box(x: float, y: float, z: float, at: Point = (0, 0, 0)) -> tuple[Point, Point]:
    return at, (at[0] + x, at[1] + y, at[2] + z)


def turned(profile: list[tuple[float, float]], sides: int = 96) -> list[Triangle]:
    """A closed (radius, z) outline, counter-clockwise, turned around z."""
    out = []
    for i in range(sides):
        a, b = 2 * math.pi * i / sides, 2 * math.pi * ((i + 1) % sides) / sides
        for (r1, z1), (r2, z2) in zip(profile, profile[1:] + profile[:1]):
            p, q = (r1 * math.cos(a), r1 * math.sin(a), z1), (r1 * math.cos(b), r1 * math.sin(b), z1)
            s, t = (r2 * math.cos(a), r2 * math.sin(a), z2), (r2 * math.cos(b), r2 * math.sin(b), z2)
            if r1:
                out.append((p, q, t))
            if r2:
                out.append((p, t, s))
    return out


def shapes() -> dict[str, list[Triangle]]:
    out = {}
    for a in (4, 7, 9, 12.34, 15, 17.77, 20, 25, 30, 40, 50, 65, 80, 100, 130, 170, 220):
        out[f"cube-{a:g}"] = blocks([box(a, a, a)])
    for length in (150, 200, 250, 300, 350, 400, 500, 600, 800, 1000, 1500):
        out[f"bar-{length}"] = blocks([box(length, 10, 10)])
    for a in (60, 100, 150, 200, 250, 300, 400, 600):
        out[f"plate-{a}"] = blocks([box(a, a, 3)])
    for wall in (0.4, 0.8, 1.2, 2, 5):
        out[f"wall-{wall:g}"] = blocks([box(40, wall, 30)])
        out[f"cup-{wall:g}"] = blocks([box(40, 40, 40)], [box(40 - 2 * wall, 40 - 2 * wall, 41, (wall, wall, wall))])
        out[f"void-{wall:g}"] = blocks([box(40, 40, 40)], [box(*[40 - 2 * wall] * 3, (wall, wall, wall))])
    # Same volume (8 cm3) and nearly the same box, growing surface.
    for n in (1, 2, 4, 8, 16):
        slot = 20 / n
        out[f"fins-{n}"] = blocks([box(40, 25, 4)] + [box(slot, 25, 16, (40 / n * i, 0, 4)) for i in range(n)])
    out["pair"] = blocks([box(10, 10, 10), box(10, 10, 10, (30, 0, 0))])
    out["frame-120"] = blocks([box(120, 120, 6)], [box(108, 108, 8, (6, 6, -1))])
    out["tube-60"] = turned([(12, 0), (15, 0), (15, 60), (12, 60)])
    out["disc-90"] = turned([(0, 0), (45, 0), (45, 4), (0, 4)])
    out["cone-50"] = turned([(0, 0), (25, 0), (0, 50)])
    # Shapes nobody picked: readings on these are kept apart and never used for fitting.
    for i in range(72):
        if i % 24 == 0:       # each 24 were made after the ones before had shown what the rules still missed
            rng = random.Random(20261225 + i)
        size = [rng.choice((12, 25, 40, 60, 90, 140)) * rng.uniform(0.6, 1.4) for _ in range(3)]
        wall = rng.uniform(1.5, 6)
        size = [round(max(s, 3 * wall), 2) for s in size]
        x, y, z = size
        kind = ("block", "tray", "bracket", "ring")[i % 4]
        if kind == "block":
            hole = [box(x / 3, y / 3, z + 2, (x / 3, y / 3, -1))]
            tris = blocks([box(x, y, z)], hole)
        elif kind == "tray":
            tris = blocks([box(x, y, z)], [box(x - 2 * wall, y - 2 * wall, z, (wall, wall, wall))])
        elif kind == "bracket":
            tris = blocks([box(x, y, wall), box(wall, y, z)])
        else:
            r = max(x, y) / 2
            tris = turned([(r * 0.6, 0), (r, 0), (r, z / 2), (r * 0.6, z / 2)], 128)
        out[f"unseen-{i:02d}-{kind}"] = tris
    # The form measures a part in the smallest box, at whatever angle the part stands in its file.
    rng = random.Random(7)
    for name in [n for n in out if n.startswith("unseen-")][:24]:
        angles, sag = [rng.uniform(0, 360) for _ in range(3)], rng.choice((0, 0, 0.004))
        out[name.replace("unseen", "slanted")] = [tuple(rotated((x, y, z + sag * x * x), angles) for x, y, z in t) for t in out[name]]
    return out


def rotated(point: Point, angles: list[float]) -> Point:
    """Turned around x, then y, then z, by degrees."""
    p = list(point)
    for axis, angle in enumerate(angles):
        i, j, c, s = (axis + 1) % 3, (axis + 2) % 3, math.cos(math.radians(angle)), math.sin(math.radians(angle))
        p[i], p[j] = c * p[i] - s * p[j], s * p[i] + c * p[j]
    return tuple(p)


def write_stl(tris: list[Triangle], path: Path) -> None:
    with path.open("wb") as f:
        f.write(b"jlc-quoter test shape".ljust(80, b" ") + struct.pack("<I", len(tris)))
        for t in tris:
            f.write(struct.pack("<12fH", 0, 0, 0, *(c for p in t for c in p), 0))


def main(out: str, *names: str) -> None:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    made = {n: t for n, t in shapes().items() if not names or n in names}
    for name, tris in made.items():
        write_stl(tris, folder / f"{name}.stl")
    (folder / "shapes.json").write_text(json.dumps({n: asdict(measure(t)) for n, t in made.items()}, indent=1) + "\n")
    print(f"wrote {len(made)} shapes to {folder}/")


if __name__ == "__main__":
    main(*sys.argv[1:])
