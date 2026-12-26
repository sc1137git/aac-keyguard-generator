"""Unscaled, front-facing paper overlay for checking a screen before printing."""

from shapely.affinity import scale
from shapely.ops import unary_union

from .design import ModelRequest, dimensions, plan


def _points(ring):
    return " ".join(f"{x:.4f},{y:.4f}" for x, y in ring.coords[:-1])


def fit_template(payload: ModelRequest) -> str:
    """Preserve the final cutouts and mount footprint in real millimetres."""
    design = plan(payload)
    sw, sh, width, height, left, top = dimensions(payload)
    outline = unary_union([design.plate, *design.tabs])
    if design.mount == "ears":
        # The manufacturing file is mirrored. The paper is viewed from the front.
        outline = scale(outline, xfact=-1, origin=(width / 2, 0))

    x0, y0, x1, y1 = outline.bounds
    w, h = x1 - x0, y1 - y0
    margin, footer = 7, 14
    # Never reduce the drawing to fit A4. Allow room for the calibration strip
    # even for a very narrow, tall custom device on a larger sheet.
    required = (max(w, 182) + margin * 2, h + margin * 2 + footer)
    sizes = [(297, 210), (210, 297)]
    if w < h:
        sizes.reverse()
    pw, ph = next(((a, b) for a, b in sizes if required[0] <= a and required[1] <= b), required)
    dx, dy = (pw - w) / 2 - x0, (ph - footer - h) / 2 - y0
    holes = "".join(f'<polygon class="opening" points="{_points(ring)}"/>'
                    for ring in outline.interiors)
    pads = "".join(f'<polygon class="pad" points="{_points(p.exterior)}" '
                   'stroke="#b34e13" stroke-dasharray="1 .6"/>' for p in design.pads)
    # The dotted line continues the edge of the case under the tabs.
    frame = (f'<rect id="body" width="{width}" height="{height}" rx="{payload.corner_radius_mm}" '
             'stroke="#555" stroke-width=".16" stroke-dasharray=".5 1"/>'
             if payload.outer_width_mm is not None else "")
    detail = ("橙色虛線為背面黏扣位置，請勿剪開" if pads else
              f"虛線為螢幕亮起範圍　{sw:g} × {sh:g} mm　請逐孔試對")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{pw:.4f}mm" height="{ph:.4f}mm"
  viewBox="0 0 {pw:.4f} {ph:.4f}" font-family="sans-serif" fill="#182b38">
  <title>AAC 導引板正面紙樣</title>
  <style>@page {{ size: {pw:.4f}mm {ph:.4f}mm; margin: 0; }} svg {{ display: block; }}</style>
  <g id="guard" transform="translate({dx:.4f} {dy:.4f})" fill="none" stroke="#111" stroke-width=".25">
    {frame}
    <polygon id="outline" points="{_points(outline.exterior)}"/>
    <rect id="screen" x="{left:.4f}" y="{top:.4f}" width="{sw:.4f}" height="{sh:.4f}"
      stroke="#086e6b" stroke-width=".2" stroke-dasharray="2 1.5"/>
    {holes}{pads}
  </g>
  <g transform="translate({(pw - 182) / 2:.4f} {ph - footer - margin})">
    <path id="ruler" d="M0 5 H50 M0 3 V7 M50 3 V7" fill="none" stroke="#111" stroke-width=".25"/>
    <text x="25" y="12" text-anchor="middle" font-size="3.4">用尺確認兩端相距 50 mm</text>
    <text x="58" y="6" font-size="3.9" font-weight="bold">導引板正面紙樣　列印 100%　關閉「符合頁面」</text>
    <text x="58" y="12" font-size="3.4">{detail}</text>
  </g>
</svg>"""
