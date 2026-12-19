# Wardrobe backend (cloud)

Free hosted backend for the Texture Touch "Wardrobe" feature. Same API as the laptop server
(`virtual-wardrobe/app/server.py`), so the Android app only needs the new address.

The try-on runs on free Hugging Face Spaces (shared GPU): **Leffa** first (tops, bottoms, dresses),
**IDM-VTON** as fallback (tops only). This server only forwards photos (no model here), so it fits
Render's free plan.

## Deploy on Render
1. Push this folder to a GitHub repo (no `.env`, no keys in the code).
2. Render -> New -> Web Service -> connect the repo.
   - Runtime: Python
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - Instance: Free
3. Environment variables:
   - `HF_TOKEN` = Hugging Face access token (type "Read")
   - optional `SPACES` = `leffa,idm` (order to try)
4. Deploy, then open `https://<your-service>.onrender.com/health` -> `{"status":"ok",...}`.
5. UptimeRobot: HTTP(s) monitor on `https://<your-service>.onrender.com/health`, every 5 minutes.
6. In the app, set the server address to `https://<your-service>.onrender.com`.

## API
- `GET /health`
- `POST /tryon` (multipart): `person`, `garment`, optional `garment_type` (`auto|upper|lower|overall`;
  `auto` is treated as `upper` here), `steps` (`20|30`).
  Returns `{"ok": true, "result_png_base64": "...", "engine": "leffa", "seconds": 41.2, "note": "..."}`,
  or `{"ok": false, "error_code": "...", "message": "..."}` (400 bad input, 503 service busy).

## Limits
- Free Hugging Face GPU quota and queue: a try-on can take 30 s to 2 min, or fail when the Spaces
  are busy (the app shows "The try-on service is busy right now...").
- No person/garment checks here (not enough memory on the free plan). Users must pick the garment
  type for pants and dresses.
- Photos pass through Render and Hugging Face; they are not stored by this backend.
- Leffa and IDM-VTON are research models (non-commercial licences): demo use only.
