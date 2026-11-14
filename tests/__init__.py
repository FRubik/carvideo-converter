"""Testes do CarVideo Converter. Rode da raiz do projeto:

    python -m unittest -v

A interface roda sem janela (offscreen); os testes que precisam de ffmpeg ou
PyQt6 são pulados com aviso quando eles não estão instalados.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
