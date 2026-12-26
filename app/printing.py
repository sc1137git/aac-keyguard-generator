"""Print the fewest pieces that fit the selected square build volume."""
from base64 import b64encode
from io import BytesIO
from typing import Literal
from zipfile import ZipFile

from pydantic import Field

from .design import ModelRequest, plan
from .split import split_design, split_quarters

BEDS = {"a1": 256, "a1-mini": 180}


class PrintRequest(ModelRequest):
    printer: Literal["a1", "a1-mini"] = "a1"
    bed_margin_mm: float = Field(default=0, ge=0, le=15)
    joint_gap_mm: float = Field(default=0.2, ge=0.1, le=0.5)


def arrange(req):
    design = plan(req)
    whole = design.mesh()
    bed = BEDS[req.printer]
    usable = bed - 2 * req.bed_margin_mm
    limits = (usable, usable, bed)
    over_x, over_y, over_z = whole.extents - limits > 1e-5
    try:
        if over_z:
            raise ValueError("超出列印高度，請調整厚度")
        if over_x and over_y:
            parts, _ = split_quarters(design, *limits, gap=req.joint_gap_mm)
        elif over_x or over_y:
            first, second, _, _ = split_design(design, *limits, gap=req.joint_gap_mm)
            parts = [first, second]
        else:
            parts = [whole]
        for part in parts:
            if not part.is_volume or (part.extents - limits > 1e-5).any():
                raise ValueError("分件後仍超出平台或模型不封閉，請改用較大平台或調整固定方式")
    except ValueError as exc:
        # Retain the assembled view to help users correct unprintable dimensions.
        return whole, [whole], str(exc)
    return whole, parts, None


def print_preview(whole, parts, error):
    return {
        "size": whole.extents.tolist(),
        "error": error,
        "parts": [
            {"size": p.extents.tolist(), "stl": b64encode(p.export(file_type="stl")).decode("ascii")}
            for p in parts
        ],
    }


def print_files(parts):
    if len(parts) == 1:
        return parts[0].export(file_type="stl"), "model/stl", "aac-keyguard.stl"
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for i, part in enumerate(parts, 1):
            archive.writestr(f"aac-keyguard-{i}-of-{len(parts)}.stl", part.export(file_type="stl"))
    return out.getvalue(), "application/zip", "aac-keyguard.zip"
