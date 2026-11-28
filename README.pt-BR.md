# Pro Micro HID Serial

[English](README.md) | **Português**

![Plataforma](https://img.shields.io/badge/plataforma-Windows%2010%20%7C%2011-0078D6)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![Dependências](https://img.shields.io/badge/depend%C3%AAncias-nenhuma%20(stdlib)-success)
![Placa](https://img.shields.io/badge/placa-ATmega32U4-00979D)
![Licença](https://img.shields.io/badge/licen%C3%A7a-GPL--3.0-blue)

Programa para Windows que troca o firmware de um **Arduino Pro Micro (ATmega32U4)**
entre dois modos, com um clique:

| Modo | O que a placa vira no PC |
|---|---|
| **Modo HID** | teclado + mouse + canal de controle USB HID, **sem porta COM** |
| **Modo Serial** | teclado + mouse + **porta COM** (USB CDC) |

O programa identifica a placa e a frequência dela (16 MHz / 5 V ou 8 MHz / 3,3 V),
**faz um backup do programa atual**, coloca a placa no modo de gravação sozinho e
grava a versão certa do firmware. O bootloader da placa nunca é alterado.

> A interface do programa está em **português (Brasil) ou inglês** (escolhido na
> janela). Os documentos em `docs/` estão em português; os comentários do código estão
> em inglês.

---

## Sumário

- [Recursos](#recursos)
- [Placas suportadas](#placas-suportadas)
- [Requisitos](#requisitos)
- [Instalação](#instalação)
- [Como usar](#como-usar)
- [Backup e restauração](#backup-e-restauração)
- [Como funciona a gravação](#como-funciona-a-gravação)
- [Segurança](#segurança)
- [Arquitetura](#arquitetura)
- [Testes](#testes)
- [Compilar os firmwares](#compilar-os-firmwares)
- [Gerar o executável](#gerar-o-executável)
- [Identidade USB](#identidade-usb)
- [Recuperar a placa (reset duplo)](#recuperar-a-placa-reset-duplo)
- [Solução de problemas](#solução-de-problemas)
- [Limitações conhecidas](#limitações-conhecidas)
- [Licença](#licença)

## Recursos

- **Troca de modo em um clique:** *Ativar modo HID* e *Ativar modo Serial*.
- **Dois idiomas:** português (Brasil) e inglês, trocados na janela sem reiniciar. Na
  primeira vez, o idioma segue o do Windows.
- **Backup obrigatório antes de cada gravação**, com SHA-256 e metadados. Se o backup
  falhar, nada é gravado.
- **Restauração** de qualquer backup, com verificação de integridade e de
  compatibilidade com a placa.
- **Identificação da placa:** modo (HID ou HID + CDC), VID:PID, fabricante, produto,
  número de série, frequência, interfaces e conexão.
- **Detecção sem interferência:** não abre a porta COM nem envia comandos de teclado ou
  mouse, para não atrapalhar outro programa conectado.
- **Seleção automática da frequência**, com **bloqueio** se ela não puder ser confirmada.
- **Entrada automática no bootloader:** comando `BOOT` via HID, reset de 1200 bps pela
  porta COM ou, se a placa não responder, reset manual (dois toques de RST no GND).
- **Gravação verificada** byte a byte pelo avrdude, com tempo limite e diagnóstico de
  falhas: placa desconectada, chip errado, tempo esgotado.
- **Etapas, progresso e cancelamento** (até o início da gravação).
- **Histórico** de operações e um **log técnico** de cada uma.
- **Firmwares com código-fonte:** todo `.hex` gravado é compilado de `firmware/src`, e
  um script confere que a compilação é idêntica, byte a byte, ao arquivo publicado.
- **Sem dependências:** só a biblioteca padrão do Python (tkinter, ctypes) e as DLLs
  do Windows. Não usa pyserial nem hidapi.

## Placas suportadas

| Placa | Bootloader (USB) | Frequência | Situação |
|---|---|---|---|
| Pro Micro 5 V (clone com bootloader Leonardo) | `2341:0036` | 16 MHz | ✅ testado |
| SparkFun Pro Micro 5 V | `1B4F:9205` | 16 MHz | suportado, não testado |
| SparkFun Pro Micro 3,3 V | `1B4F:9203` | 8 MHz | suportado, **versões de 8 MHz não testadas em hardware** |
| Arduino Leonardo | `2341:0036` / `2A03:0036` | 16 MHz | suportado, não testado |
| Arduino Micro | `2341:0037` | 16 MHz | suportado, não testado |

Placas sem USB nativo (Uno, Nano, Mega) **não** são compatíveis.

## Requisitos

- **Windows 10 ou 11** (64 bits).
- Para rodar pelo código-fonte:
  - **Python 3.10 ou mais novo**, com o tkinter, que vem no instalador oficial;
  - **avrdude**, o que vem com o [Arduino IDE](https://www.arduino.cc/en/software) no
    pacote *Arduino AVR Boards* (`%LOCALAPPDATA%\Arduino15\packages\arduino\tools\avrdude\`).
    Se ele não for encontrado, o programa avisa e não tenta gravar.
- O executável (ver [Gerar o executável](#gerar-o-executável)) já traz o avrdude e
  não precisa de Python nem do Arduino IDE.
- Nenhum driver adicional: o Windows já traz os drivers de HID e de porta COM.

## Instalação

**Mais fácil:** baixe o **Pro-Micro-HID-Serial.exe** na
[versão mais recente](https://github.com/yellowpiebr/promicro-hid-serial/releases/latest) e dê dois cliques. É um arquivo único para Windows 10/11
(64 bits) e não precisa de Python nem do Arduino IDE. O Windows pode avisar que o
arquivo não é assinado: clique em **Mais informações → Executar assim mesmo**.

**Pelo código-fonte:**

```powershell
git clone https://github.com/yellowpiebr/promicro-hid-serial.git
```

```powershell
cd promicro-hid-serial
```

```powershell
py "Pro Micro HID Serial.pyw"
```

Ou dê dois cliques em **`Pro Micro HID Serial.pyw`**: a janela abre sem console.

## Como usar

A janela tem quatro abas.

**Placa**

1. Conecte **só a placa que vai ser gravada**. A aba mostra o modo atual, a identidade
   USB e a frequência.
2. Clique em **Ativar modo HID** ou **Ativar modo Serial** e confirme.
3. Acompanhe as etapas:

   | Etapa | O que acontece |
   |---|---|
   | Identificar a placa | modo, frequência, quantidade de placas |
   | Entrar no modo de gravação | `BOOT`, 1200 bps ou reset manual |
   | Salvar cópia do programa atual | leitura da flash inteira (32 KB) |
   | Conferir a cópia | SHA-256, estrutura HEX, cobertura da área do programa |
   | Entrar de novo no modo de gravação | o bootloader sai depois de cada sessão do avrdude |
   | Gravar e verificar | gravação e verificação byte a byte |
   | Confirmar o novo modo | a placa volta e é identificada no modo pedido |

| Opção | Para que serve |
|---|---|
| **Cancelar** | interrompe a operação. Fica desativado durante a gravação, para não deixar a placa pela metade |
| **Reset manual (RST no GND)** | quando a placa não responde ao modo automático (firmware travado ou desconhecido) |
| **Só simular (não grava)** | mostra o que seria feito, sem alterar a placa |

**Backups:** lista os backups, com a verificação de cada um, e permite restaurar.
Ver [Backup e restauração](#backup-e-restauração).

**Histórico:** todas as operações, com o resultado e o log técnico de cada uma.

**Registro:** as mensagens da sessão atual.

**Idioma:** a caixa no canto superior direito troca entre *Português (Brasil)* e
*English*. A escolha fica salva em `%LOCALAPPDATA%\ProMicroHIDSerial\settings.json`;
a variável `PROMICRO_LANG` (`pt` ou `en`) tem prioridade sobre ela.

Para testar a detecção sem gravar nada:

```powershell
py promicro_gui.py --autoteste
```

## Backup e restauração

Antes de **toda** gravação o programa lê a flash inteira e grava dois arquivos em
`%LOCALAPPDATA%\ProMicroHIDSerial\backups\`:

```
AAAAMMDD-HHMMSS_<firmware>.hex    a leitura da flash (32 KB, Intel HEX)
AAAAMMDD-HHMMSS_<firmware>.json   data, SHA-256, frequência, modo, VID:PID,
                                  fabricante, produto, nº de série, bootloader
```

- O backup é conferido antes de seguir. Se a leitura falhar, o arquivo estiver
  corrompido ou não cobrir a área do programa, **a gravação é cancelada**.
- Um backup **nunca é sobrescrito**: se o nome já existir, recebe um sufixo.
- Para restaurar, use a aba **Backups**. O programa confere:
  - a integridade (SHA-256 e estrutura HEX);
  - se o backup tem um programa (o de uma placa vazia não é restaurável);
  - a frequência: um backup de 16 MHz **não** é gravado numa placa de 8 MHz, e
    vice-versa;
  - o número de série: se for de outra placa, o programa avisa antes.
- A restauração também faz um backup antes e grava só a área do programa. A parte do
  bootloader contida na leitura é ignorada.

A pasta de dados pode ser trocada pela variável `PROMICRO_DATA_DIR`. Os logs ficam
em `logs\` e o histórico em `history.jsonl`, na mesma pasta.

## Como funciona a gravação

```
 detectar ─► bootloader ─► backup ─► conferir ─► bootloader ─► gravar ─► confirmar
             (BOOT/1200/   (flash:r)  (SHA-256,   (de novo)    (flash:w,  (modo
              manual)                  HEX)                      verifica)  pedido?)
```

1. **Detecção.**
   - No **modo HID**: a coleção vendor `0xFF00`, pela API HID do Windows; a versão é
     lida com o comando `VERSION`.
   - No **modo Serial**: o VID:PID da porta COM, no registro do Windows.
2. **Frequência.** O PID `0001` indica 16 MHz e o `0002` indica 8 MHz. Os sketches de
   fábrica também são reconhecidos. A identidade do bootloader tem a palavra final.
3. **Bootloader.** O Caterina fica ativo por cerca de 8 s numa porta COM própria.
   Só portas de bootloader conhecido ou de VID compatível são aceitas.
4. **Backup e gravação.** O avrdude (`avr109`, 57600 bps, `-D`) lê a flash e depois
   grava o arquivo, recortado para a área do aplicativo (`< 0x7000`). Cada execução tem
   tempo limite (padrão 90 s, variável `PROMICRO_AVRDUDE_TIMEOUT`).
5. **Confirmação.** Só depois que o avrdude confirma a verificação **e** a placa volta
   no modo pedido, o programa informa sucesso.

Códigos de resultado (também usados pela linha de comando e pelo histórico):

| Código | Significado |
|---|---|
| 0 | concluído |
| 1 | cancelado |
| 2 | arquivo de firmware inválido |
| 3 | bootloader não encontrado |
| 4 | frequência sem versão ou não confirmada |
| 5 | falha na gravação ou na verificação |
| 6 | a placa voltou num modo diferente do pedido |
| 7 | mais de uma placa conectada |
| 8 | falha no backup (nada foi gravado) |
| 9 | tempo esgotado |
| 10 | chip diferente do ATmega32U4 |
| 11 | placa ou backup incompatível |
| 12 | placa desconectada ou sem resposta |
| 13 | avrdude não encontrado |

## Segurança

- **Bootloader e fusíveis nunca são alterados.** Mesmo depois de uma gravação ruim, a
  placa pode ser recuperada com o reset duplo e um backup.
- **Sem backup válido, sem gravação.**
- **Frequência protegida.** Um firmware de 16 MHz numa placa de 8 MHz, ou o contrário,
  deixa o USB sem funcionar. O programa escolhe a versão pela frequência e **cancela
  antes de gravar** se ela não puder ser confirmada.
- **Assinatura do chip:** se o avrdude não ler `1E 95 87` (ATmega32U4), nada é gravado.
- **Uma placa por vez:** com mais de uma placa compatível, a gravação é recusada.
- **A gravação não é cancelável** depois de iniciada, para não deixar a flash pela
  metade. Se ela falhar, o programa explica como recuperar a placa.
- **Sem internet:** o programa não envia nada para fora do computador.

## Arquitetura

```
promicro-hid-serial/
├─ Pro Micro HID Serial.pyw   abridor sem console; --verificar confere o .exe
├─ promicro_gui.py            interface (tkinter): abas Placa, Backups, Histórico, Registro
├─ fwflash.py                 orquestra: detectar, backup, gravar, confirmar, restaurar
├─ backup.py                  backups: nomes únicos, metadados, SHA-256, compatibilidade
├─ programmer.py              avrdude: localizar, executar com tempo limite, diagnosticar
├─ usbdetect.py               detecção: registro do Windows, HID, portas COM, frequência
├─ hidproto.py                protocolo do canal de controle (Feature Report 1, CRC-8)
├─ winhid.py                  API HID do Windows via ctypes
├─ hexfile.py                 Intel HEX: leitura estrita, validação de firmware
├─ usb_ids.py                 tabela única de VID/PID e parâmetros do ATmega32U4
├─ oplog.py                   etapas, log técnico por operação, histórico
├─ i18n.py                    textos da interface em português e inglês
├─ firmware/                  os 4 firmwares gravados (HID 2.0.0 e Serial 1.2.0, 16 e 8 MHz)
│  ├─ src/                    código-fonte dos firmwares e definição de placa
│  └─ legacy/                 Serial 1.1.0 antigo (só binário, não usado)
├─ docs/
│  ├─ FIRMWARE.md             código-fonte, compilação e auditoria dos firmwares
│  ├─ PROTOCOL.md             protocolo HID do firmware 2.x
│  └─ USB.md                  auditoria de VID/PID e identidade USB
├─ tests/                     testes automáticos (placa simulada)
│  └─ hardware/               teste manual com a placa real
└─ tools/
   ├─ build_exe.py            gera e testa o .exe
   └─ build_firmware.py       compila os firmwares e confere com os .hex
```

A divisão em módulos separa o que depende do Windows (`winhid`, `usbdetect`) e do
avrdude (`programmer`) da lógica de gravação. Assim, a lógica pode ser testada com uma
placa simulada.

## Testes

Testes automáticos, sem placa (uma placa simulada substitui o USB e o avrdude):

```powershell
py -m unittest discover -s tests -v
```

Eles cobrem a validação de HEX, a detecção, o protocolo, o backup, a restauração e as
falhas: leitura do backup, backup corrompido, chip errado, tempo esgotado,
cancelamento, desconexão, verificação não confirmada, mais de uma placa e frequência
errada.

Teste com a **placa real**, que grava a placa três vezes e a deixa como estava:

```powershell
py tests\hardware\hw_roundtrip.py
```

## Compilar os firmwares

Com o Arduino IDE 2 e o core *Arduino AVR Boards* 1.8.8:

```powershell
py tools\build_firmware.py
```

O script compila os quatro firmwares de `firmware/src` numa pasta temporária e confere
que eles são **idênticos** aos `.hex` publicados. Com `--write`, grava os arquivos
compilados em `firmware/`. Versões, compilação pelo IDE e auditoria em
[docs/FIRMWARE.md](docs/FIRMWARE.md).

## Gerar o executável

Um `.exe` único, que roda sem Python e com o avrdude embutido:

```powershell
py -m pip install pyinstaller
```

```powershell
py tools\build_exe.py
```

O script acha o avrdude do Arduino IDE, gera `dist\Pro Micro HID Serial.exe` e o testa
sozinho numa pasta vazia (`--verificar`): firmwares, avrdude embutido e uma simulação
de cada modo.

> O avrdude é distribuído sob a licença GPL. Ao distribuir o `.exe`, mantenha a
> licença do avrdude junto.

## Identidade USB

| Firmware | VID:PID | Frequência |
|---|---|---|
| modo HID 2.0.0 e modo Serial 1.2.0 | `1209:0001` | 16 MHz |
| modo HID 2.0.0 e modo Serial 1.2.0 | `1209:0002` | 8 MHz |

Os firmwares usam o VID `0x1209` ([pid.codes](https://pid.codes)) com **Test PIDs**,
reservados para **testes privados**: eles não são únicos e **não** devem ser usados em
dispositivos distribuídos, vendidos ou fabricados. Detalhes e auditoria completa em
[docs/USB.md](docs/USB.md).

## Recuperar a placa (reset duplo)

Se uma gravação falhar, ou se a placa parar de aparecer no Windows, **ela não está
perdida**. O bootloader fica numa área da memória que este programa nunca grava, e
ele sempre aceita um firmware novo pelo **reset duplo**.

**Quando usar**

- a placa aparece como **"Dispositivo USB desconhecido"** ou não aparece;
- a gravação parou no meio (cabo solto, PC desligou);
- o programa diz que não conseguiu colocar a placa no modo de gravação;
- o firmware atual não é deste projeto e não responde ao modo automático.

**Como fazer**

1. Deixe a placa conectada ao PC.
2. No programa, marque **Reset manual (RST no GND)**.
3. Clique em **Ativar modo HID** ou **Ativar modo Serial** e confirme. Para voltar a um
   programa anterior, use **Restaurar** na aba **Backups**.
4. Quando aparecer a faixa amarela **"Dê DOIS toques rápidos de RST no GND"**, encoste
   o pino **RST** no pino **GND** duas vezes seguidas, em menos de um segundo. Use um
   fio ou uma pinça.
   - No Pro Micro, os pinos ficam lado a lado, marcados `RST` e `GND`.
   - No Leonardo e no Micro, aperte o botão **RESET** duas vezes.
5. O bootloader fica ativo por cerca de **8 segundos**, numa porta COM própria. Em
   muitas placas, um LED pisca ou pulsa nesse tempo. O programa espera até 30 s por
   essa porta e grava sozinho.

```
   Pro Micro (lado dos pinos)
   ┌───────────────────────────┐
   │ RAW  GND  RST  VCC  A3 ...│   encoste RST no GND
   │       └─┬──┘              │   duas vezes, rápido
   └─────────┼─────────────────┘
             fio
```

> A posição exata dos pinos varia entre clones. Confira as marcações impressas na placa.

**Se não der certo**

| O que acontece | O que fazer |
|---|---|
| O programa não encontra o bootloader | dê os toques **depois** que a faixa amarela aparecer, não antes. Se ainda assim falhar, os toques podem ter sido lentos ou fracos: tente de novo, mais rápido e firme |
| A gravação termina, mas a placa continua "desconhecida" | a frequência pode estar errada. Confira se a placa é de 5 V/16 MHz ou de 3,3 V/8 MHz. O programa grava a versão que o bootloader indica |
| Nem o bootloader aparece depois do reset duplo | o bootloader pode ter sido apagado por outra ferramenta, por exemplo "Gravar bootloader" no Arduino IDE ou um programador ISP. Este programa não consegue gravar o bootloader: é preciso um programador ISP |

> Este programa **nunca** apaga o bootloader nem altera os fusíveis. O reset duplo
> funciona depois de qualquer falha causada por ele.

## Solução de problemas

| Sintoma | O que fazer |
|---|---|
| "Nenhuma placa reconhecida" | troque o cabo (alguns só carregam) ou a porta USB |
| "Há mais de um Arduino conectado" | desconecte as outras placas compatíveis |
| A placa não entra no modo de gravação | marque **Reset manual**, clique no botão e encoste RST no GND duas vezes quando pedido |
| "avrdude não encontrado" | instale o Arduino IDE e o pacote *Arduino AVR Boards*, ou use o `.exe` |
| "Gravação proibida: não foi possível confirmar..." | a placa ou o bootloader não são reconhecidos. O programa não grava para não travar o USB |
| A gravação falhou | a placa não perde o bootloader. Ver [Recuperar a placa](#recuperar-a-placa-reset-duplo) |
| A placa não aparece depois da gravação | aguarde alguns segundos; o Windows pode levar um tempo para instalar o dispositivo novo |

O log técnico de cada operação fica na aba **Histórico** (*Ver log*).

## Limitações conhecidas

- Somente **Windows**: a detecção e o acesso HID usam APIs do Windows.
- As versões de **8 MHz** foram compiladas e conferidas, mas **não testadas** numa
  placa de 3,3 V.
- O modo Serial 1.2.0 reconstrói as funções do 1.1.0, cujo código-fonte se perdeu.
  O 1.1.0 original fica em `firmware/legacy/` (só binário, não usado). Ver
  [docs/FIRMWARE.md](docs/FIRMWARE.md).
- Com um bootloader desconhecido e um firmware desconhecido, a frequência não pode ser
  confirmada e a gravação é bloqueada.
- O programa troca o firmware, mas **não envia comandos de teclado e mouse**. Isso é
  papel do software que controla a placa em cada modo.

## Licença

Copyright (C) 2026 yellowpiebr

O código deste repositório (`*.py`, `*.pyw` e o código-fonte dos firmwares em
`firmware/src`) é software livre: você pode
redistribuí-lo e/ou modificá-lo sob os termos da
[GNU General Public License versão 3](LICENSE), publicada pela Free Software
Foundation. Quem distribuir uma versão modificada deve publicar também o código-fonte,
sob a mesma licença.

Este programa é distribuído na esperança de ser útil, mas **sem nenhuma garantia**;
veja a licença para os detalhes.

Os firmwares em `firmware/` (`*.hex`) incluem componentes de terceiros que têm
licenças próprias, compatíveis com a GPL-3.0:

- o core *Arduino AVR* e a biblioteca *Keyboard*, ambos sob a LGPL-2.1;
- o avrdude, que é usado pelo programa mas **não** faz parte deste repositório, sob a
  GPL-2.0.
