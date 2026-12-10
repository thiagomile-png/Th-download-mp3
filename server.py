import os
import re
import json
import uuid
import shutil
import threading
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path
from typing import Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
import yt_dlp

TEMP_DIR = Path(os.getenv("TEMP_DIR", "/tmp/thdownload_jobs"))
TEMP_DIR.mkdir(parents=True, exist_ok=True)

JOBS: Dict[str, Dict[str, Any]] = {}
LOCK = threading.Lock()

app = FastAPI(title="ThDownload API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


class InfoRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class ConversaoRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    qualidade: str = Field(default="192")


def validar_link_youtube(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        raise HTTPException(status_code=400, detail="Link inválido.")

    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Use um link http ou https.")

    host = (parsed.hostname or "").lower()
    hosts_permitidos = {
        "youtube.com", "www.youtube.com", "https://youtube.com",
        "https://youtube.com", "youtu.be", "www.youtu.be",
    }
    if host not in hosts_permitidos or parsed.username or parsed.password:
        raise HTTPException(
            status_code=400,
            detail="Cole um link válido do YouTube ou youtu.be."
        )
    return url.strip()


def safe_job(job_id: str) -> Dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{32}", job_id or ""):
        raise HTTPException(status_code=404, detail="Tarefa não encontrada.")
    with LOCK:
        job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada ou expirada.")
    return job


def limpar_pasta_job(job_dir: Path, job_id: str):
    shutil.rmtree(job_dir, ignore_errors=True)
    with LOCK:
        JOBS.pop(job_id, None)


def executar_conversao_youtube(job_id: str, url: str, qualidade: str, job_dir: Path):
    def hook_progresso(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            baixado = d.get("downloaded_bytes") or 0
            if total > 0:
                pct = min(75, max(10, int((baixado / total) * 70) + 5))
                with LOCK:
                    if job_id in JOBS:
                        JOBS[job_id].update(status="Baixando áudio do YouTube...", progresso=pct)
        elif d.get("status") == "finished":
            with LOCK:
                if job_id in JOBS:
                    JOBS[job_id].update(status="Convertendo para MP3...", progresso=80)

    output_template = str(job_dir / "audio.%(ext)s")
    arquivo_mp3 = job_dir / "audio.mp3"

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook_progresso],
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": qualidade,
        }],
    }

    try:
        with LOCK:
            JOBS[job_id].update(status="Conectando ao YouTube...", progresso=5)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            titulo_bruto = info.get("title", "thdownload")
            titulo_limpo = re.sub(r'[\\/*?:"<>|]', "", titulo_bruto).strip()
            nome_final = f"{titulo_limpo}.mp3" if titulo_limpo else "thdownload.mp3"

        if not arquivo_mp3.is_file() or arquivo_mp3.stat().st_size == 0:
            raise RuntimeError("Não foi possível gerar o arquivo MP3.")

        with LOCK:
            JOBS[job_id].update(
                status="Concluído! Iniciando download...",
                progresso=100,
                concluido=True,
                erro=False,
                nome_arquivo=nome_final,
                output=str(arquivo_mp3),
            )
    except Exception as exc:
        msg_erro = str(exc)
        if "Sign in to confirm" in msg_erro or "bot" in msg_erro.lower():
            msg_erro = "O YouTube bloqueou o IP do servidor temporariamente. Tente novamente mais tarde."
        with LOCK:
            if job_id in JOBS:
                JOBS[job_id].update(
                    status=msg_erro,
                    erro=True,
                    concluido=False,
                )
        shutil.rmtree(job_dir, ignore_errors=True)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ThDownload"}


@app.post("/info")
async def obter_info_video(dados: InfoRequest):
    url = validar_link_youtube(dados.url)
    endpoint = "https://youtube.com?" + urllib.parse.urlencode({
        "url": url,
        "format": "json",
    })
    request = urllib.request.Request(
        endpoint, headers={"User-Agent": "ThDownload/1.0"}, method="GET"
    )

    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            info = json.loads(response.read().decode("utf-8"))
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Vídeo indisponível, privado ou link não reconhecido."
        )

    return {
        "titulo": info.get("title", "Vídeo do YouTube"),
        "thumbnail": info.get("thumbnail_url", ""),
        "canal": info.get("author_name", ""),
        "duracao": "",
        "provedor": info.get("provider_name", "YouTube"),
        "url": url,
    }


@app.post("/iniciar-conversao")
async def iniciar_conversao(dados: ConversaoRequest):
    url = validar_link_youtube(dados.url)
    qualidade = dados.qualidade.strip()
    if qualidade not in {"64", "128", "192", "256", "320"}:
        qualidade = "192"

    job_id = uuid.uuid4().hex
    job_dir = TEMP_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    with LOCK:
        JOBS[job_id] = {
            "status": "Tarefa criada. Aguardando início...",
            "progresso": 2,
            "concluido": False,
            "erro": False,
            "output": None,
            "nome_arquivo": "thdownload.mp3",
            "job_dir": str(job_dir),
        }

    thread = threading.Thread(
        target=executar_conversao_youtube,
        args=(job_id, url, qualidade, job_dir),
        daemon=True,
    )
    thread.start()

    return {"job_id": job_id}


@app.get("/progresso/{job_id}")
async def progresso(job_id: str):
    job = safe_job(job_id)
    return {
        "status": job["status"],
        "progresso": job["progresso"],
        "concluido": job["concluido"],
        "erro": job["erro"],
        "nome_arquivo": job.get("nome_arquivo"),
    }


@app.get("/baixar/{job_id}")
async def baixar(job_id: str):
    job = safe_job(job_id)
    if not job.get("concluido") or not job.get("output"):
        raise HTTPException(status_code=409, detail="A conversão ainda não foi concluída.")

    path = Path(job["output"])
    job_dir = Path(job["job_dir"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo convertido não encontrado.")

    return FileResponse(
        path=path,
        filename=job.get("nome_arquivo", "thdownload.mp3"),
        media_type="audio/mpeg",
        background=BackgroundTask(limpar_pasta_job, job_dir, job_id),
    )


app.mount("/", StaticFiles(directory=".", html=True), name="site")
