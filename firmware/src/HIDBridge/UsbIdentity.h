/*
 * UsbIdentity.h - identidade USB do dispositivo (ÚNICO lugar a editar).
 *
 * O módulo HidCtl serve o Device Descriptor e as strings a partir destes
 * valores, então eles valem independentemente do que a definição de placa
 * passar ao core. Mantenha HB_USB_VID/HB_USB_PID iguais aos de usb_ids.py,
 * que o programa usa para procurar o dispositivo.
 *
 * IMPORTANTE - VID/PID AUTORIZADOS
 *   O par padrão 1209:0001 é um "Test PID" do pid.codes. Segundo o pid.codes,
 *   ele é reservado para TESTES PRIVADOS: qualquer um pode usá-lo enquanto
 *   testa internamente, mas ele NÃO é único e NÃO pode ser usado em
 *   dispositivos redistribuídos, vendidos ou fabricados.
 *   Para uso definitivo, use um par autorizado:
 *     - um PID próprio do pid.codes (projetos open source: https://pid.codes/howto/), ou
 *     - um VID da sua organização junto ao USB-IF.
 *   Não use VIDs de terceiros (Arduino 0x2341, SparkFun 0x1B4F etc.).
 *
 * bcdDevice: aumente sempre que mudar o conjunto de interfaces/descritores.
 * O Windows guarda em cache a configuração por VID/PID/bcdDevice; um valor
 * novo força a reenumeração limpa.
 *
 * Observação: o bootloader Caterina tem identidade própria (gravada nele) e
 * aparece como porta COM só durante a gravação; isso não muda aqui.
 */
#pragma once

// Os valores podem ser trocados na compilação (-DHB_USB_PID=...). O Pro Micro
// HID Serial usa PID 0x0002 nas versões de 8 MHz (Pro Micro 3,3 V), para
// identificar a frequência da placa pela identidade USB.
#ifndef HB_USB_VID
#define HB_USB_VID           0x1209
#endif
#ifndef HB_USB_PID
#if F_CPU == 8000000L
#define HB_USB_PID           0x0002          // versão de 8 MHz (3,3 V)
#else
#define HB_USB_PID           0x0001
#endif
#endif
#define HB_USB_BCD_DEVICE    0x0200          // 2.00 = protocolo HID v2

#define HB_USB_MANUFACTURER  "HIDAutomation"
#if F_CPU == 8000000L
#define HB_USB_PRODUCT       "HIDBridge Pro Micro 3V3"
#else
#define HB_USB_PRODUCT       "HIDBridge Pro Micro"
#endif

// Número de série (iSerialNumber):
//   1 = único por chip: 20 dígitos hex dos bytes 0x0E..0x17 da linha de
//       assinatura do ATmega32U4 (o mesmo que o LUFA usa). Se o chip não tiver
//       esse valor gravado (tudo 0xFF/0x00), usa HB_USB_SERIAL.
//   0 = fixo: HB_USB_SERIAL (use um valor diferente por placa).
#define HB_USB_SERIAL_FROM_SIGROW  1
#define HB_USB_SERIAL        "HB-0001"

#if (HB_USB_VID == 0x1209) && (HB_USB_PID >= 0x0001) && (HB_USB_PID <= 0x0010)
#warning "HIDBridge: usando um Test PID do pid.codes (1209:0001-0010). Apenas para testes privados; nao redistribua. Veja UsbIdentity.h."
#endif
