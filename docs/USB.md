# Identidade USB: auditoria de VID/PID

Todos os identificadores ficam num só lugar: [`usb_ids.py`](../usb_ids.py).

## 1. Identificadores dos firmwares deste projeto

| Firmware | VID:PID | bcdDevice | Classe | Frequência |
|---|---|---|---|---|
| HIDBridge 2.0.0, modo HID | `1209:0001` | `0200` | 00 (por interface) | 16 MHz |
| HIDBridge 2.0.0, modo HID | `1209:0002` | `0200` | 00 (por interface) | 8 MHz |
| HIDBridge 1.1.0, modo Serial | `1209:0001` | `0110` | EF/02/01 (IAD, com CDC) | 16 MHz |
| HIDBridge 1.0.1, modo Serial | `1209:0002` | `0100` | EF/02/01 (IAD, com CDC) | 8 MHz |

Strings: fabricante `HIDAutomation`; produto `HIDBridge Pro Micro` (16 MHz) ou
`HIDBridge Pro Micro 3V3` (8 MHz, modo HID). No modo Serial: `HIDAutomation Bridge`
(1.1.0) ou `HIDBridge CDC 3V3` (1.0.1).

Os valores foram lidos dos binários em `firmware/` (Device Descriptor e strings) e,
para o modo HID a 16 MHz, confirmados numa placa real (tabela no
[README](../README.md#identidade-usb)).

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

### Descritor duplicado no binário do modo HID

Os binários do modo HID contêm **dois** Device Descriptors:

| Binário | Endereço | VID:PID | bcdDevice | Origem |
|---|---|---|---|---|
| 2.0.0, 16 MHz | `0x014A` | `1209:0001` | `0100` | padrão do core do Arduino |
| 2.0.0, 16 MHz | `0x36F3` | `1209:0001` | `0200` | `HidCtl::sendDeviceDescriptor()` |
| 2.0.0, 8 MHz | `0x014E` | `1209:0001` | `0100` | padrão do core do Arduino |
| 2.0.0, 8 MHz | `0x36F9` | `1209:0002` | `0200` | `HidCtl::sendDeviceDescriptor()` |

O firmware intercepta o pedido do Device Descriptor e responde com o do `HidCtl`; o
do core fica no binário, mas não é enviado. Na placa de 16 MHz o Windows mostra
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
