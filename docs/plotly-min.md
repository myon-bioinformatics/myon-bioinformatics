# plotly_min.py

`plotly_min.py` is a stand-in for the plotly `graph_objects` calls our consumers make. It is a single file using only standard modules and runs on Python 3.9+. The source of truth is this repository's `tools/stdlib_min/plotly_min.py`. Consumers lock the exact bytes from here, like the other `tools/stdlib_min/` stand-ins. The planned first consumer is DRAgoWing: it draws the static figures (Sankey, T–Q, tornado, heatmap and so on) from FluidFullSpeedSimulation's `--jsonl` records, and can drop Chrome for SVG export of figures this module covers. FluidFullSpeedSimulation itself keeps to animated GIFs of flows and does not lock this file.

The figure is plotly's own JSON, so `to_dict` / `to_json` / `write_html` feed plotly.js unchanged. Static export is the difference. In plotly.py, `write_image` needs Kaleido 1.x, which drives a Chrome install. Here `to_image` / `write_image` draw SVG with the standard library, in plotly's default look (colorway, `#E5ECF6` plot area, white grid, U+2212 minus on tick labels).

When inserting multiple SVGs inline into one HTML document, give each figure a distinct stable `id_prefix` (`fig.to_image(id_prefix="distance")` or `fig.write_image(path, id_prefix="kinds")`). It scopes clip definitions and their references together without changing geometry. Standalone exports remain deterministic with the empty default; the embedding caller owns uniqueness.

## Scope

| Category | API |
|---|---|
| Figure | `Figure(data, layout)` (also `Figure(dict)`), `add_trace`, `update_layout`, `add_shape`, `add_annotation`, `add_vline`, `add_hline`, `to_dict` / `to_plotly_json`, `to_json` |
| Traces | `Scatter` (`mode` lines / markers / text, `line`, `marker`, `fill` `tozeroy` / `toself`, `cliponaxis`), `Bar` (`orientation`, `base`, `marker.color`, `marker.line`, `text`), `Waterfall` (`measure` absolute / relative / total), `Sankey` (`node.label` / `color` / `pad` / `thickness`, `link.source` / `target` / `value` / `color`), `Heatmap` (`z`, `x`, `y` on numeric or category axes, `zmin` / `zmax`, `colorscale` name or list, `xgap` / `ygap`, `texttemplate` `%{z}` / `%{text}` with a contrasting colour, colour bar), `Pie` (see static pie / donut below) |
| Keywords | plotly's magic underscores (`line_color=...` → `{"line": {"color": ...}}`), bare string titles (→ `{"text": ...}`) |
| Layout | Subplots: every (`xaxis`, `yaxis`) pair the traces name (`xaxis="x2"` → `layout.xaxis2`, as plotly.js; `x2axis` is not read) is a plot area placed by the axes' `domain`; `scaleanchor` / `scaleratio`; `barmode` group / overlay / stack / relative, `bargap`; `legend` `x` / `y` / `xanchor` / `yanchor` / `font`; `template={}` or `"none"` gives plotly.js's own look (white, `#eee` grid, d3 colours), otherwise plotly.py's default |
| Text | plotly's markup in titles, names, ticks and annotations: `<br>` lines, `<b>` bold, the other markup tags (`<i>`, `<sup>`, `<span>`, …) keep their text, HTML entities decode |
| Output | `to_image` / `write_image` (SVG only), `to_html` / `write_html` (plotly.js from `cdn.plot.ly`, version `PLOTLY_JS`; `include_plotlyjs=False` leaves the script tag out) |
| Namespace | `graph_objects` (`go = plotly_min.graph_objects`) |

Text uses `FONT` (`Meiryo, メイリオ, sans-serif`, the same stack as DRAgoWing) unless `layout.font.family` is set. `write_html` also puts `FONT` into the layout when the figure sets no font, so the browser view matches the SVG. Meiryo cannot be bundled; other systems fall back to their sans-serif.

### Scatter clipping

By default all Cartesian scatter geometry stays clipped to its own plot area. An explicit `cliponaxis=False` removes that clip only from the trace's markers and text, keeping line paths, fills, other traces, and the outer SVG viewport unchanged. This lets graph labels extend into reserved margins without changing their data coordinates, text, or identity. It is not a guarantee of text fit, contrast, or overlap; those still need real-browser observations.

### Static pie / donut

`Pie(labels=[...], values=[...], hole=0.5, sort=False)` accepts one pie trace per figure, with unique string labels, finite nonnegative values and a positive total. Set `hole=0` for a pie. Static SVG uses circular arcs (including a single 100% slice), normalized weights, optional `marker.colors`, `sort`, `rotation`, `direction`, and `textinfo` (label, value, percent, combinations, or none). The existing legend and font renderer are reused. SVG draws labels inside the sectors; domain subplots, automatic outside label placement, pull, and interactive selection are outside this static subset. HTML keeps the original Plotly JSON. Gauge/indicator traces are not covered.

## Intentional differences from plotly

| Item | plotly | plotly_min |
|---|---|---|
| Static export | Kaleido 1.x + Chrome; PNG / JPEG / WebP / SVG / PDF | SVG only, drawn in Python; other formats raise `ValueError` |
| Layout engine | plotly.js (auto margins, text measurement in the browser) | Fixed margins (`l` 80, `r` 80, `t` 100, `b` 80, overridable); the right margin grows for the legend; text width is estimated (CJK = 1 em, others 0.58 em) |
| Axes | Many types and tick formats | `linear` or `category` (any string value makes a category axis; `categoryorder="array"` + `categoryarray`); `range`, `autorange="reversed"`, `rangemode="tozero"`, `nticks`, `dtick` / `tick0`, `tickvals` / `ticktext`, `tickformat="d"`, `tickangle`, `tickfont.size`, `ticks` / `ticklen`, `side="top"` (x), `showgrid`, `zeroline`, `gridcolor`; `automargin` widens only the left margin for long y labels; 1 / 2 / 2.5 / 5 steps |
| Sankey placement | Iterative relaxation (d3-sankey) | Column = longest path from a source, sinks in the last column, nodes in input order, each column centred; `node.x` / `node.y` are not read |
| Annotations | Full arrow styling | Text in data, axis-domain or paper coordinates with an optional straight pointer (`showarrow`, `ax`, `ay`), `xanchor` / `yanchor`, and a box (`bgcolor`, `bordercolor`, `borderwidth`, `borderpad`) |
| Not covered | — | 3D / geo / polar, templates other than the two looks above, animation, hover (`hovertemplate` and `customdata` are kept in the JSON only), legend groups, `tonexty` fills, other trace types (they raise `ValueError` when added as dicts) |

## Verification

- `test_plotly_min_pie_*`: exact arc geometry for quarter/full slices, donut holes, direction/rotation, zero weights, large finite weights, deterministic SVG, unchanged JSON, escaping, legend labels and invalid inputs.

- `tests/test_tools.py` (`test_plotly_min_*`): figure JSON (magic underscores, titles, shapes, `Figure(dict)` round trip); SVG is byte-stable, escaped, and every text node carries the font; scatter paths are linear in the data and unchanged when the data and ranges are scaled by random A×10^-N factors; bar `base` and waterfall running totals map to the expected rectangles and colours; Sankey node heights are max(in, out), each band keeps its width end to end, and the picture is unchanged when all values are scaled by A×10^-N; heatmap colours reach both ends of the colour scale; HTML loads the pinned CDN build and cannot be closed by a `</script>` in the data.
- `test_plotly_min_matches_plotly_figure_json` compares `to_dict()["data"]` with plotly.py for each trace type when plotly is installed. plotly is a reference only and is not installed by default, so the test is skipped there.
- `test_plotly_min_subplots_and_scaleanchor` / `test_plotly_min_stacks_heatmap_text_and_markup`: two plot areas side by side by `domain`, one unit equal on both axes with `scaleanchor`, `template={}` look, stacked bars on top of each other with `categoryarray` and reversed order, `marker.line`, heatmap cell text in a contrasting colour and `xgap`, `tickvals` / `ticktext`, `<br>` / `<b>` / entities, an annotation box. DRAgoWing's four NPB figures (trajectory subplots, team × year heatmap, condition overlap grid, stacked breakdown) were drawn with it before switching DRAgoWing's SVG export from Chrome.
- `test_stdlib_min_stand_ins_import_only_the_standard_library` runs the file with nothing installed.
