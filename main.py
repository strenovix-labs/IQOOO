"""Wardrobe backend (cloud): same API as the laptop server, but the try-on runs on a free
Hugging Face Space (shared GPU) instead of a local GPU.

  App  --photos-->  this backend (Render)  --photos-->  Hugging Face Space (Leffa / IDM-VTON)
  App  <--image---  this backend           <--image---  Space

Endpoints (same contract as virtual-wardrobe/app/server.py, so the app does not change):
  GET  /health
  POST /tryon   multipart: person, garment, [garment_type=auto|upper|lower|overall], [steps=20|30]

Space APIs (read with gradio_client view_api):
  franciszzj/Leffa   /leffa_predict_vt(src_image_path, ref_image_path, ref_acceleration, step, scale,
                     seed, vt_model_type, vt_garment_type, vt_repaint) -> (image, mask, densepose)
  yisol/IDM-VTON     /tryon(dict, garm_img, garment_des, is_checked, is_checked_crop, denoise_steps,
                     seed) -> (output, masked_image_output)          (tops only)

Env vars: HF_TOKEN (Hugging Face read token, for the free GPU quota), optional
SPACES = "leffa,idm" (order to try).
"""
import base64
import io
import os
import tempfile
import threading
import time

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse
from gradio_client import Client, handle_file
from PIL import Image, ImageOps, UnidentifiedImageError

HF_TOKEN = os.environ.get("HF_TOKEN") or None
SPACES = [s.strip() for s in os.environ.get("SPACES", "leffa,idm").split(",") if s.strip()]
NOTE = "AI-generated preview. Fit and size are approximate."
MAX_UPLOAD = 15 * 1024 * 1024
MAX_SIDE = 1024                       # photos are resized before sending to the Space

app = FastAPI(title="Texture Touch wardrobe backend (cloud)")
_clients = {}
_clients_lock = threading.Lock()


def client(space_id):
    """One gradio client per Space, created on first use and reused."""
    with _clients_lock:
        if space_id not in _clients:
            _clients[space_id] = Client(space_id, token=HF_TOKEN, verbose=False)
        return _clients[space_id]


def error(status, code, message):
    return JSONResponse(status_code=status, content={"ok": False, "error_code": code, "message": message})


def load_image(upload, field):
    """Upload -> RGB PIL image (EXIF rotation applied, longest side <= MAX_SIDE), or error text."""
    data = upload.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        return None, f"{field}: photo is larger than 15 MB"
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except (UnidentifiedImageError, OSError):
        return None, f"{field}: not a readable image (use JPEG or PNG)"
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    return img, None


def save_tmp(img, folder, name):
    path = os.path.join(folder, name)
    img.save(path, "JPEG", quality=92)
    return path


def output_path(value):
    """gradio returns either a file path or a dict with 'path'."""
    return value.get("path") if isinstance(value, dict) else value


def run_leffa(person_path, garment_path, garment_type, steps):
    vt_type = {"upper": "upper_body", "lower": "lower_body", "overall": "dresses"}.get(garment_type, "upper_body")
    model = "dress_code" if garment_type in ("lower", "overall") else "viton_hd"
    out = client("franciszzj/Leffa").predict(
        handle_file(person_path), handle_file(garment_path),
        # booleans (view_api shows strings, but the Space wants bools); Leffa's minimum is 30 steps
        False, max(steps, 30), 2.5, 42, model, vt_type, False,
        api_name="/leffa_predict_vt")
    return output_path(out[0])


def run_idm(person_path, garment_path, garment_type, steps):
    if garment_type in ("lower", "overall"):
        raise ValueError("IDM-VTON supports tops only")
    out = client("yisol/IDM-VTON").predict(
        {"background": handle_file(person_path), "layers": [], "composite": None},
        handle_file(garment_path), "a garment", True, False, steps, 42,
        api_name="/tryon")
    return output_path(out[0])


RUNNERS = {"leffa": run_leffa, "idm": run_idm}


@app.get("/")
def root():
    return {"service": "wardrobe backend", "endpoints": ["/health", "/tryon"]}


@app.get("/health")
def health():
    return {"status": "ok", "busy": False, "gpu": "Hugging Face Space: " + ", ".join(SPACES)}


@app.post("/tryon")
def tryon(person: UploadFile = File(...), garment: UploadFile = File(...),
          garment2: UploadFile = File(None), garment_type: str = Form("auto"),
          steps: int = Form(20), size: str = Form("768x576")):
    if garment_type not in ("auto", "upper", "lower", "overall"):
        return error(400, "bad_garment_type", "garment_type must be auto, upper, lower or overall")
    if steps not in (20, 30):
        return error(400, "bad_steps", "steps must be 20 or 30")
    p, err = load_image(person, "person")
    if err:
        return error(400, "bad_image", err)
    g, err = load_image(garment, "garment")
    if err:
        return error(400, "bad_image", err)
    kind = "upper" if garment_type == "auto" else garment_type   # no local detector on the free server

    t0 = time.perf_counter()
    errors = []
    with tempfile.TemporaryDirectory() as tmp:                    # photos deleted after the request
        pp, gp = save_tmp(p, tmp, "person.jpg"), save_tmp(g, tmp, "garment.jpg")
        for name in SPACES:
            try:
                result = Image.open(RUNNERS[name](pp, gp, kind, steps)).convert("RGB")
                buf = io.BytesIO()
                result.save(buf, "PNG")
                return {"ok": True, "blocked": False, "message": "ok",
                        "result_png_base64": base64.b64encode(buf.getvalue()).decode(),
                        "detected_type": kind, "passes": [kind], "engine": name,
                        "seconds": round(time.perf_counter() - t0, 1), "peak_vram_gb": None,
                        "warning": None, "note": NOTE}
            except Exception as e:  # noqa: BLE001 - try the next Space, report all errors if none works
                errors.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
    print("try-on failed:", errors, flush=True)
    return error(503, "service_busy",
                 "The try-on service is busy right now. Please try again in a minute.")
