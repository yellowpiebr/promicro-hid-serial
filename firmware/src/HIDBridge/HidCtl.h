/*
 * HidCtl.h - PC <-> firmware control channel over USB HID (vendor-defined).
 *
 * Replaces the CDC serial port. It is a PluggableUSB module of its own (the
 * same mechanism as MouseEx and the core's HID library), with:
 *
 *   Generic HID interface (class 3, subclass 0, protocol 0)
 *     Application collection Usage Page 0xFF00 (vendor), Usage 0x01
 *       Report ID 1: Feature 63 bytes  -> commands (SET) and responses (GET)
 *       Report ID 2: Input   15 bytes  -> spontaneous events
 *     Interrupt IN endpoint, 16 bytes, bInterval 2 ms (required by the HID
 *     specification; used for events)
 *
 * Feature Reports travel over the control endpoint (EP0). The core handles
 * setup requests in the USB_COM_vect interrupt, so SET/GET_FEATURE are served
 * even while loop() runs a long command - that is how the emergency stop
 * arrives immediately.
 *
 * The module also serves the Device Descriptor and the manufacturer, product
 * and serial number strings from UsbIdentity.h (the core asks the PluggableUSB
 * modules before using its own descriptors).
 *
 * Why not the core's HID library: HID_::setup() does not implement
 * GET_REPORT/SET_REPORT (they are a "TODO" in the AVR core 1.8.x).
 */
#pragma once
#include <Arduino.h>
#include <HID.h>
#include "Protocol.h"

#if !defined(_USING_HID)
#error "Board without native USB. Use a Pro Micro, Leonardo or Micro (ATmega32U4)."
#endif

#define HIDCTL_EP_SIZE      16
#define HIDCTL_INTERVAL_MS  2

/**
 * Called INSIDE the USB interrupt with the received Feature Report
 * (HB_REPORT_LEN bytes, report[0] = Report ID). Must be fast and must not
 * send USB reports.
 */
typedef void (*HidCtlSetHandler)(const uint8_t *report);

class HidCtl_ : public PluggableUSBModule {
 public:
  HidCtl_();
  /**
   * @param onSet      command handler (interrupt context)
   * @param response   HB_REPORT_LEN-byte buffer returned by GET_FEATURE.
   *                   Code that changes it outside the interrupt must do so
   *                   with interrupts disabled (ATOMIC_BLOCK).
   */
  void begin(HidCtlSetHandler onSet, const uint8_t *response);
  /** Sends an event Input Report (HB_EVENT_LEN bytes). Outside the ISR only. */
  int sendEvent(const uint8_t *report);
  /** millis() of the last class request received on this interface. */
  unsigned long lastActivityMs() const;
  uint8_t interfaceNumber() const { return pluggedInterface; }
  uint8_t endpointNumber() const { return pluggedEndpoint; }
  /** Active USB configuration (0 = not configured by the host yet). */
  static uint8_t configuration();
  /** Advertised serial number (RAM, zero-terminated). */
  const char *serialNumber();

 protected:
  bool setup(USBSetup &setup) override;
  int getInterface(uint8_t *interfaceCount) override;
  int getDescriptor(USBSetup &setup) override;
  uint8_t getShortName(char *name) override;

 private:
  uint8_t _epType[1];
  HidCtlSetHandler _onSet;
  const uint8_t *_response;
  volatile uint8_t _idle;
  volatile unsigned long _lastActivity;

  char _serial[21];
  bool _serialReady;

  int sendDeviceDescriptor();
  int sendStringDescriptor(const char *s, bool pgm);
  void buildSerial();
};

extern HidCtl_ HidCtl;
