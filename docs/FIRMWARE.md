# Auditoria dos firmwares

Os quatro arquivos em `firmware/` foram auditados a partir dos binários. Nenhum
firmware foi alterado. "Testado" abaixo significa testado numa placa real; o resto é
evidência tirada do arquivo.

## 1. Resumo

| Arquivo | Modo | MHz | Bytes de programa | USB | Situação |
|---|---|---|---|---|---|
| `HIDBridge-2.0.0-hid-16MHz.hex` | HID | 16 | 14 324 (50 %) | `1209:0001` bcd `0200` | **testado em hardware** |
| `HIDBridge-2.0.0-hid-8MHz.hex` | HID | 8 | 14 330 (50 %) | `1209:0002` bcd `0200` | compilado, **não testado em hardware** |
| `HIDBridge-1.1.0-cdc-16MHz.hex` | Serial | 16 | 14 616 (51 %) | `1209:0001` bcd `0110` | **testado em hardware** (versão original da placa) |
| `HIDBridge-1.0.1-cdc-8MHz.hex` | Serial | 8 | 14 362 (50 %) | `1209:0002` bcd `0100` | compilado, **não testado em hardware** |

A área do aplicativo é de 28 672 bytes (`0x0000`–`0x6FFF`). Os 4 KB de cima são do
bootloader Caterina e nunca são gravados.

## 2. Verificações feitas em cada arquivo

O programa repete estas verificações antes de cada gravação
([`hexfile.validate_firmware`](../hexfile.py)):

| Verificação | Resultado nos 4 arquivos |
|---|---|
| Intel HEX válido: `:`, dígitos, tamanho dos registros, checksum, registro de fim | ✅ |
| Endereços dentro dos 32 KB | ✅ |
| Nada acima de `0x7000` (o firmware cabe sem invadir o bootloader) | ✅ |
| Primeira instrução é `JMP` (`0x940C`), início da tabela de vetores do avr-gcc | ✅ |
| Descritores HID de teclado e mouse (com rolagem horizontal, AC Pan) | ✅ |
| Coleção vendor `0xFF00` (canal de controle) | ✅ só nos 2.0.0, como esperado |
| Device Descriptor e strings coerentes com o modo e a frequência | ✅ (ver o ponto 3.2) |

Um arquivo com dados acima de `0x7000` é **recusado**. Antes desta revisão, essa parte
era descartada em silêncio, e um firmware grande demais seria gravado cortado.

## 3. Achados

### 3.1 O 1.1.0 (modo Serial, 16 MHz) só existe como binário

O código-fonte da versão 1.1.0 não está disponível. O arquivo veio do backup da placa
original, com a área do bootloader removida. Sabemos dele só o que se lê do binário
(versão, VID:PID, strings, descritores) e que a placa funcionou com ele antes da troca.
Não foi possível auditar o uso de SRAM nem o comportamento interno.

### 3.2 Descritor do core no binário de 8 MHz

O binário HID de 8 MHz contém o Device Descriptor padrão do core com `PID 0001`, além
do descritor real com `PID 0002`. Pelo código-fonte, só o segundo é enviado. Ver
[USB.md](USB.md#descritor-duplicado-no-binário-do-modo-hid).

### 3.3 Versões de 8 MHz

As versões de 8 MHz foram compiladas com `F_CPU=8000000` e conferidas no binário, mas
nunca rodaram numa placa de 3,3 V. Pontos que só um teste real confirma:

- a enumeração USB (o PLL do USB usa outro divisor a 8 MHz);
- os tempos de teclado, mouse e cliques;
- o comando `BOOT` e o retorno ao bootloader.

### 3.4 Fusíveis e bootloader

O programa nunca grava fusíveis nem a área do bootloader: o avrdude é chamado só com
`-U flash:w` (gravação) e `-U flash:r` (backup), com `-D` e com o arquivo recortado
para `< 0x7000`. Um teste automático confirma que a área do bootloader nunca é
gravada.

## 4. Como repetir a auditoria

```powershell
py -c "import hexfile, pathlib; [print(p.name, hexfile.validate_firmware(p)) for p in sorted(pathlib.Path('firmware').glob('*.hex'))]"
```

## 5. Licenças

Os binários incluem o core *Arduino AVR* e a biblioteca *Keyboard*, ambos sob a
LGPL-2.1.
