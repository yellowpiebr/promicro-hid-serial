# Protocolo de controle do firmware HIDBridge 2.x (modo HID)

Este documento descreve o canal de controle do firmware em **modo HID**. O programa
usa só três comandos (`VERSION`, `USB` e `BOOT`), implementados em
[`hidproto.py`](../hidproto.py). O protocolo **não foi alterado** por este projeto: é o
mesmo do firmware e de outros programas clientes.

O firmware em **modo Serial** (1.x, CDC) usa um protocolo de texto na porta COM
(por exemplo `0 INFO`). Ele só é usado aqui para ler a versão.

## 1. Interfaces USB

O dispositivo é composto (`bDeviceClass 0x00`) e só usa drivers do Windows
(usbccgp, hidusb, kbdhid, mouhid).

| Interface | Função | Endpoint |
|---|---|---|
| 0 | teclado (biblioteca Keyboard) | IN de interrupção, 1 ms |
| 1 ou 2 | mouse, 5 botões, rolagem V/H | IN de interrupção, 1 ms |
| 2 ou 1 | **canal de controle** (vendor-defined) | IN de interrupção, 2 ms |

A ordem entre o mouse e o canal de controle depende do binário. O comando `USB`
informa os números reais.

## 2. Coleção do canal de controle

```
06 00 FF   Usage Page (Vendor Defined 0xFF00)
09 01      Usage (0x01)
A1 01      Collection (Application)
15 00        Logical Minimum (0)
26 FF 00     Logical Maximum (255)
75 08        Report Size (8)
85 01        Report ID (1)
09 02        Usage (0x02)
95 3F        Report Count (63)
B1 02        Feature (Data,Var,Abs)   -> comando/resposta, 64 bytes com o ID
85 02        Report ID (2)
09 03        Usage (0x03)
95 0F        Report Count (15)
81 02        Input (Data,Var,Abs)     -> eventos, 16 bytes com o ID
C0         End Collection
```

No Windows, cada coleção de nível superior é um dispositivo HID separado. O programa
abre **só** a coleção `Usage Page 0xFF00 / Usage 0x01` (constantes em
[`usb_ids.py`](../usb_ids.py)). O teclado e o mouse ficam com o Windows.

## 3. Feature Report ID 1 (64 bytes, os dois sentidos)

| Byte | Campo | Comando (SET_FEATURE) | Resposta (GET_FEATURE) |
|---|---|---|---|
| 0 | Report ID | 1 | 1 |
| 1 | versão do protocolo | 2 | 2 |
| 2 | comando | `CMD_*` | eco |
| 3 | subcomando | | eco |
| 4–5 | sequência (uint16 LE) | 1…65535 (0 = sem deduplicação) | eco |
| 6 | status | 0 | `ST_*` |
| 7 | tamanho dos dados | 0…55 | 0…55 |
| 8–62 | dados | argumentos (binário LE) | texto ASCII |
| 63 | CRC-8 | dos bytes 1…62 | dos bytes 1…62 |

**CRC-8:** polinômio `0x07`, valor inicial 0 (CRC-8/SMBUS). O valor de verificação
de `"123456789"` é `0xF4` (há um teste automático para isso).

## 4. Ciclo de um comando

```
PC                                       firmware
SET_FEATURE {cmd, seq=N, dados, CRC} ──► valida CRC e versão, deduplica por seq
GET_FEATURE ◄── {N, QUEUED}                aceito
GET_FEATURE ◄── {N, BUSY}                  executando
GET_FEATURE ◄── {N, OK, "texto"}  ou  {N, <status de erro>}
```

- Um comando por vez.
- O PC começa num `seq` aleatório. Uma resposta só vale se trouxer o mesmo `seq` e o
  mesmo comando.
- Uma resposta com CRC errado é descartada e lida de novo.
- `hidproto.command()` espera até o prazo (padrão 2 s) e levanta `HidProtocolError`
  em caso de status de erro, versão diferente ou tempo esgotado.

## 5. Status (byte 6)

| Valor | Nome | Significado |
|---|---|---|
| 0x00 | NONE | nenhum comando desde que a placa ligou |
| 0x01 | QUEUED | aceito, aguardando execução |
| 0x02 | BUSY | em execução |
| 0x03 | OK | concluído (dados = texto opcional) |
| 0x10 | BADARGS | argumentos inválidos |
| 0x11 | UNKNOWN | comando/subcomando desconhecido |
| 0x12 | ABORTED | interrompido pela emergência |
| 0x13 | SAFEMODE | botão físico pressionado (pino 2 no GND) |
| 0x14 | KEYFULL | mais de 6 teclas ao mesmo tempo |
| 0x15 | BADCRC | relatório corrompido |
| 0x16 | BADVERSION | versão de protocolo diferente |

## 6. Comandos

Os marcados com ✔ são usados por este programa. Os demais estão listados só como
referência do firmware.

| Cód. | Comando | Sub | Dados | Resposta OK | |
|---|---|---|---|---|---|
| 0x01 | PING | 0 | – | `PONG` | |
| 0x02 | STAT | 0 / 1 | – | estado / contadores | |
| 0x03 | USB | 0 | – | `vid=1209 pid=0001 bcd=0200 cfg=1 if=<mouse>,<controle> ep=<n>` | ✔ |
| | | 1 / 2 / 3 | – | fabricante / produto / nº de série | |
| 0x04 | VERSION | 0 | – | `HIDBridge 2.0.0 proto=2` | ✔ |
| 0x05 | RESET | 0 / 1 / 2 | – | solta teclas e botões | |
| 0x06 | CONFIG | 1 / 2 | u32 ms | tempo HOLD / vigia LINK | |
| 0x10 | KEY | 1…4 | vários | teclado | |
| 0x20 | MOUSE | 1…6 | vários | mouse | |
| 0x7E | BOOT | 0 | ASCII `"BOOT"` | OK e, ~250 ms depois, reinicia no bootloader | ✔ |
| 0x7F | EMERGENCY | 0 | – | aborta tudo, sem resposta própria | |

O texto `"BOOT"` nos dados evita que um relatório corrompido ou um programa errado
coloque a placa no bootloader por acidente.

## 7. Eventos (Input Report ID 2, 16 bytes)

`[0]=2`, `[1]` versão, `[2]` evento, `[3]` argumento, `[4–5]` sequência,
`[6–14]` texto, `[15]` CRC-8 dos bytes 1…14.

| Evento | Arg | Texto | Quando |
|---|---|---|---|
| 1 ABORT | 1 HOST / 2 BUTTON | `HOST` / `BUTTON` | emergência atendida |
| 2 TIMEOUT | – | `released` | auto-liberação HOLD |
| 3 LINK | – | `lost` | vigia de conexão disparou |

Este programa não lê eventos.

## 8. BOOT: entrar no bootloader sem porta COM

Sem CDC não existe o reset de 1200 bps. O comando `BOOT` faz o que o core do Arduino
faria com esse toque:

1. grava a chave `0x7777` na posição mágica do Caterina;
2. desconecta do barramento USB;
3. reinicia por watchdog.

O Caterina fica ativo por cerca de 8 s numa porta COM própria. É nela que o avrdude
grava (`avr109`, 57600 bps).

## 9. Exemplo

```
PC  SET  01 02 04 00 7A 3C 00 00 ...                         VERSION seq=0x3C7A
PC  GET  01 02 04 00 7A 3C 01 00 ...                         QUEUED
PC  GET  01 02 04 00 7A 3C 03 17 "HIDBridge 2.0.0 proto=2"   OK
```
