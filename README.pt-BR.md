<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logos/logo-escuro.png">
    <img src="logos/logo-claro.png" alt="CarVideo Converter" width="420">
  </picture>
</p>

*Read this in [English](README.md).*

Conversor de vídeo com interface gráfica para multimídia automotivo. Você arrasta
os vídeos, ele devolve arquivos que o aparelho realmente reproduz — sem precisar
descobrir na tentativa e erro qual combinação de parâmetros ele aceita.

Feito para uso pessoal, testado num **KX3 KC3200**. Não tem relação com a KX3
Acessórios Automotivos: é um projeto independente, e a menção ao modelo serve só
para dizer em que aparelho a receita foi validada.

<p align="center"><img src="assets/prints/janela.png" alt="Janela principal convertendo uma fila" width="620"></p>

## O problema

Esses aparelhos aceitam H.264 em MP4, mas nem todo H.264 em MP4 toca. Um arquivo
pode ter codec, container e resolução corretos e ainda assim não aparecer na
lista. Descobrir o motivo no estacionamento, um pendrive por vez, é lento.

A receita aqui foi isolada com clipes de 40 segundos cortados de um vídeo que
**não** tocava, mudando um parâmetro por vez:

| clipe | o que mudava | resultado |
|-------|--------------|-----------|
| A | 1080p, profile Main | tocou |
| B | 720p, profile High | tocou |
| C | 720p, profile Main (controle) | tocou |
| D | 1080p, profile High | tocou |
| E | bitstream original, sem reencodar | **não tocou** |
| F | bitstream original, só o áudio reencodado | **não tocou** |

A conclusão foi contra-intuitiva: **resolução, profile e áudio não têm nada a
ver**. 1080p toca, High toca, áudio de 300 kbps toca. O que derruba está no
bitstream de vídeo da origem — o arquivo reprovado tinha `b-frames=2` e `refs=4`,
enquanto todos os aprovados têm `b-frames<=1` e `refs<=3`. Os dois andam juntos
no reencode e não foi possível separá-los, então o conversor barra ambos.

Por isso a saída é sempre reencodada, e o `esta_conforme` (que decide quando dá
para pular o reencode) é deliberadamente restritivo.

## Requisitos

- Python 3.10+
- `ffmpeg` e `ffprobe`
- `PyQt6` — no Arch: `pacman -S python-pyqt6`
- `mediainfo` (opcional) — lê o número de reference frames. Sem ele, arquivos que
  já estariam prontos são reencodados por precaução, o que só custa tempo.

Aceleração por GPU via VAAPI é usada quando disponível; sem ela, cai para
`libx264` na CPU automaticamente.

## Instalação

```bash
./instalar.sh
```

Cria três coisas em `~/.local`, sem sudo e sem tocar no sistema:

| caminho | o que é |
|---------|---------|
| `~/.local/bin/carvideo-converter` | link para o `.py` deste diretório |
| `~/.local/share/applications/carvideo-converter.desktop` | entrada no menu |
| `~/.local/share/icons/.../carvideo-converter.svg` | ícone |

Como o executável é um **link**, editar o `.py` aqui vale na hora, sem
reinstalar. Para remover tudo: `./desinstalar.sh`.

Sem clonar, dá para instalar só o comando com o
[uv](https://docs.astral.sh/uv/) (o PyQt6 vem do pip; o `ffmpeg` continua
tendo de estar no sistema):

```bash
uv tool install git+https://github.com/FRubik/carvideo-converter
```

Isso dá o comando `carvideo-converter`, mas não a entrada no menu nem o
"Abrir com" — esses vêm do `./instalar.sh`.

## Uso

Pelo menu de aplicativos, ou:

```bash
carvideo-converter                                # interface
carvideo-converter video.mkv                      # interface com a fila pronta
carvideo-converter --cli video.mkv                # converte no terminal
carvideo-converter --cli --preset 1080p video.mkv
carvideo-converter --cli ~/Vídeos/pasta/          # a pasta inteira
```

Pasta entra inteira, só o primeiro nível (subpastas ficam de fora). Na
interface, use **Adicionar pasta...** ou arraste a pasta para a lista.

**Primeiro a análise, depois o trabalho.** Antes de converter qualquer coisa, o
programa lê todos os vídeos e mostra o plano: cada linha diz se o vídeo já está
no padrão do carro (só remux, segundos) ou por que vai ser convertido
(`converter: codec hevc, refs 4`), e embaixo da lista vem o resumo — quantos
são remux, quantos são conversão e quantas horas de vídeo vão para o reencode.
Na conversão, os remux vão primeiro. O plano muda com o preset: troque a
qualidade e ele é refeito na hora, sem analisar de novo.

Os tipos de vídeo estão registrados no `.desktop`, então **Abrir com → CarVideo
Converter** funciona no gerenciador de arquivos.

## Qualidade

| preset | resolução | teto de bitrate |
|--------|-----------|-----------------|
| `720p` (padrão) | 1280x720 | 2500 kbps |
| `1080p` | 1920x1080 | 4000 kbps |
| `480p` | 854x480 | 1000 kbps |

O padrão é 720p porque a tela do aparelho é 1280x800: um 1080p seria reduzido na
exibição de qualquer forma, custando arquivo maior e mais trabalho para o decoder
sem ganho visível.

Os tetos são baixos de propósito. A tela é um painel barato de 9", visto a quase
um metro, num carro em movimento — 2500 kbps em 720p já é mais do que ela mostra.
Os valores antigos (4000/5500) só faziam o arquivo pesar o dobro.

Bitrate é **teto, não meta**. O alvo real é o bitrate da origem reduzido na mesma
proporção em que os pixels caem, e nunca acima da origem — reencodar não inventa
detalhe que o arquivo já não tem, e tratar o teto como meta fazia um 1080p de
800 MB virar um 720p de 1,1 GB.

O teto é o da **resolução em que o vídeo vai ficar**, não o do preset escolhido.
Como o conversor nunca amplia, um 480p no preset 720p continua 480p — e recebe
o teto do 480p (1000 kbps), não os 2500 do 720p. Sem isso, um 480p de 3000 kbps
passava como "já pronto" e ia inchado para o pendrive.

## O que ele resolve sozinho

- **Limite do FAT32.** Pendrive de carro costuma ser FAT32, que não aceita arquivo
  de 4 GB ou mais. Se a conversão for estourar, o bitrate é reduzido e o motivo
  aparece na lista. Vale também para o remux: um filme longo que passaria em
  tudo mas não cabe no pendrive é reencodado em vez de copiado.
- **Nomes de arquivo.** Remove acentos e os caracteres que o FAT32 rejeita, que é
  onde o aparelho costuma se perder.
- **Reencode desnecessário.** Um arquivo que já está no formato certo é apenas
  remuxado (os streams copiados para a pasta de saída, com nome seguro para o
  FAT32; o original fica onde está), em segundos em vez de meia hora. "Formato certo" inclui o bitrate:
  um 720p de 5500 kbps toca, mas é reencodado mesmo assim, porque copiá-lo
  entregaria um arquivo 2x maior do que o conversor faria. Até 25% acima do
  teto da resolução ainda é só remux, porque aí o ganho não compensa a perda
  de recodificar.
- **Vídeos menores.** Nunca amplia: um 480p continua 480p.
- **Falhas.** Arquivo parcial é removido, para não sobrar na pasta algo que parece
  pronto e só falha no carro.

## Testes

```bash
python -m unittest -v
```

É o `unittest` da biblioteca padrão: roda no mesmo Python do sistema que já
tem o PyQt6, sem instalar mais nada. Os testes de unidade cobrem as regras
(escala, tetos de bitrate, FAT32, quando pular o reencode); os de ponta a
ponta geram vídeos sintéticos com o `ffmpeg`, convertem e conferem o que o
aparelho veria no arquivo final (resolução, profile, b-frames, refs, áudio). A
interface é testada sem janela (offscreen). Testes que precisam do `ffmpeg` ou
do PyQt6 são pulados quando eles não estão instalados.

## Aviso

A receita foi validada num aparelho só. Em outro modelo ela é um bom ponto de
partida, não uma garantia — o método dos clipes curtos descrito acima é mais útil
que os valores em si.
