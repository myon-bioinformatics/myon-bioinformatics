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
