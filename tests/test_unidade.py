"""Regras de negócio do conversor, sem ffmpeg: escala, bitrate, bypass e nomes."""

import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

import carvideo_converter as cv
from tests.apoio import video

P720, P1080, P480 = (next(p for p in cv.PRESETS if p.chave == c) for c in ("720p", "1080p", "480p"))


class TestFormatacao(unittest.TestCase):
    def test_formatar_tempo(self):
        self.assertEqual(cv.formatar_tempo(0), "00:00")
        self.assertEqual(cv.formatar_tempo(65.9), "01:05")
        self.assertEqual(cv.formatar_tempo(3 * 3600 + 7), "3:00:07")
        self.assertEqual(cv.formatar_tempo(-5), "00:00")

    def test_plural(self):
        self.assertEqual(cv.plural(1, "arquivo", "arquivos"), "1 arquivo")
        self.assertEqual(cv.plural(0, "arquivo", "arquivos"), "0 arquivos")
        self.assertEqual(cv.plural(2, "arquivo", "arquivos"), "2 arquivos")


class TestNomeFat32(unittest.TestCase):
    def test_tira_acentos(self):
        self.assertEqual(cv.nome_para_fat32("Ação no Coração"), "Acao no Coracao")

    def test_troca_caracteres_proibidos(self):
        self.assertEqual(cv.nome_para_fat32('a:b*c?"d<e>f|g\\h'), "a-b-c--d-e-f-g-h")

    def test_espacos_e_pontas(self):
        self.assertEqual(cv.nome_para_fat32("  muito   espaço. "), "muito espaco")

    def test_nome_vazio_vira_video(self):
        self.assertEqual(cv.nome_para_fat32("ブ"), "video")

    def test_corta_nomes_longos(self):
        self.assertEqual(len(cv.nome_para_fat32("x" * 300)), 180)


class TestEscala(unittest.TestCase):
    def test_reduz_para_o_preset(self):
        self.assertEqual(cv.calcular_escala(video(largura=1920, altura=1080), P720), (1280, 720))

    def test_mantem_proporcao_4_3(self):
        self.assertEqual(cv.calcular_escala(video(largura=1440, altura=1080), P720), (960, 720))

    def test_dimensoes_pares(self):
        largura, altura = cv.calcular_escala(video(largura=1920, altura=1080), P480)
        self.assertEqual((largura % 2, altura % 2), (0, 0))

    def test_nunca_amplia(self):
        self.assertIsNone(cv.calcular_escala(video(largura=854, altura=480), P1080))


class TestTetoBitrate(unittest.TestCase):
    def test_teto_do_preset(self):
        self.assertEqual(cv.teto_bitrate(video(largura=1920, altura=1080), P720), 2500)
        self.assertEqual(cv.teto_bitrate(video(largura=3840, altura=2160), P1080), 4000)

    def test_teto_pela_resolucao_de_saida(self):
        # um 480p no preset 720p continua 480p, e ganha o teto do 480p
        self.assertEqual(cv.teto_bitrate(video(largura=854, altura=480), P720), 1000)
        self.assertEqual(cv.teto_bitrate(video(largura=1280, altura=720), P1080), 2500)


class TestCalcularBitrate(unittest.TestCase):
    def test_origem_boa_usa_o_teto(self):
        v = video(largura=1920, altura=1080, video_kbps=8000)
        self.assertEqual(cv.calcular_bitrate(v, P720), (2500, None))

    def test_nunca_gasta_mais_que_a_origem(self):
        v = video(largura=1920, altura=1080, video_kbps=1000)
        bitrate, aviso = cv.calcular_bitrate(v, P720)
        self.assertEqual(bitrate, int(1000 * (1280 * 720) / (1920 * 1080) * cv.FOLGA_REENCODE))
        self.assertIn("limitado", aviso)

    def test_reduz_para_caber_no_fat32(self):
        v = video(video_kbps=5000, duracao=4 * 3600)
        bitrate, aviso = cv.calcular_bitrate(v, P720)
        self.assertEqual(bitrate, 2058)
        self.assertIn("FAT32", aviso)
        tamanho_mb = (bitrate + cv.AUDIO_BITRATE) * v.duracao / 8 / 1024
        self.assertLessEqual(tamanho_mb, cv.LIMITE_FAT32_MB)

    def test_video_muito_longo_avisa_da_qualidade(self):
        bitrate, aviso = cv.calcular_bitrate(video(video_kbps=5000, duracao=10 * 3600), P720)
        self.assertLess(bitrate, cv.BITRATE_MINIMO)
        self.assertIn("qualidade", aviso)

    def test_sem_duracao_nao_quebra(self):
        self.assertEqual(cv.calcular_bitrate(video(video_kbps=0, duracao=0), P720), (2500, None))


class TestEstaConforme(unittest.TestCase):
    def test_video_pronto(self):
        self.assertTrue(video().esta_conforme(P720))
        self.assertTrue(video(profile="Constrained Baseline").esta_conforme(P720))

    def test_b_frames_e_refs_barram(self):
        # é o que separa o arquivo que não tocava no carro dos que tocavam
        self.assertFalse(video(b_frames=2).esta_conforme(P720))
        self.assertFalse(video(refs=4).esta_conforme(P720))

    def test_refs_desconhecido_reencoda(self):
        self.assertFalse(video(refs=None).esta_conforme(P720))

    def test_folga_do_bitrate(self):
        self.assertTrue(video(video_kbps=3100).esta_conforme(P720))
        self.assertFalse(video(video_kbps=3200).esta_conforme(P720))
        self.assertFalse(video(video_kbps=0).esta_conforme(P720))

    def test_480p_inchado_nao_passa_no_preset_720p(self):
        self.assertTrue(video(largura=854, altura=480, video_kbps=1200).esta_conforme(P720))
        self.assertFalse(video(largura=854, altura=480, video_kbps=3000).esta_conforme(P720))

    def test_remux_que_estoura_o_fat32(self):
        self.assertFalse(video(duracao=5 * 3600).esta_conforme(P720))

    def test_resto_da_receita(self):
        for campos in (
            dict(largura=1920, altura=1080),
            dict(codec="hevc"),
            dict(codec_audio="mp3"),
            dict(audio_kbps=256),
            dict(fps=60.0),
        ):
            with self.subTest(**campos):
                self.assertFalse(video(**campos).esta_conforme(P720))


class TestMotivosReencode(unittest.TestCase):
    def test_pronto_nao_tem_motivo(self):
        self.assertEqual(video().motivos_reencode(P720), [])
        self.assertEqual(cv.descrever(video(), P720), "ja no padrao: so remux")

    def test_lista_cada_motivo(self):
        v = video(codec="hevc", b_frames=2, refs=4, codec_audio="")
        self.assertEqual(v.motivos_reencode(P720), ["codec hevc", "sem audio", "b-frames 2", "refs 4"])
        self.assertEqual(cv.descrever(v, P720), "converter: codec hevc, sem audio, b-frames 2, refs 4")

    def test_bitrate_e_refs_desconhecidos(self):
        motivos = video(video_kbps=0, refs=None).motivos_reencode(P720)
        self.assertEqual(motivos, ["bitrate desconhecido", "refs desconhecido"])

    def test_bitrate_acima_do_teto_da_resolucao(self):
        motivos = video(largura=854, altura=480, video_kbps=3000).motivos_reencode(P720)
        self.assertEqual(motivos, ["3000 kbps (teto 1000)"])


class TestPlano(unittest.TestCase):
    def test_remux_primeiro_mantendo_a_ordem(self):
        videos = [video(refs=4), video(), video(b_frames=2), video()]
        self.assertEqual(cv.ordem_de_conversao(videos, P720), [1, 3, 0, 2])

    def test_resumo(self):
        videos = [video(), video(refs=4, duracao=3600), video(codec="hevc", duracao=1800)]
        self.assertEqual(
            cv.resumir_plano(videos, P720, erros=1),
            "1 ja no padrao (so remux), 2 para converter (1:30:00 de video), 1 ilegivel",
        )
        self.assertEqual(cv.resumir_plano([video()], P720), "1 ja no padrao (so remux), 0 para converter")

    def test_listar_videos_abre_so_o_primeiro_nivel(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            for nome in ("b.MKV", "a.mp4", "notas.txt", "sub/c.mp4"):
                (pasta / nome).parent.mkdir(exist_ok=True)
                (pasta / nome).write_text("")
            avulso = Path("nao-existe.avi")
            self.assertEqual(cv.listar_videos([pasta, avulso]), [pasta / "a.mp4", pasta / "b.MKV", avulso])


class TestMontarComando(unittest.TestCase):
    destino = Path("saida.mp4")

    def test_conforme_so_remuxa(self):
        cmd, aviso = cv.montar_comando(video(), self.destino, False, P720)
        self.assertIn("copy", cmd)
        self.assertNotIn("libx264", cmd)
        self.assertIsNone(aviso)

    def test_reencode_na_cpu(self):
        v = video(largura=1920, altura=1080, fps=59.94, b_frames=2, video_kbps=8000)
        cmd, _ = cv.montar_comando(v, self.destino, False, P720)
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd[cmd.index("-bf") + 1], str(cv.BFRAMES_MAX))
        self.assertIn("scale=1280:720", cmd[cmd.index("-vf") + 1])
        self.assertEqual(cmd[cmd.index("-r") + 1], str(cv.FPS_MAX))
        self.assertEqual(cmd[cmd.index("-b:v") + 1], "2500k")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")
        self.assertEqual(cmd[-1], str(self.destino))

    def test_reencode_na_gpu(self):
        cmd, _ = cv.montar_comando(video(refs=4), self.destino, True, P720)
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "h264_vaapi")
        self.assertIn("hwupload", cmd[cmd.index("-vf") + 1])
        self.assertNotIn("-r", cmd)


class TestArgumentosCli(unittest.TestCase):
    def rodar(self, argumentos):
        erro = StringIO()
        with redirect_stderr(erro):
            codigo = cv._cli(argumentos)
        return codigo, erro.getvalue()

    def test_preset_sem_valor(self):
        self.assertEqual(self.rodar(["--preset"]), (2, "--preset precisa de um valor: 720p, 1080p, 480p\n"))

    def test_preset_desconhecido(self):
        codigo, erro = self.rodar(["--preset", "4k", "a.mkv"])
        self.assertEqual(codigo, 2)
        self.assertIn("preset desconhecido: 4k", erro)

    def test_sem_videos(self):
        self.assertEqual(self.rodar([]), (2, "nenhum video informado\n"))


if __name__ == "__main__":
    unittest.main()
