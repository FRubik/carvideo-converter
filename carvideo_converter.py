#!/usr/bin/env python3
"""
CarVideo Converter — converte vídeos para o multimídia do carro.

A receita foi validada num KX3 KC3200; deve servir para MP5 semelhantes.

Uso:
    carvideo-converter                                   # abre a interface
    carvideo-converter video.mkv                         # interface com a fila pronta
    carvideo-converter --cli video.mkv                   # converte pelo terminal
    carvideo-converter --cli --preset 1080p video.mkv    # escolhendo o preset
    carvideo-converter ~/Videos/pasta/                   # interface com a pasta na fila
    carvideo-converter --cli ~/Videos/pasta/             # a pasta inteira (sem subpastas)

Antes de converter, tudo e' analisado: o plano mostra quais videos ja estao
no padrao do carro (so remux, segundos) e por que os outros serao convertidos.
Os remux vao primeiro.

Os presets estão em PRESETS; o resto da receita (profile, b-frames, refs)
é o que foi validado no carro e não deve mudar sem um novo teste lá.
"""

import re
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

__version__ = "1.0.0"

# ---------------------------------------------------------------------------
# A RECEITA
# ---------------------------------------------------------------------------
# Testado no carro com clipes de 40s cortados do video que NAO tocava:
#   A 1080p Main  -> tocou      D 1080p High -> tocou
#   B  720p High  -> tocou      E bitstream original, sem reencode -> NAO tocou
#   C  720p Main  -> tocou
#   F bitstream original + audio 160k -> NAO tocou (inocenta o audio)
# Ou seja: nem 1080p, nem profile High, nem o audio incomodam o aparelho. O que
# derruba esta no bitstream de video da origem, e some quando reencodamos.
# Duas diferencas sobraram sem separacao possivel, porque o VAAPI produz as
# duas juntas e ignora -bf: o reprovado tem b-frames=2 e refs=4; todos os
# aprovados tem b-frames<=1 e refs<=3. Por isso ja_conforme barra os dois.
#
# A tela do aparelho tem 9" e 1280x800, entao 720p ja preenche a largura toda:
# um 1080p seria reduzido pelo proprio MP5 na hora de exibir, custando arquivo
# maior e mais trabalho para o decoder sem nenhum ganho visivel. Por isso o
# preset padrao e' 720p, e o 1080p fica disponivel para quem quiser o arquivo
# igual a origem.
#
# Os bitrates nunca sobem acima de 5500, que foi o teto dos clipes aprovados:
# bitrate alto e' um jeito conhecido de sufocar decoder de MP5 barato. Descer
# e' seguro - o que trava esses aparelhos e' excesso de dados, nao falta.
#
# E descer bastante nao custa nada visivel: a tela de 9" e' um painel barato,
# visto a quase um metro, num carro em movimento. Um 720p a 2500 kbps ja e'
# mais do que ela consegue mostrar; os 4000-5500 de antes so faziam o arquivo
# pesar o dobro. Pelo mesmo motivo o remux (ver esta_conforme) so vale quando
# a origem ja esta perto do teto do preset - copiar um 720p de 5500 kbps sem
# tocar nele entregava um arquivo 2x maior do que o proprio conversor faria.

# O .desktop instalado tem este nome; a janela precisa se identificar com
# ele para o KDE ligar uma coisa na outra (ver _iniciar_gui).
NOME_DESKTOP = "carvideo-converter"
ICONE_ARQUIVO = Path(__file__).resolve().parent / "carvideo-converter.svg"

PROFILE = "high"
LEVEL = "40"
FPS_MAX = 30
BFRAMES_MAX = 1  # o arquivo reprovado tinha 2; nao arriscamos
REFS_MAX = 3  # aprovados tem 1, 2 e 3; o reprovado tem 4


@dataclass(frozen=True)
class Preset:
    chave: str  # usado na linha de comando
    nome: str  # mostrado na interface
    largura: int
    altura: int
    bitrate: int  # kbps


PRESETS = [
    Preset("720p", 'HD 720p - recomendado para a tela de 9"', 1280, 720, 2500),
    Preset("1080p", "Full HD 1080p - arquivo maior, sem ganho na tela", 1920, 1080, 4000),
    Preset("480p", "480p - economico, cabe muito mais no pendrive", 854, 480, 1000),
]
PRESET_PADRAO = PRESETS[0]

AUDIO_BITRATE = 160  # kbps
AUDIO_SAMPLERATE = 48000
AUDIO_CANAIS = 2

# FAT32 nao aceita arquivo de 4 GiB ou mais. Deixamos margem de seguranca.
LIMITE_FAT32_MB = 3900
BITRATE_MINIMO = 1200  # kbps; abaixo disso avisamos que a qualidade cai
FOLGA_REENCODE = 1.15  # recodificar por cima de video comprimido custa um pouco
# ate esta margem acima do teto ainda so remuxamos: o ganho de reencodar
# seria pequeno e custaria qualidade
FOLGA_REMUX = 1.25

EXTENSOES = (
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".mpg",
    ".mpeg",
    ".ts",
    ".3gp",
)

# ---------------------------------------------------------------------------


def _rodar(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def tem_vaapi() -> bool:
    """Codificar na GPU e' muito mais rapido; cai para a CPU se nao der."""
    if not Path("/dev/dri/renderD128").exists():
        return False
    try:
        _rodar(["ffmpeg", "-hide_banner", "-encoders"])
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False
    return "h264_vaapi" in _rodar(["ffmpeg", "-hide_banner", "-encoders"])


def pasta_videos_padrao() -> Path:
    """Pasta de saida sugerida.

    O nome da pasta de videos e' traduzido: num sistema em pt_BR ela e'
    ~/Videos com acento. Cravar "Videos" criava uma pasta nova e duplicada,
    entao perguntamos ao proprio sistema qual e' a dele.
    """
    try:
        saida = _rodar(["xdg-user-dir", "VIDEOS"]).strip()
        if saida and Path(saida) != Path.home():
            return Path(saida) / "carro"
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        pass
    return Path.home() / "Videos" / "carro"


def formatar_tempo(segundos: float) -> str:
    segundos = max(int(segundos), 0)
    h, resto = divmod(segundos, 3600)
    m, s = divmod(resto, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def plural(n: int, singular: str, muitos: str) -> str:
    return f"{n} {singular if n == 1 else muitos}"


def _contar_refs(caminho: Path) -> int | None:
    """Numero de reference frames do H.264.

    O ffprobe desta versao nao expoe max_num_ref_frames, entao usamos o
    mediainfo. Se ele nao estiver instalado devolvemos None, e ja_conforme
    trata isso como "nao sei" -> reencoda.
    """
    try:
        saida = _rodar(
            [
                "mediainfo",
                "--Inform=Video;%Format_Settings_RefFrames%",
                str(caminho),
            ]
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None
    return int(saida) if saida.isdigit() else None


@dataclass
class Video:
    caminho: Path
    largura: int
    altura: int
    fps: float
    duracao: float
    codec: str
    profile: str
    codec_audio: str
    b_frames: int
    audio_kbps: int
    refs: int | None  # None = nao foi possivel medir
    video_kbps: int  # 0 = nao foi possivel medir

    def tamanho_remux_mb(self) -> float:
        """Quanto o arquivo pesaria so remuxado: os streams copiados como estao."""
        return (self.video_kbps + self.audio_kbps) * self.duracao / 8 / 1024

    def esta_conforme(self, preset: Preset) -> bool:
        """Ja esta no formato do carro: da para so remuxar, sem reencodar.

        A regra mora em motivos_reencode, que diz tambem O QUE falta - e' o
        que a analise mostra na fila antes da conversao comecar.

        Cuidado ao afrouxar isto. O video de not_supported/ passa em resolucao,
        profile, codec e audio - e mesmo assim nao toca. Sao b_frames e refs
        que o barram aqui, entao os dois precisam continuar na checagem.

        Sem refs medido (mediainfo ausente) devolvemos False de proposito:
        reencodar a toa custa tempo, entregar um arquivo que nao toca custa
        uma viagem ate o carro.

        Bitrate tambem conta: um arquivo que toca mas pesa o dobro do que o
        conversor produziria nao esta "pronto", so esta gastando pendrive. O
        teto e' o da resolucao em que o video vai ficar (ver teto_bitrate), e
        a FOLGA_REMUX evita reencodar por uma diferenca que nao compensa.

        E o tamanho final tambem: o remux copia o stream como esta, entao um
        filme longo dentro do bitrate ainda pode passar dos 4 GiB que o FAT32
        aceita. So o reencode sabe encolher (ver calcular_bitrate), entao
        arquivo que nao cabe vai para la.
        """
        return not self.motivos_reencode(preset)

    def motivos_reencode(self, preset: Preset) -> list[str]:
        """Por que este video nao pode ser so remuxado; vazio = ja esta no padrao."""
        motivos = []
        if self.codec != "h264":
            motivos.append(f"codec {self.codec or '?'}")
        if self.largura > preset.largura or self.altura > preset.altura:
            motivos.append(f"{self.largura}x{self.altura}")
        teto = teto_bitrate(self, preset)
        if self.video_kbps <= 0:
            motivos.append("bitrate desconhecido")
        elif self.video_kbps > teto * FOLGA_REMUX:
            motivos.append(f"{self.video_kbps} kbps (teto {teto})")
        if self.tamanho_remux_mb() > LIMITE_FAT32_MB:
            motivos.append("passaria de 4 GB")
        if self.profile.lower().replace("constrained ", "") not in ("baseline", "main", "high"):
            motivos.append(f"profile {self.profile or '?'}")
        if self.codec_audio != "aac":
            motivos.append(f"audio {self.codec_audio}" if self.codec_audio else "sem audio")
        if self.fps > FPS_MAX + 0.5:
            motivos.append(f"{self.fps:.0f} fps")
        if self.b_frames > BFRAMES_MAX:
            motivos.append(f"b-frames {self.b_frames}")
        if self.audio_kbps > AUDIO_BITRATE + 40:
            motivos.append(f"audio {self.audio_kbps} kbps")
        if self.refs is None:
            motivos.append("refs desconhecido")
        elif self.refs > REFS_MAX:
            motivos.append(f"refs {self.refs}")
        return motivos


def inspecionar(caminho: Path) -> Video:
    try:
        saida = _rodar(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,r_frame_rate,codec_name,profile,has_b_frames,bit_rate",
                "-show_entries",
                "format=duration,size",
                "-of",
                "default=nw=1",
                str(caminho),
            ]
        )
    except subprocess.CalledProcessError:
        raise ValueError("nao consegui ler o arquivo (corrompido ou nao e video)") from None
    campos = dict(linha.split("=", 1) for linha in saida.strip().splitlines() if "=" in linha)
    if not campos.get("width") or not campos.get("codec_name"):
        raise ValueError("o arquivo nao tem stream de video")
    num, _, den = campos.get("r_frame_rate", "0/1").partition("/")
    fps = float(num) / float(den) if float(den or 0) else 0.0

    audio = _rodar(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name,bit_rate",
            "-of",
            "csv=p=0",
            str(caminho),
        ]
    ).strip()
    codec_audio, _, audio_bps = audio.splitlines()[0].partition(",") if audio else ("", "", "")

    duracao = float(campos.get("duration", 0) or 0)
    audio_kbps = int(audio_bps) // 1000 if audio_bps.isdigit() else 0

    # bit_rate do stream costuma vir, mas alguns containers (MKV, TS) o omitem;
    # nesse caso estimamos pelo tamanho do arquivo menos o audio.
    video_kbps = int(campos["bit_rate"]) // 1000 if campos.get("bit_rate", "").isdigit() else 0
    if not video_kbps and duracao > 0 and campos.get("size", "").isdigit():
        total = int(campos["size"]) * 8 / duracao / 1000
        video_kbps = max(int(total - audio_kbps), 0)

    return Video(
        caminho=caminho,
        largura=int(campos.get("width", 0)),
        altura=int(campos.get("height", 0)),
        fps=fps,
        duracao=duracao,
        codec=campos.get("codec_name", ""),
        profile=campos.get("profile", ""),
        codec_audio=codec_audio,
        b_frames=int(campos.get("has_b_frames", 0) or 0),
        refs=_contar_refs(caminho),
        audio_kbps=audio_kbps,
        video_kbps=video_kbps,
    )


def listar_videos(caminhos: list[Path]) -> list[Path]:
    """Abre as pastas: entram os videos do primeiro nivel, em ordem de nome.

    Sem recursao de proposito - uma pasta "convertidos/" dentro da origem
    seria convertida de novo. Arquivos passados um a um entram como vieram,
    para quem chamou poder avisar dos que nao existem.
    """
    saida = []
    for caminho in caminhos:
        if caminho.is_dir():
            saida += sorted(
                (p for p in caminho.iterdir() if p.is_file() and p.suffix.lower() in EXTENSOES),
                key=lambda p: p.name.casefold(),
            )
        else:
            saida.append(caminho)
    return saida


def descrever(v: Video, preset: Preset) -> str:
    """O que a conversao vai fazer com o video, numa linha para a fila."""
    motivos = v.motivos_reencode(preset)
    if not motivos:
        return "ja no padrao: so remux"
    return "converter: " + ", ".join(motivos)


def ordem_de_conversao(videos: list[Video], preset: Preset) -> list[int]:
    """Indices na ordem de conversao: primeiro os que so remuxam.

    O remux leva segundos; deixa-los no fim faria quem quer levar alguns
    videos ja para o carro esperar a fila de reencodes inteira.
    """
    prontos = [i for i, v in enumerate(videos) if v.esta_conforme(preset)]
    return prontos + [i for i, v in enumerate(videos) if not v.esta_conforme(preset)]


def resumir_plano(videos: list[Video], preset: Preset, erros: int = 0) -> str:
    remux = [v for v in videos if v.esta_conforme(preset)]
    reencode = [v for v in videos if not v.esta_conforme(preset)]
    partes = [
        plural(len(remux), "ja no padrao (so remux)", "ja no padrao (so remux)"),
        plural(len(reencode), "para converter", "para converter"),
    ]
    if reencode:
        partes[-1] += f" ({formatar_tempo(sum(v.duracao for v in reencode))} de video)"
    if erros:
        partes.append(plural(erros, "ilegivel", "ilegiveis"))
    return ", ".join(partes)


def calcular_escala(v: Video, preset: Preset) -> tuple[int, int] | None:
    """Reduz para caber na resolucao do preset. Nunca aumenta."""
    if v.largura <= preset.largura and v.altura <= preset.altura:
        return None
    fator = min(preset.largura / v.largura, preset.altura / v.altura)
    # dimensoes precisam ser pares para yuv420p
    return (int(v.largura * fator) // 2 * 2, int(v.altura * fator) // 2 * 2)


def teto_bitrate(v: Video, preset: Preset) -> int:
    """Teto de bitrate para ESTE video: o do preset ou o da faixa de resolucao
    em que a saida vai ficar, o que for menor.

    O preset diz ate onde reduzir, nao quanto gastar. Como nunca ampliamos,
    um 480p no preset 720p continua 480p - e 480p nao precisa dos 2500 kbps
    do 720p. Sem isto, um 480p de 3000 kbps passava no bypass (esta abaixo
    do teto do 720p) e saia inchado no pendrive; com isto ele cai na faixa
    dos 1000 kbps do 480p, tanto no bypass quanto no reencode.
    """
    escala = calcular_escala(v, preset)
    largura, altura = escala if escala else (v.largura, v.altura)
    for faixa in sorted(PRESETS, key=lambda pr: pr.largura * pr.altura):
        if largura <= faixa.largura and altura <= faixa.altura:
            return min(preset.bitrate, faixa.bitrate)
    return preset.bitrate


def calcular_bitrate(v: Video, preset: Preset) -> tuple[int, str | None]:
    """Escolhe o bitrate de saida.

    O teto (ver teto_bitrate) e' um TETO, nunca uma meta. Gastar mais bits que a
    origem nao recupera detalhe que ela ja nao tem - so incha o arquivo, que
    foi como um 1080p de 800 MB virava um 720p de 1,1 GB. Entao limitamos ao
    bitrate da origem reduzido na mesma proporcao em que os pixels caem, com
    uma folga para a perda de recodificar por cima de video ja comprimido.
    """
    alvo, aviso = teto_bitrate(v, preset), None

    if v.video_kbps > 0 and v.largura and v.altura:
        escala = calcular_escala(v, preset)
        pixels_saida = escala[0] * escala[1] if escala else v.largura * v.altura
        proporcao = pixels_saida / (v.largura * v.altura)
        # a folga cobre a perda de recodificar sobre video ja comprimido, mas o
        # min garante que nunca gastamos mais bits que a origem - reencodar nao
        # inventa detalhe, e era isso que inchava o arquivo
        teto = min(int(v.video_kbps * proporcao * FOLGA_REENCODE), v.video_kbps)
        teto = max(teto, 300)
        if teto < alvo:
            alvo = teto
            aviso = (
                f"Bitrate limitado a {alvo} kbps: a origem tem {v.video_kbps} "
                f"kbps e subir acima disso so aumentaria o arquivo."
            )

    if v.duracao <= 0:
        return alvo, aviso
    tamanho_mb = (alvo + AUDIO_BITRATE) * v.duracao / 8 / 1024
    if tamanho_mb <= LIMITE_FAT32_MB:
        return alvo, aviso

    novo = int(LIMITE_FAT32_MB * 8 * 1024 / v.duracao) - AUDIO_BITRATE
    if novo >= alvo:
        return alvo, aviso
    if novo < BITRATE_MINIMO:
        return max(novo, 300), (
            f"Video muito longo: para caber nos {LIMITE_FAT32_MB} MB do FAT32 o "
            f"bitrate cai para {novo} kbps e a qualidade vai sofrer bastante."
        )
    return novo, (
        f"Bitrate reduzido de {alvo} para {novo} kbps para o arquivo caber no limite de 4 GB do FAT32."
    )


def nome_para_fat32(nome: str) -> str:
    """FAT32 rejeita alguns caracteres, e o MP5 costuma se perder com acentos."""
    nome = unicodedata.normalize("NFKD", nome)
    nome = nome.encode("ascii", "ignore").decode("ascii")
    nome = re.sub(r'[\\/:*?"<>|]', "-", nome)
    nome = re.sub(r"\s+", " ", nome).strip(" .")
    return nome[:180] or "video"


def montar_comando(v: Video, destino: Path, usar_gpu: bool, preset: Preset) -> tuple[list[str], str | None]:
    if v.esta_conforme(preset):
        return (
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(v.caminho),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-map_metadata",
                "-1",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(destino),
            ],
            None,
        )

    bitrate, aviso = calcular_bitrate(v, preset)
    escala = calcular_escala(v, preset)

    filtros = []
    if escala:
        filtros.append(f"scale={escala[0]}:{escala[1]}")

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if usar_gpu:
        cmd += ["-vaapi_device", "/dev/dri/renderD128"]
    cmd += ["-i", str(v.caminho)]
    cmd += ["-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1"]

    if usar_gpu:
        filtros += ["format=nv12", "hwupload"]
        cmd += ["-c:v", "h264_vaapi"]
    else:
        filtros.append("format=yuv420p")
        cmd += ["-c:v", "libx264", "-preset", "medium", "-bf", str(BFRAMES_MAX)]

    cmd += ["-vf", ",".join(filtros)]
    cmd += ["-profile:v", PROFILE, "-level", LEVEL]
    cmd += ["-b:v", f"{bitrate}k", "-maxrate", f"{bitrate}k", "-bufsize", f"{bitrate * 2}k"]
    if v.fps > FPS_MAX + 0.5:
        cmd += ["-r", str(FPS_MAX)]
    cmd += [
        "-c:a",
        "aac",
        "-b:a",
        f"{AUDIO_BITRATE}k",
        "-ar",
        str(AUDIO_SAMPLERATE),
        "-ac",
        str(AUDIO_CANAIS),
    ]
    cmd += ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats"]
    cmd.append(str(destino))
    return cmd, aviso


def converter(
    v: Video, destino: Path, usar_gpu: bool, preset: Preset, ao_progredir=None, deve_parar=None
) -> str | None:
    """Roda o ffmpeg. Devolve o aviso sobre bitrate, se houver."""
    cmd, aviso = montar_comando(v, destino, usar_gpu, preset)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    erro_final = []
    try:
        for linha in proc.stdout:
            if deve_parar and deve_parar():
                proc.terminate()
                proc.wait(timeout=5)
                destino.unlink(missing_ok=True)
                raise KeyboardInterrupt
            if linha.startswith("out_time_us=") and ao_progredir and v.duracao > 0:
                try:
                    segundos = int(linha.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    continue
                ao_progredir(min(segundos / v.duracao, 1.0))
    finally:
        if proc.stderr:
            erro_final = proc.stderr.read().strip().splitlines()
        proc.wait()
        # sem fechar, cada conversao deixava dois descritores abertos ate o
        # coletor de lixo passar - numa fila longa na interface isso acumula
        for pipe in (proc.stdout, proc.stderr):
            if pipe:
                pipe.close()

    if proc.returncode != 0:
        # sem isto o ffmpeg deixa na pasta de saida um arquivo vazio ou pela
        # metade, que parece um video pronto ate a hora de tocar no carro
        destino.unlink(missing_ok=True)
        detalhe = erro_final[-1] if erro_final else f"codigo {proc.returncode}"
        raise RuntimeError(detalhe)
    return aviso


# ---------------------------------------------------------------------------
# Interface
# ---------------------------------------------------------------------------


def _iniciar_gui(iniciais: list[Path] | None = None) -> int:
    app, janela = _montar_gui(iniciais)
    janela.show()
    return app.exec()


def _montar_gui(iniciais: list[Path] | None = None):
    """Cria o QApplication e a janela, sem entrar no loop de eventos.

    Separado do _iniciar_gui para os testes e o scripts/gerar_prints.py
    poderem montar a janela de verdade sem ficar presos no app.exec().
    """
    from PyQt6.QtCore import QRect, Qt, QThread, QTimer, QUrl, pyqtSignal
    from PyQt6.QtGui import QColor, QDesktopServices, QIcon
    from PyQt6.QtWidgets import (
        QApplication,
        QComboBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QStyle,
        QStyledItemDelegate,
        QStyleOptionProgressBar,
        QStyleOptionViewItem,
        QVBoxLayout,
        QWidget,
    )

    FILA, ANDAMENTO, OK, ERRO = range(4)
    COR_ESTADO = {OK: "#3a9d5d", ERRO: "#d04437"}
    # quanto um remux pesa na barra e na estimativa de tempo, perto de um
    # reencode do mesmo video: copiar o stream e' dezenas de vezes mais rapido
    PESO_REMUX = 0.03

    class LinhaDaFila(QStyledItemDelegate):
        """Desenha cada video em duas linhas: nome em cima, estado embaixo.

        A barra do arquivo ocupa sempre o mesmo retangulo dentro da linha,
        entao as barras de todos os videos da fila ficam alinhadas entre si.
        """

        ALTURA = 48
        MARGEM = 8
        COLUNA_PCT = 42

        def sizeHint(self, opcao, indice):
            tamanho = super().sizeHint(opcao, indice)
            tamanho.setHeight(self.ALTURA)
            return tamanho

        def paint(self, pintor, opcao, indice):
            dados = indice.data(Qt.ItemDataRole.UserRole)
            if not isinstance(dados, dict):
                super().paint(pintor, opcao, indice)
                return

            estilo = opcao.widget.style() if opcao.widget else QApplication.style()
            fundo = QStyleOptionViewItem(opcao)
            self.initStyleOption(fundo, indice)
            fundo.text = ""
            estilo.drawControl(QStyle.ControlElement.CE_ItemViewItem, fundo, pintor, opcao.widget)

            area = opcao.rect.adjusted(self.MARGEM, 4, -self.MARGEM, -4)
            meio = area.height() // 2
            alto = QRect(area.x(), area.y(), area.width(), meio)
            baixo = QRect(area.x(), area.y() + meio, area.width(), area.height() - meio)

            selecionado = bool(opcao.state & QStyle.StateFlag.State_Selected)
            cor_normal = (
                opcao.palette.highlightedText().color() if selecionado else opcao.palette.text().color()
            )

            pintor.save()
            pintor.setPen(cor_normal)
            pintor.drawText(
                alto,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                opcao.fontMetrics.elidedText(dados["nome"], Qt.TextElideMode.ElideMiddle, alto.width()),
            )
            pintor.restore()

            if dados["estado"] == ANDAMENTO:
                pct = int(dados["fracao"] * 100)
                # a porcentagem fica numa coluna propria em vez de dentro da
                # barra: o texto que o estilo desenha por cima do preenchimento
                # sai cortado, e assim todos os numeros ficam alinhados
                caixa_pct = QRect(baixo.right() - self.COLUNA_PCT, baixo.y(), self.COLUNA_PCT, baixo.height())
                barra = QStyleOptionProgressBar()
                barra.palette = opcao.palette
                barra.fontMetrics = opcao.fontMetrics
                barra.direction = opcao.direction
                barra.rect = QRect(
                    baixo.x(), baixo.y() + 3, baixo.width() - self.COLUNA_PCT - 6, baixo.height() - 6
                )
                barra.minimum = 0
                barra.maximum = 100
                barra.progress = pct
                barra.textVisible = False
                # State_Horizontal e' obrigatorio: sem ele o estilo desenha a
                # barra como vertical, enchendo de baixo para cima na altura
                # toda, e o preenchimento nao tem relacao com a porcentagem
                barra.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Horizontal
                estilo.drawControl(QStyle.ControlElement.CE_ProgressBar, barra, pintor)

                pintor.save()
                pintor.setPen(cor_normal)
                fonte = pintor.font()
                fonte.setPointSizeF(max(fonte.pointSizeF() - 1, 7.0))
                pintor.setFont(fonte)
                pintor.drawText(
                    caixa_pct,
                    int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                    f"{pct}%",
                )
                pintor.restore()
                return

            pintor.save()
            cor = COR_ESTADO.get(dados["estado"])
            pintor.setPen(cor_normal if selecionado or cor is None else QColor(cor))
            fonte = pintor.font()
            fonte.setPointSizeF(max(fonte.pointSizeF() - 1, 7.0))
            pintor.setFont(fonte)
            pintor.drawText(
                baixo,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                pintor.fontMetrics().elidedText(dados["texto"], Qt.TextElideMode.ElideRight, baixo.width()),
            )
            pintor.restore()

    class Analisador(QThread):
        """Sonda os videos fora da thread da janela: numa pasta de 60 arquivos
        sao uns 8 s de ffprobe e mediainfo, que travariam a interface."""

        analisado = pyqtSignal(str, object, str)  # caminho, Video ou None, erro

        def __init__(self, caminhos: list[Path]):
            super().__init__()
            self.caminhos = caminhos
            self._cancelado = False

        def cancelar(self):
            self._cancelado = True

        def run(self):
            for caminho in self.caminhos:
                if self._cancelado:
                    return
                try:
                    self.analisado.emit(str(caminho), inspecionar(caminho), "")
                except Exception as e:
                    self.analisado.emit(str(caminho), None, str(e) or type(e).__name__)

    class Conversao(QThread):
        progresso = pyqtSignal(int, float)
        concluido = pyqtSignal(int, bool, str)
        terminou = pyqtSignal()

        def __init__(self, fila: list[tuple[int, Video]], pasta_saida: Path, usar_gpu: bool, preset: Preset):
            """fila: (indice na lista, video ja analisado), na ordem de conversao."""
            super().__init__()
            self.fila = fila
            self.pasta_saida = pasta_saida
            self.usar_gpu = usar_gpu
            self.preset = preset
            self._cancelado = False

        def cancelar(self):
            self._cancelado = True

        def run(self):
            for i, v in self.fila:
                if self._cancelado:
                    break
                caminho = v.caminho
                try:
                    destino = self.pasta_saida / (nome_para_fat32(caminho.stem) + ".mp4")
                    if destino.resolve() == caminho.resolve():
                        destino = destino.with_name(destino.stem + "_carro.mp4")
                    conforme = v.esta_conforme(self.preset)
                    aviso = converter(
                        v,
                        destino,
                        self.usar_gpu,
                        self.preset,
                        ao_progredir=lambda p, i=i: self.progresso.emit(i, p),
                        deve_parar=lambda: self._cancelado,
                    )
                    msg = "pronto (so remuxado)" if conforme else "pronto"
                    if aviso:
                        msg += f" - {aviso}"
                    self.concluido.emit(i, True, msg)
                except KeyboardInterrupt:
                    break
                except Exception as e:
                    self.concluido.emit(i, False, str(e))
            self.terminou.emit()

    class Janela(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("CarVideo Converter")
            self.resize(620, 460)
            self.setAcceptDrops(True)

            self.arquivos: list[Path] = []
            # resultado da analise, na mesma posicao de self.arquivos:
            # o Video, ou None com o erro em self.erros ("" = ainda analisando)
            self.videos: list[Video | None] = []
            self.erros: list[str] = []
            self.analisadores: list[Analisador] = []
            self.pasta_saida = pasta_videos_padrao()
            self.usar_gpu = tem_vaapi()
            self.tarefa: Conversao | None = None

            self.lista = QListWidget()
            self.lista.setItemDelegate(LinhaDaFila(self.lista))
            self.lista.setUniformItemSizes(True)
            self.combo = QComboBox()
            for pr in PRESETS:
                self.combo.addItem(pr.nome, pr)
            self.combo.setCurrentIndex(PRESETS.index(PRESET_PADRAO))
            self.combo.currentIndexChanged.connect(self.ao_trocar_preset)
            self.rotulo_saida = QLabel()
            self.rotulo_saida.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.rotulo_saida.setWordWrap(True)
            self.barra_geral = QProgressBar()
            self.barra_geral.setFormat("Fila: %p%")
            self.barra_geral.setVisible(False)
            self.tempo = QLabel()
            self.tempo.setVisible(False)
            self.status = QLabel()
            self.plano = QLabel()
            self.plano.setWordWrap(True)

            self.cronometro = QTimer(self)
            self.cronometro.setInterval(1000)
            self.cronometro.timeout.connect(self.atualizar_tempo)
            self.inicio: float | None = None
            # a conversao segue self.ordem (indices da lista, remux primeiro);
            # self.posicao e' onde ela esta nessa ordem
            self.ordem: list[int] = []
            self.pesos: dict[int, float] = {}
            self.posicao = 0
            self.fracao_atual = 0.0
            self.total_ok = 0
            self.total_falhas = 0
            self.cancelado = False

            b_add = QPushButton("Adicionar videos...")
            b_add.clicked.connect(self.escolher_arquivos)
            b_add_pasta = QPushButton("Adicionar pasta...")
            b_add_pasta.clicked.connect(self.escolher_pasta_origem)
            b_limpar = QPushButton("Limpar")
            b_limpar.clicked.connect(self.limpar)
            b_pasta = QPushButton("Pasta de saida...")
            b_pasta.clicked.connect(self.escolher_pasta)
            b_abrir = QPushButton("Abrir pasta")
            b_abrir.clicked.connect(self.abrir_pasta)
            self.b_converter = QPushButton("Converter")
            self.b_converter.clicked.connect(self.alternar)

            topo = QHBoxLayout()
            for b in (b_add, b_add_pasta, b_limpar, b_pasta, b_abrir):
                topo.addWidget(b)
            topo.addStretch()

            layout = QVBoxLayout()
            linha_preset = QHBoxLayout()
            linha_preset.addWidget(QLabel("Qualidade:"))
            linha_preset.addWidget(self.combo, 1)

            layout.addLayout(topo)
            layout.addLayout(linha_preset)
            layout.addWidget(QLabel("Arraste videos ou pastas para a lista:"))
            layout.addWidget(self.lista, 1)
            layout.addWidget(self.plano)
            layout.addWidget(self.rotulo_saida)
            layout.addWidget(self.barra_geral)
            layout.addWidget(self.tempo)
            layout.addWidget(self.status)
            layout.addWidget(self.b_converter)

            central = QWidget()
            central.setLayout(layout)
            self.setCentralWidget(central)
            self.atualizar_rotulo_saida()
            self.atualizar_status()

        @property
        def preset(self) -> Preset:
            return self.combo.currentData()

        def atualizar_status(self):
            pr = self.preset
            self.status.setText(
                f"Saida: {pr.largura}x{pr.altura} {PROFILE.title()}, "
                f"{pr.bitrate} kbps, AAC {AUDIO_BITRATE}k - "
                f"{'GPU (VAAPI)' if self.usar_gpu else 'CPU'}"
            )

        # -- entrada de arquivos ------------------------------------------
        def dragEnterEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()

        def dropEvent(self, e):
            caminhos = listar_videos([Path(u.toLocalFile()) for u in e.mimeData().urls()])
            self.adicionar([p for p in caminhos if p.is_file() and p.suffix.lower() in EXTENSOES])

        def escolher_pasta_origem(self):
            pasta = QFileDialog.getExistingDirectory(self, "Pasta com videos", str(Path.home()))
            if pasta:
                self.adicionar(listar_videos([Path(pasta)]))

        def escolher_arquivos(self):
            filtro = "Videos (" + " ".join(f"*{e}" for e in EXTENSOES) + ")"
            nomes, _ = QFileDialog.getOpenFileNames(self, "Escolher videos", str(Path.home()), filtro)
            self.adicionar([Path(n) for n in nomes])

        def adicionar(self, novos: list[Path]):
            """Poe na fila e manda analisar: o plano aparece antes de converter."""
            if self.convertendo():
                return
            aceitos = []
            for p in novos:
                if p not in self.arquivos and p not in aceitos:
                    aceitos.append(p)
                    self.arquivos.append(p)
                    self.videos.append(None)
                    self.erros.append("")
                    item = QListWidgetItem(self.lista)
                    item.setToolTip(str(p))
                    item.setData(
                        Qt.ItemDataRole.UserRole,
                        {"nome": p.name, "estado": FILA, "fracao": 0.0, "texto": "analisando..."},
                    )
            if aceitos:
                tarefa = Analisador(aceitos)
                tarefa.analisado.connect(self.ao_analisar)
                tarefa.finished.connect(lambda t=tarefa: self.ao_fim_da_analise(t))
                self.analisadores.append(tarefa)
                tarefa.start()
            self.atualizar_plano()

        def analisando(self) -> bool:
            return self.pendentes() > 0

        def pendentes(self) -> int:
            return sum(1 for v, e in zip(self.videos, self.erros, strict=True) if v is None and not e)

        def convertendo(self) -> bool:
            return bool(self.tarefa and self.tarefa.isRunning())

        def ao_analisar(self, caminho: str, video, erro: str):
            try:
                i = self.arquivos.index(Path(caminho))
            except ValueError:
                return  # a lista foi limpa enquanto a analise rodava
            self.videos[i], self.erros[i] = video, erro
            self.descrever_linha(i)
            self.atualizar_plano()

        def ao_fim_da_analise(self, tarefa):
            if tarefa in self.analisadores:
                self.analisadores.remove(tarefa)

        def aguardar_analise(self):
            """Espera as analises em andamento (testes e fechamento da janela)."""
            for tarefa in list(self.analisadores):
                tarefa.wait()
            QApplication.processEvents()

        def descrever_linha(self, i: int):
            v = self.videos[i]
            if v is not None:
                self.marcar(i, estado=FILA, fracao=0.0, texto=descrever(v, self.preset))
            elif self.erros[i]:
                self.marcar(i, estado=ERRO, fracao=0.0, texto=f"ilegivel: {self.erros[i]}")

        def atualizar_plano(self):
            if not self.arquivos:
                self.plano.setText("")
            elif self.analisando():
                feitos = len(self.arquivos) - self.pendentes()
                self.plano.setText(f"Analisando: {feitos} de {len(self.arquivos)}...")
            else:
                validos = [v for v in self.videos if v is not None]
                erros = len(self.videos) - len(validos)
                self.plano.setText("Plano: " + resumir_plano(validos, self.preset, erros))
            if not self.convertendo():
                self.b_converter.setEnabled(not self.analisando())
                self.b_converter.setText("Analisando..." if self.analisando() else "Converter")

        def ao_trocar_preset(self):
            """O plano depende do preset: um 1080p e' remux no 1080p e reencode no 720p."""
            self.atualizar_status()
            if self.convertendo():
                return
            for i in range(len(self.arquivos)):
                self.descrever_linha(i)
            self.atualizar_plano()

        def closeEvent(self, e):
            for tarefa in list(self.analisadores):
                tarefa.cancelar()
            self.aguardar_analise()
            super().closeEvent(e)

        def marcar(self, indice: int, **campos):
            """Atualiza o estado de uma linha; quem desenha e' LinhaDaFila."""
            item = self.lista.item(indice)
            if not item:
                return
            dados = dict(item.data(Qt.ItemDataRole.UserRole) or {})
            dados.update(campos)
            item.setData(Qt.ItemDataRole.UserRole, dados)

        def limpar(self):
            if self.convertendo():
                return
            for tarefa in self.analisadores:
                tarefa.cancelar()
            self.arquivos.clear()
            self.videos.clear()
            self.erros.clear()
            self.lista.clear()
            self.atualizar_plano()

        def escolher_pasta(self):
            pasta = QFileDialog.getExistingDirectory(self, "Pasta de saida", str(self.pasta_saida.parent))
            if pasta:
                self.pasta_saida = Path(pasta)
                self.atualizar_rotulo_saida()

        def atualizar_rotulo_saida(self):
            existe = "" if self.pasta_saida.exists() else "  (sera criada)"
            self.rotulo_saida.setText(f"Os arquivos convertidos vao para:  {self.pasta_saida}{existe}")

        def abrir_pasta(self):
            self.pasta_saida.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.pasta_saida)))

        # -- conversao ----------------------------------------------------
        def alternar(self):
            if self.tarefa and self.tarefa.isRunning():
                self.cancelado = True
                self.tarefa.cancelar()
                self.b_converter.setEnabled(False)
                self.b_converter.setText("Cancelando...")
                return

            if not self.arquivos:
                QMessageBox.information(self, "CarVideo Converter", "Adicione ao menos um video.")
                return
            if self.analisando():
                return
            validos = [(i, v) for i, v in enumerate(self.videos) if v is not None]
            if not validos:
                QMessageBox.information(self, "CarVideo Converter", "Nenhum video legivel na fila.")
                return
            try:
                self.pasta_saida.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                QMessageBox.critical(self, "CarVideo Converter", f"Nao consegui criar a pasta: {e}")
                return

            preset = self.preset
            self.ordem = [validos[k][0] for k in ordem_de_conversao([v for _, v in validos], preset)]
            self.pesos = {i: v.duracao * (PESO_REMUX if v.esta_conforme(preset) else 1.0) for i, v in validos}
            for i in range(self.lista.count()):
                self.descrever_linha(i)
            self.barra_geral.setVisible(True)
            self.barra_geral.setValue(0)
            self.tempo.setVisible(True)
            self.inicio = time.time()
            self.posicao = 0
            self.fracao_atual = 0.0
            self.total_ok = 0
            # os ilegiveis ja estao marcados na lista e contam como falha no aviso final
            self.total_falhas = len(self.arquivos) - len(validos)
            self.cancelado = False
            self.cronometro.start()
            self.atualizar_tempo()
            self.b_converter.setText("Cancelar")
            self.combo.setEnabled(False)
            fila = [(i, self.videos[i]) for i in self.ordem]
            self.tarefa = Conversao(fila, self.pasta_saida, self.usar_gpu, preset)
            self.tarefa.progresso.connect(self.ao_progredir)
            self.tarefa.concluido.connect(self.ao_concluir)
            self.tarefa.terminou.connect(self.ao_terminar)
            self.tarefa.start()

        def ao_progredir(self, indice: int, fracao: float):
            self.posicao = self.ordem.index(indice)
            self.fracao_atual = fracao
            self.marcar(indice, estado=ANDAMENTO, fracao=fracao, texto="convertendo")
            self.barra_geral.setValue(int(self.fracao_da_fila() * 100))
            self.atualizar_tempo()

        def fracao_da_fila(self) -> float:
            """Quanto da fila inteira ja foi feito, pesado pela duracao.

            Um clipe de 30s e um filme de duas horas nao valem a mesma coisa,
            entao contar arquivos prontos daria uma barra que empaca. E o
            remux pesa PESO_REMUX: sem isso os remux do comeco da fila
            encheriam a barra em segundos e a estimativa de tempo despencaria.
            So caimos na contagem por arquivo quando nenhuma duracao foi
            descoberta.
            """
            if not self.ordem:
                return 0.0
            total = sum(self.pesos.get(i, 0.0) for i in self.ordem)
            if total <= 0:
                return min((self.posicao + self.fracao_atual) / len(self.ordem), 1.0)
            feito = sum(self.pesos.get(i, 0.0) for i in self.ordem[: self.posicao])
            if self.posicao < len(self.ordem):
                feito += self.fracao_atual * self.pesos.get(self.ordem[self.posicao], 0.0)
            return min(feito / total, 1.0)

        def atualizar_tempo(self):
            """Estima pelo total de video ja processado, nao pelo arquivo atual.

            Assim a conta continua valendo quando a fila mistura um clipe curto
            com um filme de duas horas.
            """
            if self.inicio is None:
                return
            decorrido = time.time() - self.inicio
            partes = [
                f"Arquivo {min(self.posicao + 1, len(self.ordem))} de {len(self.ordem)}",
                f"decorrido {formatar_tempo(decorrido)}",
            ]
            fracao = self.fracao_da_fila()
            # so estimamos depois de alguns segundos: no comeco a medida
            # oscila demais e mostrar "restante 4:31:00" assusta a toa
            if fracao > 0.002 and decorrido > 3:
                restante = decorrido * (1 - fracao) / fracao
                partes.append(f"restante ~{formatar_tempo(restante)}")
            self.tempo.setText("     ".join(partes))

        def ao_concluir(self, indice: int, ok: bool, msg: str):
            if ok:
                self.total_ok += 1
            else:
                self.total_falhas += 1
            self.marcar(
                indice,
                estado=OK if ok else ERRO,
                fracao=1.0 if ok else 0.0,
                texto=msg if ok else f"falhou: {msg}",
            )

        def ao_terminar(self):
            self.cronometro.stop()
            gasto = time.time() - self.inicio if self.inicio else 0
            self.inicio = None
            if not self.cancelado:
                self.barra_geral.setValue(100)
            self.tempo.setText(f"Tempo total: {formatar_tempo(gasto)}")
            self.combo.setEnabled(True)
            self.tarefa.wait()
            self.atualizar_plano()
            self.status.setText(f"Terminado. Arquivos em {self.pasta_saida}")
            self.avisar_fim(gasto)

        def avisar_fim(self, gasto: float):
            """Sem isto a conversao termina em silencio: quem saiu de perto do
            computador nao tem como saber que acabou."""
            if not self.total_ok and not self.total_falhas:
                return
            if self.cancelado:
                titulo, icone = "Conversao cancelada", QMessageBox.Icon.Warning
            elif self.total_falhas:
                titulo, icone = "Terminou com falhas", QMessageBox.Icon.Warning
            else:
                titulo, icone = "Conversao concluida", QMessageBox.Icon.Information

            quando = "em menos de um segundo" if gasto < 1 else f"em {formatar_tempo(gasto)}"
            linhas = [plural(self.total_ok, "arquivo convertido", "arquivos convertidos") + f" {quando}."]
            if self.total_falhas:
                linhas.append(
                    plural(self.total_falhas, "arquivo falhou", "arquivos falharam")
                    + " - o motivo esta na lista, embaixo do nome."
                )
            if self.cancelado:
                linhas.append("O resto da fila nao foi convertido.")

            caixa = QMessageBox(self)
            caixa.setIcon(icone)
            caixa.setWindowTitle(titulo)
            caixa.setText(titulo)
            caixa.setInformativeText("\n".join(linhas) + f"\n\nPasta: {self.pasta_saida}")
            abrir = caixa.addButton("Abrir pasta", QMessageBox.ButtonRole.AcceptRole)
            caixa.addButton("Fechar", QMessageBox.ButtonRole.RejectRole)
            caixa.exec()
            if caixa.clickedButton() is abrir:
                self.abrir_pasta()

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("CarVideo Converter")
    # No Wayland o KDE nao le o Icon= do .desktop pela janela: ele casa o
    # app_id da janela com o nome do arquivo .desktop, e o Qt so manda esse
    # app_id se setDesktopFileName for chamado. Sem esta linha a janela e a
    # entrada na barra de tarefas ficam com o icone generico, mesmo com o
    # .desktop e o SVG instalados corretamente.
    app.setDesktopFileName(NOME_DESKTOP)
    icone = QIcon.fromTheme(NOME_DESKTOP)
    if icone.isNull() and ICONE_ARQUIVO.exists():
        icone = QIcon(str(ICONE_ARQUIVO))  # rodando direto do projeto
    if not icone.isNull():
        app.setWindowIcon(icone)
    janela = Janela()
    if iniciais:
        janela.adicionar([p for p in listar_videos(iniciais) if p.is_file()])
    return app, janela


def _cli(argumentos: list[str]) -> int:
    preset = PRESET_PADRAO
    if argumentos and argumentos[0] == "--preset":
        if len(argumentos) < 2:
            print("--preset precisa de um valor: " + ", ".join(pr.chave for pr in PRESETS), file=sys.stderr)
            return 2
        escolhido = [pr for pr in PRESETS if pr.chave == argumentos[1]]
        if not escolhido:
            print(
                f"preset desconhecido: {argumentos[1]} (use " + ", ".join(pr.chave for pr in PRESETS) + ")",
                file=sys.stderr,
            )
            return 2
        preset, argumentos = escolhido[0], argumentos[2:]
    if not argumentos:
        print("nenhum video informado", file=sys.stderr)
        return 2

    print(f"preset: {preset.nome}")
    usar_gpu = tem_vaapi()
    saida = Path.cwd() / "convertidos"
    falhas = 0

    # primeiro a varredura: o plano inteiro aparece antes do primeiro ffmpeg,
    # e quem viu que nao vale a pena pode parar com Ctrl+C sem perder nada
    arquivos = listar_videos([Path(a) for a in argumentos])
    print(f"analisando {plural(len(arquivos), 'video', 'videos')}...", flush=True)
    videos = []
    for caminho in arquivos:
        if not caminho.is_file():
            print(f"  nao encontrei: {caminho}", file=sys.stderr)
            falhas += 1
            continue
        try:
            v = inspecionar(caminho)
        except Exception as e:
            print(f"  ilegivel: {caminho.name}: {e}", file=sys.stderr)
            falhas += 1
            continue
        videos.append(v)
        print(f"  {caminho.name}: {descrever(v, preset)}")
    print("plano: " + resumir_plano(videos, preset, falhas), flush=True)

    if videos:
        saida.mkdir(exist_ok=True)
    for n, i in enumerate(ordem_de_conversao(videos, preset), 1):
        v = videos[i]
        try:
            destino = saida / (nome_para_fat32(v.caminho.stem) + ".mp4")
            print(f"[{n}/{len(videos)}] {v.caminho.name} -> {destino.name}", flush=True)
            aviso = converter(
                v,
                destino,
                usar_gpu,
                preset,
                ao_progredir=lambda p: print(f"\r  {int(p * 100):3d}%", end="", flush=True),
            )
            print("\r  100% pronto" + (" (so remuxado)" if v.esta_conforme(preset) else ""))
            if aviso:
                print(f"  aviso: {aviso}")
        except Exception as e:
            print(f"\r  falhou: {e}", file=sys.stderr)
            falhas += 1
    return 1 if falhas else 0


def main() -> int:
    """Ponto de entrada: o do ./instalar.sh (link para este .py) e o do pyproject."""
    # Sem --cli, os arquivos passados abrem a interface com a fila pronta: e'
    # assim que o "Abrir com" do gerenciador de arquivos entrega os videos.
    args = sys.argv[1:]
    if args and args[0] == "--cli":
        return _cli(args[1:])
    return _iniciar_gui([Path(a) for a in args])


if __name__ == "__main__":
    sys.exit(main())
