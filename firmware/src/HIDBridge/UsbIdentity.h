/*
 * UsbIdentity.h - USB identity of the device (the ONLY place to edit).
 *
 * The HidCtl module serves the Device Descriptor and the strings from these
 * values, so they apply regardless of what the board definition passes to
 * the core. Keep HB_USB_VID/HB_USB_PID equal to those in usb_ids.py, which the
 * program uses to find the device.
 *
 * IMPORTANT - AUTHORIZED VID/PID
 *   The default pair 1209:0001 is a pid.codes "Test PID". According to
 *   pid.codes, it is reserved for PRIVATE TESTING: anyone may use it while
 *   testing internally, but it is NOT unique and must NOT be used in devices
 *   that are redistributed, sold or manufactured.
 *   For permanent use, use an authorized pair:
 *     - your own pid.codes PID (open source projects: https://pid.codes/howto/), or
 *     - a VID of your organization from the USB-IF.
 *   Do not use third-party VIDs (Arduino 0x2341, SparkFun 0x1B4F etc.).
 *
 * bcdDevice: increase it whenever the set of interfaces/descriptors changes.
 * Windows caches the configuration per VID/PID/bcdDevice; a new value forces a
 * clean re-enumeration.
 *
 * Note: the Caterina bootloader has its own identity (stored in it) and only
 * shows up as a COM port while flashing; that does not change here.
 */
#pragma once

// The values can be overridden at build time (-DHB_USB_PID=...). Pro Micro HID
// Serial uses PID 0x0002 for the 8 MHz builds (Pro Micro 3.3 V), to identify
// the board's clock from its USB identity.
#ifndef HB_USB_VID
#define HB_USB_VID           0x1209
#endif
#ifndef HB_USB_PID
#if F_CPU == 8000000L
#define HB_USB_PID           0x0002          // 8 MHz build (3.3 V)
#else
#define HB_USB_PID           0x0001
#endif
#endif
#define HB_USB_BCD_DEVICE    0x0200          // 2.00 = HID protocol v2

#define HB_USB_MANUFACTURER  "HIDAutomation"
#if F_CPU == 8000000L
#define HB_USB_PRODUCT       "HIDBridge Pro Micro 3V3"
#else
#define HB_USB_PRODUCT       "HIDBridge Pro Micro"
#endif

// Serial number (iSerialNumber):
//   1 = unique per chip: 20 hex digits from bytes 0x0E..0x17 of the ATmega32U4
//       signature row (the same LUFA uses). If the chip does not have this
//       value programmed (all 0xFF/0x00), HB_USB_SERIAL is used.
//   0 = fixed: HB_USB_SERIAL (use a different value for each board).
#define HB_USB_SERIAL_FROM_SIGROW  1
#define HB_USB_SERIAL        "HB-0001"

#if (HB_USB_VID == 0x1209) && (HB_USB_PID >= 0x0001) && (HB_USB_PID <= 0x0010)
#warning "HIDBridge: using a pid.codes Test PID (1209:0001-0010). For private testing only; do not redistribute. See UsbIdentity.h."
#endif
