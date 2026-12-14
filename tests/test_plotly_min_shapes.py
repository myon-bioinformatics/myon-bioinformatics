"""Anchored Plotly shapes use the existing axes; pixel offsets are not data."""
import importlib.util
from pathlib import Path
import xml.etree.ElementTree as ET


def _provider():
    path = Path(__file__).resolve().parents[1] / "tools/stdlib_min/plotly_min.py"
    spec = importlib.util.spec_from_file_location("plotly_min_shapes", path)
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    return pm


NS = "{http://www.w3.org/2000/svg}"


def _render(data, **layout):
    fig = _provider().Figure(dict(data=data, layout=dict(showlegend=False, **layout)))
    before = fig.to_dict()
    root = ET.fromstring(fig.to_image("svg"))
    assert fig.to_dict() == before
    return root


def _centers(root):
    return [(float(n.get("cx")), float(n.get("cy")))
            for n in root.iter(NS + "circle") if n.get("fill") == "#123456"]


def test_pixel_circle_and_box_follow_observations_without_rescaling():
    data = [dict(type="scatter", mode="lines+markers",
                 x=[100, 200, 300], y=[1000, 3000, 2000], marker=dict(color="#123456"))]
    centers = _centers(_render(data))
    assert len(centers) == 3
    shapes = [
        dict(type="circle", xref="x", yref="y", xsizemode="pixel", ysizemode="pixel",
             xanchor=200, yanchor=3000, x0=-8, x1=8, y0=-8, y1=8,
             fillcolor="none", line=dict(color="#abcdef", width=2)),
        dict(type="rect", xref="x", yref="y", xsizemode="pixel", ysizemode="pixel",
             xanchor=300, yanchor=2000, x0=-7, x1=7, y0=-7, y1=7,
             fillcolor="none", line=dict(color="#abcdef", width=2)),
    ]
    for size in ({}, dict(width=360, height=240), dict(width=800, height=400)):
        root = _render(data, shapes=shapes, **size)
        assert _centers(root) == _centers(_render(data, **size))
        a, b = _centers(root)[1:]
        ring, = [n for n in root.iter(NS + "ellipse") if n.get("stroke") == "#abcdef"]
        assert (float(ring.get("cx")), float(ring.get("cy"))) == a
        assert (ring.get("rx"), ring.get("ry"), ring.get("fill")) == ("8", "8", "none")
        box, = [n for n in root.iter(NS + "rect") if n.get("stroke") == "#abcdef"]
        assert abs(float(box.get("x")) + 7 - b[0]) < 0.011
        assert abs(float(box.get("y")) + 7 - b[1]) < 0.011
        assert (box.get("width"), box.get("height"), box.get("fill")) == ("14", "14", "none")


def test_pixel_y_offset_is_up_and_category_anchor_is_not_a_new_category():
    data = [dict(type="scatter", mode="markers", x=["A", "B"], y=[100, 200],
                 marker=dict(color="#123456"))]
    base = _centers(_render(data))
    shape = dict(type="line", xsizemode="pixel", ysizemode="pixel", xanchor="B", yanchor=200,
                 x0=0, x1=12, y0=0, y1=15, line=dict(color="#abcdef"))
    root = _render(data, shapes=[shape])
    assert _centers(root) == base
    line, = [n for n in root.iter(NS + "line") if n.get("stroke") == "#abcdef"]
    x, y = base[1]
    assert (float(line.get("x1")), float(line.get("y1"))) == (x, y)
    assert abs(float(line.get("x2")) - x - 12) < 0.011
    assert abs(float(line.get("y2")) - y + 15) < 0.011


def test_scaled_circle_and_mixed_size_modes_use_the_same_axes():
    data = [dict(type="scatter", mode="markers", x=[0, 1, 2], y=[0, 1, 2],
                 marker=dict(color="#123456"))]
    shapes = [
        dict(type="circle", x0=0, x1=2, y0=0, y1=2,
             fillcolor="none", line=dict(color="#abcdef")),
        dict(type="rect", xsizemode="pixel", xanchor=1, x0=-5, x1=5, y0=0, y1=2,
             fillcolor="none", line=dict(color="#abcdef")),
    ]
    root = _render(data, shapes=shapes, xaxis=dict(range=[0, 2]), yaxis=dict(range=[0, 2]))
    a, b, c = _centers(root)
    ring, = [n for n in root.iter(NS + "ellipse") if n.get("stroke") == "#abcdef"]
    assert abs(float(ring.get("cx")) - b[0]) < 0.011
    assert abs(float(ring.get("cy")) - b[1]) < 0.011
    assert abs(float(ring.get("rx")) * 2 - (c[0] - a[0])) < 0.021
    assert abs(float(ring.get("ry")) * 2 - (a[1] - c[1])) < 0.021
    box, = [n for n in root.iter(NS + "rect") if n.get("stroke") == "#abcdef"]
    assert box.get("width") == "10"
    assert abs(float(box.get("height")) - (a[1] - c[1])) < 0.011
