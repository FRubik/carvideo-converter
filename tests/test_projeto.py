"""O que não é código: pyproject coerente com o programa e links do README que existem."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

import carvideo_converter as cv

try:
    import tomllib  # 3.11+; o programa aceita 3.10, só este teste precisa dele
except ImportError:
    tomllib = None

RAIZ = Path(__file__).resolve().parent.parent


@unittest.skipUnless(tomllib, "precisa do tomllib (Python 3.11+)")
class TestPyproject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dados = tomllib.loads((RAIZ / "pyproject.toml").read_text())
        cls.projeto = cls.dados["project"]

    def test_campos_basicos(self):
        for campo in ("name", "description", "readme", "requires-python", "license", "dependencies"):
            with self.subTest(campo=campo):
                self.assertIn(campo, self.projeto)
        self.assertIn("version", self.projeto["dynamic"])
        self.assertRegex(cv.__version__, r"^\d+\.\d+\.\d+$")

    def test_comando_aponta_para_main(self):
        alvo = self.projeto["scripts"]["carvideo-converter"]
        modulo, funcao = alvo.split(":")
        self.assertEqual(modulo, "carvideo_converter")
        self.assertTrue(callable(getattr(cv, funcao)))

    def test_pyqt6_declarado(self):
        self.assertTrue(any(d.startswith("PyQt6") for d in self.projeto["dependencies"]))

    def test_arquivos_do_build_existem(self):
        hatch = self.dados["tool"]["hatch"]["build"]["targets"]
        for origem in [*hatch["wheel"]["only-include"], *hatch["wheel"]["force-include"]]:
            self.assertTrue((RAIZ / origem).exists(), origem)
        for padrao in hatch["sdist"]["include"]:
            with self.subTest(padrao=padrao):
                self.assertTrue(padrao.startswith("/"), "padrão sem âncora leva sessoes/ junto")
                self.assertTrue((RAIZ / padrao.strip("/")).exists(), padrao)


class TestReadme(unittest.TestCase):
    def test_links_locais_existem(self):
        for nome in ("README.md", "README.pt-BR.md"):
            texto = (RAIZ / nome).read_text()
            links = re.findall(r"\]\(([^)#]+)\)", texto) + re.findall(r'(?:src|srcset)="([^"]+)"', texto)
            for link in links:
                if "://" in link:
                    continue
                with self.subTest(readme=nome, link=link):
                    self.assertTrue((RAIZ / link).exists())


def _comando_ruff() -> list[str] | None:
    if shutil.which("ruff"):
        return ["ruff"]
    if shutil.which("uvx"):
        return ["uvx", "ruff"]
    return None


@unittest.skipUnless(_comando_ruff(), "precisa do ruff ou do uvx no PATH")
class TestRuff(unittest.TestCase):
    """Lint e formatação fazem parte da suíte: rodar os testes já cobre os dois."""

    def rodar(self, *args):
        proc = subprocess.run([*_comando_ruff(), *args], cwd=RAIZ, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_lint(self):
        self.rodar("check", ".")

    def test_formatacao(self):
        self.rodar("format", "--check", ".")


if __name__ == "__main__":
    unittest.main()
