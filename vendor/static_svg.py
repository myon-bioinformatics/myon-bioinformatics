"""DRAgoWing's own standard-library static SVG renderer for Plotly-format figure JSON, behind the plotly
``graph_objects`` calls our consumers make (Python 3.9+).

The figure is plotly's own JSON (``{"data": [...], "layout": {...}}``), so ``to_dict`` / ``to_json`` /
``write_html`` feed plotly.js unchanged. Static export is the difference: plotly needs Kaleido and a
Chrome install for ``write_image``; here ``to_image`` / ``write_image`` draw SVG directly with the
standard library, in plotly's default look (colorway, #E5ECF6 plot area, white grid).

Covered: ``Figure`` (``add_trace`` / ``update_layout`` / ``add_shape`` / ``add_annotation`` /
``add_vline`` / ``add_hline`` / ``to_dict`` / ``to_json`` / ``to_html`` / ``write_html`` / ``to_image`` /
``write_image``) and the traces ``Scatter`` / ``Bar`` / ``Waterfall`` / ``Sankey`` / ``Heatmap`` / ``Pie``, with
plotly's "magic underscore" keywords (``line_color=...``). One cartesian plot area (``xaxis`` /
``yaxis``), one Sankey or one Pie per figure; no subplots, 3D, geo, polar, templates or animation. Text uses
``FONT`` (Meiryo first) unless ``layout.font.family`` says otherwise. Scope and differences:
``docs/static-svg.md``.

Small pictures are drawn here too: ``pixel_grid_svg`` (Ironmate's pixel grid, dot art, a ``<rect>`` a cell) and
``icon_svg`` (an icon as its owner gives it: that pixel grid, or one filled outline, TaxOntOy's
``taxontoy-icon-path/1``) at a square size; ``qr_svg`` draws a QR code's modules, and ``QR_SVG_JS`` is the same drawing for a page
that makes its code in the browser. The shapes are their owners' (a code's modules are its encoder's); drawing them is DRAgoWing's.
"""
from __future__ import annotations

import json, math, re
from copy import deepcopy
from html import escape, unescape
from pathlib import Path
from types import SimpleNamespace

__all__ = ['Figure', 'Scatter', 'Bar', 'Waterfall', 'Sankey', 'Heatmap', 'Pie', 'graph_objects', 'FONT', 'COLORWAY',
           'PLOTLY_JS', 'PIXEL_GRID', 'ICON_PATH', 'pixel_grid_svg', 'icon_svg', 'qr_svg', 'QR_SVG_JS',
           'FIGURE_SPACINGS', 'spacing_margin', 'apply_spacing']

PLOTLY_JS = '4.1.2'  # plotly.js on the CDN for write_html (v2+ needs an exact version)
FONT = 'Meiryo, メイリオ, sans-serif'  # Meiryo cannot be bundled; other OSes fall back to sans-serif
COLORWAY = ('#636efa', '#EF553B', '#00cc96', '#ab63fa', '#FFA15A', '#19d3f3', '#FF6692', '#B6E880', '#FF97FF',
            '#FECB52')
# Native plot-area padding, independent of the host's outer figure/table padding.
# The normal values are the existing static defaults (also Plotly's defaults).
_SPACING_MARGIN = {
    'narrow': (40, 32, 48, 40),
    'normal': (80, 80, 100, 80),
    'wide': (112, 112, 128, 112),
}
FIGURE_SPACINGS = tuple(_SPACING_MARGIN)


def spacing_margin(spacing: str) -> dict:
    if not isinstance(spacing, str) or spacing not in FIGURE_SPACINGS:
        raise ValueError('spacing must be narrow, normal or wide')
    return dict(zip(('l', 'r', 't', 'b'), _SPACING_MARGIN[spacing]))


_INK, _PLOT_BG, _GRID = '#2a3f5f', '#E5ECF6', 'white'
_WATERFALL = {'increasing': '#3D9970', 'decreasing': '#FF4136', 'totals': '#4499FF'}
_SCALES = {
    'plasma': ('#0d0887', '#46039f', '#7201a8', '#9c179e', '#bd3786', '#d8576b', '#ed7953', '#fb9f3a', '#fdca26',
               '#f0f921'),
    'viridis': ('#440154', '#482878', '#3e4989', '#31688e', '#26828e', '#1f9e89', '#35b779', '#6ece58', '#b5de2b',
                '#fde725'),
    'rdbu': ('#053061', '#2166ac', '#4393c3', '#92c5de', '#d1e5f0', '#f7f7f7', '#fddbc7', '#f4a582', '#d6604d',
             '#b2182b', '#67001f'),
}
_KEEP = {'paper_bgcolor', 'plot_bgcolor', 'error_x', 'error_y'}  # attribute names that contain "_"


PIXEL_GRID = 'ironmate-pixel-grid/1'   # Ironmate's pixel grid: width, height, colors (#RRGGBBAA) and pixels (rows of colour numbers)
ICON_PATH = 'taxontoy-icon-path/1'     # one filled outline: the size of its square view box, a fill (#RRGGBB) and SVG path data
_PATH_DATA = re.compile(r'[MmLlHhVvCcSsQqTtAaZz][0-9MmLlHhVvCcSsQqTtAaZz .,\-]*')


def _whole(value, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _cells(grid, width: int, height: int) -> str:
    """The grid as an SVG ``width`` x ``height`` px: one 1 x 1 ``<rect>`` a cell, fully transparent cells left out."""
    if not isinstance(grid, dict) or grid.get('schema') != PIXEL_GRID or not _whole(grid.get('width'), 1, 256) \
            or not _whole(grid.get('height'), 1, 256):
        raise ValueError(f'a pixel grid is {PIXEL_GRID!r} with 1 to 256 cells a side')
    colors, pixels = grid.get('colors'), grid.get('pixels')
    if not isinstance(colors, list) or not colors or any(not isinstance(c, str) or not re.fullmatch(r'#[0-9a-fA-F]{8}', c) for c in colors):
        raise ValueError('a pixel grid\'s colors are #RRGGBBAA')
    if not isinstance(pixels, list) or len(pixels) != grid['height'] or any(
            not isinstance(row, list) or len(row) != grid['width'] or any(not _whole(i, 0, len(colors) - 1) for i in row) for row in pixels):
        raise ValueError('a pixel grid\'s pixels are height rows of width colour numbers')

    def opacity(color: str) -> str:   # as JavaScript writes the number: 1, 0.5019607843137255
        text = repr(int(color[7:], 16) / 255)
        return text[:-2] if text.endswith('.0') else text

    cells = ''.join(f'<rect x="{x}" y="{y}" width="1" height="1" fill="{colors[i][:7]}" fill-opacity="{opacity(colors[i])}"/>'
                    for y, row in enumerate(pixels) for x, i in enumerate(row) if int(colors[i][7:], 16))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {grid["width"]} {grid["height"]}" shape-rendering="crispEdges">{cells}</svg>')


def pixel_grid_svg(grid, scale=1) -> str:
    """A pixel grid (``PIXEL_GRID``) as SVG: one 1 x 1 ``<rect>`` a cell (fully transparent cells left out), ``viewBox`` in
    cells, drawn ``scale`` (1 to 16) times as large with crisp edges. What Ironmate's browser tools write for the same grid."""
    if not _whole(scale, 1, 16):
        raise ValueError('a pixel grid is drawn 1 to 16 times as large')
    if not isinstance(grid, dict) or not _whole(grid.get('width'), 1, 256) or not _whole(grid.get('height'), 1, 256):
        return _cells(grid, 0, 0)   # raises what is wrong with it
    return _cells(grid, grid['width'] * scale, grid['height'] * scale)


def icon_svg(icon, size=24) -> str:
    """An icon as SVG, ``size`` px square (8 to 512): one filled outline (``ICON_PATH``: ``size`` of its view box, ``fill``
    and path data ``d``) or a square pixel grid (``PIXEL_GRID``). The markup is only numbers, colours and path letters."""
    if not _whole(size, 8, 512):
        raise ValueError('an icon is drawn 8 to 512 px square')
    if isinstance(icon, dict) and icon.get('schema') == ICON_PATH:
        if not _whole(icon.get('size'), 8, 512) or not isinstance(icon.get('fill'), str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', icon['fill']) \
                or not isinstance(icon.get('d'), str) or not _PATH_DATA.fullmatch(icon['d']):
            raise ValueError(f'an outline icon is {ICON_PATH!r} with the size of its view box, a fill (#RRGGBB) and SVG path data')
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {icon["size"]} {icon["size"]}">'
                f'<path d="{icon["d"]}" fill="{icon["fill"]}"/></svg>')
    if isinstance(icon, dict) and icon.get('schema') == PIXEL_GRID and icon.get('width') != icon.get('height'):
        raise ValueError('a pixel grid drawn as an icon is square')
    return _cells(icon, size, size)


def qr_svg(rows) -> str:
    """A QR code as SVG from its modules (``rows``: a string of 0 and 1 a row, 1 dark, as an encoder gives them): 21 to 177 a side, with
    the 4 light modules around it that a reader needs. Black on white whatever the page's theme, since a light-on-dark code is not
    read everywhere; ``viewBox`` in modules and no size of its own, so the page gives it one. The dark modules of a row that touch are one shape."""
    count = len(rows) if isinstance(rows, (list, tuple)) else 0
    if not 21 <= count <= 177 or count % 4 != 1 or any(not isinstance(row, str) or len(row) != count or set(row) - {'0', '1'} for row in rows):
        raise ValueError('a QR code is 21 to 177 rows (4 apart) of as many 0 and 1')
    side = count + 8
    path = ''.join(f'M{run.start() + 4} {y + 4}h{len(run[0])}v1h-{len(run[0])}z' for y, row in enumerate(rows) for run in re.finditer('1+', row))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" shape-rendering="crispEdges">'
            f'<path fill="#fff" d="M0 0h{side}v{side}H0z"/><path fill="#000" d="{path}"/></svg>')


# 🔳 qr_svg for a page: the same modules give the same SVG, character for character (tests/test_icon_svg.py compares the two).
QR_SVG_JS = r"""function qrSvg(rows) {
  const count = rows.length, side = count + 8;
  if (count < 21 || count > 177 || count % 4 !== 1 || rows.some(row => row.length !== count || /[^01]/.test(row))) throw new Error('a QR code is 21 to 177 rows (4 apart) of as many 0 and 1');
  const path = rows.map((row, y) => [...row.matchAll(/1+/g)].map(run => `M${run.index + 4} ${y + 4}h${run[0].length}v1h-${run[0].length}z`).join('')).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${side} ${side}" shape-rendering="crispEdges"><path fill="#fff" d="M0 0h${side}v${side}H0z"/><path fill="#000" d="${path}"/></svg>`;
}
"""


def _html_json(value) -> str:
    """JSON for inline HTML scripts; retain values through JSON Unicode escapes."""
    return (json.dumps(value, ensure_ascii=False)
            .replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e'))


def _plain(value):
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if hasattr(value, 'to_plotly_json'):
        return _plain(value.to_plotly_json())
    return value


def _merge(target: dict, updates: dict) -> dict:
    """Deep-merge ``updates`` into ``target``; ``a_b=1`` means ``{"a": {"b": 1}}`` (plotly's magic underscore),
    and a bare string title means ``{"text": ...}`` as in plotly.py."""
    for key, value in updates.items():
        path = [key] if key in _KEEP or '_' not in key else key.split('_')
        node = target
        for part in path[:-1]:
            node = node.setdefault(part, {})
        value = _plain(value)
        if path[-1] == 'title' and isinstance(value, str):
            value = {'text': value}
        if isinstance(value, dict) and isinstance(node.get(path[-1]), dict):
            _merge(node[path[-1]], value)
        else:
            node[path[-1]] = value
    return target


class _Trace(dict):
    kind = ''

    def __init__(self, arg=None, **kwargs):
        super().__init__(type=self.kind)
        _merge(self, {**(arg or {}), **kwargs})

    def to_plotly_json(self) -> dict:
        return dict(self)


class Scatter(_Trace):
    kind = 'scatter'


class Bar(_Trace):
    kind = 'bar'


class Waterfall(_Trace):
    kind = 'waterfall'


class Sankey(_Trace):
    kind = 'sankey'


class Heatmap(_Trace):
    kind = 'heatmap'


class Pie(_Trace):
    kind = 'pie'


_TRACES = {c.kind: c for c in (Scatter, Bar, Waterfall, Sankey, Heatmap, Pie)}


class Figure:
    """``go.Figure``: ``data`` (traces) and ``layout`` as plotly's JSON."""

    def __init__(self, data=None, layout=None):
        if isinstance(data, dict) and 'data' in data:  # Figure(dict) like plotly
            data, layout = data.get('data'), data.get('layout', layout)
        self.data: list = []
        self.layout: dict = {}
        for trace in ([data] if isinstance(data, dict) else data or []):
            self.add_trace(trace)
        if layout:
            self.update_layout(layout)

    def add_trace(self, trace) -> 'Figure':
        if not isinstance(trace, _Trace):
            trace = dict(trace)
            kind = trace.pop('type', 'scatter')
            if kind not in _TRACES:
                raise ValueError(f'trace type {kind!r} is not covered by static_svg')
            trace = _TRACES[kind](trace)
        self.data.append(trace)
        return self

    def update_layout(self, dict1=None, **kwargs) -> 'Figure':
        _merge(self.layout, {**(dict1 or {}), **kwargs})
        return self

    def add_shape(self, dict1=None, **kwargs) -> 'Figure':
        self.layout.setdefault('shapes', []).append(_merge({}, {**(dict1 or {}), **kwargs}))
        return self

    def add_annotation(self, dict1=None, **kwargs) -> 'Figure':
        self.layout.setdefault('annotations', []).append(_merge({}, {**(dict1 or {}), **kwargs}))
        return self

    def add_vline(self, x, **kwargs) -> 'Figure':
        return self.add_shape(type='line', x0=x, x1=x, xref='x', y0=0, y1=1, yref='y domain', **kwargs)

    def add_hline(self, y, **kwargs) -> 'Figure':
        return self.add_shape(type='line', y0=y, y1=y, yref='y', x0=0, x1=1, xref='x domain', **kwargs)

    def to_dict(self) -> dict:
        return {'data': [_plain(t) for t in self.data], 'layout': _plain(self.layout)}

    to_plotly_json = to_dict

    def to_json(self, **kwargs) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, **kwargs)

    def to_html(self, *, include_plotlyjs='cdn', full_html: bool = True, div_id: str = 'plotly-figure') -> str:
        """HTML that draws the figure with plotly.js (``'cdn'`` = script tag to cdn.plot.ly, ``False`` = none)."""
        fig = self.to_dict()
        fig['layout'] = _merge({'font': {'family': FONT}}, fig['layout'])
        payload = _html_json(fig)
        script = f'<script src="https://cdn.plot.ly/plotly-{PLOTLY_JS}.min.js" charset="utf-8"></script>' \
            if include_plotlyjs == 'cdn' else ''
        div = (f'<div id="{escape(div_id)}"></div>{script}<script>const f = {payload};'
               f'Plotly.newPlot({_html_json(div_id)}, f.data, f.layout);</script>')
        if not full_html:
            return div
        return f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>{div}</body></html>\n'

    def write_html(self, file, **kwargs) -> None:
        Path(file).write_text(self.to_html(**kwargs), encoding='utf-8')

    def to_image(self, format: str = 'svg', width: int | None = None, height: int | None = None,
                 *, id_prefix: str = '') -> bytes:
        """Give each inline SVG in a shared document a distinct, stable ID prefix."""
        if format != 'svg':
            raise ValueError('static_svg draws SVG only (plotly needs Kaleido and Chrome for other formats)')
        if not isinstance(id_prefix, str) or (id_prefix and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', id_prefix)):
            raise ValueError('id_prefix must be an empty string or an ASCII identifier')
        return _svg(self, width, height, id_prefix=id_prefix).encode('utf-8')

    def write_image(self, file, format: str | None = None, width: int | None = None,
                    height: int | None = None, *, id_prefix: str = '') -> None:
        fmt = format or Path(file).suffix.lstrip('.').lower() or 'svg'
        Path(file).write_bytes(self.to_image(fmt, width, height, id_prefix=id_prefix))


graph_objects = SimpleNamespace(Figure=Figure, Scatter=Scatter, Bar=Bar, Waterfall=Waterfall, Sankey=Sankey,
                                Heatmap=Heatmap, Pie=Pie)


# --- SVG ---------------------------------------------------------------------------------------------

_D3 = ('#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#8c564b', '#e377c2', '#7f7f7f', '#bcbd22', '#17becf')
# plotly.py's default template, and plotly.js with no template (``template={}`` or ``"none"``)
_THEMES = {'plotly': {'plot_bg': _PLOT_BG, 'grid': _GRID, 'zero': _GRID, 'ink': _INK, 'colorway': COLORWAY},
           'none': {'plot_bg': 'white', 'grid': '#eee', 'zero': '#444', 'ink': '#444', 'colorway': _D3}}
_TAG = re.compile(r'</?(?:b|i|em|sup|sub|span|a|s|u)\b[^>]*>', re.I)  # plotly's markup tags; other <...> stay text


def _theme(layout: dict) -> dict:
    return _THEMES['none' if layout.get('template', 'plotly') in ({}, 'none', None) else 'plotly']


def _n(x: float) -> str:
    """Fixed, short number text (the same figure always gives the same bytes)."""
    text = f'{x:.2f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def _runs(part: str) -> list[tuple[str, bool]]:
    """One line of plotly's markup as (text, bold) runs: ``<b>…</b>`` is bold, an unclosed ``<b>`` to the line's end."""
    runs, depth = [], 0
    for piece in re.split(r'(</?b\b[^>]*>)', part, flags=re.I):
        if re.fullmatch(r'<b\b[^>]*>', piece, re.I):
            depth += 1
        elif re.fullmatch(r'</b\b[^>]*>', piece, re.I):
            depth = max(0, depth - 1)
        elif (text := unescape(_TAG.sub('', piece))):
            runs.append((text, depth > 0))
    return runs


def _lines(text) -> list[tuple[str, bool]]:
    """plotly's text markup: ``<br>`` breaks lines, ``<b>`` is bold (the line's flag says all of it is; a part is
    ``_runs``'s), the other markup tags drop (their text stays), entities decode."""
    return [(unescape(_TAG.sub('', part)), bool(re.search(r'<b>', part, re.I)) and all(bold for _t, bold in _runs(part)))
            for part in re.split(r'<br\s*/?>', str(text), flags=re.I)]


def _text_width(text, size: float) -> float:
    return max((sum(size if ord(ch) > 0x2E7F else 0.58 * size for ch in line) for line, _b in _lines(text)), default=0)


def _label(value: float, step: float) -> str:
    digits = f'{step:.12f}'.rstrip('0')
    places = len(digits.split('.')[1]) if '.' in digits else 0
    text = f'{abs(value):.{places}f}'
    text = text.rstrip('0').rstrip('.') if '.' in text else text  # 1.5, 2, 2.5 like plotly
    return ('−' if value < 0 and float(text) != 0 else '') + text  # plotly prints U+2212


def _ticks(lo: float, hi: float, count: int = 6) -> tuple[list[float], float]:
    raw = (hi - lo) / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw * (1 - 1e-9))
    first = math.ceil(lo / step - 1e-9)
    return [round((first + i) * step, 12) for i in range(int(math.floor(hi / step + 1e-9)) - first + 1)], step


def _color_at(scale, t: float) -> str:
    """Colour at t in [0, 1] of a plotly colorscale (name or [[pos, colour], ...])."""
    if isinstance(scale, str):
        stops = _SCALES[scale.lower()]
        scale = [[i / (len(stops) - 1), c] for i, c in enumerate(stops)]
    t = min(1.0, max(0.0, t))
    for (p0, c0), (p1, c1) in zip(scale, scale[1:]):
        if t <= p1:
            f = 0.0 if p1 == p0 else (t - p0) / (p1 - p0)
            a, b = _rgb(c0), _rgb(c1)
            return '#%02x%02x%02x' % tuple(round(x + (y - x) * f) for x, y in zip(a, b))
    return scale[-1][1]


def _rgb(color: str) -> tuple[int, int, int]:
    color = color.strip()
    if color.startswith('#'):
        h = color[1:]
        h = ''.join(c * 2 for c in h) if len(h) == 3 else h
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    if color.startswith('rgb'):
        return tuple(int(float(v)) for v in color[color.index('(') + 1:color.index(')')].split(',')[:3])
    return {'white': (255, 255, 255), 'black': (0, 0, 0)}.get(color, (0, 0, 0))


def _text_line_start(y, size, count, valign):
    step = size * 1.3
    return y - (count - 1) * step * {'top': 0, 'middle': 0.5, 'bottom': 1}[valign] \
        + {'top': size / 2, 'middle': 0, 'bottom': -size / 2}[valign], step


class _Svg:
    def __init__(self, width: int, height: int, font: dict, ink: str, *, id_prefix=''):
        self.w, self.h, self.out = width, height, []
        self.id_prefix = id_prefix + '-' if id_prefix else ''
        self.family = font.get('family', FONT)
        self.size = font.get('size', 12)
        self.ink = font.get('color', ink)

    def rect(self, x, y, w, h, fill, extra=''):
        self.out.append(f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(max(w, 0))}" height="{_n(max(h, 0))}" '
                        f'fill="{escape(fill)}"{extra}/>')

    def line(self, x0, y0, x1, y1, stroke, width=1.0, dash=None):
        self.out.append(f'<line x1="{_n(x0)}" y1="{_n(y0)}" x2="{_n(x1)}" y2="{_n(y1)}" stroke="{escape(stroke)}" '
                        f'stroke-width="{_n(width)}"{_dash(dash, width)}/>')

    def text(self, x, y, text, *, anchor='middle', size=None, color=None, rotate=None, weight=None, family=None,
             valign='middle', halo=None):
        """Text with plotly's markup (``<br>`` lines, ``<b>``, entities); ``valign`` places the block on y; ``halo``
        (colour, width px) strokes each glyph that wide beneath it, as plotly's ``textfont.shadow`` does around it."""
        size = size or self.size
        lines = _lines(text)
        parts = re.split(r'<br\s*/?>', str(text), flags=re.I)
        first, step = _text_line_start(y, size, len(lines), valign)
        for k, (line, bold) in enumerate(lines):
            ly = first + k * step
            extra = f' transform="rotate({_n(rotate)} {_n(x)} {_n(y)})"' if rotate else ''
            extra += ' font-weight="bold"' if (bold or weight) else ''
            if halo:   # its own element beneath (not paint-order, which not every SVG renderer reads)
                self.out.append(f'<text x="{_n(x)}" y="{_n(ly)}" text-anchor="{anchor}" dominant-baseline="middle" '
                                f'font-family="{escape(family or self.family)}" font-size="{_n(size)}" fill="{escape(halo[0])}" '
                                f'stroke="{escape(halo[0])}" stroke-width="{_n(halo[1])}" stroke-linejoin="round"{extra}>'
                                f'{escape(line, quote=False)}</text>')
            shown = escape(line, quote=False)
            if not (bold or weight) and any(strong for _t, strong in _runs(parts[k])):   # 🖍️ a part of the line is bold
                shown = ''.join(f'<tspan font-weight="bold">{escape(run, quote=False)}</tspan>' if strong else escape(run, quote=False)
                                for run, strong in _runs(parts[k]))
            self.out.append(f'<text x="{_n(x)}" y="{_n(ly)}" text-anchor="{anchor}" dominant-baseline="middle" '
                            f'font-family="{escape(family or self.family)}" font-size="{_n(size)}" '
                            f'fill="{escape(color or self.ink)}"{extra}>{shown}</text>')

    def raw(self, element: str):
        self.out.append(element)

    def done(self, bg: str) -> str:
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}"><rect width="{self.w}" height="{self.h}" fill="{escape(bg)}"/>')
        return head + ''.join(self.out) + '</svg>\n'


def _dash(dash, width) -> str:
    pattern = {'dash': (3, 3), 'dot': (1, 2), 'dashdot': (3, 2, 1, 2), 'longdash': (5, 3)}.get(dash)
    return f' stroke-dasharray="{",".join(_n(p * max(width, 1)) for p in pattern)}"' if pattern else ''


def _title(spec: dict) -> str:
    title = spec.get('title', {})
    return title.get('text', '') if isinstance(title, dict) else str(title)


def _axis_key(ref: str) -> str:
    """'x' → 'xaxis', 'x2' → 'xaxis2' (plotly.js reads only these names)."""
    return f'{ref[0]}axis{ref[1:]}'


def _legend_items(fig: Figure) -> list:
    return [t for t in fig.data if t.get('name') and t.get('showlegend', True) and t['type'] != 'sankey']


def _pie_parts(trace: dict, theme: dict) -> list:
    """Normalize positive weights without overflowing the total; never change the input JSON."""
    values = trace.get('values', [])
    labels = trace.get('labels', [])
    if (not isinstance(values, (list, tuple)) or not isinstance(labels, (list, tuple))
            or not values or len(labels) != len(values)
            or any(not isinstance(label, str) for label in labels)
            or len(set(labels)) != len(labels)):
        raise ValueError('pie requires nonempty aligned values and unique string labels')
    try:
        valid = all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in values)
    except OverflowError:
        valid = False
    if not valid or max(values) <= 0:
        raise ValueError('pie values must be finite, nonnegative and have a positive total')
    scale = max(values)
    weights = [v / scale for v in values]
    total = math.fsum(weights)
    order = list(range(len(values)))
    if trace.get('sort', True):
        order.sort(key=values.__getitem__, reverse=True)
    colors = trace.get('marker', {}).get('colors', [])
    if (not isinstance(colors, (list, tuple))
            or any(not isinstance(color, str) for color in colors)):
        raise ValueError('pie marker.colors must be an array of strings')
    way = theme['colorway']
    return [(labels[i], values[i], weights[i] / total,
             colors[i] if i < len(colors) else way[k % len(way)])
            for k, i in enumerate(order)]


def _pie(svg: _Svg, trace: dict, box, parts: list) -> None:
    """One static pie/donut, using true SVG arcs and the shared text renderer."""
    hole = trace.get('hole', 0)
    rotation = trace.get('rotation', 0)
    direction = trace.get('direction', 'clockwise')
    try:
        valid = (type(hole) in (int, float) and math.isfinite(hole) and 0 <= hole < 1
                 and type(rotation) in (int, float) and math.isfinite(rotation))
    except OverflowError:
        valid = False
    if not valid or direction not in ('clockwise', 'counterclockwise'):
        raise ValueError('invalid pie hole, rotation or direction')
    info = trace.get('textinfo', 'percent')
    if not isinstance(info, str):
        raise ValueError('invalid pie textinfo')
    fields = info.split('+')
    if info != 'none' and (not set(fields) <= {'label', 'value', 'percent'}
                           or len(fields) != len(set(fields))):
        raise ValueError('pie textinfo supports label, value, percent or none')
    x, y, width, height = box
    r = min(width, height) / 2
    if r <= 0:
        raise ValueError('pie needs a positive drawing area')
    cx, cy = x + width / 2, y + height / 2
    inner = r * hole
    sign = 1 if direction == 'clockwise' else -1
    start = math.radians(rotation % 360) - math.pi / 2

    def point(radius, angle):
        return f'{_n(cx + radius * math.cos(angle))} {_n(cy + radius * math.sin(angle))}'

    def arc(radius, a, b):
        # Split half/full circles so identical endpoints never discard a 100% slice.
        steps = max(1, math.ceil(abs(b - a) / math.pi))
        sweep = int(b > a)
        return ''.join(f' A{_n(radius)} {_n(radius)} 0 0 {sweep} '
                       + point(radius, a + (b - a) * j / steps)
                       for j in range(1, steps + 1))

    for label, value, fraction, color in parts:
        if not fraction:
            continue
        end = start + sign * math.tau * fraction
        d = 'M' + point(r, start) + arc(r, start, end)
        if inner:
            d += ' L' + point(inner, end) + arc(inner, end, start)
        else:
            d += f' L{_n(cx)} {_n(cy)}'
        svg.raw(f'<path d="{d} Z" fill="{escape(color)}"/>')
        if info != 'none':
            text = {'label': escape(label), 'value': str(value), 'percent': f'{fraction:.1%}'}
            angle = (start + end) / 2
            radius = (r + inner) / 2
            svg.text(cx + radius * math.cos(angle), cy + radius * math.sin(angle),
                     '<br>'.join(text[field] for field in fields))
        start = end


def _reserve_plot_space(fig: Figure, theme: dict, w: int, m: dict, font_size: float):
    """Actual legend/colorbar/margin expansion shared by the renderer and native preset measurement."""
    lay = fig.layout
    pies = [t for t in fig.data if t['type'] == 'pie']
    if pies and len(fig.data) != 1:
        raise ValueError('static_svg supports one pie per figure, without other traces')
    parts = _pie_parts(pies[0], theme) if pies else []
    if pies:
        legend = ([{'type': 'bar', 'name': label, 'marker': {'color': color}}
                   for label, _, _, color in parts] if pies[0].get('showlegend', True) else [])
    else:
        legend = _legend_items(fig)
    show_legend = lay.get('showlegend', bool(pies) or len(legend) > 1) and bool(legend)
    spec = lay.get('legend', {})
    size = spec.get('font', {}).get('size', font_size)
    across = show_legend and spec.get('orientation') == 'h'
    if show_legend and 'x' not in spec and not across:  # plotly's default legend sits right of the plot and pushes the margin
        m['r'] += _legend_right_margin(legend, size)
    if any(t['type'] == 'heatmap' and t.get('showscale', True) for t in fig.data):
        m['r'] += 64  # colour bar
    for t in fig.data:  # automargin: long category labels on the left
        ref = _axis_key(t.get('yaxis', 'y'))
        if lay.get(ref, {}).get('automargin') and t['type'] != 'sankey':
            labels = ([v for v in t.get('y', []) if isinstance(v, str)] + list(lay[ref].get('categoryarray', []))
                      + [str(v) for v in lay[ref].get('ticktext', [])])   # rows named by ticktext over numeric positions
            m['l'] = max(m['l'], max((_text_width(v, font_size) for v in labels), default=0) + 40)
    if across and spec.get('y', -0.1) < 0:  # a horizontal legend under the plot: its rows get their own room at the bottom
        m['b'] += _legend_bottom_margin(legend, w - m['l'] - m['r'], size)
    return pies, parts, legend, show_legend, size


def _figure_title(svg, layout, width, top):
    title = layout.get('title', {}) if isinstance(layout.get('title'), dict) else {'text': layout.get('title', '')}
    if title.get('text'):
        x = width * title.get('x', 0.05)
        anchor = {'center': 'middle', 'right': 'end'}.get(title.get('xanchor'), 'start')
        svg.text(max(x, 8) if anchor == 'start' else x, top / 2, title['text'], anchor=anchor,
                 size=title.get('font', {}).get('size', 17))


def _svg(fig: Figure, width=None, height=None, *, id_prefix='') -> str:
    lay = fig.layout
    theme = _theme(lay)
    w, h = int(width or lay.get('width', 700)), int(height or lay.get('height', 500))
    svg = _Svg(w, h, {**{'family': FONT}, **lay.get('font', {})}, theme['ink'], id_prefix=id_prefix)
    m = {**spacing_margin('normal'), **lay.get('margin', {})}
    pies, parts, legend, show_legend, size = _reserve_plot_space(fig, theme, w, m, svg.size)
    box = (m['l'], m['t'], w - m['l'] - m['r'], h - m['t'] - m['b'])
    _figure_title(svg, lay, w, m['t'])
    if pies:
        _pie(svg, pies[0], box, parts)
        for note in lay.get('annotations', []):
            _annotation(svg, note, box, {})
    elif any(t['type'] == 'sankey' for t in fig.data):
        for trace in fig.data:
            if trace['type'] == 'sankey':
                _sankey(svg, trace, box, theme)
        for note in lay.get('annotations', []):
            _annotation(svg, note, box, {})
    else:
        _cartesian(svg, fig, box, theme)
    if show_legend:
        _legend(svg, fig, legend, box, w, m, size, theme)
    return svg.done(lay.get('paper_bgcolor', 'white'))


def _legend_row_height(size: float) -> float:
    return max(20.0, size * 1.6)


def _legend_right_margin(items: list, size: float) -> float:
    return max(_text_width(t['name'], size) for t in items) + 40


def _legend_bottom_margin(items: list, width: float, size: float) -> float:
    return len(_legend_rows(items, width, size)) * _legend_row_height(size) + 8


def _legend_rows(items: list, width: float, size: float) -> list:
    """A horizontal legend's entries as rows of (x offset, trace), wrapped at the plot's width, in the given order."""
    rows, x = [[]], 0.0
    for trace in items:
        step = _text_width(trace['name'], size) + 48
        if rows[-1] and x + step > width:
            rows.append([])
            x = 0.0
        rows[-1].append((x, trace))
        x += step
    return rows


def _legend_placements(spec, items, box, h, size):
    """The same native row positions for drawing and explicit-size validation."""
    x0, y0, pw, ph = box
    row = _legend_row_height(size)
    if spec.get('orientation') == 'h':  # entries side by side from the plot's left, as Plotly lays a horizontal legend
        rows = _legend_rows(items, pw, size)
        lx = x0 + spec.get('x', 0) * pw
        # Explicit native horizontal legends may use the Plotly container's
        # bottom anchor; their rows have already been reserved in margin.b.
        at_bottom = (spec.get('y', -0.1) < 0 or
                     (spec.get('yref') == 'container' and spec.get('y') == 0 and
                      spec.get('yanchor') == 'bottom'))
        ly = h - len(rows) * row - 4 if at_bottom else y0 + (1 - spec['y']) * ph - len(rows) * row
        return [(lx + dx, ly + row * (k + 0.5), trace) for k, line in enumerate(rows) for dx, trace in line]
    width = max(_text_width(t['name'], size) for t in items) + 36
    lx = x0 + spec.get('x', 1.02) * pw
    lx -= {'right': width, 'center': width / 2}.get(spec.get('xanchor'), 0)
    ly = y0 + (1 - spec.get('y', 1.0)) * ph
    ly -= {'bottom': row * len(items), 'middle': row * len(items) / 2}.get(spec.get('yanchor'), 0)
    return [(lx, ly + row * (i + 0.5), trace) for i, trace in enumerate(items)]


def _legend(svg: _Svg, fig: Figure, items: list, box, w: int, m: dict, size: float, theme: dict) -> None:
    placed = _legend_placements(fig.layout.get('legend', {}), items, box, svg.h, size)
    for i, (x, y, trace) in enumerate(placed):
        color = _trace_color(trace, fig.data.index(trace) if trace in fig.data else i, theme)
        mode = _mode(trace) if trace['type'] == 'scatter' else ''
        if 'lines' in mode:
            line = trace.get('line', {})
            svg.line(x, y, x + 20, y, color, line.get('width', 2), line.get('dash'))
        if 'markers' in mode:
            mc = trace.get('marker', {}).get('color', color)
            _marker(svg, x + 10, y, trace.get('marker', {}), mc[0] if isinstance(mc, (list, tuple)) and mc else
                    color if isinstance(mc, (list, tuple)) else mc)
        if not mode:
            svg.rect(x + 4, y - 6, 12, 12, color)
        svg.text(x + 26, y, trace['name'], anchor='start', size=size)


def _mode(trace: dict) -> str:
    return trace.get('mode') or ('lines+markers' if len(trace.get('y', trace.get('x', []))) < 20 else 'lines')


def _trace_color(trace: dict, index: int, theme: dict | None = None) -> str:
    for key in ('line', 'marker'):
        color = trace.get(key, {}).get('color')
        if isinstance(color, str):
            return color
    way = (theme or _THEMES['plotly'])['colorway']
    return way[index % len(way)]


class _Axis:
    """One axis: category (any string value, or ``type="category"``) or linear; pixels lo_px → hi_px."""

    def __init__(self, spec: dict, values: list, lo_px: float, hi_px: float, *, zero: bool, pad: float):
        self.spec, self.lo_px, self.hi_px = spec, lo_px, hi_px
        self.categories = None
        values = [v for v in values if v is not None]
        if spec.get('type') == 'category' or any(isinstance(v, str) for v in values):
            seen = [str(v) for v in values]
            first = [str(v) for v in spec.get('categoryarray', [])] if spec.get('categoryorder') == 'array' else []
            self.categories = list(dict.fromkeys(first + seen))
            self.range = tuple(spec['range']) if 'range' in spec else (-0.5, len(self.categories) - 0.5)
        elif 'range' in spec:
            self.range = tuple(float(v) for v in spec['range'])
        else:
            zero = zero or spec.get('rangemode') == 'tozero'
            nums = [float(v) for v in values] + ([0.0] if zero else [])
            lo, hi = (min(nums), max(nums)) if nums else (0.0, 1.0)
            if hi == lo:
                lo, hi = lo - 1, hi + 1
            span = hi - lo
            lo -= pad * span if not (zero and lo == 0) else 0
            hi += pad * span if not (zero and hi == 0) else 0
            self.range = (lo, hi)
        if spec.get('autorange') == 'reversed':
            self.range = (max(self.range), min(self.range))

    def unit(self) -> float:
        """Pixels per one unit (one category step on a category axis)."""
        lo, hi = self.range
        return abs(self.hi_px - self.lo_px) / abs(hi - lo)

    def stretch(self, unit: float) -> None:
        """Widen the range about its centre until one unit is ``unit`` px (plotly's scaleanchor, constrain=range)."""
        lo, hi = self.range
        half = abs(self.hi_px - self.lo_px) / unit / 2 * (1 if hi >= lo else -1)
        mid = (lo + hi) / 2
        self.range = (mid - half, mid + half)

    def pos(self, value) -> float:
        v = self.categories.index(str(value)) if self.categories is not None else float(value)
        lo, hi = self.range
        return self.lo_px + (v - lo) / (hi - lo) * (self.hi_px - self.lo_px)

    def ticks(self) -> list[tuple[float, str]]:
        lo, hi = sorted(self.range)
        if 'tickvals' in self.spec:
            texts = self.spec.get('ticktext', [])
            return [(self.pos(v), str(texts[k]) if k < len(texts) else str(v)) for k, v in enumerate(self.spec['tickvals'])
                    if self.categories is not None or lo - 1e-9 <= float(v) <= hi + 1e-9]
        if self.categories is not None:
            return [(self.pos(c), c) for c in self.categories]
        if 'dtick' in self.spec:
            step, start = float(self.spec['dtick']), float(self.spec.get('tick0', 0))
            ticks = [start + k * step for k in range(math.ceil((lo - start) / step - 1e-9),
                                                     math.floor((hi - start) / step + 1e-9) + 1)]
        else:
            ticks, step = _ticks(lo, hi, self.spec.get('nticks', 6))
        if self.spec.get('tickformat') == 'd':
            return [(self.pos(t), _label(round(t), 1)) for t in ticks if abs(t - round(t)) < 1e-9]
        return [(self.pos(t), _label(t, step)) for t in ticks if lo - 1e-9 <= t <= hi + 1e-9]


def _cartesian_axes(fig: Figure, box):
    """The exact axis coordinates, ranges and labels used both for measurement and drawing."""
    lay = fig.layout
    x0, y0, pw, ph = box
    traces = [t for t in fig.data if t['type'] != 'sankey']
    pairs = list(dict.fromkeys((t.get('xaxis', 'x'), t.get('yaxis', 'y')) for t in traces)) or [('x', 'y')]
    vals: dict[str, list] = {}
    flags: dict[str, dict] = {}
    stacks = _stacks(traces, lay)
    for t in traces:
        xr, yr = t.get('xaxis', 'x'), t.get('yaxis', 'y')
        xs, ys = vals.setdefault(xr, []), vals.setdefault(yr, [])
        fx, fy = flags.setdefault(xr, {}), flags.setdefault(yr, {})
        if t['type'] == 'scatter':
            xs += list(t.get('x', range(len(t.get('y', [])))))
            ys += list(t.get('y', []))
            if 'markers' in _mode(t) or 'text' in _mode(t):
                fx['marks'] = fy['marks'] = True
        elif t['type'] in ('bar', 'waterfall'):
            cats, (starts, lengths) = _bar_parts(t, stacks.get(id(t)))
            ends = [b + v for b, v in zip(starts, lengths)] + starts
            cat_vals, val_vals, val_flag = (ys, xs, fx) if t.get('orientation', 'v') == 'h' else (xs, ys, fy)
            cat_vals += cats
            val_vals += ends
            val_flag['bars'] = True
            val_flag['labels'] = val_flag.get('labels') or (t.get('text') is not None
                                                            and t.get('textposition') != 'inside')
        elif t['type'] == 'heatmap':
            z = t.get('z', [[]])
            for ref, got, keys in ((xr, xs, list(t.get('x', range(len(z[0]) if z else 0)))),
                                   (yr, ys, list(t.get('y', range(len(z)))))):
                got += keys if lay.get(_axis_key(ref), {}).get('type') == 'category' else _cell_edges(keys)
            fx['heat'] = fy['heat'] = True
    for s in lay.get('shapes', []):
        for axis in ('x', 'y'):
            ref = s.get(axis + 'ref', axis)
            if ref in vals:
                vals[ref] += _shape_axis_values(s, axis)
    axes = {}
    for xr, yr in pairs:
        for ref in (xr, yr):
            if ref in axes:
                continue
            spec = lay.get(_axis_key(ref), {})
            d0, d1 = spec.get('domain', [0.0, 1.0])
            lo_px, hi_px = (x0 + d0 * pw, x0 + d1 * pw) if ref[0] == 'x' else (y0 + ph - d0 * ph, y0 + ph - d1 * ph)
            f = flags.get(ref, {})
            pad = 0.0 if f.get('heat') else 0.12 if f.get('bars') and f.get('labels') else \
                0.05 if f.get('bars') or f.get('marks') else 0.0
            axes[ref] = _Axis(spec, vals.get(ref, []), lo_px, hi_px, zero=bool(f.get('bars')), pad=pad)
    for ref, axis in axes.items():  # scaleanchor: one unit on this axis = scaleratio units of the anchor
        anchor = axis.spec.get('scaleanchor')
        if anchor in axes and axis.categories is None and axes[anchor].categories is None:
            other, r = axes[anchor], float(axis.spec.get('scaleratio', 1))
            if axis.unit() > other.unit() * r:
                axis.stretch(other.unit() * r)
            else:
                other.stretch(axis.unit() / r)
    return traces, pairs, axes, stacks


def _cartesian(svg: _Svg, fig: Figure, box, theme: dict) -> None:
    """Every (xaxis, yaxis) pair the traces use is its own plot area, placed by the axes' ``domain``."""
    lay = fig.layout
    traces, pairs, axes, stacks = _cartesian_axes(fig, box)
    for n, (xr, yr) in enumerate(pairs):
        ax, ay = axes[xr], axes[yr]
        left, right = sorted((ax.lo_px, ax.hi_px))
        top, bottom = sorted((ay.lo_px, ay.hi_px))
        svg.rect(left, top, right - left, bottom - top, lay.get('plot_bgcolor', theme['plot_bg']))
        for axis, horizontal in ((ax, False), (ay, True)):
            grid = axis.spec.get('gridcolor', theme['grid'])
            if axis.spec.get('showgrid', True):
                for p, _t in axis.ticks():
                    svg.line(left, p, right, p, grid) if horizontal else svg.line(p, top, p, bottom, grid)
            if axis.spec.get('zeroline', True) and axis.categories is None and min(axis.range) < 0 < max(axis.range):
                p, color = axis.pos(0), axis.spec.get('zerolinecolor', theme['zero'])
                svg.line(left, p, right, p, color, 2) if horizontal else svg.line(p, top, p, bottom, color, 2)
        clip = f'{svg.id_prefix}plot-area-{n}'
        svg.raw(f'<clipPath id="{clip}"><rect x="{_n(left)}" y="{_n(top)}" width="{_n(right - left)}" '
                f'height="{_n(bottom - top)}"/></clipPath>')
        clip_group = f'<g clip-path="url(#{clip})">'
        mine = [t for t in traces if (t.get('xaxis', 'x'), t.get('yaxis', 'y')) == (xr, yr)]
        bars = [t for t in mine if t['type'] in ('bar', 'waterfall')]
        native_values = []
        clipped = False
        for t in mine:
            outside = t['type'] == 'scatter' and t.get('cliponaxis') is False
            if clipped and outside:
                svg.raw('</g>')
                clipped = False
            elif not clipped and not outside:
                svg.raw(clip_group)
                clipped = True
            i = fig.data.index(t)
            if t['type'] == 'heatmap':
                _heatmap(svg, t, ax, ay)
            elif t['type'] in ('bar', 'waterfall'):
                # Explicit native bars honor their outside text contract;
                # the bars stay clipped but their values are painted once
                # after leaving the plot clip.
                outside_text = native_values if _native_bar_labels(lay, t) else None
                _bars(svg, t, i, ax, ay, bars.index(t), len(bars), lay,
                      stacks.get(id(t)), theme, outside_text=outside_text)
            elif t['type'] == 'scatter':
                _scatter(svg, t, i, ax, ay, theme, line_clip=clip if outside else None)
        if clipped:
            svg.raw('</g>')
        for x, y, label, anchor in native_values:
            svg.text(x, y, label, anchor=anchor)
        _axis_labels(svg, ax, ay, (left, top, right, bottom))
    full = {'paper': box, **{ref: a for ref, a in axes.items()}}
    for s in sorted(lay.get('shapes', []), key=lambda s: s.get('layer', 'above') != 'below'):
        _shape(svg, s, full)
    for t in traces:
        if t['type'] == 'heatmap' and t.get('showscale', True):
            ay = axes[t.get('yaxis', 'y')]
            ax = axes[t.get('xaxis', 'x')]
            _colorbar(svg, t, (max(ax.lo_px, ax.hi_px), min(ay.lo_px, ay.hi_px), abs(ay.hi_px - ay.lo_px)))
    for note in lay.get('annotations', []):
        _annotation(svg, note, box, axes)


def _axis_label_metrics(axis: _Axis, base_size: float, horizontal: bool):
    """Resolve the same tick/title spacing used by measurement and actual SVG text."""
    spec = axis.spec
    size = (spec.get('tickfont') or {}).get('size') or base_size
    gap = max(2, (spec.get('ticklen', 5) if spec.get('ticks') == 'outside' else 0)
              + (8 if horizontal else 6) + (spec.get('ticklabelstandoff') or 0))
    ticks = axis.ticks()
    texts = [text for _p, text in ticks]
    width = max((_text_width(text, size) for text in texts), default=0)
    height = max((size * (1 + 1.3 * (len(_lines(text)) - 1)) for text in texts), default=0)
    angle = math.radians(spec.get('tickangle') or 0) if horizontal else 0
    extent = abs(math.sin(angle)) * width + abs(math.cos(angle)) * height if horizontal else width
    title = spec.get('title', {})
    title = title if isinstance(title, dict) else {'text': title}
    title_size = (title.get('font') or {}).get('size') or 14
    title_half = title_size / 2
    if title.get('standoff') is not None:
        title_offset = gap + extent + max(0, title['standoff']) + title_half
        if horizontal and _title(spec) and texts:
            # SVG middle-baseline positioning uses em size, but fallback fonts
            # can have a 1.5em glyph box (13px ticks measured 19px in Chromium).
            # A level tick's centre is half an em from the nominal edge:
            # 0.5em + 0.75em outward plus rounding room. A rotated tick needs
            # the full glyph box. Keep the requested gap when sufficient.
            glyph_height = height + size * (0.5 if angle else 0.3)
            glyph_extent = abs(math.sin(angle)) * width + abs(math.cos(angle)) * glyph_height
            title_half = title_size * (0.75 + 0.65 * (len(_lines(_title(spec))) - 1))
            title_offset = max(title_offset, gap + glyph_extent + 2 + title_half)
            extent = glyph_extent
    else:  # no authored spacing: exactly the previous layout
        title_offset = gap + (26 if horizontal else width + 18)
    outward = max(gap + extent, title_offset + title_half if _title(spec) else 0)
    return gap, size, title_size, title_offset, outward, width, height, ticks


class _NativeTextBounds:
    """Measure the renderer's text placements with conservative fallback glyph boxes."""

    def __init__(self, w, h, size):
        self.w, self.h, self.size, self.bounds = w, h, size, []

    def text(self, x, y, text, *, anchor='middle', size=None, rotate=None, valign='middle', **kwargs):
        size = size or self.size
        lines = _lines(text)
        first, step = _text_line_start(y, size, len(lines), valign)
        angle = math.radians(rotate or 0)
        cos, sin = math.cos(angle), math.sin(angle)
        for k, (line, _) in enumerate(lines):
            width = _text_width(escape(line), size)
            left = x - width * {'start': 0, 'middle': .5, 'end': 1}[anchor]
            center_y = first + k * step
            corners = [(x + (px-x)*cos - (py-y)*sin, y + (px-x)*sin + (py-y)*cos)
                       for px in (left, left+width) for py in (center_y-.75*size, center_y+.75*size)]
            rect = (min(px for px, _ in corners), min(py for _, py in corners),
                    max(px for px, _ in corners), max(py for _, py in corners))
            if rect[0] < -1e-6 or rect[1] < -1e-6 or rect[2] > self.w+1e-6 or rect[3] > self.h+1e-6:
                raise ValueError('figure dimensions leave insufficient room for data and labels')
            self.bounds.append(rect)


def _require_native_text(fig, w, h, box, legend, show_legend, legend_size):
    traces, pairs, axes, stacks = _cartesian_axes(fig, box)
    size = fig.layout.get('font', {}).get('size', 12)
    measure = _NativeTextBounds(w, h, size)
    for xr, yr in pairs:
        ax, ay = axes[xr], axes[yr]
        left, right = sorted((ax.lo_px, ax.hi_px))
        top, bottom = sorted((ay.lo_px, ay.hi_px))
        _axis_labels(measure, ax, ay, (left, top, right, bottom))
    axis_bounds = list(measure.bounds)
    if show_legend:
        measure.bounds.clear()
        for x, y, trace in _legend_placements(fig.layout.get('legend', {}), legend, box, h, legend_size):
            measure.text(x+26, y, trace['name'], anchor='start', size=legend_size)
        if any(min(a[2], b[2]) > max(a[0], b[0]) + 1 and
               min(a[3], b[3]) > max(a[1], b[1]) + 1
               for a in axis_bounds for b in measure.bounds):
            raise ValueError('figure dimensions leave insufficient room for data and labels')
    # Unclipped named scatter points (including spatial anchors) are drawn
    # outside the plot, but must remain inside an explicitly sized canvas.
    for trace in traces:
        if trace['type'] != 'scatter' or 'text' not in _mode(trace) or trace.get('text') is None:
            continue
        if trace.get('cliponaxis') is not False:
            continue
        ax, ay = axes[trace.get('xaxis', 'x')], axes[trace.get('yaxis', 'y')]
        ys = list(trace.get('y', []))
        xs = list(trace.get('x', range(len(ys))))
        pts = [(ax.pos(x), ay.pos(y)) for x, y in zip(xs, ys) if x is not None and y is not None]
        for x, y, label in _scatter_text_positions(trace, pts, size):
            measure.text(x, y, label, size=trace.get('textfont', {}).get('size'))
    # Measure the same outside bar labels that are painted by _bars, not
    # a second approximation of bar groups or signed endpoints.
    start = len(measure.bounds)
    for xr, yr in pairs:
        bars = [t for t in traces if t['type'] in ('bar', 'waterfall') and
                (t.get('xaxis', 'x'), t.get('yaxis', 'y')) == (xr, yr)]
        for slot, trace in enumerate(bars):
            if trace.get('textposition') == 'outside' and trace.get('text') is not None:
                _bars(measure, trace, fig.data.index(trace), axes[xr], axes[yr], slot, len(bars),
                      fig.layout, stacks.get(id(trace)), _theme(fig.layout), draw_shapes=False)
    bar_bounds = measure.bounds[start:]
    if any(min(a[2], b[2]) > max(a[0], b[0]) + 1 and
           min(a[3], b[3]) > max(a[1], b[1]) + 1
           for i, a in enumerate(bar_bounds) for b in axis_bounds + bar_bounds[:i]):
        raise ValueError('figure dimensions leave insufficient room for data and labels')
    # The figure constructors expose unboxed, arrowless paper annotations.
    # Their supplied positions and text must remain inside a native canvas.
    for note in fig.layout.get('annotations', []):
        if (note.get('xref') == note.get('yref') == 'paper'
                and note.get('showarrow') is False and not note.get('bgcolor')
                and not note.get('borderwidth')):
            _annotation(measure, note, box, axes)


def _require_native_room(fig, w, h, side, legend, show_legend, legend_size, *, check_text=False):
    """Check an explicitly sized canvas using the renderer's own text and legend metrics."""
    if w-side['l']-side['r'] < 64 or h-side['t']-side['b'] < 64:
        raise ValueError('figure dimensions leave insufficient room for data and labels')
    layout = fig.layout
    _figure_title(_NativeTextBounds(w, h, layout.get('font', {}).get('size', 12)),
                  layout, w, side['t'])
    box = (side['l'], side['t'], w-side['l']-side['r'], h-side['t']-side['b'])
    if show_legend:
        placed = _legend_placements(layout.get('legend', {}), legend, box, h, legend_size)
        if any(x < 0 or x+26+_text_width(trace['name'], legend_size) > w
               or y-.75*legend_size < 0 or y+.75*legend_size > h
               for x, y, trace in placed):
            raise ValueError('figure dimensions leave insufficient room for data and labels')
    if any(t.get('type', 'scatter') not in _TRACES or t.get('type') in ('pie', 'sankey')
           for t in fig.data):
        return {}
    _, _, axes, _ = _cartesian_axes(fig, box)
    for ref, axis in axes.items():
        title = _title(axis.spec)
        if title and axis.spec.get('visible') is not False:
            horizontal = ref.startswith('x')
            title_size = _axis_label_metrics(axis, layout.get('font', {}).get('size', 12), horizontal)[2]
            half = _text_width(title, title_size)/2
            center = (axis.lo_px+axis.hi_px)/2
            if center-half < 0 or center+half > (w if horizontal else h):
                raise ValueError('figure dimensions leave insufficient room for data and labels')
    if check_text:
        _require_native_text(fig, w, h, box, legend, show_legend, legend_size)
    return axes


def _reserve_native_negative_bar_labels(out, original, fig, w, h, side):
    """Keep outside negative bar values clear of the opposite category axis.

    Plotly puts a negative outside label beyond the negative endpoint. The
    static renderer reserves the other margin, so the ordinary automatic
    range is not enough on a compact native canvas. Reserve that label's
    measured extent within the existing numeric axis, without moving data.
    """
    traces = out.get('data', [])
    if len(traces) != 1:
        return fig
    trace = traces[0]
    if (trace.get('type') != 'bar' or trace.get('textposition') != 'outside'
            or 'base' in trace):
        return fig
    horizontal = trace.get('orientation', 'v') == 'h'
    ref = trace.get('xaxis', 'x') if horizontal else trace.get('yaxis', 'y')
    key = _axis_key(ref)
    authored = original.get(key, {})
    if 'range' in authored or authored.get('autorange') == 'reversed':
        return fig
    axis_spec = out['layout'][key]
    # Recompute from the unsized range if actual margins changed on a later
    # native-fit iteration; never accumulate padding.
    if 'range' in axis_spec:
        axis_spec.pop('range')
        fig = Figure(out)
    values = trace.get('x' if horizontal else 'y', [])
    labels = trace.get('text', [])
    if not isinstance(labels, (list, tuple)):
        labels = [labels] * len(values)
    negative = [(float(v), labels[i]) for i, v in enumerate(values)
                if v is not None and v < 0 and i < len(labels)]
    if not negative:
        return fig
    box = (side['l'], side['t'], w-side['l']-side['r'], h-side['t']-side['b'])
    axis = _cartesian_axes(fig, box)[2][ref]
    size = out['layout'].get('font', {}).get('size', 12)
    pixels = abs(axis.hi_px - axis.lo_px)
    low, high = axis.range
    for value, label in negative:
        extent = (_text_width(label, size) if horizontal else
                  size * (1.5 + 1.3 * (len(_lines(label))-1))) + 12
        if pixels-extent < 64:
            raise ValueError('figure dimensions leave insufficient room for data and labels')
        fraction = extent / pixels
        required_low = (value - fraction * high) / (1-fraction)
        if not math.isfinite(required_low):
            raise ValueError('figure dimensions leave insufficient room for data and labels')
        low = min(low, required_low)
    axis_spec['range'] = [low, high]
    return Figure(out)


def apply_spacing(spec: dict, spacing: str = 'normal', *, preserve_margin: bool = True, require_plot_area: bool = False) -> dict:
    """Return Plotly-compatible display settings without mutating the input.

    Explicit numeric margins and already placed topology/animated geometry stay
    intact. For ordinary Cartesian figures, the existing actual axis and legend
    calculations measure labels first. Explicit normal keeps its ordinary
    native margins and raises them only when text needs more room. Narrow uses smaller gaps and title type, never below
    12 px unless explicitly supplied by the caller. If a fixed-size plot has
    insufficient room, keep its authored/default geometry rather than squeeze
    the data or remove text.
    """
    chosen = spacing_margin(spacing)
    original = spec.get('layout', {})
    if preserve_margin and 'margin' in original:
        if require_plot_area:
            # Explicit native dimensions still need enough actual plot area;
            # validate the authored margin without adjusting it.
            fig = Figure(spec)
            w, h = int(original.get('width', 700)), int(original.get('height', 500))
            side = {**spacing_margin('normal'), **original['margin']}
            _, _, legend, show_legend, legend_size = _reserve_plot_space(
                fig, _theme(original), w, side, original.get('font', {}).get('size', 12))
            _require_native_room(fig, w, h, side, legend, show_legend, legend_size, check_text=True)
        return spec
    if any(t.get('type', 'scatter') not in _TRACES for t in spec.get('data', ())):
        return spec  # a 3D host or a different renderer owns this geometry
    if (original.get('xaxis', {}).get('visible') is False
            and original.get('yaxis', {}).get('visible') is False):
        return spec   # graph collision geometry must be rebuilt by its constructor
    if isinstance(original.get('meta'), dict) and original['meta'].get('gif'):
        return spec   # animation has a fixed screen
    out = deepcopy(spec)
    layout = out.setdefault('layout', {})
    if not preserve_margin and 'margin' in original:
        old = {**spacing_margin('normal'), **original['margin']}
        normal = spacing_margin('normal')
        chosen = {k: max(16, old[k] + chosen[k] - normal[k]) for k in chosen}
    baseline = dict(chosen)
    normal_title_adjusted = False
    cartesian = not any(t.get('type') in ('pie', 'sankey') for t in out.get('data', ()))
    if cartesian:
        # Plotly's native automargin is a second guard when its real font metrics differ.
        for direction in ('x', 'y'):
            refs = tuple(dict.fromkeys(str(t.get(direction + 'axis', direction)) for t in out['data'])) or (direction,)
            for ref in refs:
                axis = layout.setdefault(_axis_key(ref), {})
                if axis.get('visible') is False or spacing == 'normal':
                    continue
                axis.setdefault('automargin', True)
                axis.setdefault('ticklabelstandoff', -4 if spacing == 'narrow' else 4)
                title = axis.get('title', {})
                title = title if isinstance(title, dict) else {'text': title}
                if title.get('text'):
                    axis['title'] = title
                    title.setdefault('standoff', 4 if spacing == 'narrow' else 22)
                    if spacing == 'narrow' and 'size' not in layout.get('font', {}):
                        title.setdefault('font', {}).setdefault('size', 12)
        fig = Figure(out)
        w, h = int(layout.get('width', 700)), int(layout.get('height', 500))
        size = layout.get('font', {}).get('size', 12)
        # The existing renderer's range/tick calculation, not a parallel label parser.
        _, _, axes, _ = _cartesian_axes(fig, (chosen['l'], chosen['t'],
                                             max(32, w-chosen['l']-chosen['r']),
                                             max(32, h-chosen['t']-chosen['b'])))
        for ref, axis in axes.items():
            horizontal = ref.startswith('x')
            if axis.spec.get('visible') is False:
                continue
            gap, tick_size, title_size, offset, outward, width, height, _ticks_ = _axis_label_metrics(axis, size, horizontal)
            if spacing == 'normal' and horizontal and _title(axis.spec):
                title = axis.spec.get('title', {})
                title = dict(title) if isinstance(title, dict) else {'text': title}
                if title.get('standoff') is None and _ticks_:
                    angle = math.radians(axis.spec.get('tickangle') or 0)
                    extent = abs(math.sin(angle)) * width + abs(math.cos(angle)) * height
                    # Preserve the ordinary nominal offset where it already
                    # clears the glyph boxes. Explicit normal uses the same
                    # measured safeguard as narrow when it does not.
                    title['standoff'] = max(0, offset - gap - extent - title_size / 2)
                    previous = axis.spec.get('title')
                    axis.spec['title'] = title
                    measured = _axis_label_metrics(axis, size, horizontal)
                    if measured[3] > offset:
                        layout[_axis_key(ref)]['title'] = title
                        gap, tick_size, title_size, offset, outward, width, height, _ticks_ = measured
                        normal_title_adjusted = True
                    else:
                        axis.spec['title'] = previous
            if horizontal:
                side = 't' if axis.spec.get('side') == 'top' else 'b'
                chosen[side] = max(chosen[side], math.ceil(outward + 8))
                angle = math.radians(axis.spec.get('tickangle') or 0)
                half = width / 2 if not angle else abs(math.cos(angle)) * width + abs(math.sin(angle)) * height
                for end in ('l', 'r'):
                    chosen[end] = max(chosen[end], math.ceil(half + 8))
            else:
                chosen['l'] = max(chosen['l'], math.ceil(outward + 8))
        # Outside bar values are text, not extra observations. Reserve room on
        # the relevant side rather than cutting or formatting the value.
        for trace in out['data']:
            if trace.get('type') == 'bar' and trace.get('textposition') == 'outside':
                labels = trace.get('text', [])
                labels = labels if isinstance(labels, (list, tuple)) else [labels]
                if trace.get('orientation') == 'h':
                    extent = max((_text_width(label, size) for label in labels), default=0)
                    chosen['r'] = max(chosen['r'], math.ceil(extent + 12))
                else:
                    chosen['t'] = max(chosen['t'], math.ceil(size * 1.5 + 12))
    else:
        w, h = int(layout.get('width', 700)), int(layout.get('height', 500))
    title = layout.get('title', {})
    title = title if isinstance(title, dict) else {'text': title}
    if title.get('text'):
        title_size = title.get('font', {}).get('size', 17)
        lines = len(_lines(title['text'])) - 1
        title_height = title_size * (1 + 1.3 * lines) + 16
        if require_plot_area:
            title_height = max(title_height, title_size * (1.5 + 1.3 * lines) + 8)
        chosen['t'] = max(chosen['t'], math.ceil(title_height))
    # The renderer adds these actual legend/colorbar reserves, so do not
    # bake them into Plotly's margin twice. Account for a colorbar title
    # that extends to the right of its scale.
    for trace in out['data']:
        if trace.get('type') == 'heatmap' and trace.get('showscale', True):
            title = trace.get('colorbar', {}).get('title', {})
            label = title.get('text', '') if isinstance(title, dict) else title
            size = layout.get('font', {}).get('size', 12)
            chosen['r'] = max(chosen['r'], math.ceil(_text_width(label, size) + 20 - 64))
    if spacing == 'normal' and chosen == baseline and not normal_title_adjusted and not require_plot_area:
        return spec  # sufficient explicit normal geometry stays unchanged
    fig = Figure(out)
    side = dict(chosen)
    _, _, legend, show_legend, legend_size = _reserve_plot_space(
        fig, _theme(layout), w, side, layout.get('font', {}).get('size', 12))
    legend_spec = layout.get('legend', {})
    legend_reserve = 0
    if (require_plot_area and cartesian and show_legend and legend_spec.get('orientation') == 'h'
            and not any(key in legend_spec for key in ('x', 'xanchor', 'y', 'yanchor', 'yref'))
            and any(ref.startswith('x') and _title(axis.spec) and axis.spec.get('side') != 'top'
                    for ref, axis in axes.items())):
        # Plotly's default paper-relative y=-0.1 can move a legend over an
        # x-axis title on short plots. Reserve the same measured rows in the
        # shared margin and anchor to the container, not the shrinking plot.
        # The renderer no longer adds these rows a second time (y is zero).
        legend_reserve = _legend_bottom_margin(legend, w-side['l']-side['r'], legend_size) + 8
        chosen['b'] += legend_reserve
        legend_spec.update(y=0, yref='container', yanchor='bottom')
        fig = Figure(out)
        side = dict(chosen)
        _, _, legend, show_legend, legend_size = _reserve_plot_space(
            fig, _theme(layout), w, side, layout.get('font', {}).get('size', 12))
    if require_plot_area:
        fig = _reserve_native_negative_bar_labels(out, original, fig, w, h, side)
        native_axes = _require_native_room(fig, w, h, side, legend, show_legend, legend_size)
    elif w-side['l']-side['r'] < 64 or h-side['t']-side['b'] < 64:
        return spec
    if require_plot_area and cartesian:
        # For explicitly sized charts, choose from the existing numeric tick
        # count using the actual reserved area and measured labels. Authored
        # intervals and category labels are never coarsened.
        # Choosing a tick count can change integer labels to wider decimal
        # labels after aspect/legend reservation. Re-measure the actual axes
        # and grow only the required margin until the selected geometry fits.
        for _ in range(8):
            for ref, axis in native_axes.items():
                if axis.categories is not None or 'dtick' in axis.spec or 'tickvals' in axis.spec:
                    continue
                key = _axis_key(ref)
                for count in range(6, 1, -1):
                    axis.spec['nticks'] = count
                    ticks = sorted(axis.ticks())
                    size = (axis.spec.get('tickfont') or {}).get('size') or layout.get('font', {}).get('size', 12)
                    extent = (lambda label: _text_width(label, size)) if ref.startswith('x') else (lambda label: 1.5 * size)
                    if all(b-a >= (extent(x)+extent(y))/2 + 4
                           for (a, x), (b, y) in zip(ticks, ticks[1:])):
                        break
                else:
                    raise ValueError('figure dimensions leave insufficient room for automatic axis labels')
                layout[key]['nticks'] = count
            before = dict(chosen)
            for ref, axis in native_axes.items():
                if axis.spec.get('visible') is False:
                    continue
                horizontal = ref.startswith('x')
                _, _, title_size, _, outward, _, _, _ = _axis_label_metrics(
                    axis, layout.get('font', {}).get('size', 12), horizontal)
                if horizontal:
                    edge = 't' if axis.spec.get('side') == 'top' else 'b'
                    extra = legend_reserve if edge == 'b' else 0
                else:
                    edge, extra = 'l', 0
                    # A rotated title's measured fallback glyph box can be
                    # 1.5em wide (not just one em in the nominal metrics).
                    if _title(axis.spec):
                        outward += title_size * .25
                chosen[edge] = max(chosen[edge], math.ceil(outward + 8 + extra))
            if chosen == before:
                break
            fig = Figure(out)
            side = dict(chosen)
            _, _, legend, show_legend, legend_size = _reserve_plot_space(
                fig, _theme(layout), w, side, layout.get('font', {}).get('size', 12))
            if legend_reserve:
                needed = max(legend_reserve, _legend_bottom_margin(
                    legend, w-side['l']-side['r'], legend_size) + 8)
                chosen['b'] += needed - legend_reserve
                side['b'] += needed - legend_reserve
                legend_reserve = needed
            fig = _reserve_native_negative_bar_labels(out, original, fig, w, h, side)
            native_axes = _require_native_room(fig, w, h, side, legend, show_legend, legend_size)
        else:
            raise ValueError('figure dimensions leave insufficient room for automatic axis labels')
    layout['margin'] = chosen
    if require_plot_area and cartesian:
        fig = Figure(out)
        side = dict(chosen)
        _, _, legend, show_legend, legend_size = _reserve_plot_space(
            fig, _theme(layout), w, side, layout.get('font', {}).get('size', 12))
        _require_native_room(fig, w, h, side, legend, show_legend, legend_size, check_text=True)
    if spacing == 'normal' and cartesian:
        # Only explicit normal resolution with an actually insufficient
        # native margin gets a Plotly text guard; ordinary normal stays intact.
        for key, axis in layout.items():
            if re.fullmatch(r'[xy]axis[0-9]*', key) and axis.get('visible') is not False:
                axis.setdefault('automargin', True)
    return out


def _axis_labels(svg: _Svg, ax: _Axis, ay: _Axis, area) -> None:
    left, top, right, bottom = area
    xs, ys = ax.spec, ay.spec
    gap_x, x_size, x_title_size, x_offset, _, _, _, xticks = _axis_label_metrics(ax, svg.size, True)
    gap_y, y_size, y_title_size, y_offset, _, _, _, yticks = _axis_label_metrics(ay, svg.size, False)
    angle, on_top = xs.get('tickangle'), xs.get('side') == 'top'
    for px, text in xticks:  # tickangle rotates the labels about their top end, as in plotly
        y = top - gap_x if on_top else bottom + gap_x
        if angle:
            svg.text(px, y, text, anchor='end' if angle < 0 else 'start', rotate=angle, size=x_size)
        else:
            svg.text(px, y, text, size=x_size, valign='bottom' if on_top else 'top')
    for py, text in yticks:
        svg.text(left - gap_y, py, text, anchor='end', size=y_size)
    if _title(xs):
        svg.text((left + right) / 2, (top - x_offset) if on_top else (bottom + x_offset), _title(xs), size=x_title_size)
    if _title(ys):
        svg.text(left - y_offset, (top + bottom) / 2, _title(ys), size=y_title_size, rotate=-90)


def _cell_edges(values: list) -> list:
    if any(isinstance(v, str) for v in values) or len(values) < 2:
        return values
    nums = sorted(set(float(v) for v in values))
    half = (nums[1] - nums[0]) / 2 if len(nums) > 1 else 0.5
    return [nums[0] - half, nums[-1] + half]


def _stacks(traces: list, lay: dict) -> dict:
    """barmode stack / relative: each bar starts where the bars before it (same axes, same category, same sign) end."""
    if lay.get('barmode') not in ('stack', 'relative'):
        return {}
    ends: dict = {}
    out = {}
    for t in traces:
        if t['type'] != 'bar':
            continue
        horizontal = t.get('orientation', 'v') == 'h'
        vals = list(t.get('x' if horizontal else 'y', []))
        cats = list(t.get('y' if horizontal else 'x', range(len(vals))))
        where = (t.get('xaxis', 'x'), t.get('yaxis', 'y'))
        starts = []
        for c, v in zip(cats, vals):
            key = (where, str(c), (v or 0) >= 0)
            starts.append(ends.get(key, 0.0))
            ends[key] = starts[-1] + float(v or 0)
        out[id(t)] = starts
    return out


def _bar_parts(t: dict, stacked=None) -> tuple[list, tuple[list, list]]:
    """(categories, (starts, lengths)) of each bar; waterfall bars float on the running total."""
    horizontal = t.get('orientation', 'v') == 'h'
    vals = [float(v or 0) for v in t.get('x' if horizontal else 'y', [])]
    cats = list(t.get('y' if horizontal else 'x', range(len(vals))))
    if t['type'] == 'waterfall':
        starts, lengths, total = [], [], 0.0
        for v, kind in zip(vals, t.get('measure', ['relative'] * len(vals))):
            if kind == 'absolute':
                starts.append(0.0), lengths.append(v)
                total = v
            elif kind == 'total':
                starts.append(0.0), lengths.append(total)
            else:
                starts.append(total), lengths.append(v)
                total += v
        return cats, (starts, lengths)
    if stacked is not None:
        return cats, (stacked, vals)
    base = t.get('base', 0)
    starts = list(base) if isinstance(base, (list, tuple)) else [base] * len(vals)
    return cats, ([float(s) for s in starts], vals)


def _native_bar_labels(lay, trace):
    meta = lay.get('meta', {})
    return (isinstance(meta, dict) and meta.get('native_bar_labels') is True
            and trace['type'] == 'bar' and trace.get('textposition') == 'outside'
            and trace.get('cliponaxis') is False)


def _bars(svg: _Svg, t: dict, index: int, ax: _Axis, ay: _Axis, slot: int, count: int, lay: dict, stacked,
          theme: dict, *, draw_shapes=True, outside_text=None) -> None:
    horizontal = t.get('orientation', 'v') == 'h'
    cats, (starts, lengths) = _bar_parts(t, stacked)
    cat_axis, val_axis = (ay, ax) if horizontal else (ax, ay)
    group = lay.get('barmode', 'group') == 'group' and t['type'] == 'bar'
    full = (1 - lay.get('bargap', 0.2)) * (cat_axis.unit() if cat_axis.categories is not None else _slot(cats, cat_axis))
    width = full / count if group else full
    shift = (-full / 2 + width * (slot + 0.5)) if group else 0.0
    marker = t.get('marker', {})
    colors = marker.get('color', _trace_color(t, index, theme))
    edge = marker.get('line', {})
    stroke = f' stroke="{escape(edge["color"])}" stroke-width="{_n(edge.get("width", 0))}"' \
        if edge.get('color') and edge.get('width', 0) else ''
    texts = t.get('text')
    measures = t.get('measure', [])
    prev = None
    for k, (c, s, v) in enumerate(zip(cats, starts, lengths)):
        if t['type'] == 'waterfall':
            kind = measures[k] if k < len(measures) else 'relative'
            color = _WATERFALL['totals' if kind in ('total', 'absolute') else 'increasing' if v >= 0 else 'decreasing']
        else:
            color = colors[k] if isinstance(colors, (list, tuple)) else colors
        mid = cat_axis.pos(c) + shift
        a, b = sorted((val_axis.pos(s), val_axis.pos(s + v)))
        point = f'{stroke} class="point" data-curve="{index}" data-point="{k}"'   # plotly's curveNumber / pointNumber
        if draw_shapes and (v != 0 or t['type'] == 'waterfall'):
            if horizontal:
                svg.rect(a, mid - width / 2, b - a, width, color, point)
            else:
                svg.rect(mid - width / 2, a, width, b - a, color, point)
        if draw_shapes and t['type'] == 'waterfall' and prev is not None:  # connector from the last bar's end
            if horizontal:
                svg.line(prev[0], prev[1], prev[0], mid - width / 2, '#444', 1)
            else:
                svg.line(prev[0], prev[1], mid - width / 2, prev[1], '#444', 1)
        end = val_axis.pos(s + v)
        prev = (end, mid + width / 2) if horizontal else (mid + width / 2, end)
        if texts is not None:
            label = texts[k] if isinstance(texts, (list, tuple)) else texts
            if t.get('textposition') == 'inside':
                # centred in its own part, black or white, whichever contrasts more with the part's colour (WCAG);
                # a part too small to hold it has none
                wide, tall = (b - a, width) if horizontal else (width, b - a)
                if _text_width(label, svg.size) + 8 <= wide and len(_lines(label)) * svg.size * 1.3 <= tall:
                    x, y = ((a + b) / 2, mid) if horizontal else (mid, (a + b) / 2)
                    svg.text(x, y, label, color=_ink_on(color))
            elif _native_bar_labels(lay, t):
                if horizontal:
                    forward = end >= val_axis.pos(s)
                    x, y, anchor = end + (4 if forward else -4), mid, 'start' if forward else 'end'
                else:
                    forward = end <= val_axis.pos(s)
                    x, y, anchor = mid, end + (-8 if forward else 8), 'middle'
                if outside_text is None:
                    svg.text(x, y, label, anchor=anchor)
                else:
                    outside_text.append((x, y, label, anchor))
            elif horizontal:
                svg.text(max(a, b) + 4, mid, label, anchor='start')
            else:
                svg.text(mid, min(a, b) - 8, label)


def _slot(cats: list, axis: _Axis) -> float:
    nums = sorted(set(float(c) for c in cats))
    step = min((b - a for a, b in zip(nums, nums[1:])), default=1.0)
    return abs(axis.pos(nums[0] + step) - axis.pos(nums[0])) if nums else 1.0


def _scatter_text_rise(marker_size, font_size: float) -> float:
    """Distance from marker or text point to the text baseline centre (px)."""
    return max(12, marker_size / 1.6 + 1 + .6 * font_size) if type(marker_size) in (int, float) else 12


def _scatter_text_positions(t, pts, base_size):
    texts = t['text'] if isinstance(t['text'], (list, tuple)) else [t['text']] * len(pts)
    below = t.get('textposition', 'top center').startswith('bottom')
    font = t.get('textfont', {})
    size = t.get('marker', {}).get('size', 6) if 'markers' in _mode(t) else 0
    rise = _scatter_text_rise(size, font.get('size', base_size))
    return ((x, y + (rise if below else -rise), label) for (x, y), label in zip(pts, texts))


def _scatter(svg: _Svg, t: dict, index: int, ax: _Axis, ay: _Axis, theme: dict, *, line_clip=None) -> None:
    ys = list(t.get('y', []))
    xs = list(t.get('x', range(len(ys))))
    pts = [(ax.pos(x), ay.pos(y)) for x, y in zip(xs, ys) if x is not None and y is not None]
    if not pts:
        return
    mode, color = _mode(t), _trace_color(t, index, theme)
    line = t.get('line', {})
    fill = t.get('fill')
    # Plotly's trace ``opacity`` fades the whole trace as one layer: a line over its own arrowhead or crossing
    # itself is composited once, never darker where it overlaps (an opacity per path would stack).
    faded = t.get('opacity', 1) < 1
    if faded:
        svg.raw(f'<g opacity="{_n(t["opacity"])}">')
    clip_lines = line_clip is not None and ('lines' in mode or fill in ('tozeroy', 'toself'))
    if clip_lines:
        svg.raw(f'<g clip-path="url(#{line_clip})">')
    if fill in ('tozeroy', 'toself'):
        base = ay.pos(0) if fill == 'tozeroy' else None
        rings = [pts + [(pts[-1][0], base), (pts[0][0], base)]] if base is not None else [[]]
        if base is None:   # plotly closes each gap-separated segment of a ``toself`` trace on its own, in one path
            for x, y in zip(xs, ys):
                if x is None or y is None:
                    rings += [[]] if rings[-1] else []
                else:
                    rings[-1].append((ax.pos(x), ay.pos(y)))
        d = " ".join(f'M{" L".join(f"{_n(x)} {_n(y)}" for x, y in ring)} Z' for ring in rings if ring)
        svg.raw(f'<path d="{d}" '
                f'fill="{escape(t.get("fillcolor", color))}" fill-opacity="{1 if "fillcolor" in t else 0.5}" stroke="none"/>')
    if 'lines' in mode:
        # Plotly's default connectgaps=False: missing coordinates break the
        # path, not just disappear from it (especially graph edges/arrows).
        segments = [pts] if t.get('connectgaps', False) else []
        if not t.get('connectgaps', False):
            segment = []
            for x, y in zip(xs, ys):
                if x is None or y is None:
                    if segment:
                        segments.append(segment)
                        segment = []
                else:
                    segment.append((ax.pos(x), ay.pos(y)))
            if segment:
                segments.append(segment)
        for segment in segments:
            svg.raw(f'<path d="M{" L".join(f"{_n(x)} {_n(y)}" for x, y in segment)}" fill="none" stroke="{escape(color)}" '
                    f'stroke-width="{_n(line.get("width", 2))}"{_dash(line.get("dash"), line.get("width", 2))}/>')
    if clip_lines:
        svg.raw('</g>')
    if 'markers' in mode:
        marker = t.get('marker', {})
        mc = marker.get('color', color)
        for k, (x, y) in enumerate(pts):
            _marker(svg, x, y, marker, mc[k] if isinstance(mc, (list, tuple)) else mc, k)
    if 'text' in mode and t.get('text') is not None:
        # textfont as plotly reads it: colour, size, bold weight and a text-shadow as a halo (its first colour, as wide
        # as twice its farthest reach: an offset's length or half a blur); above/below a marker larger than the
        # default, the text clears it as plotly's does (its radius / .8 + 1, plus .6 em)
        font = t.get('textfont', {})
        shadow = font.get('shadow', 'none')
        halo = re.search(r'#[0-9a-fA-F]{3,6}\b|rgba?\([^)]*\)', shadow)
        reach = [max(math.hypot(float(x), float(y)), float(b or 0) / 2)
                 for x, y, b in re.findall(r'(-?[\d.]+)px\s+(-?[\d.]+)px(?:\s+([\d.]+)px)?', shadow)]
        halo = halo and (halo[0], 2 * max(reach, default=0))
        for x, y, label in _scatter_text_positions(t, pts, svg.size):
            svg.text(x, y, label, size=font.get('size'), color=font.get('color'),
                     weight=font.get('weight') in ('bold', 700, 800, 900) or None, family=font.get('family'),
                     halo=halo)
    if faded:
        svg.raw('</g>')


def _contrast(a: str, b: str) -> float:
    """WCAG 2 contrast ratio of two colours (1..21)."""
    def lum(color):
        v = [c / 255 for c in _rgb(color)[:3]]
        v = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in v]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def _ink_on(color: str) -> str:
    """White or black, whichever reads better on ``color``; one of the two always reaches 4.5:1."""
    return max(('#ffffff', '#000000'), key=lambda c: _contrast(c, color))


def _marker(svg: _Svg, x: float, y: float, marker: dict, color: str, point: int = 0) -> None:
    """One marker, ``marker.size`` px across: circle (default), square, diamond, cross or x; ``marker.symbol`` is one
    name or one per point. A name ending in ``-open`` is drawn hollow (an outline in the colour, as plotly's), so an
    open and a closed end can be told apart; any other symbol name is a circle."""
    r, symbol = marker.get('size', 6) / 2, marker.get('symbol', 'circle')
    if isinstance(symbol, (list, tuple)):
        symbol = symbol[point] if point < len(symbol) else 'circle'
    symbol, is_open = (symbol[:-5], True) if str(symbol).endswith('-open') else (symbol, False)
    paint = f'fill="none" stroke="{escape(color)}" stroke-width="1.5"' if is_open else f'fill="{escape(color)}"'
    if symbol == 'square':
        svg.raw(f'<path d="M{_n(x - r)} {_n(y - r)} h{_n(2 * r)} v{_n(2 * r)} h{_n(-2 * r)} Z" {paint}/>')
    elif symbol == 'diamond':
        d = r * 1.3
        svg.raw(f'<path d="M{_n(x)} {_n(y - d)} L{_n(x + d)} {_n(y)} L{_n(x)} {_n(y + d)} L{_n(x - d)} {_n(y)} Z" '
                f'{paint}/>')
    elif symbol in ('cross', 'x'):   # two bars, upright (cross) or diagonal (x); too thin to be hollow
        d = r if symbol == 'cross' else r * 0.8
        ends = ((0, d), (d, 0)) if symbol == 'cross' else ((d, d), (d, -d))
        svg.raw(f'<path d="{" ".join(f"M{_n(x - a)} {_n(y - b)} L{_n(x + a)} {_n(y + b)}" for a, b in ends)}" '
                f'fill="none" stroke="{escape(color)}" stroke-width="{_n(1.5 if is_open else max(2, r / 2))}"/>')
    else:
        svg.raw(f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}" {paint}/>')


def _heatmap(svg: _Svg, t: dict, ax: _Axis, ay: _Axis) -> None:
    """Cells (``xgap`` / ``ygap`` px apart) and, with ``texttemplate`` (``%{z}`` / ``%{text}``), their text."""
    z = t.get('z', [])
    cols = list(t.get('x', range(len(z[0]) if z else 0)))
    rows = list(t.get('y', range(len(z))))
    zmin, zmax = _z_range(t)
    scale = t.get('colorscale', 'plasma')
    gx, gy = t.get('xgap', 0) / 2, t.get('ygap', 0) / 2
    template, texts = t.get('texttemplate'), t.get('text')
    font = t.get('textfont', {})

    def edges(axis, keys):
        if axis.categories is not None:
            return [(axis.pos(k) - axis.unit() / 2, axis.pos(k) + axis.unit() / 2) for k in keys]
        nums = [float(k) for k in keys]
        mids = [(a + b) / 2 for a, b in zip(nums, nums[1:])]
        lo = [nums[0] - (mids[0] - nums[0] if mids else 0.5)] + mids
        hi = mids + [nums[-1] + (nums[-1] - mids[-1] if mids else 0.5)]
        return [(axis.pos(a), axis.pos(b)) for a, b in zip(lo, hi)]

    for i, ((ya, yb), row) in enumerate(zip(edges(ay, rows), z)):
        for j, ((xa, xb), v) in enumerate(zip(edges(ax, cols), row)):
            if v is None:
                continue
            color = _color_at(scale, 0.0 if zmax == zmin else (v - zmin) / (zmax - zmin))
            left, top = min(xa, xb) + gx, min(ya, yb) + gy
            wide, tall = abs(xb - xa) - 2 * gx, abs(yb - ya) - 2 * gy
            svg.rect(left, top, wide + (0.5 if not gx else 0), tall + (0.5 if not gy else 0), color)
            if template:
                cell = texts[i][j] if isinstance(texts, (list, tuple)) and i < len(texts) and j < len(texts[i]) else ''
                value = int(v) if float(v).is_integer() else round(v, 2)
                label = template.replace('%{z}', str(value)).replace('%{text}', str(cell))
                svg.text(left + wide / 2, top + tall / 2, label, size=font.get('size'), family=font.get('family'),
                         color=font.get('color') or _ink_on(color))


def _z_range(t: dict) -> tuple[float, float]:
    flat = [v for row in t.get('z', []) for v in row if v is not None]
    return t.get('zmin', min(flat, default=0)), t.get('zmax', max(flat, default=1))


def _colorbar(svg: _Svg, t: dict, where) -> None:
    """A vertical colour bar right of the plot area (32 steps), ticks like the axes."""
    right, top, height = where
    zmin, zmax = _z_range(t)
    scale, bx, steps = t.get('colorscale', 'plasma'), right + 12, 32
    for k in range(steps):
        svg.rect(bx, top + height * (1 - (k + 1) / steps), 14, height / steps + 0.5, _color_at(scale, (k + 0.5) / steps))
    if zmax != zmin:
        ticks, step = _ticks(min(zmin, zmax), max(zmin, zmax), 5)
        for v in ticks:
            if min(zmin, zmax) <= v <= max(zmin, zmax):
                svg.text(bx + 18, top + height * (1 - (v - zmin) / (zmax - zmin)), _label(v, step), anchor='start')
    title = t.get('colorbar', {}).get('title', {})
    text = title.get('text', '') if isinstance(title, dict) else str(title or '')
    if text:
        svg.text(bx, top - 12, text, anchor='start')


def _ref_pos(ref: str, value, full: dict, horizontal: bool) -> float:
    """A shape / annotation coordinate: 'paper' (the whole plot box), '<axis> domain' (that axis' span), or data."""
    if ref == 'paper' or ref.endswith(' domain') or ref not in full:
        if ref.endswith(' domain') and ref.split()[0] in full:
            a = full[ref.split()[0]]
            return a.lo_px + float(value) * (a.hi_px - a.lo_px)
        x0, y0, pw, ph = full['paper']
        return x0 + float(value) * pw if horizontal else y0 + ph - float(value) * ph
    return full[ref].pos(value)


def _shape_axis_values(s: dict, axis: str) -> list:
    """Data coordinates only: pixel offsets must not expand the axis range."""
    if s.get(axis + 'sizemode') == 'pixel':
        return [s.get(axis + 'anchor', 0)]
    return [s.get(axis + suffix) for suffix in ('0', '1')]


def _shape_extent(s: dict, axis: str, full: dict) -> tuple[float, float]:
    horizontal = axis == 'x'
    ref = s.get(axis + 'ref', axis)
    if s.get(axis + 'sizemode') == 'pixel':
        anchor = _ref_pos(ref, s.get(axis + 'anchor', 0), full, horizontal)
        direction = 1 if horizontal else -1  # positive Plotly y offsets point up
        return tuple(anchor + direction * float(s.get(axis + k, 0)) for k in ('0', '1'))
    return tuple(_ref_pos(ref, s.get(axis + k, 0), full, horizontal) for k in ('0', '1'))


def _shape(svg: _Svg, s: dict, full: dict) -> None:
    a, b = _shape_extent(s, 'x', full)
    c, d = _shape_extent(s, 'y', full)
    line = s.get('line', {})
    color, width = line.get('color', '#444'), line.get('width', 2)
    kind = s.get('type', 'line')
    if kind in ('rect', 'circle'):
        extra = f' fill-opacity="{_n(s.get("opacity", 1))}"'
        if width:
            extra += f' stroke="{escape(color)}" stroke-width="{_n(width)}"{_dash(line.get("dash"), width)}'
        fill = s.get('fillcolor', 'rgba(0,0,0,0)')
        if kind == 'rect':
            svg.rect(min(a, b), min(c, d), abs(b - a), abs(d - c), fill, extra)
        else:
            svg.raw(f'<ellipse cx="{_n((a + b) / 2)}" cy="{_n((c + d) / 2)}" '
                    f'rx="{_n(abs(b - a) / 2)}" ry="{_n(abs(d - c) / 2)}" '
                    f'fill="{escape(fill)}"{extra}/>')
    else:
        svg.line(a, c, b, d, color, width, line.get('dash'))


def _annotation(svg: _Svg, note: dict, box, axes: dict) -> None:
    """Text at (x, y) in data (``xref="x"``) or paper coordinates. With ``showarrow`` (plotly's default) the text
    sits ``ax`` / ``ay`` px away (default -10 / -30) and a line points at (x, y). ``bgcolor`` / ``bordercolor``
    draw a box (``borderpad`` inside)."""
    full = {'paper': box, **axes}
    x = _ref_pos(note.get('xref', 'x'), note.get('x', 0), full, True)
    y = _ref_pos(note.get('yref', 'y'), note.get('y', 0), full, False)
    font = note.get('font', {})
    size = font.get('size', svg.size)
    tx, ty = x, y
    if note.get('showarrow', True):
        tx, ty = x + note.get('ax', -10), y + note.get('ay', -30)
        svg.line(tx, ty + (6 if note.get('ay', -30) < 0 else -6), x, y, note.get('arrowcolor', '#444'), 1)
        svg.raw(f'<circle cx="{_n(x)}" cy="{_n(y)}" r="2" fill="{escape(note.get("arrowcolor", "#444"))}"/>')
    anchor = {'left': 'start', 'right': 'end'}.get(note.get('xanchor'), 'middle')
    valign = {'top': 'top', 'bottom': 'bottom'}.get(note.get('yanchor'), 'middle')
    if note.get('bgcolor') or note.get('borderwidth'):
        pad = note.get('borderpad', 1) + note.get('borderwidth', 1)
        wide, lines = _text_width(note.get('text', ''), size), len(_lines(note.get('text', '')))
        tall = lines * size * 1.3
        left = tx - {'start': 0, 'end': wide, 'middle': wide / 2}[anchor] - pad
        top = ty - {'top': 0, 'bottom': tall, 'middle': tall / 2}[valign] - pad
        tx += {'start': pad, 'end': -pad, 'middle': 0}[anchor]
        ty += {'top': pad, 'bottom': -pad, 'middle': 0}[valign]
        edge = (f' stroke="{escape(note["bordercolor"])}" stroke-width="{_n(note.get("borderwidth", 1))}"'
                if note.get('bordercolor') else '')
        svg.rect(left, top, wide + 2 * pad, tall + 2 * pad, note.get('bgcolor', 'rgba(0,0,0,0)'), edge)
    svg.text(tx, ty, note.get('text', ''), anchor=anchor, size=size, color=font.get('color'), valign=valign)


# --- Sankey ------------------------------------------------------------------------------------------

def _sankey(svg: _Svg, t: dict, box, theme: dict) -> None:
    """Columns by longest path from the sources (sinks go to the last column), node height = max(in, out),
    nodes in input order, links as cubic bands (``node.pad`` / ``node.thickness`` as in plotly)."""
    x0, y0, pw, ph = box
    node, link = t.get('node', {}), t.get('link', {})
    src, dst, val = link.get('source', []), link.get('target', []), [float(v) for v in link.get('value', [])]
    labels = node.get('label', [])
    n = max([len(labels)] + [i + 1 for i in src + dst])
    out_v, in_v = [0.0] * n, [0.0] * n
    for s, d, v in zip(src, dst, val):
        out_v[s] += v
        in_v[d] += v
    size = [max(a, b) for a, b in zip(in_v, out_v)]
    depth = [0] * n
    for _ in range(n):  # longest path (a cycle stops growing after n rounds)
        changed = False
        for s, d in zip(src, dst):
            if depth[d] < depth[s] + 1 and depth[s] + 1 < n:
                depth[d], changed = depth[s] + 1, True
        if not changed:
            break
    last = max(depth, default=0)
    depth = [last if out_v[i] == 0 and in_v[i] > 0 else depth[i] for i in range(n)]
    pad, thick = node.get('pad', 15), node.get('thickness', 20)
    cols = [[i for i in range(n) if depth[i] == c] for c in range(last + 1)]
    ky = min((ph - pad * (len(c) - 1)) / max(sum(size[i] for i in c), 1e-300) for c in cols if c)
    top = [0.0] * n
    for c in cols:
        y = y0 + (ph - (sum(size[i] for i in c) * ky + pad * (len(c) - 1))) / 2
        for i in c:
            top[i] = y
            y += size[i] * ky + pad
    left = [x0 + (pw - thick) * (d / last if last else 0) for d in depth]
    colors = node.get('color', theme['colorway'])
    colors = [colors[i % len(colors)] if isinstance(colors, (list, tuple)) else colors for i in range(n)]
    link_colors = link.get('color', 'rgba(0,0,0,0.2)')
    out_y, in_y = list(top), list(top)
    order = sorted(range(len(val)), key=lambda k: (top[src[k]], top[dst[k]]))
    bands = {}
    for k in order:  # outgoing ends, stacked by source then target position
        bands[k] = [out_y[src[k]]]
        out_y[src[k]] += val[k] * ky
    for k in sorted(range(len(val)), key=lambda k: (top[dst[k]], top[src[k]])):
        bands[k].append(in_y[dst[k]])
        in_y[dst[k]] += val[k] * ky
    for k in range(len(val)):
        s, d, hgt = src[k], dst[k], val[k] * ky
        xa, xb = left[s] + thick, left[d]
        xm = (xa + xb) / 2
        ya, yb = bands[k]
        color = link_colors[k] if isinstance(link_colors, (list, tuple)) else link_colors
        svg.raw(f'<path d="M{_n(xa)} {_n(ya)} C{_n(xm)} {_n(ya)} {_n(xm)} {_n(yb)} {_n(xb)} {_n(yb)} '
                f'L{_n(xb)} {_n(yb + hgt)} C{_n(xm)} {_n(yb + hgt)} {_n(xm)} {_n(ya + hgt)} {_n(xa)} {_n(ya + hgt)} Z" '
                f'fill="{escape(color)}"/>')
    for i in range(n):
        svg.rect(left[i], top[i], thick, size[i] * ky, colors[i], ' stroke="#444" stroke-width="0.5"')
        if i < len(labels):
            right = depth[i] < last
            svg.text(left[i] + (thick + 6 if right else -6), top[i] + size[i] * ky / 2, labels[i],
                     anchor='start' if right else 'end')
