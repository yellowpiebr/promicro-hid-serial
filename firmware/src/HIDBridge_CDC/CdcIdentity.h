/*
 * CdcIdentity.h - USB identity of the serial firmware, without a core patch.
 *
 * PluggableUSB module with no interfaces and no endpoints. The Arduino AVR
 * core (1.8.x) asks the modules before answering a descriptor request
 * (USB_SendDescriptor -> PluggableUSB().getDescriptor), so this module answers
 * the Device Descriptor (with its own bcdDevice) and the manufacturer/product/
 * serial number strings. The CDC, keyboard and mouse interfaces still belong
 * to the core, the Keyboard library and MouseEx.
 *
 * Replaces the USBCore.cpp patch used by version 1.1.0.
 */
#pragma once

#include <Arduino.h>
#include "PluggableUSB.h"

class CdcIdentity_ : public PluggableUSBModule {
 public:
  CdcIdentity_();
  /** Serial number served to the PC (20 hex digits, or the fixed value). */
  const char *serialNumber();

 protected:
  int getInterface(uint8_t *interfaceCount) override;
  int getDescriptor(USBSetup &setup) override;
  bool setup(USBSetup &setup) override;
  uint8_t getShortName(char *name) override;

 private:
  void buildSerial();
  int sendStringDescriptor(const char *s, bool pgm);
  uint8_t _epType[1];
  char _serial[21];
  bool _serialReady;
};

extern CdcIdentity_ CdcIdentity;
