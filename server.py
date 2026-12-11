import json
import os
import urllib.parse
import urllib.request
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent

app = FastAPI(title="ThDownload API", version="3.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

def validar_link_youtube(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        raise HTTPException(status_code=400, detail="Link inválido.")
    host = (parsed.hostname or "").lower()
    hosts = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"}
    if parsed.scheme not in {"http", "https"} or host not in hosts:
        raise HTTPException(status_code=400, detail="Informe um link válido do YouTube.")
    video_id = ""
    if host.endswith("youtu.be"):
        video_id = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        video_id = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live", "v"}:
            video_id = parts[1]
    if len(video_id) != 11 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in video_id):
        raise HTTPException(status_code=400, detail="Não foi possível identificar o vídeo nesse link.")
    return video_id

@app.get("/health")
def health():
    return {"status": "ok", "service": "ThDownload", "modo": "youtube-preview"}

@app.post("/info")
def youtube_info(payload: dict):
    url = str(payload.get("url") or "").strip()
    video_id = validar_link_youtube(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    endpoint = "https://www.youtube.com/oembed?" + urllib.parse.urlencode({
        "url": canonical_url, "format": "json"
    })
    try:
        request = urllib.request.Request(
            endpoint, headers={"User-Agent": "ThDownload/3.0"}
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
        return {
            "video_id": video_id,
            "url": canonical_url,
            "titulo": data.get("title", "Vídeo do YouTube"),
            "thumbnail": data.get("thumbnail_url"),
            "canal": data.get("author_name", "YouTube"),
            "provider": "YouTube",
            "mensagem": "Metadados públicos e reprodução oficial. Esta rota não baixa nem converte mídia."
        }
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="O YouTube não disponibilizou a prévia deste vídeo. Verifique o link e a disponibilidade pública."
        )

# Servir o site estático, se index.html estiver na mesma pasta.
if (APP_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(APP_DIR), html=True), name="site")
