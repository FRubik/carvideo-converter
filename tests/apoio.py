"""Peças comuns aos testes: vídeos sintéticos e um Video montado à mão."""

import json
import shutil
import subprocess
from pathlib import Path

import carvideo_converter as cv

TEM_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
TEM_MEDIAINFO = bool(shutil.which("mediainfo"))


def video(**campos) -> cv.Video:
    """Um Video que já está no formato do carro; os testes mudam só o campo que importa."""
    base = dict(
        caminho=Path("entrada.mp4"),
        largura=1280,
        altura=720,
        fps=30.0,
        duracao=600.0,
        codec="h264",
        profile="High",
        codec_audio="aac",
        b_frames=1,
        audio_kbps=160,
        refs=3,
        video_kbps=2000,
    )
    base.update(campos)
    return cv.Video(**base)


def gerar_video(
    destino: Path,
    largura: int = 1920,
    altura: int = 1080,
    fps: int = 60,
    segundos: float = 2,
    bframes: int = 3,
    refs: int = 4,
) -> Path:
    """Vídeo sintético (testsrc2 + seno) com o que o carro recusa: b-frames=3, refs=4."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size={largura}x{altura}:rate={fps}",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
            "-t", str(segundos),
            "-c:v", "libx264", "-preset", "veryfast",
            "-bf", str(bframes), "-refs", str(refs), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "256k",
            str(destino),
        ],
        check=True,
    )  # fmt: skip
    return destino


def sondar(caminho: Path) -> dict:
    """Os streams do arquivo, como o ffprobe os vê."""
    saida = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(caminho)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    dados = json.loads(saida)
    return {
        "video": next(s for s in dados["streams"] if s["codec_type"] == "video"),
        "audio": next((s for s in dados["streams"] if s["codec_type"] == "audio"), None),
        "formato": dados["format"],
    }
