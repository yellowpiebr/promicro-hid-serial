# Firmwares: código-fonte, compilação e auditoria

Todo firmware que o programa grava é compilado a partir do código-fonte que está em
`firmware/src`. O script `tools/build_firmware.py` recompila tudo e confere que o
resultado é **idêntico, byte a byte**, aos `.hex` publicados.

## 1. Arquivos

| Arquivo | Modo | MHz | Fonte | Bytes | USB | Hardware |
|---|---|---|---|---|---|---|
| `HIDBridge-2.0.0-hid-16MHz.hex` | HID | 16 | `src/HIDBridge` | 14 324 | `1209:0001` bcd `0200` | ✅ testado |
| `HIDBridge-2.0.0-hid-8MHz.hex` | HID | 8 | `src/HIDBridge` | 14 330 | `1209:0002` bcd `0200` | não testado |
| `HIDBridge-1.2.0-cdc-16MHz.hex` | Serial | 16 | `src/HIDBridge_CDC` | 15 192 | `1209:0001` bcd `0120` | ✅ testado |
| `HIDBridge-1.2.0-cdc-8MHz.hex` | Serial | 8 | `src/HIDBridge_CDC` | 15 202 | `1209:0002` bcd `0120` | não testado |
| `legacy/HIDBridge-1.1.0-cdc-16MHz.hex` | Serial | 16 | **perdido** | 14 616 | `1209:0001` bcd `0110` | original da placa; **não usado** |

A área do aplicativo tem 28 672 bytes (`0x0000`–`0x6FFF`). Os 4 KB de cima são do
bootloader Caterina e nunca são gravados.

```
firmware/src/
├─ HIDBridge/                 modo HID 2.0.0 (sem CDC)
│  ├─ HIDBridge.ino           comandos, segurança, BOOT
│  ├─ Protocol.h              protocolo (= hidproto.py, conferido por teste)
│  ├─ HidCtl.h/.cpp           canal de controle vendor 0xFF00 e identidade USB
│  ├─ MouseEx.h/.cpp          mouse boot, 5 botões, rolagem V/H
│  └─ UsbIdentity.h           VID/PID/bcdDevice/strings
├─ HIDBridge_CDC/             modo Serial 1.2.0 (porta COM)
│  ├─ HIDBridge_CDC.ino       protocolo de texto, comando USB
│  ├─ CdcIdentity.h/.cpp      identidade USB sem patch no core
│  ├─ MouseEx.h/.cpp          o mesmo mouse do modo HID
│  └─ UsbIdentity.h           VID/PID/bcdDevice/strings
└─ hardware/hidbridge/avr/    definição de placa (só opções de compilação)
```

## 2. Compilar

Ferramentas, as mesmas que geraram os `.hex` publicados:

| Componente | Versão |
|---|---|
| arduino-cli | o do Arduino IDE 2 (testado com 1.6.0) |
| Arduino AVR Boards | **1.8.8** (avr-gcc 7.3.0-atmel3.6.1-arduino7) |
| Biblioteca Keyboard | **1.0.7** |

```powershell
& "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe" core install arduino:avr@1.8.8
```

```powershell
py tools\build_firmware.py
```

O script compila numa pasta temporária, instala a Keyboard 1.0.7 ali e compara os
quatro `.hex`. Com `--write`, grava o resultado em `firmware/`. A instalação do
Arduino IDE e o seu sketchbook não são alterados.

Pelo Arduino IDE: copie `firmware/src/hardware/hidbridge` para
`Documentos\Arduino\hardware\hidbridge`, reinicie o IDE e escolha a placa:

- **HIDBridge - Pro Micro (USB HID, sem CDC)** para o `HIDBridge.ino`;
- **HIDBridge - Pro Micro (serial CDC, porta COM)** para o `HIDBridge_CDC.ino`.

Depois escolha o **Processador** de acordo com o cristal da placa: 16 MHz (5 V) ou
8 MHz (3,3 V).

> ⚠ Para gravar, prefira o programa: ele faz o backup e confere a frequência. Pelo IDE,
> um processador errado deixa o USB sem funcionar. O bootloader não é afetado, e a
> placa se recupera com o reset duplo.

## 3. Modo Serial 1.2.0: reconstrução do 1.1.0

| Versão | O que é |
|---|---|
| 1.0.1 | protocolo serial de texto. Fonte preservado (é a base do 1.2.0) |
| 1.1.0 | 1.0.1 + comando `USB` + identidade USB própria, via **patch no `USBCore.cpp`** do core. **O fonte se perdeu**; restou só o binário (`legacy/`) |
| 1.2.0 | reconstrução das funções do 1.1.0 a partir do 1.0.1, **sem patch no core** |

O 1.1.0 foi comparado com o 1.0.1 pelos textos do binário. Ele tem só três coisas a
mais, e o 1.2.0 reproduz as três:

| Função do 1.1.0 | No 1.2.0 |
|---|---|
| comando `USB` → `OK <id> 1209:0001 rev=0110 sn=<série>` | igual, com `rev=0120` |
| número de série de 20 dígitos hex da linha de assinatura do chip, com reserva `HA00000000` | igual (`CdcIdentity`) |
| fabricante "HIDAutomation", produto "HIDAutomation Bridge" | igual; a 8 MHz, "HIDAutomation Bridge 3V3" |

Como a identidade é feita sem patch: o core 1.8.8 pergunta aos módulos PluggableUSB
antes de responder um descritor. O `CdcIdentity` é um módulo sem interfaces nem
endpoints que responde o Device Descriptor (classe `EF/02/01`, exigida pela CDC) e
as strings. É o mesmo mecanismo do `HidCtl` no modo HID.

O 1.2.0 **não é idêntico** ao 1.1.0, e não tem como ser sem o fonte original.
Diferenças:

- `bcdDevice` `0x0120` em vez de `0x0110`, para o Windows não reaproveitar o cache do
  1.1.0;
- 576 bytes a mais de programa: o módulo de identidade e o código do comando `USB`;
- os textos `INFO` e `EVT READY` mostram `1.2.0`.

Os comandos e o protocolo de texto são os mesmos.

**Teste numa placa real** (Pro Micro 5 V, 16 MHz, bootloader `2341:0036`), com
`tests/hardware/hw_roundtrip.py`:

- gravação com backup antes e verificação de 15 192 bytes;
- o Windows enumerou a placa como `1209:0001`, com porta COM, produto
  "HIDAutomation Bridge" e o número de série do chip, o mesmo que a placa tem no modo
  HID. Isso confirma que o `CdcIdentity` serve os descritores;
- `INFO` → `HIDBridge 1.2.0 proto=1`;
- `0 USB` → `OK 0 1209:0001 rev=0120 sn=<série do chip>`;
- depois, a gravação do modo HID e a restauração do backup inicial também deram certo.

O teclado e o mouse no modo Serial não foram exercitados neste teste. O código deles é
o mesmo do 1.0.1.

## 4. Verificações em cada arquivo

O programa repete estas verificações antes de cada gravação
([`hexfile.validate_firmware`](../hexfile.py)):

| Verificação | Resultado |
|---|---|
| Intel HEX válido: `:`, dígitos, tamanho dos registros, checksum, registro de fim | ✅ todos |
| Endereços dentro dos 32 KB e nada acima de `0x7000` | ✅ todos |
| Primeira instrução é `JMP` (`0x940C`), início da tabela de vetores do avr-gcc | ✅ todos |
| Descritores HID de teclado e mouse | ✅ todos |
| Coleção vendor `0xFF00` (canal de controle) | ✅ só no 2.0.0, como esperado |
| Device Descriptor do firmware com o PID da frequência | ✅ todos (teste `test_firmware_src`) |
| Compilado do fonte = arquivo publicado | ✅ os 4 (`tools/build_firmware.py`) |

Um arquivo com dados acima de `0x7000` é **recusado**. Antes, essa parte era
descartada em silêncio, e um firmware grande demais seria gravado cortado.

## 5. Achados

### 5.1 Descritor do core nos binários

Todos os binários têm **dois** Device Descriptors: o padrão do core (`bcdDevice 0100`)
e o do firmware (`HidCtl` ou `CdcIdentity`). Só o segundo é enviado. No 2.0.0 de
8 MHz, o descritor do core tem `PID 0001`. Ver
[USB.md](USB.md#descritor-duplicado-nos-binários).

### 5.2 Versões de 8 MHz

Compiladas com `F_CPU=8000000` e conferidas no binário, mas nunca rodaram numa placa
de 3,3 V. Só um teste real confirma:

- a enumeração USB (o PLL do USB usa outro divisor a 8 MHz);
- os tempos de teclado, mouse e cliques;
- a entrada no bootloader.

### 5.3 Fusíveis e bootloader

O programa nunca grava fusíveis nem a área do bootloader: o avrdude é chamado só com
`-U flash:w` e `-U flash:r`, com `-D` e com o arquivo recortado para `< 0x7000`. Um
teste automático confirma isso.

## 6. Licenças

O código-fonte dos firmwares está sob a GPL-3.0, como o resto do repositório. Os
binários incluem o core *Arduino AVR* e a biblioteca *Keyboard*, ambos sob a
LGPL-2.1.
