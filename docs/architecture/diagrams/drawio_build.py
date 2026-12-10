"""Tiny authoring helper that emits native, uncompressed .drawio XML.

It follows the rules in the drawio-skill's references/xml-authoring.md:
reserved root cells 0/1, expanded edge geometry, ``&#xa;``-safe escaping,
parent-relative child coordinates, explicit exit/entry pins and waypoints, and
the skill's own ``UserObject`` + ``data-*`` convention for semantic metadata
(see scripts/diagram_ir.py).
"""
from __future__ import annotations

import html
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

Point = tuple[float, float]

SIDES = ("L", "R", "T", "B")


class BuildError(ValueError):
    """Raised when a diagram definition is internally inconsistent."""


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def fmt(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


@dataclass
class Vertex:
    id: str
    x: float
    y: float
    w: float
    h: float
    style: str
    value: str = ""
    parent: str | None = None
    kind: str | None = None
    props: dict[str, str] = field(default_factory=dict)

    def port(self, side: str, t: float = 0.5) -> Point:
        """Absolute point on one border; ``t`` runs along that border."""
        if side == "L":
            return (self.x, self.y + t * self.h)
        if side == "R":
            return (self.x + self.w, self.y + t * self.h)
        if side == "T":
            return (self.x + t * self.w, self.y)
        if side == "B":
            return (self.x + t * self.w, self.y + self.h)
        raise BuildError(f"bad side {side!r}")

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Edge:
    id: str
    source: str | None
    target: str | None
    style: str
    route: list[Point]
    value: str = ""
    kind: str = "relation"
    label_t: float = 0.5
    label_dy: float = 0.0
    props: dict[str, str] = field(default_factory=dict)


def route_length(route: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(route, route[1:]))


class Page:
    """One <diagram> page. Vertices keep absolute coords; XML is relative."""

    def __init__(self, name: str, width: int, height: int) -> None:
        self.name = name
        self.width = width
        self.height = height
        self.vertices: dict[str, Vertex] = {}
        self.edges: list[Edge] = []

    # ---- vertices -----------------------------------------------------
    def add(self, v: Vertex) -> Vertex:
        if v.id in self.vertices or v.id in {"0", "1"}:
            raise BuildError(f"duplicate or reserved id {v.id!r}")
        if v.parent and v.parent not in self.vertices:
            raise BuildError(f"{v.id}: unknown parent {v.parent!r}")
        self.vertices[v.id] = v
        return v

    def __getitem__(self, vid: str) -> Vertex:
        return self.vertices[vid]

    # ---- edges --------------------------------------------------------
    def connect(self, e: Edge) -> Edge:
        for end in (e.source, e.target):
            if end is not None and end not in self.vertices:
                raise BuildError(f"edge {e.id}: unknown endpoint {end!r}")
        if len(e.route) < 2:
            raise BuildError(f"edge {e.id}: route needs >= 2 points")
        route = [e.route[0]]
        for b in e.route[1:]:
            a = route[-1]
            if abs(a[0] - b[0]) <= 0.5:      # snap sub-pixel pin differences
                b = (a[0], b[1])
            elif abs(a[1] - b[1]) <= 0.5:
                b = (b[0], a[1])
            else:
                raise BuildError(f"edge {e.id}: non-orthogonal segment {a}->{b}")
            route.append(b)
        e.route = route
        if e.source is not None:
            self._check_on_border(e, self.vertices[e.source], e.route[0], "start")
        if e.target is not None:
            self._check_on_border(e, self.vertices[e.target], e.route[-1], "end")
        self.edges.append(e)
        return e

    @staticmethod
    def _check_on_border(e: Edge, v: Vertex, p: Point, what: str) -> None:
        tol = 0.6
        inside_x = v.x - tol <= p[0] <= v.x + v.w + tol
        inside_y = v.y - tol <= p[1] <= v.y + v.h + tol
        on_border = (
            (abs(p[0] - v.x) < tol or abs(p[0] - v.x - v.w) < tol) and inside_y
        ) or ((abs(p[1] - v.y) < tol or abs(p[1] - v.y - v.h) < tol) and inside_x)
        if not on_border:
            raise BuildError(f"edge {e.id}: {what} {p} not on border of {v.id}")

    # ---- XML ----------------------------------------------------------
    def _abs_origin(self, v: Vertex) -> Point:
        if not v.parent:
            return (0.0, 0.0)
        p = self.vertices[v.parent]
        return (p.x, p.y)

    def _vertex_xml(self, v: Vertex) -> str:
        ox, oy = self._abs_origin(v)
        geom = (
            f'<mxGeometry x="{fmt(v.x - ox)}" y="{fmt(v.y - oy)}" '
            f'width="{fmt(v.w)}" height="{fmt(v.h)}" as="geometry"/>'
        )
        cell = (
            f'<mxCell style="{esc(v.style)}" vertex="1" '
            f'parent="{esc(v.parent or "1")}">{geom}</mxCell>'
        )
        attrs = f'label="{esc(v.value)}" id="{esc(v.id)}"'
        if v.kind:
            attrs += f' data-kind="{esc(v.kind)}"'
        if v.props:
            blob = json.dumps(v.props, separators=(",", ":"), ensure_ascii=False)
            attrs += f' data-properties="{esc(blob)}"'
            if "trust_boundary" in v.props:
                attrs += f' data-boundary="{esc(v.props["trust_boundary"])}"'
            if "owner" in v.props:
                attrs += f' data-owner="{esc(v.props["owner"])}"'
        return f"        <UserObject {attrs}>{cell}</UserObject>"

    def _edge_xml(self, e: Edge) -> str:
        pins = []
        ends = ""
        free = ""
        if e.source is not None and e.target is not None:
            s, t = self.vertices[e.source], self.vertices[e.target]
            for prefix, v, p in (("exit", s, e.route[0]), ("entry", t, e.route[-1])):
                pins.append(
                    f"{prefix}X={round((p[0] - v.x) / v.w, 4)};"
                    f"{prefix}Y={round((p[1] - v.y) / v.h, 4)};"
                    f"{prefix}Dx=0;{prefix}Dy=0;"
                )
            ends = f' source="{esc(e.source)}" target="{esc(e.target)}"'
        else:
            a, b = e.route[0], e.route[-1]
            free = (
                f'<mxPoint x="{fmt(a[0])}" y="{fmt(a[1])}" as="sourcePoint"/>'
                f'<mxPoint x="{fmt(b[0])}" y="{fmt(b[1])}" as="targetPoint"/>'
            )
        style = e.style + "".join(pins)
        pts = "".join(
            f'<mxPoint x="{fmt(x)}" y="{fmt(y)}"/>' for x, y in e.route[1:-1]
        )
        arr = f'<Array as="points">{pts}</Array>' if pts else ""
        total = route_length(e.route)
        lx = 2 * e.label_t - 1 if total else 0
        geom = (
            f'<mxGeometry x="{round(lx, 4)}" y="{fmt(e.label_dy)}" relative="1" '
            f'as="geometry">{free}{arr}</mxGeometry>'
        )
        attrs = (
            f'id="{esc(e.id)}" value="{esc(e.value)}" style="{esc(style)}" '
            f'edge="1" parent="1"{ends} '
            f'data-model-id="{esc(e.id)}" data-kind="{esc(e.kind)}"'
        )
        if e.props:
            blob = json.dumps(e.props, separators=(",", ":"), ensure_ascii=False)
            attrs += f' data-properties="{esc(blob)}"'
        return f"        <mxCell {attrs}>{geom}</mxCell>"

    def to_xml(self, page_id: str) -> str:
        rows = [self._vertex_xml(v) for v in self.vertices.values()]
        rows += [self._edge_xml(e) for e in self.edges]
        body = "\n".join(rows)
        return (
            f'  <diagram id="{esc(page_id)}" name="{esc(self.name)}">\n'
            f'    <mxGraphModel dx="1600" dy="1000" grid="1" gridSize="10" guides="1" '
            f'tooltips="1" connect="1" arrows="1" fold="1" page="0" pageScale="1" '
            f'pageWidth="{self.width}" pageHeight="{self.height}" math="0" shadow="0">\n'
            f"      <root>\n"
            f'        <mxCell id="0"/>\n'
            f'        <mxCell id="1" parent="0"/>\n'
            f"{body}\n"
            f"      </root>\n"
            f"    </mxGraphModel>\n"
            f"  </diagram>"
        )


def write_drawio(pages: list[Page], out: Path) -> None:
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<mxfile host="drawio" version="26.0.0">']
    for i, page in enumerate(pages, 1):
        parts.append(page.to_xml(f"page-{i}"))
    parts.append("</mxfile>")
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")


def label(title: str, sub: str = "", sub_color: str = "#475569") -> str:
    """Two-tier HTML label: bold title, small grey detail lines."""
    out = f"<b>{html.escape(title)}</b>"
    if sub:
        lines = "<br>".join(html.escape(s) for s in sub.split("\n"))
        out += f'<br><font style="font-size:10px" color="{sub_color}">{lines}</font>'
    return out


def strip_style_keys(style: str, keys: set[str]) -> str:
    kept = [p for p in style.split(";") if p and p.split("=")[0] not in keys]
    return ";".join(kept) + ";"


IMAGE_RE = re.compile(r"image=([^;]+)")


def image_uri(style: str) -> str:
    m = IMAGE_RE.search(style)
    if not m:
        raise BuildError("no image= in style")
    return m.group(1)
