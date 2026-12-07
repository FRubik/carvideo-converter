"""A janela de verdade, montada sem tela (offscreen) e sem entrar no loop de eventos."""

import tempfile
import unittest
from pathlib import Path

import carvideo_converter as cv
from tests.apoio import TEM_FFMPEG, gerar_video, video

try:
    import PyQt6  # noqa: F401

    TEM_QT = True
except ImportError:
    TEM_QT = False

# referência de módulo: se o QApplication for coletado, o próximo widget derruba o processo
_APP = None


@unittest.skipUnless(TEM_QT, "precisa do PyQt6")
class TestJanela(unittest.TestCase):
    def setUp(self):
        global _APP
        self._tmp = tempfile.TemporaryDirectory(prefix="carvideo-gui-")
        self.pasta = Path(self._tmp.name)
        _APP, self.janela = cv._montar_gui()

    def tearDown(self):
        self.janela.close()
        self.janela.deleteLater()
        self._tmp.cleanup()

    def test_abre_no_preset_padrao(self):
        self.assertIs(self.janela.preset, cv.PRESET_PADRAO)
        self.assertIn("1280x720", self.janela.status.text())
        self.assertEqual(self.janela.lista.count(), 0)

    def test_trocar_preset_atualiza_o_status(self):
        self.janela.combo.setCurrentIndex(cv.PRESETS.index(next(p for p in cv.PRESETS if p.chave == "1080p")))
        self.assertIn("1920x1080", self.janela.status.text())

    def test_adicionar_ignora_repetidos_e_limpar_esvazia(self):
        a, b = self.pasta / "a.mp4", self.pasta / "b.mp4"
        self.janela.adicionar([a, b, a])
        self.assertEqual(self.janela.lista.count(), 2)
        self.janela.limpar()
        self.assertEqual((self.janela.lista.count(), self.janela.arquivos), (0, []))

    def test_fracao_da_fila_pesa_pela_duracao(self):
        j = self.janela
        # a fila segue j.ordem: o item 1 (curto) vai antes do 0 (longo)
        j.ordem, j.pesos = [1, 0], {0: 90.0, 1: 30.0}
        j.posicao, j.fracao_atual = 1, 0.5
        self.assertAlmostEqual(j.fracao_da_fila(), (30 + 45) / 120)
        j.pesos = {0: 0.0, 1: 0.0}  # sem duração conhecida, conta por arquivo
        self.assertAlmostEqual(j.fracao_da_fila(), 0.75)

    def texto(self, i=0):
        return self.janela.lista.item(i).data(cv_user_role())["texto"]

    def test_arquivo_ilegivel_aparece_no_plano(self):
        falso = self.pasta / "falso.mp4"
        falso.write_text("isto nao e um video")
        self.janela.adicionar([falso])
        self.janela.aguardar_analise()
        self.assertTrue(self.texto().startswith("ilegivel"), self.texto())
        self.assertIn("1 ilegivel", self.janela.plano.text())
        self.assertTrue(self.janela.b_converter.isEnabled())

    def test_trocar_preset_refaz_o_plano(self):
        # um 1080p pronto é remux no preset 1080p e reencode no 720p
        falso = self.pasta / "x.mp4"
        falso.write_text("")
        self.janela.adicionar([falso])
        self.janela.aguardar_analise()
        self.janela.videos[0], self.janela.erros[0] = video(largura=1920, altura=1080), ""
        self.janela.ao_trocar_preset()
        self.assertEqual(self.texto(), "converter: 1920x1080")
        self.assertIn("0 ja no padrao (so remux), 1 para converter", self.janela.plano.text())
        self.janela.combo.setCurrentIndex(cv.PRESETS.index(next(p for p in cv.PRESETS if p.chave == "1080p")))
        self.assertEqual(self.texto(), "ja no padrao: so remux")
        self.assertIn("1 ja no padrao (so remux), 0 para converter", self.janela.plano.text())

    @unittest.skipUnless(TEM_FFMPEG, "precisa de ffmpeg")
    def test_fila_analisa_antes_de_converter(self):
        origem = gerar_video(self.pasta / "clipe.mkv", 640, 360, 30, segundos=1)
        self.janela.adicionar([origem])
        dados = self.janela.lista.item(0).data(cv_user_role())
        self.assertEqual((dados["nome"], dados["texto"]), ("clipe.mkv", "analisando..."))
        self.assertFalse(self.janela.b_converter.isEnabled())  # não converte sem o plano

        self.janela.aguardar_analise()
        self.assertIn("b-frames", self.texto())  # o motivo do reencode, na própria linha
        self.assertAlmostEqual(self.janela.videos[0].duracao, 1, delta=0.2)
        self.assertIn("1 para converter", self.janela.plano.text())
        self.assertTrue(self.janela.b_converter.isEnabled())


def cv_user_role():
    from PyQt6.QtCore import Qt

    return Qt.ItemDataRole.UserRole


if __name__ == "__main__":
    unittest.main()
