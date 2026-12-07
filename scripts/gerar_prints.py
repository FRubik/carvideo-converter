#!/usr/bin/env python3
"""Refaz os prints do README a partir da janela de verdade.

    python scripts/gerar_prints.py

Abre a interface sem tela (offscreen), com vídeos sintéticos gerados pelo
ffmpeg numa pasta temporária (nunca vídeos de quem roda), põe a fila no meio
de uma conversão e salva em assets/prints/. Rode de novo quando a interface
mudar.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import carvideo_converter as cv  # noqa: E402

SAIDA = RAIZ / "assets" / "prints"

# (nome, segundos de vídeo, estado na fila, fração, texto embaixo do nome)
FILA = [
    ("Show no parque.mp4", 12, "ok", 1.0, "pronto (so remuxado)"),
    ("Viagem para a praia.mkv", 8, "ok", 1.0, "pronto"),
    ("Desenho para as crianças.mkv", 20, "andamento", 0.62, "convertendo"),
    ("Filme de domingo.avi", 30, "fila", 0.0, "converter: codec hevc, 1920x1080"),
]


def gerar_clipe(destino: Path, segundos: int) -> None:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
            "-t", str(segundos), "-c:v", "libx264", "-preset", "ultrafast",
            str(destino),
        ],
        check=True,
    )  # fmt: skip


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="carvideo-exemplo-") as tmp:
        pasta = Path(tmp)
        arquivos = []
        for nome, segundos, *_ in FILA:
            gerar_clipe(pasta / nome, segundos)
            arquivos.append(pasta / nome)

        app, janela = cv._montar_gui(arquivos)
        janela.aguardar_analise()
        # caminho fixo e genérico: o print não muda a cada geração nem mostra o usuário
        janela.pasta_saida = Path("~/Vídeos/carro")
        janela.atualizar_rotulo_saida()

        # o estado que a janela teria no meio da fila, pelos mesmos métodos que a conversão usa
        estados = {"ok": 2, "andamento": 1, "fila": 0}
        for i, (_, _, estado, fracao, texto) in enumerate(FILA):
            janela.marcar(i, estado=estados[estado], fracao=fracao, texto=texto)
        janela.ordem, janela.posicao, janela.fracao_atual = [0, 1, 2, 3], 2, 0.62
        janela.pesos = {i: float(segundos) for i, (_, segundos, *_) in enumerate(FILA)}
        janela.plano.setText("Plano: 1 ja no padrao (so remux), 3 para converter (01:58 de video)")
        janela.barra_geral.setVisible(True)
        janela.barra_geral.setValue(int(janela.fracao_da_fila() * 100))
        janela.tempo.setVisible(True)
        janela.tempo.setText(
            f"Arquivo 3 de 4     decorrido {cv.formatar_tempo(194)}     restante ~{cv.formatar_tempo(241)}"
        )
        janela.b_converter.setText("Cancelar")
        janela.combo.setEnabled(False)

        janela.show()
        app.processEvents()
        destino = SAIDA / "janela.png"
        janela.grab().save(str(destino))
        print(f"salvo: {destino.relative_to(RAIZ)}")
        janela.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
