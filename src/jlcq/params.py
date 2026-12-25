"""Load, address and save the prices: params.toml, joined with the catalogue and delivery prices of JLC3DP."""

from __future__ import annotations

import fnmatch
import json
import tomllib
from pathlib import Path
from typing import Any, Iterator

import tomlkit

DEFAULT_PARAMS = Path(__file__).with_name("params.toml")
PRINTING = Path(__file__).with_name("printing.json")      # both written by scripts/read_jlc3dp.mjs
DELIVERY = Path(__file__).with_name("delivery.json")


def plain(path: str | Path = DEFAULT_PARAMS) -> dict:
    """params.toml without its comments."""
    text = Path(path).read_text()
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:         # a copy from before 2026-12-25 has {tables} over several lines
        return tomlkit.parse(text).unwrap()


def rates(path: str | Path | None = None) -> dict:
    """All prices as one tree: params.toml, with what JLC3DP's form publishes joined to its [printing] table."""
    p = plain()
    if path and Path(path) != DEFAULT_PARAMS:
        p.update(plain(path))               # an older copy can lack a whole table
    printing = p["printing"]
    printing.update(json.loads(PRINTING.read_text()), delivery=json.loads(DELIVERY.read_text()))
    for key in printing["not_expedited"]:
        printing["materials"][key]["lead"].pop("expedited", None)
    return p


def load(path: str | Path | None = None) -> tomlkit.TOMLDocument:
    """params.toml with its comments, to change and save. Reading it takes a second."""
    return tomlkit.parse(Path(path or DEFAULT_PARAMS).read_text())


def save(doc: tomlkit.TOMLDocument, path: str | Path | None = None) -> None:
    Path(path or DEFAULT_PARAMS).write_text(tomlkit.dumps(doc))


def _child(node: Any, part: str) -> Any:
    if isinstance(node, list):
        return node[int(part)]
    return node[part]


def _split(tree: Any, path: str) -> list[str]:
    """Path -> keys. A key can hold a dot itself (pcb.options.min_via.0.25.fixed)."""
    parts, out, node = path.split("."), [], tree
    while parts:
        n = 1
        if isinstance(node, dict):
            n = next((k for k in range(len(parts), 0, -1) if ".".join(parts[:k]) in node), 1)
        key, parts = ".".join(parts[:n]), parts[n:]
        out.append(key)
        node = _child(node, key) if parts else None
    return out


def get(tree: Any, path: str) -> Any:
    node = tree
    for part in _split(tree, path):
        node = _child(node, part)
    return node


def as_of(p: dict, day: str) -> dict:
    """The plain parameter tree with the rates JLC charged on `day` (see `superseded` in params.toml)."""
    p, rates = {k: v for k, v in p.items() if k != "superseded"}, p.get("superseded", [])    # no work the second time
    for old in rates:
        if day and day <= old["until"]:
            *parents, last = _split(p, old["path"])
            node = p
            for part in parents:       # copy the changed branch only
                node[part] = dict(node[part])
                node = node[part]
            node[last] = old["value"]
    return p


def set_(tree: Any, path: str, value: Any) -> None:
    parts = _split(tree, path)
    node = tree
    for part in parts[:-1]:
        node = _child(node, part)
    last = parts[-1]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value


def numeric_leaves(tree: Any, prefix: str = "") -> Iterator[str]:
    if isinstance(tree, dict):
        items = tree.items()
    elif isinstance(tree, list):
        items = ((str(i), v) for i, v in enumerate(tree))
    else:
        return
    for k, v in items:
        if not prefix and k == "superseded":
            continue
        path = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            yield path
        else:
            yield from numeric_leaves(v, path)


def match(tree: Any, patterns: list[str]) -> list[str]:
    """Numeric leaf paths matching any glob pattern. `*` matches within one path segment: a key, or a part of it
    between dots when the pattern spells out the others."""
    leaves = [(leaf, _split(tree, leaf)) for leaf in numeric_leaves(tree)]
    out: list[str] = []
    for pat in patterns:
        pat_parts = pat.split(".")
        for leaf, leaf_parts in leaves:
            if any(len(parts) == len(pat_parts) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pat_parts))
                   for parts in (leaf_parts, leaf.split("."))):
                if leaf not in out:
                    out.append(leaf)
    return out
