from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .printing import PrintRequest, arrange, print_files, print_preview
from .design import PRESETS, ModelRequest, build_plate, plan

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="AAC Keyguard Generator", version="0.5.0")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/presets")
def presets():
    return PRESETS


def _cluster(values: list[float], tolerance: float) -> list[float]:
    if not values:
        return []
    values = sorted(values)
    groups: list[list[float]] = []
    for value in values:
        if not groups or abs(value - float(np.mean(groups[-1]))) > tolerance:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [float(np.mean(group)) for group in groups]


def _dedupe_rects(rects: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    output: list[tuple[float, float, float, float]] = []
    for rect in sorted(rects, key=lambda r: r[2] * r[3], reverse=True):
        x, y, w, h = rect
        cx, cy = x + w / 2, y + h / 2
        duplicate = False
        for other in output:
            ox, oy, ow, oh = other
            ocx, ocy = ox + ow / 2, oy + oh / 2
            if abs(cx - ocx) < min(w, ow) * 0.12 and abs(cy - ocy) < min(h, oh) * 0.12:
                duplicate = True
                break
        if not duplicate:
            output.append(rect)
    return output


def _border_score(gray: np.ndarray, cx: float, cy: float, w: float, h: float) -> float:
    height, width = gray.shape
    x0 = max(0, int((cx - w / 2) * width))
    x1 = min(width - 1, int((cx + w / 2) * width))
    y0 = max(0, int((cy - h / 2) * height))
    y1 = min(height - 1, int((cy + h / 2) * height))
    band = max(2, int(min(width, height) * 0.004))
    strips = [
        gray[max(0, y0 - band):min(height, y0 + band + 1), x0:x1 + 1],
        gray[max(0, y1 - band):min(height, y1 + band + 1), x0:x1 + 1],
        gray[y0:y1 + 1, max(0, x0 - band):min(width, x0 + band + 1)],
        gray[y0:y1 + 1, max(0, x1 - band):min(width, x1 + band + 1)],
    ]
    pixels = np.concatenate([strip.ravel() for strip in strips if strip.size])
    return float(np.mean(pixels < 190)) if pixels.size else 0.0


def _inset_rect(x: float, y: float, w: float, h: float, factor: float = 0.025) -> dict:
    ix = min(w * factor, 0.006)
    iy = min(h * factor, 0.006)
    return {
        "x": max(0.0, x + ix),
        "y": max(0.0, y + iy),
        "w": max(0.001, w - 2 * ix),
        "h": max(0.001, h - 2 * iy),
    }


def detect_aac_holes(image: np.ndarray) -> tuple[list[dict], dict]:
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    _, dark = cv2.threshold(gray, 110, 255, cv2.THRESH_BINARY_INV)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(dark, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates: list[tuple[float, float, float, float]] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        nw, nh = w / width, h / height
        # 直式手機的按鈕可能很窄。用相對尺寸和輪廓面積過濾小圖示與文字，
        # 不依賴橫式平板的像素長寬比。
        if 0.04 < nw < 0.50 and 0.04 < nh < 0.50 and cv2.contourArea(contour) > 0.5 * w * h:
            candidates.append((x / width, y / height, nw, nh))
    candidates = _dedupe_rects(candidates)

    def _similar_count(seed: tuple[float, float, float, float]) -> int:
        return sum(
            abs(rect[2] - seed[2]) / seed[2] < 0.13 and abs(rect[3] - seed[3]) / seed[3] < 0.13
            for rect in candidates
        )

    dominant: list[tuple[float, float, float, float]] = []
    if candidates:
        # 數量相同時優先選面積較大者（按鈕外框通常比按鈕內的圖示大）。
        best_seed = max(candidates, key=lambda seed: (_similar_count(seed), seed[2] * seed[3]))
        dominant = [
            rect for rect in candidates
            if abs(rect[2] - best_seed[2]) / best_seed[2] < 0.13
            and abs(rect[3] - best_seed[3]) / best_seed[3] < 0.13
        ]

    holes: list[dict] = []
    grid_count = 0
    dashed_included = False

    if len(dominant) >= 4:
        cell_w = float(np.median([rect[2] for rect in dominant]))
        cell_h = float(np.median([rect[3] for rect in dominant]))
        x_centers = _cluster([rect[0] + rect[2] / 2 for rect in dominant], max(0.018, cell_w * 0.20))
        y_centers = _cluster([rect[1] + rect[3] / 2 for rect in dominant], max(0.018, cell_h * 0.20))

        # 由孔距判斷能否形成格線，避免用固定的欄數、列數限制不同螢幕。
        x_gaps, y_gaps = np.diff(x_centers), np.diff(y_centers)
        if (
            x_gaps.size and y_gaps.size
            and min(x_gaps) >= cell_w * 0.95 and min(y_gaps) >= cell_h * 0.95
        ):
            cell_w = min(cell_w, float(min(x_gaps)), 2 * x_centers[0], 2 * (1 - x_centers[-1]))
            cell_h = min(cell_h, float(min(y_gaps)), 2 * y_centers[0], 2 * (1 - y_centers[-1]))
            # 保留實測列中心，避免逐列累積截圖縮放／取整誤差。
            row_centers = y_centers.copy()
            row_gap = float(np.median(y_gaps))
            cy = y_centers[0] + row_gap
            while cy + cell_h / 2 < 0.845:
                if all(abs(cy - known) >= cell_h for known in y_centers):
                    scores = [_border_score(gray, cx, cy, cell_w, cell_h) for cx in x_centers]
                    if np.mean(scores) >= 0.12:
                        row_centers.append(cy)
                        dashed_included = True
                    elif cy > y_centers[-1]:
                        break
                cy += row_gap

            for cy in row_centers:
                for cx in x_centers:
                    holes.append(_inset_rect(cx - cell_w / 2, cy - cell_h / 2, cell_w, cell_h))
            grid_count = len(row_centers) * len(x_centers)

    edges = cv2.Canny(gray, 50, 150)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    edge_contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    top_rects: list[tuple[float, float, float, float]] = []
    for contour in edge_contours:
        x, y, w, h = cv2.boundingRect(contour)
        nw, nh = w / width, h / height
        rectangularity = cv2.contourArea(contour) / max(w * h, 1)
        if y / height < 0.16 and 0.07 < nh < 0.19 and nw > 0.08 and rectangularity > 0.72:
            top_rects.append((x / width, y / height, nw, nh))
    top_rects = _dedupe_rects(top_rects)
    # 上方列的孔要和外框保留一定厚度：左右對齊按鈕格的外緣，上緣留同樣寬的框。
    # 沒有格線時，至少保留 TOP_FRAME_MIN（以寬度為基準，iPad 9 約 3.7 mm）。
    TOP_FRAME_MIN = 0.018
    if holes:
        frame_left = max(TOP_FRAME_MIN, min(h["x"] for h in holes))
        frame_right = min(1 - TOP_FRAME_MIN, max(h["x"] + h["w"] for h in holes))
    else:
        frame_left, frame_right = TOP_FRAME_MIN, 1 - TOP_FRAME_MIN
    frame_top = frame_left * width / height  # 換成高度方向的比例，讓上框和側框一樣厚

    def _framed(rect: dict) -> dict | None:
        x0 = max(rect["x"], frame_left)
        x1 = min(rect["x"] + rect["w"], frame_right)
        y0 = max(rect["y"], frame_top)
        y1 = rect["y"] + rect["h"]
        if x1 - x0 < 0.01 or y1 - y0 < 0.01:
            return None
        return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}

    if top_rects:
        large = [rect for rect in top_rects if rect[2] > 0.45]
        right = [rect for rect in top_rects if rect[0] > 0.72 and rect[2] < 0.30]
        for group in (large, right):
            for rect in sorted(group, key=lambda r: r[2] * r[3], reverse=True):
                framed = _framed(_inset_rect(*rect, factor=0.035))
                # 密集格線的右上角按鈕也可能被判為工具列，不能重複開孔。
                if framed and not any(
                    framed["x"] < h["x"] + h["w"] and h["x"] < framed["x"] + framed["w"]
                    and framed["y"] < h["y"] + h["h"] and h["y"] < framed["y"] + framed["h"]
                    for h in holes
                ):
                    holes.append(framed)
                    break

    holes.sort(key=lambda item: (item["y"], item["x"]))
    return holes, {
        "grid_holes": grid_count,
        "total_holes": len(holes),
        "dashed_placeholders_included": dashed_included,
        "message": "已將實心按鈕與「點擊以添加按鈕」虛線格一起保留為孔位。",
    }


@app.post("/api/detect")
async def detect(file: UploadFile = File(...)):
    raw = await file.read()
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


@app.post("/api/export/svg")
def export_svg(payload: ModelRequest):
    if payload.mount == "clips":
        raise HTTPException(status_code=422, detail="立體側扣需要 STL，SVG 無法製作背勾")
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
            return print_preview(whole, parts, error)
        if error:
            raise ValueError(error)
        data, mime, name = print_files(parts)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")
