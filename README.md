# Pro Micro HID Serial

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
coloca a placa no modo de gravação sozinho e grava a versão certa do firmware.
O bootloader da placa nunca é alterado.

---

## Sumário

- [Recursos](#recursos)
- [Placas suportadas](#placas-suportadas)
- [Requisitos](#requisitos)
- [Como usar](#como-usar)
- [Como funciona](#como-funciona)
- [Segurança](#segurança)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Gerar um executável (opcional)](#gerar-um-executável-opcional)
- [Identidade USB](#identidade-usb)
- [Limitações conhecidas](#limitações-conhecidas)
- [Licença](#licença)

## Recursos

- **Troca de modo em um clique:** *Ativar modo HID* e *Ativar modo Serial*.
- **Detecção automática da placa**, sem abrir a porta COM nem enviar comandos.
  Assim ela não atrapalha outro programa conectado.
- **Seleção automática da frequência:** grava a versão de 16 MHz ou de 8 MHz conforme
  a placa, e **bloqueia a gravação** se a frequência não puder ser confirmada.
- **Entrada automática no bootloader:**
  - pelo comando `BOOT` via USB HID, no firmware em modo HID;
  - pelo reset de 1200 bps da porta COM, no firmware em modo Serial.
  - Se a placa não responder, o programa pede o reset manual (dois toques de RST no GND).
- **Gravação verificada** byte a byte pelo avrdude.
- **Bootloader preservado:** a área do bootloader (0x7000–0x7FFF) é recortada do
  arquivo antes da gravação.
- **Sem dependências:** só a biblioteca padrão do Python (tkinter, ctypes) e as DLLs
  do Windows (`setupapi`, `hid`, `kernel32`). Não usa pyserial nem hidapi.
- **Interface simples**, com registro em linguagem comum e modo *Só simular*.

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
- **Python 3.10 ou mais novo**, com o tkinter, que vem no instalador oficial.
- **avrdude:** o programa usa o que vem com o
  [Arduino IDE](https://www.arduino.cc/en/software), no pacote *Arduino AVR Boards*
  (em `%LOCALAPPDATA%\Arduino15\packages\arduino\tools\avrdude\`).
- Nenhum driver adicional: o Windows já traz os drivers de HID e de porta COM.

## Como usar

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

1. Conecte **só a placa que vai ser gravada**. O quadro **Placa agora** mostra o modo
   atual e a frequência.
2. Clique em **Ativar modo HID** ou **Ativar modo Serial** e confirme.
3. Acompanhe as etapas no registro. No fim, a placa volta no modo escolhido.

| Opção | Para que serve |
|---|---|
| **Reset manual (RST no GND)** | quando a placa não responde ao modo automático (firmware travado ou desconhecido) |
| **Só simular (não grava)** | mostra o que seria feito, sem alterar a placa |

Para testar a detecção sem gravar nada:

```powershell
py promicro_gui.py --autoteste
```

## Como funciona

```
 ┌─────────────────┐   1. detecta (registro do Windows + coleção HID 0xFF00)
 │  Pro Micro HID  │   2. entra no bootloader (BOOT via HID │ 1200 bps │ manual)
 │     Serial      │   3. confirma a frequência pelo bootloader Caterina
 │   (tkinter)     │   4. recorta a área do bootloader e grava com o avrdude
 └────────┬────────┘   5. espera a placa voltar e confirma o modo
          │
          ▼
  avrdude (avr109, 57600) ──► bootloader Caterina ──► firmware novo
```

1. **Detecção.** A placa é identificada pela identidade USB:
   - no **modo HID**, pela coleção *vendor-defined* (Usage Page `0xFF00`), lida com
     a API HID do Windows;
   - no **modo Serial**, pelo VID/PID da porta COM, lido no registro do Windows.
2. **Frequência.** Vem da identidade USB:
   - o PID `0001` indica 16 MHz e o PID `0002` indica 8 MHz;
   - os sketches de fábrica (Leonardo, Micro, SparkFun) também são reconhecidos;
   - a identidade do bootloader confirma, e ela tem a palavra final.
3. **Bootloader.**
   - No modo HID, o programa envia o comando `BOOT` (Feature Report ID 1, CRC-8).
   - No modo Serial, abre e fecha a porta a 1200 bps.
   - O bootloader Caterina fica ativo por cerca de 8 s, numa porta COM própria.
4. **Gravação.**
   - O arquivo Intel HEX é recortado para a área do aplicativo (`< 0x7000`).
   - O avrdude grava com o protocolo `avr109` e verifica.

## Segurança

- **Frequência protegida.** Um firmware de 16 MHz numa placa de 8 MHz, ou o contrário,
  deixa o USB sem funcionar. Por isso o programa:
  - escolhe a versão pela frequência detectada;
  - **cancela antes de gravar** se a frequência não tiver versão ou não puder ser
    confirmada.
- **Bootloader e fusíveis nunca são alterados.** Mesmo depois de uma gravação ruim, a
  placa sempre pode ser recuperada com o reset duplo.
- **Uma placa por vez:** com mais de uma placa compatível conectada, a gravação é
  recusada, para não gravar a placa errada.
- **Porta certa:** só uma porta de bootloader conhecido, ou de placa com VID de
  Arduino/compatível, é usada na gravação. Outros dispositivos seriais são ignorados.
- **Sem dados pessoais:** o programa não acessa a internet. Ele só cria um `erro.log` na
  pasta do programa se ocorrer um erro inesperado.

## Estrutura do projeto

```
promicro-hid-serial/
├─ Pro Micro HID Serial.pyw   abridor sem console (erros vão para erro.log)
├─ promicro_gui.py            interface gráfica (tkinter)
├─ fwflash.py                 núcleo: detecção, bootloader, Intel HEX, avrdude
└─ firmware/
   ├─ HIDBridge-2.0.0-hid-16MHz.hex   modo HID, 16 MHz  (USB 1209:0001)
   ├─ HIDBridge-2.0.0-hid-8MHz.hex    modo HID, 8 MHz   (USB 1209:0002)
   ├─ HIDBridge-1.1.0-cdc-16MHz.hex   modo Serial, 16 MHz (USB 1209:0001)
   └─ HIDBridge-1.0.1-cdc-8MHz.hex    modo Serial, 8 MHz  (USB 1209:0002)
```

## Gerar um executável (opcional)

Para ter um `.exe` único que roda sem Python e com o avrdude embutido:

```powershell
py -m pip install pyinstaller
```

```powershell
$av = (Get-ChildItem "$env:LOCALAPPDATA\Arduino15\packages\arduino\tools\avrdude" -Directory | Select-Object -Last 1).FullName
```

```powershell
py -m PyInstaller --onefile --windowed --name "Pro Micro HID Serial" --paths . --add-data "firmware\*.hex;firmware" --add-binary "$av\bin\avrdude.exe;avrdude" --add-data "$av\etc\avrdude.conf;avrdude" --add-data "$av\LICENSE.txt;avrdude" --hidden-import promicro_gui --hidden-import fwflash "Pro Micro HID Serial.pyw"
```

O executável fica em `dist\`. Para conferir os recursos embutidos:

```powershell
Start-Process ".\dist\Pro Micro HID Serial.exe" -ArgumentList "--verificar", "verificacao.txt" -Wait; Get-Content .\verificacao.txt
```

> O avrdude é distribuído sob a licença GPL. Ao distribuir o `.exe` com ele embutido,
> mantenha a licença do avrdude junto.

## Identidade USB

Os firmwares usam o VID `0x1209` ([pid.codes](https://pid.codes)) com os **Test PIDs**
`0x0001` (16 MHz) e `0x0002` (8 MHz).

O pid.codes reserva esses PIDs para **testes privados**: eles não são únicos e **não**
devem ser usados em dispositivos distribuídos, vendidos ou fabricados. Para um produto,
solicite um PID próprio em [pid.codes](https://pid.codes/howto/) ou use um VID
registrado no USB-IF.

## Limitações conhecidas

- Somente **Windows**: a detecção e o acesso HID usam APIs do Windows.
- As versões de **8 MHz** dos firmwares foram compiladas e conferidas, mas **ainda não
  foram testadas** numa placa de 3,3 V.
- O firmware de modo Serial a 16 MHz (1.1.0) está disponível apenas como binário.
- O programa troca o firmware, mas **não envia comandos de teclado e mouse**. Isso é
  papel do software que controla a placa em cada modo.

## Licença

Copyright (C) 2026 yellowpiebr

O código deste repositório (`*.py` e `*.pyw`) é software livre: você pode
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
