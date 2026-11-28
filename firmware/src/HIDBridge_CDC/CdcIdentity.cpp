/*
 * CdcIdentity.cpp - ver CdcIdentity.h.
 */
#include "CdcIdentity.h"
#include "UsbIdentity.h"
#include <avr/boot.h>

#ifndef CDC_ENABLED
#error "Este firmware precisa da porta serial USB (CDC). Use a placa 'HIDBridge - Pro Micro (serial CDC, porta COM)'."
#endif

static const char _strManufacturer[] PROGMEM = HB_USB_MANUFACTURER;
static const char _strProduct[] PROGMEM = HB_USB_PRODUCT;
static const char _strSerial[] PROGMEM = HB_USB_SERIAL;

CdcIdentity_::CdcIdentity_() : PluggableUSBModule(0, 0, _epType), _serialReady(false) {
  _epType[0] = 0;
  _serial[0] = 0;
  PluggableUSB().plug(this);
}

void CdcIdentity_::buildSerial() {
  // Chamado com interrupções desligadas (interrupção USB ou bloco atômico).
  if (_serialReady) return;
  bool useFixed = true;
#if HB_USB_SERIAL_FROM_SIGROW
  static const char hex[] = "0123456789ABCDEF";
  bool all00 = true, allFF = true;
  for (uint8_t i = 0; i < 10; i++) {
    uint8_t b = boot_signature_byte_get(0x0E + i);
    if (b != 0x00) all00 = false;
    if (b != 0xFF) allFF = false;
    _serial[2 * i] = hex[b >> 4];
    _serial[2 * i + 1] = hex[b & 0x0F];
  }
  _serial[20] = 0;
  useFixed = all00 || allFF;   // chip sem número de série de fábrica
#endif
  if (useFixed) {
    strncpy_P(_serial, _strSerial, sizeof(_serial) - 1);
    _serial[sizeof(_serial) - 1] = 0;
  }
  _serialReady = true;
}

const char *CdcIdentity_::serialNumber() {
  uint8_t sreg = SREG;
  cli();
  buildSerial();
  SREG = sreg;
  return _serial;
}

int CdcIdentity_::sendStringDescriptor(const char *s, bool pgm) {
  // String descriptor: bLength, bDescriptorType=3, UTF-16LE (ASCII -> 2 bytes)
  uint8_t n = (uint8_t)(pgm ? strlen_P(s) : strlen(s));
  if (n > 126) n = 126;
  uint8_t hdr[2] = {(uint8_t)(2 + 2 * n), 3};
  if (USB_SendControl(0, hdr, 2) < 0) return -1;
  for (uint8_t i = 0; i < n; i++) {
    uint8_t w[2] = {(uint8_t)(pgm ? pgm_read_byte(s + i) : s[i]), 0};
    if (USB_SendControl(0, w, 2) < 0) return -1;
  }
  return 2 + 2 * n;
}

int CdcIdentity_::getInterface(uint8_t *) { return 0; }   // nenhuma interface própria

int CdcIdentity_::getDescriptor(USBSetup &setup) {
  if (setup.bmRequestType != (REQUEST_DEVICETOHOST | REQUEST_STANDARD | REQUEST_DEVICE)) return 0;
  if (setup.wValueH == USB_DEVICE_DESCRIPTOR_TYPE) {
    // Classe EF/02/01 (Interface Association Descriptor), exigida pela CDC.
    DeviceDescriptor d = D_DEVICE(0xEF, 0x02, 0x01, 64, HB_USB_VID, HB_USB_PID,
                                  HB_USB_BCD_DEVICE, IMANUFACTURER, IPRODUCT, ISERIAL, 1);
    return USB_SendControl(0, &d, sizeof(d));
  }
  if (setup.wValueH == USB_STRING_DESCRIPTOR_TYPE) {
    switch (setup.wValueL) {
      case IMANUFACTURER: return sendStringDescriptor(_strManufacturer, true);
      case IPRODUCT:      return sendStringDescriptor(_strProduct, true);
      case ISERIAL:       buildSerial(); return sendStringDescriptor(_serial, false);
      default:            return 0;  // 0 = idiomas: o core responde
    }
  }
  return 0;
}

bool CdcIdentity_::setup(USBSetup &) { return false; }

uint8_t CdcIdentity_::getShortName(char *) { return 0; }

CdcIdentity_ CdcIdentity;
