# Identidade USB: auditoria de VID/PID

Todos os identificadores ficam num só lugar: [`usb_ids.py`](../usb_ids.py).

## 1. Identificadores dos firmwares deste projeto

| Firmware | VID:PID | bcdDevice | Classe | Frequência |
|---|---|---|---|---|
| HIDBridge 2.0.0, modo HID | `1209:0001` | `0200` | 00 (por interface) | 16 MHz |
| HIDBridge 2.0.0, modo HID | `1209:0002` | `0200` | 00 (por interface) | 8 MHz |
| HIDBridge 1.2.0, modo Serial | `1209:0001` | `0120` | EF/02/01 (IAD, com CDC) | 16 MHz |
| HIDBridge 1.2.0, modo Serial | `1209:0002` | `0120` | EF/02/01 (IAD, com CDC) | 8 MHz |
| *1.1.0, antigo, não usado* | `1209:0001` | `0110` | EF/02/01 | 16 MHz |

Strings:

| Modo | Fabricante | Produto (16 MHz / 8 MHz) | Nº de série |
|---|---|---|---|
| HID 2.0.0 | `HIDAutomation` | `HIDBridge Pro Micro` / `HIDBridge Pro Micro 3V3` | 20 dígitos hex do chip |
| Serial 1.2.0 | `HIDAutomation` | `HIDAutomation Bridge` / `HIDAutomation Bridge 3V3` | 20 dígitos hex do chip |

O número de série vem dos bytes `0x0E`–`0x17` da linha de assinatura do ATmega32U4.
Assim, a mesma placa tem o mesmo número nos dois modos. Num chip sem esse valor
gravado, os firmwares usam um número fixo (`HB-0001` no HID, `HA00000000` no Serial).

Os valores ficam em `firmware/src/*/UsbIdentity.h`. Um teste automático confere que
eles e os binários publicados batem com `usb_ids.py`.

### VID 0x1209 e os Test PIDs

`0x1209` é o VID do [pid.codes](https://pid.codes), que distribui PIDs para projetos
abertos. Os PIDs `0x0001`–`0x0010` são **Test PIDs**:

- reservados para **testes privados**;
- **não são únicos**: outros projetos de teste usam os mesmos;
- **não podem** ser usados em dispositivos distribuídos, vendidos ou fabricados.

Para distribuir placas com este firmware, peça um PID próprio em
[pid.codes/howto](https://pid.codes/howto/) ou use um VID registrado no USB-IF, e
troque o PID nos firmwares e em `usb_ids.py`.

### A frequência vem do PID

O PID `0001` é sempre a versão de 16 MHz e o `0002` a de 8 MHz. Um firmware que
funciona no USB prova que o cristal tem a frequência para a qual ele foi compilado.
O programa usa isso para escolher a versão certa e, por segurança, ainda confere a
identidade do bootloader antes de gravar.

### Descritor duplicado nos binários

Todos os binários contêm **dois** Device Descriptors:

| Binário | Endereço | VID:PID | bcdDevice | Origem |
|---|---|---|---|---|
| HID 2.0.0, 16 MHz | `0x014A` | `1209:0001` | `0100` | padrão do core do Arduino |
| HID 2.0.0, 16 MHz | `0x36F3` | `1209:0001` | `0200` | `HidCtl` |
| HID 2.0.0, 8 MHz | `0x014E` | `1209:0001` | `0100` | padrão do core do Arduino |
| HID 2.0.0, 8 MHz | `0x36F9` | `1209:0002` | `0200` | `HidCtl` |
| Serial 1.2.0, 16 MHz | `0x017C` | `1209:0001` | `0100` | padrão do core do Arduino |
| Serial 1.2.0, 16 MHz | `0x39E5` | `1209:0001` | `0120` | `CdcIdentity` |
| Serial 1.2.0, 8 MHz | `0x0180` | `1209:0002` | `0100` | padrão do core do Arduino |
| Serial 1.2.0, 8 MHz | `0x39EF` | `1209:0002` | `0120` | `CdcIdentity` |

O core pergunta aos módulos PluggableUSB antes de usar o próprio descritor. O `HidCtl`
(modo HID) e o `CdcIdentity` (modo Serial) respondem, e o descritor do core fica no
binário, mas não é enviado. Na placa de 16 MHz, em modo HID, o Windows mostra
`bcdDevice 0200`, o que confirma isso.

No binário de **8 MHz** o descritor do core diz `PID 0001`, que é o PID da versão de
16 MHz. Se ele fosse enviado, a placa de 8 MHz seria tratada como de 16 MHz. Pelo
código-fonte isso não acontece, mas **não foi testado numa placa de 3,3 V**. O
programa tem uma segunda proteção: a frequência sempre é confirmada pelo bootloader
antes da gravação.

## 2. Identificadores de terceiros (só para reconhecer)

Nenhum firmware deste projeto se apresenta com estes identificadores. Eles servem
apenas para **reconhecer** bootloaders e placas que já existem. Não há imitação de
identidade (spoofing).

| VID:PID | O que é | Frequência |
|---|---|---|
| `2341:0036`, `2A03:0036` | bootloader Caterina do Arduino Leonardo | 16 MHz |
| `2341:0037` | bootloader do Arduino Micro | 16 MHz |
| `1B4F:9205` | bootloader do SparkFun Pro Micro 5 V | 16 MHz |
| `1B4F:9203` | bootloader do SparkFun Pro Micro 3,3 V | 8 MHz |
| `2341:8036`, `2A03:8036` | sketch do Leonardo | 16 MHz |
| `2341:8037`, `2A03:8037` | sketch do Micro | 16 MHz |
| `1B4F:9206` | sketch do SparkFun Pro Micro 5 V | 16 MHz |
| `1B4F:9204` | sketch do SparkFun Pro Micro 3,3 V | 8 MHz |

Portas COM com estes VIDs, ou com o VID `239A` (Adafruit), são aceitas como "placa
compatível". Qualquer outra porta serial é ignorada.

Bootloaders desconhecidos (por exemplo, clones que usam o VID de 16 MHz numa placa
de 8 MHz) não indicam a frequência. Nesses casos, o programa usa a frequência do
firmware em execução e **bloqueia a gravação** se nenhuma das duas puder ser
confirmada.

## 3. Informações mostradas pelo programa

A aba **Placa** mostra: firmware e modo (HID ou HID + CDC), VID:PID com o nome do
fabricante do VID, fabricante e produto (strings USB), número de série, frequência,
interfaces e a conexão (caminho HID ou porta COM).

- No modo HID, os dados vêm da API HID do Windows (`HidD_Get*String`).
- No modo Serial, vêm do registro do Windows e do PnP.
