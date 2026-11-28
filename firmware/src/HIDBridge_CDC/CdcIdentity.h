/*
 * CdcIdentity.h - identidade USB do firmware serial, sem patch no core.
 *
 * Módulo PluggableUSB sem interfaces nem endpoints. O core do Arduino AVR
 * (1.8.x) pergunta aos módulos antes de responder um descritor
 * (USB_SendDescriptor -> PluggableUSB().getDescriptor), então este módulo
 * responde o Device Descriptor (com bcdDevice próprio) e as strings
 * fabricante/produto/número de série. As interfaces CDC, teclado e mouse
 * continuam sendo do core, da biblioteca Keyboard e do MouseEx.
 *
 * Substitui o patch em USBCore.cpp usado pela versão 1.1.0.
 */
#pragma once

#include <Arduino.h>
#include "PluggableUSB.h"

class CdcIdentity_ : public PluggableUSBModule {
 public:
  CdcIdentity_();
  /** Número de série servido ao PC (20 dígitos hex, ou o valor fixo). */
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
