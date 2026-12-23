#!/usr/bin/env python3
"""Copper connectivity of the board from geometry alone (KiCad's python).

Net names on tracks, vias, pads and zones are ignored: two items are joined when their copper touches on a layer or
through a plated hole. This proves the connections and their isolation without trusting the labels that the design rule
check uses.
"""
from __future__ import annotations

from pathlib import Path

import pcbnew

LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)
POUR_MIN = 0.5  # share of the card that the ground pour must cover on each layer


def islands(board) -> list[set]:
    """Sets of (reference, pad) that share copper, one per connected piece."""
    items = []  # (pad key or None, {layer: shape})
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            items.append(((fp.GetReference(), pad.GetNumber()), {l: pad.GetEffectiveShape(l) for l in LAYERS if pad.IsOnLayer(l)}))
    for t in board.GetTracks():
        items.append((None, {l: t.GetEffectiveShape(l) for l in LAYERS if t.IsOnLayer(l)}))
    for zone in board.Zones():
        for layer in LAYERS:
            if zone.IsOnLayer(layer):
                fill = zone.GetFilledPolysList(layer)
                items += [(None, {layer: pcbnew.SHAPE_POLY_SET(fill.Outline(i))} if not fill.HoleCount(i) else {layer: fill.UnitSet(i)})
                          for i in range(fill.OutlineCount())]
    boxes = [{l: s.BBox() for l, s in shapes.items()} for _, shapes in items]
    parent = list(range(len(items)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for i, (_, a) in enumerate(items):
        for j, (_, b) in enumerate(items[:i]):
            if root(i) != root(j) and any(boxes[i][l].Intersects(boxes[j][l]) and a[l].Collide(b[l], 0) for l in a.keys() & b.keys()):
                parent[root(i)] = root(j)
    out: dict[int, set] = {}
    for i, (key, _) in enumerate(items):
        out.setdefault(root(i), set()).update([key] if key else [])
    return list(out.values())


def check(path: Path, nets: dict) -> list[str]:
    """nets: spec.nets(variant), {(ref, pin): net name or None}. Every net must be exactly one piece of copper."""
    board = pcbnew.LoadBoard(str(path))
    want: dict[str, set] = {}
    for pin, net in nets.items():
        want.setdefault(net or f'unconnected {pin[0]}.{pin[1]}', set()).add(pin)
    have = islands(board)
    out = [f'copper: {name} is not one separate piece' for name, pins in want.items() if pins not in have]
    if not all(have):
        out.append('copper: a piece without any pad')
    box = board.GetBoardEdgesBoundingBox()
    card = box.GetWidth() / 1e6 * box.GetHeight() / 1e6
    for layer in LAYERS:
        area = sum(z.GetFilledPolysList(layer).Area() / 1e12 for z in board.Zones() if z.IsOnLayer(layer))
        if area < POUR_MIN * card:
            out.append(f'copper: the ground pour on {board.GetLayerName(layer)} covers {area:.0f} of {card:.0f} mm2')
    return out
