/*
 * UsbIdentity.h - identidade USB do firmware serial (ÚNICO lugar a editar).
 *
 * O módulo CdcIdentity serve o Device Descriptor e as strings a partir destes
 * valores, sem patch no core. Mantenha HB_USB_VID/HB_USB_PID iguais aos de
 * usb_ids.py, que o programa usa para reconhecer a placa e a frequência.
 *
 * IMPORTANTE - VID/PID AUTORIZADOS
 *   O par 1209:0001/0002 é um "Test PID" do pid.codes, reservado para TESTES
 *   PRIVADOS: não é único e NÃO pode ser usado em dispositivos redistribuídos,
 *   vendidos ou fabricados. Para isso, peça um PID próprio
 *   (https://pid.codes/howto/) ou use um VID da sua organização (USB-IF).
 *   Não use VIDs de terceiros (Arduino 0x2341, SparkFun 0x1B4F etc.).
 *
 * bcdDevice: aumente sempre que mudar o conjunto de interfaces/descritores.
 */
#pragma once

#ifndef HB_USB_VID
#define HB_USB_VID           0x1209
#endif
#ifndef HB_USB_PID
#if F_CPU == 8000000L
#define HB_USB_PID           0x0002          // versão de 8 MHz (3,3 V)
#else
#define HB_USB_PID           0x0001          // versão de 16 MHz (5 V)
#endif
#endif
#define HB_USB_BCD_DEVICE    0x0120          // 1.20 = firmware serial 1.2.0

#define HB_USB_MANUFACTURER  "HIDAutomation"
#if F_CPU == 8000000L
#define HB_USB_PRODUCT       "HIDAutomation Bridge 3V3"
#else
#define HB_USB_PRODUCT       "HIDAutomation Bridge"
#endif

// Número de série (iSerialNumber): 20 dígitos hex dos bytes 0x0E..0x17 da
// linha de assinatura do ATmega32U4. Se o chip não tiver esse valor gravado
// (tudo 0x00/0xFF), usa HB_USB_SERIAL. Com 0, usa sempre HB_USB_SERIAL.
#define HB_USB_SERIAL_FROM_SIGROW  1
#define HB_USB_SERIAL        "HA00000000"

#if (HB_USB_VID == 0x1209) && (HB_USB_PID >= 0x0001) && (HB_USB_PID <= 0x0010)
#warning "HIDBridge: usando um Test PID do pid.codes (1209:0001-0010). Apenas para testes privados; nao redistribua. Veja UsbIdentity.h."
#endif
