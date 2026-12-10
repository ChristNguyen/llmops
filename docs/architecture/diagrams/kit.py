"""Cards, zones, orthogonal connectors and legends shared by the diagram pages."""

from __future__ import annotations

from drawio_build import Edge, Page, Vertex, label

CARD = (
    "rounded=1;arcSize=10;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
    "strokeColor=#334155;strokeWidth=1.5;fontSize=11;fontColor=#1E293B;"
)
EDGE_BASE = (
    "html=1;rounded=1;endArrow=block;endFill=1;endSize=7;fontSize=10;"
    "fontColor=#334155;labelBackgroundColor=#FFFFFF;"
)
FLOWS = {
    "sync": ("strokeColor=#1F6FD1;strokeWidth=2.5;", "Synchronous request / response"),
    "stream": ("strokeColor=#007C89;strokeWidth=4;", "Token streaming"),
    "data": ("strokeColor=#2E9D4F;strokeWidth=2.5;", "Data and state access"),
    "control": ("strokeColor=#D32F2F;strokeWidth=2.5;", "Identity and security control"),
    "step": ("strokeColor=#8E44AD;strokeWidth=2.5;dashed=1;dashPattern=8 4;", "Lifecycle step"),
    "retry": ("strokeColor=#D9A100;strokeWidth=2.5;dashed=1;dashPattern=4 3;",
              "Retry, fallback or recovery"),
    "obs": ("strokeColor=#7A7A7A;strokeWidth=2.5;dashed=1;dashPattern=1 4;",
            "Observability / telemetry"),
}


def _parent(pg: Page, x: float, y: float, w: float, h: float) -> str | None:
    """The smallest container already on the page that encloses the box."""
    holders = [
        v for v in pg.vertices.values()
        if v.kind in {"layer", "group"} and v.x <= x and v.y <= y
        and v.x + v.w >= x + w and v.y + v.h >= y + h
    ]
    return min(holders, key=lambda v: v.w * v.h).id if holders else None


def title(pg: Page, text: str, sub: str) -> None:
    style = "text;html=1;align=left;verticalAlign=top;strokeColor=none;fillColor=none;"
    pg.add(Vertex("title", 20, 8, 1500, 52, style + "fontSize=18;fontColor=#0F172A;",
                  f'<b><i>{text}</i></b><br><font style="font-size:11px" color="#475569">'
                  f"<i>{sub}</i></font>", kind="note"))


def card(pg: Page, vid: str, x: float, y: float, w: float, h: float, name: str,
         sub: str = "", *, dashed: bool = False) -> Vertex:
    style = CARD + ("dashed=1;dashPattern=6 3;" if dashed else "")
    return pg.add(Vertex(vid, x, y, w, h, style, label(name, sub),
                         _parent(pg, x, y, w, h), "service"))


def layer(pg: Page, vid: str, number: int, name: str, x: float, y: float, w: float,
          h: float) -> Vertex:
    style = (
        "swimlane;html=1;startSize=38;rounded=1;arcSize=3;fillColor=#FFFFFF;"
        "strokeColor=#64748B;swimlaneFillColor=#FFFFFF;fontSize=12;fontColor=#0F172A;"
        "align=left;spacingLeft=10;collapsible=0;"
    )
    text = f'<font style="font-size:9px" color="#64748B">LAYER {number}</font><br><b>{name}</b>'
    return pg.add(Vertex(vid, x, y, w, h, style, text, _parent(pg, x, y, w, h), "layer"))


def zone(pg: Page, vid: str, x: float, y: float, w: float, h: float, caption: str) -> Vertex:
    style = (
        "rounded=1;arcSize=2;html=1;whiteSpace=wrap;container=1;collapsible=0;fillColor=none;"
        "strokeColor=#94A3B8;strokeWidth=1.5;dashed=1;dashPattern=8 4;verticalAlign=bottom;"
        "align=left;spacingLeft=8;spacingBottom=4;fontSize=10;fontStyle=1;fontColor=#475569;"
    )
    return pg.add(Vertex(vid, x, y, w, h, style, caption, _parent(pg, x, y, w, h), "group"))


def note(pg: Page, vid: str, x: float, y: float, w: float, h: float, text: str) -> Vertex:
    style = (
        "text;html=1;whiteSpace=wrap;strokeColor=none;fillColor=none;align=left;"
        "verticalAlign=top;fontSize=10;fontColor=#64748B;fontStyle=2;"
    )
    return pg.add(Vertex(vid, x, y, w, h, style, text, _parent(pg, x, y, w, h), "note"))


Port = tuple[str, str, float]  # vertex id, side (L R T B), position along that side


def link(pg: Page, eid: str, flow: str, start: Port, end: Port, text: str = "",
         via: tuple[tuple[str, float], ...] = (), *, t: float = 0.5, dy: float = 0.0) -> None:
    """Orthogonal connector; ``via`` moves one coordinate at a time."""
    points = [pg[start[0]].port(start[1], start[2])]
    for axis, value in via:
        last = points[-1]
        points.append((value, last[1]) if axis == "x" else (last[0], value))
    points.append(pg[end[0]].port(end[1], end[2]))
    pg.connect(Edge(eid, start[0], end[0], EDGE_BASE + FLOWS[flow][0], points, text, flow, t, dy))


def legend(pg: Page, x: float, y: float, flows: tuple[str, ...], story: tuple[str, ...]) -> None:
    """Connector legend (only the kinds used) and the lettered execution flows."""
    height = 50 + 28 * max(len(flows), len(story))
    for vid, left, width, name in (
        ("legend", x, 420, "Connector legend"),
        ("flows", x + 440, 1000, "Execution flows"),
    ):
        style = "rounded=1;arcSize=4;html=1;fillColor=#FFFFFF;strokeColor=#94A3B8;"
        pg.add(Vertex(vid, left, y, width, height, style + "container=1;", "", None, "group"))
        pg.add(Vertex(f"{vid}-title", left + 14, y + 8, 300, 20,
                      "text;html=1;strokeColor=none;fillColor=none;align=left;fontSize=12;",
                      f"<b><i>{name}</i></b>", vid, "note"))
    for i, flow in enumerate(flows):
        row = y + 46 + i * 28
        pg.connect(Edge(f"lg-{flow}", None, None, EDGE_BASE + FLOWS[flow][0],
                        [(x + 20, row), (x + 90, row)], "", flow))
        note(pg, f"lg-t-{flow}", x + 104, row - 9, 300, 18, FLOWS[flow][1])
    for i, line in enumerate(story):
        note(pg, f"story-{i}", x + 456, y + 36 + i * 28, 960, 20, line)
