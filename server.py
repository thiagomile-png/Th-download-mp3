import os
import json
import urllib.parse
import urllib.request
import urllib.error
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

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

def validar_link_youtube(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        raise HTTPException(status_code=400, detail="Link inválido.")

    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Use um link http ou https.")

    host = (parsed.hostname or "").lower()
    hosts_permitidos = {
        "youtube.com", "www.youtube.com", "m.youtube.com",
        "music.youtube.com", "youtu.be", "www.youtu.be",
    }
    if host not in hosts_permitidos or parsed.username or parsed.password:
        raise HTTPException(
            status_code=400,
            detail="Cole um link válido do YouTube ou youtu.be."
        )
    return url.strip()

@app.get("/health")
async def health():
    return {"status": "ok", "service": "ThDownload"}

@app.post("/info")
async def obter_info_video(dados: InfoRequest):
    url = validar_link_youtube(dados.url)
    endpoint = "https://www.youtube.com/oembed?" + urllib.parse.urlencode({
        "url": url,
        "format": "json",
    })
    request = urllib.request.Request(
        endpoint, headers={"User-Agent": "ThDownload/1.0"}, method="GET"
    )

    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            if response.status != 200:
                raise HTTPException(
                    status_code=400,
                    detail="O YouTube não disponibilizou informações para esse link."
                )
            info = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            raise HTTPException(
                status_code=400,
                detail="Vídeo indisponível, privado ou link não reconhecido pelo YouTube."
            )
        raise HTTPException(
            status_code=502,
            detail="Não foi possível consultar as informações no YouTube agora."
        )
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        raise HTTPException(
            status_code=502,
            detail="Falha ao consultar o YouTube. Tente novamente."
        )

    return {
        "titulo": info.get("title", "Vídeo do YouTube"),
        "thumbnail": info.get("thumbnail_url", ""),
        "canal": info.get("author_name", ""),
        "duracao": "",
        "provedor": info.get("provider_name", "YouTube"),
        "url": url,
        "mensagem": (
            "Informações carregadas. A conversão/transferência do conteúdo "
            "depende das opções de download autorizadas para esse conteúdo."
        ),
    }

@app.post("/iniciar-conversao")
async def iniciar_conversao():
    raise HTTPException(
        status_code=501,
        detail=(
            "A análise do link está disponível. A conversão de conteúdo do "
            "YouTube não está habilitada. Uma próxima etapa pode adicionar "
            "conversão de arquivos enviados pelo próprio usuário."
        ),
    )

# Mantém a publicação de arquivos estáticos, caso estejam na pasta do servidor.
app.mount("/", StaticFiles(directory=".", html=True), name="site")
