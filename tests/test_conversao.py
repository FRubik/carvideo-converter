"""Ponta a ponta: vídeos sintéticos passando pelo ffmpeg de verdade.

Confere o que o carro vai ver no arquivo final (resolução, profile, b-frames,
refs, áudio), não só que o ffmpeg terminou sem erro.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import carvideo_converter as cv
from tests.apoio import TEM_FFMPEG, TEM_MEDIAINFO, gerar_video, sondar

RAIZ = Path(__file__).resolve().parent.parent


@unittest.skipUnless(TEM_FFMPEG, "precisa de ffmpeg e ffprobe no PATH")
class TestConversao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="carvideo-teste-")
        cls.pasta = Path(cls._tmp.name)
        cls.origem = gerar_video(cls.pasta / "origem 1080p60.mkv")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_inspecionar(self):
        v = cv.inspecionar(self.origem)
        self.assertEqual((v.largura, v.altura, v.codec, v.codec_audio), (1920, 1080, "h264", "aac"))
        self.assertAlmostEqual(v.fps, 60, places=1)
        self.assertAlmostEqual(v.duracao, 2, delta=0.2)
        self.assertGreater(v.video_kbps, 0)  # MKV não traz bit_rate: vem da estimativa
        if TEM_MEDIAINFO:
            self.assertEqual(v.refs, 4)
        self.assertFalse(v.esta_conforme(cv.PRESET_PADRAO))

    def test_reencode_na_cpu_sai_no_formato_do_carro(self):
        destino = self.pasta / "convertido.mp4"
        progresso = []
        cv.converter(
            cv.inspecionar(self.origem), destino, False, cv.PRESET_PADRAO, ao_progredir=progresso.append
        )

        info = sondar(destino)
        v, a = info["video"], info["audio"]
        self.assertEqual((v["codec_name"], v["width"], v["height"]), ("h264", 1280, 720))
        self.assertEqual(v["profile"], "High")
        self.assertLessEqual(float(Fraction(v["r_frame_rate"])), cv.FPS_MAX + 0.5)
        self.assertLessEqual(int(v.get("has_b_frames", 0)), cv.BFRAMES_MAX)
        self.assertEqual((a["codec_name"], int(a["sample_rate"]), a["channels"]), ("aac", 48000, 2))
        self.assertTrue(progresso and all(0 <= p <= 1 for p in progresso))

        # o próprio arquivo convertido já deve passar no bypass: reconverter só remuxa
        saida = cv.inspecionar(destino)
        if TEM_MEDIAINFO:
            self.assertLessEqual(saida.refs, cv.REFS_MAX)
            self.assertTrue(saida.esta_conforme(cv.PRESET_PADRAO))
            remux = self.pasta / "remux.mp4"
            cmd, _ = cv.montar_comando(saida, remux, False, cv.PRESET_PADRAO)
            self.assertIn("copy", cmd)
            cv.converter(saida, remux, False, cv.PRESET_PADRAO)
            self.assertEqual(sondar(remux)["video"]["width"], 1280)

    def test_arquivo_que_nao_e_video(self):
        falso = self.pasta / "falso.mp4"
        falso.write_text("isto nao e um video")
        with self.assertRaises(ValueError):
            cv.inspecionar(falso)

    def test_falha_nao_deixa_arquivo_pela_metade(self):
        v = cv.inspecionar(self.origem)
        v.caminho = self.pasta / "sumiu.mkv"
        destino = self.pasta / "pela-metade.mp4"
        destino.write_bytes(b"resto de uma tentativa anterior")
        with self.assertRaises(RuntimeError):
            cv.converter(v, destino, False, cv.PRESET_PADRAO)
        self.assertFalse(destino.exists())

    def test_cli_converte_para_convertidos(self):
        with tempfile.TemporaryDirectory(prefix="carvideo-cli-") as cwd:
            # a CLI escolhe a GPU sozinha quando há VAAPI; o resultado tem de ser o mesmo
            proc = subprocess.run(
                [sys.executable, str(RAIZ / "carvideo_converter.py"), "--cli", str(self.origem)],
                cwd=cwd,
                capture_output=True,
                text=True,
                env={**os.environ, "LC_ALL": "C"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("100% pronto", proc.stdout)
            saida = Path(cwd) / "convertidos" / "origem 1080p60.mp4"
            v = sondar(saida)["video"]
            self.assertEqual((v["codec_name"], v["width"], v["height"]), ("h264", 1280, 720))

    @unittest.skipUnless(TEM_MEDIAINFO, "sem mediainfo nada passa no bypass")
    def test_cli_pasta_analisa_e_remuxa_primeiro(self):
        with tempfile.TemporaryDirectory(prefix="carvideo-cli-") as cwd:
            pasta = Path(cwd) / "origem"
            pasta.mkdir()
            gerar_video(pasta / "a bruto.mkv", 640, 360, 30, segundos=1)
            # um arquivo que o próprio conversor gerou já está no padrão
            cv.converter(cv.inspecionar(self.origem), pasta / "b pronto.mp4", False, cv.PRESET_PADRAO)
            (pasta / "sub").mkdir()
            gerar_video(pasta / "sub" / "ignorado.mkv", 320, 180, 30, segundos=1)

            proc = subprocess.run(
                [sys.executable, str(RAIZ / "carvideo_converter.py"), "--cli", str(pasta)],
                cwd=cwd,
                capture_output=True,
                text=True,
                env={**os.environ, "LC_ALL": "C"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            saida = proc.stdout
            self.assertIn("analisando 2 videos", saida)
            self.assertIn("b pronto.mp4: ja no padrao: so remux", saida)
            self.assertIn("a bruto.mkv: converter:", saida)
            self.assertIn("plano: 1 ja no padrao (so remux), 1 para converter", saida)
            # o plano vem inteiro antes da primeira conversão, e o remux vai primeiro
            self.assertLess(saida.index("plano:"), saida.index("[1/2] b pronto.mp4"))
            self.assertLess(saida.index("[1/2] b pronto.mp4"), saida.index("[2/2] a bruto.mkv"))
            self.assertIn("pronto (so remuxado)", saida)
            convertidos = sorted(p.name for p in (Path(cwd) / "convertidos").iterdir())
            self.assertEqual(convertidos, ["a bruto.mp4", "b pronto.mp4"])

    def test_cli_arquivo_inexistente(self):
        with tempfile.TemporaryDirectory(prefix="carvideo-cli-") as cwd:
            proc = subprocess.run(
                [sys.executable, str(RAIZ / "carvideo_converter.py"), "--cli", "nao-existe.mkv"],
                cwd=cwd,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("nao encontrei", proc.stderr)


if __name__ == "__main__":
    unittest.main()
