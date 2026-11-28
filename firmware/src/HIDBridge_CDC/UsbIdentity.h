/*
 * UsbIdentity.h - USB identity of the serial firmware (the ONLY place to edit).
 *
 * The CdcIdentity module serves the Device Descriptor and the strings from
 * these values, without a core patch. Keep HB_USB_VID/HB_USB_PID equal to those
 * in usb_ids.py, which the program uses to recognize the board and its clock.
 *
 * IMPORTANT - AUTHORIZED VID/PID
 *   The pair 1209:0001/0002 is a pid.codes "Test PID", reserved for PRIVATE
 *   TESTING: it is not unique and must NOT be used in devices that are
 *   redistributed, sold or manufactured. For that, request your own PID
 *   (https://pid.codes/howto/) or use a VID of your organization (USB-IF).
 *   Do not use third-party VIDs (Arduino 0x2341, SparkFun 0x1B4F etc.).
 *
 * bcdDevice: increase it whenever the set of interfaces/descriptors changes.
 */
#pragma once

#ifndef HB_USB_VID
#define HB_USB_VID           0x1209
#endif
#ifndef HB_USB_PID
#if F_CPU == 8000000L
#define HB_USB_PID           0x0002          // 8 MHz build (3.3 V)
#else
#define HB_USB_PID           0x0001          // 16 MHz build (5 V)
#endif
#endif
#define HB_USB_BCD_DEVICE    0x0120          // 1.20 = serial firmware 1.2.0

#define HB_USB_MANUFACTURER  "HIDAutomation"
#if F_CPU == 8000000L
#define HB_USB_PRODUCT       "HIDAutomation Bridge 3V3"
#else
#define HB_USB_PRODUCT       "HIDAutomation Bridge"
#endif

// Serial number (iSerialNumber): 20 hex digits from bytes 0x0E..0x17 of the
// ATmega32U4 signature row. If the chip does not have this value programmed
// (all 0x00/0xFF), HB_USB_SERIAL is used. With 0, HB_USB_SERIAL is always used.
#define HB_USB_SERIAL_FROM_SIGROW  1
#define HB_USB_SERIAL        "HA00000000"

#if (HB_USB_VID == 0x1209) && (HB_USB_PID >= 0x0001) && (HB_USB_PID <= 0x0010)
#warning "HIDBridge: using a pid.codes Test PID (1209:0001-0010). For private testing only; do not redistribute. See UsbIdentity.h."
#endif
