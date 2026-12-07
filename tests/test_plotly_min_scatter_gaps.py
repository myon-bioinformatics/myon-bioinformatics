"""Scatter gaps are topology, not a request to connect unrelated points."""
import importlib.util
from pathlib import Path
import xml.etree.ElementTree as ET


def test_scatter_disjoint_paths_and_explicit_connectgaps():
    path = Path(__file__).resolve().parents[1] / "tools/stdlib_min/plotly_min.py"
    spec = importlib.util.spec_from_file_location("plotly_min_scatter_gaps", path)
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    trace = dict(type="scatter", mode="lines", x=[None, 0, 1, None, 2, 3, 4, 5, None],
                 y=[None, 0, 1, None, 3, 2, None, 0, None], line=dict(color="#123456"))
    def paths(**kwargs):
        fig = pm.Figure(dict(data=[{**trace, **kwargs}], layout=dict(showlegend=False)))
        root = ET.fromstring(fig.to_image("svg"))
        return [p.get("d") for p in root.iter("{http://www.w3.org/2000/svg}path")
                if p.get("stroke") == "#123456" and p.get("fill") == "none"]

    separated = paths()
    assert len(separated) == 3
    assert [p.count(" L") for p in separated] == [1, 1, 0]
    assert paths(connectgaps=False) == separated
    joined = paths(connectgaps=True)
    assert len(joined) == 1
    assert joined[0].count(" L") == 4


def test_scatter_cliponaxis_false_releases_only_markers_and_text():
    """Explicit opt-out does not remove clipping of lines, fills or other traces."""
    path = Path(__file__).resolve().parents[1] / "tools/stdlib_min/plotly_min.py"
    spec = importlib.util.spec_from_file_location("plotly_min_scatter_clip", path)
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    ns = "{http://www.w3.org/2000/svg}"
    trace = dict(type="scatter", mode="lines+markers+text", x=[0, 1], y=[0, 1],
                 text=["申請状態ABC123", "審査"], line=dict(color="#123456"),
                 marker=dict(color="#234567"), fill="tozeroy", fillcolor="#345678")
    following = dict(type="scatter", mode="markers+text", x=[0.5], y=[0.5],
                     text=["default"], marker=dict(color="#456789"))
    bar = dict(type="bar", x=[0.5], y=[0.25], marker=dict(color="#56789a"))

    def render(**kwargs):
        data = [{**trace, **kwargs}, following, bar]
        fig = pm.Figure(dict(data=data, layout=dict(showlegend=False,
                        xaxis=dict(range=[0, 1]), yaxis=dict(range=[0, 1]))))
        before = fig.to_dict()
        svg = fig.to_image("svg")
        assert fig.to_dict() == before
        return svg

    def observe(svg):
        root = ET.fromstring(svg)
        parent = {child: node for node in root.iter() for child in node}

        def clips(node):
            found = []
            while node in parent:
                node = parent[node]
                if node.get("clip-path"):
                    found.append(node.get("clip-path"))
            return found

        nodes = [n for n in root.iter() if
                 n.tag == ns + "text" and n.text in {"申請状態ABC123", "審査", "default"}
                 or n.get("stroke") == "#123456"
                 or n.get("fill") in {"#234567", "#345678", "#456789", "#56789a"}]
        assert len(nodes) == 9
        return [(n.tag, dict(n.attrib), n.text, clips(n)) for n in nodes]

    normal = render()
    assert render(cliponaxis=True) == normal
    original, released = observe(normal), observe(render(cliponaxis=False))
    assert [n[:3] for n in original] == [n[:3] for n in released]
    assert all(row[3] == ["url(#plot-area-0)"] for row in original)
    for tag, attrs, label, clips in released:
        opt_out = attrs.get("fill") == "#234567" or label in {"申請状態ABC123", "審査"}
        assert clips == ([] if opt_out else ["url(#plot-area-0)"])


def test_scatter_text_only_opt_out_does_not_unclip_adjacent_traces():
    path = Path(__file__).resolve().parents[1] / "tools/stdlib_min/plotly_min.py"
    spec = importlib.util.spec_from_file_location("plotly_min_text_clip", path)
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    ns = "{http://www.w3.org/2000/svg}"
    data = [dict(type="scatter", mode="text", x=[i], y=[i], text=[label],
                 cliponaxis=clip) for i, (label, clip) in
            enumerate((("before", True), ("関係ABC", False), ("after", True)))]
    root = ET.fromstring(pm.Figure(dict(data=data, layout=dict(showlegend=False))).to_image("svg"))
    parent = {child: node for node in root.iter() for child in node}
    labels = [n for n in root.iter(ns + "text") if n.text in {"before", "関係ABC", "after"}]
    assert [n.text for n in labels] == ["before", "関係ABC", "after"]
    assert [parent[n].get("clip-path") for n in labels] == [
        "url(#plot-area-0)", None, "url(#plot-area-0)"]
