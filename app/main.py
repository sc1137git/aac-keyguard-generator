from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .template import fit_template
from . import quick
from .rack import RackRequest, gauge_stl, preview_rack, rack_stl
from .recognition import detect_aac_holes
from .printing import BEDS, PrintRequest, arrange, print_files, print_preview
from .design import PRESETS, ModelRequest, build_plate, plan

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="AAC Keyguard Generator", version="0.8.0")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/presets")
def presets():
    return PRESETS


@app.post("/api/detect")
def detect(file: UploadFile = File(...)):
    # Use the worker thread for decoding and CPU-bound contour analysis.
    raw = file.file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="圖片是空的")
    array = np.frombuffer(raw, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="無法讀取圖片")
    holes, info = detect_aac_holes(image)
    return {"holes": holes, "info": info}


@app.post("/api/preview")
def preview(payload: ModelRequest):
    try:
        return Response(plan(payload).svg(), media_type="image/svg+xml")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/template")
def template(payload: ModelRequest):
    try:
        return Response(fit_template(payload), media_type="image/svg+xml",
                        headers={"Content-Disposition": 'attachment; filename="aac-keyguard-1-to-1.svg"'})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/export/svg")
def export_svg(payload: ModelRequest):
    if payload.mount in ("clips", "quick"):
        raise HTTPException(status_code=422, detail="立體扣具或擋片需要 STL，SVG 無法呈現高度")
    response = preview(payload)
    response.headers["Content-Disposition"] = 'attachment; filename="aac-keyguard.svg"'
    return response


@app.post("/api/export/stl")
def export_stl(payload: ModelRequest):
    try:
        mesh = build_plate(payload)
        data = mesh.export(file_type="stl")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="STL 無法成形，請檢查孔位與固定點") from exc
    return Response(
        content=data,
        media_type="model/stl",
        headers={"Content-Disposition": 'attachment; filename="aac-keyguard.stl"'},
    )


@app.post("/api/print")
def prepare_print(payload: PrintRequest, download: bool = False):
    try:
        whole, parts, error = arrange(payload)
        if not download:
            result = print_preview(whole, parts, error)
            if payload.mount == "quick":
                result["quick"] = quick.description(plan(payload))
            return result
        if error:
            raise ValueError(error)
        data, mime, name = print_files(parts)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/fit-corner")
def fit_corner(payload: PrintRequest):
    try:
        mesh = quick.trial_corner(plan(payload))
        if max(mesh.extents[:2]) > BEDS[payload.printer] - 2 * payload.bed_margin_mm:
            raise ValueError("試裝角樣超出平台可用範圍")
        return Response(mesh.export(file_type="stl"), media_type="model/stl",
                        headers={"Content-Disposition": 'attachment; filename="aac-trial-corner.stl"'})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/rack")
def storage_rack(payload: RackRequest, download: bool = False, gauge: bool = False):
    try:
        if gauge:
            data = gauge_stl(payload.opening)
            filename = f"aac-rack-test-{payload.opening:g}mm.stl"
        else:
            payload.validate_bed()
            data = rack_stl(payload.slots, payload.opening)
            if not download:
                return preview_rack(payload, data)
            filename = f"aac-rack-{payload.slots}-slot-{payload.opening:g}mm.stl"
        return Response(data, media_type="model/stl",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
