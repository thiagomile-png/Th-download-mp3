import json
import os
import shutil
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

import yt_dlp
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

APP_DIR = Path(__file__).resolve().parent

YT_MAIN = "youtube.com"
YT_WWW = "www." + YT_MAIN
YT_MOBILE = "m." + YT_MAIN
YT_SHORT = "youtu.be"
YT_SHORT_WWW = "www." + YT_SHORT

app = FastAPI(title="ThDownload API", version="3.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

def validar_link_youtube(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        raise HTTPException(status_code=400, detail="Link inválido.")

    host = (parsed.hostname or "").lower()
    hosts = {YT_MAIN, YT_WWW, YT_MOBILE, YT_SHORT, YT_SHORT_WWW}
    if parsed.scheme not in {"http", "https"} or host not in hosts:
        raise HTTPException(status_code=400, detail="Informe um link válido do YouTube.")

    video_id = ""
    if host.endswith(YT_SHORT):
        video_id = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        video_id = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live", "v"}:
            video_id = parts[1]

    caracteres_validos = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
    if len(video_id) != 11 or any(c not in caracteres_validos for c in video_id):
        raise HTTPException(
            status_code=400, detail="Não foi possível identificar o vídeo nesse link."
        )
    return video_id

def montar_url_canonica(video_id: str) -> str:
    return f"https://{YT_WWW}/watch?v={video_id}"

def limpar_pasta(caminho: str):
    shutil.rmtree(caminho, ignore_errors=True)

@app.get("/health")
def health():
    return {"status": "ok", "service": "ThDownload", "modo": "youtube-mp3"}

@app.post("/info")
def youtube_info(payload: dict):
    url = str(payload.get("url") or "").strip()
    video_id = validar_link_youtube(url)
    canonical_url = montar_url_canonica(video_id)
    oembed_base = f"https://{YT_WWW}/oembed?"
    endpoint = oembed_base + urllib.parse.urlencode(
        {"url": canonical_url, "format": "json"}
    )
    try:
        request = urllib.request.Request(
            endpoint, headers={"User-Agent": "ThDownload/3.2"}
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
        }
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="O YouTube não disponibilizou a prévia deste vídeo. Verifique o link e a disponibilidade pública.",
        )

@app.post("/download-mp3")
def download_mp3(payload: dict, background_tasks: BackgroundTasks):
    url = str(payload.get("url") or "").strip()
    qualidade = str(payload.get("qualidade") or "192").strip()
    if qualidade not in {"64", "128", "192", "256", "320"}:
        qualidade = "192"

    video_id = validar_link_youtube(url)
    canonical_url = montar_url_canonica(video_id)

    temp_dir = tempfile.mkdtemp(prefix="thdownload_")
    output_template = os.path.join(temp_dir, "%(title)s.%(ext)s")

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": qualidade,
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(canonical_url, download=True)
            base_filename = ydl.prepare_filename(info)
            mp3_path = os.path.splitext(base_filename)[0] + ".mp3"

        if not os.path.isfile(mp3_path):
            limpar_pasta(temp_dir)
            raise HTTPException(
                status_code=500, detail="Falha ao converter o áudio para MP3."
            )

        background_tasks.add_task(limpar_pasta, temp_dir)
        return FileResponse(
            path=mp3_path,
            media_type="audio/mpeg",
            filename=os.path.basename(mp3_path),
        )
    except HTTPException:
        raise
    except Exception as e:
        limpar_pasta(temp_dir)
        raise HTTPException(
            status_code=502,
            detail=f"Não foi possível baixar ou converter o áudio: {str(e)}",
        )

# Servir o site estático, se index.html estiver na mesma pasta.
if (APP_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(APP_DIR), html=True), name="site")
