/*
 * MouseEx.cpp - implementation of the HID mouse on its own interface (see MouseEx.h).
 *
 * Follows the same structure as HID_ (libraries/HID/src/HID.cpp in the AVR
 * core), with three differences:
 *   - Interface Descriptor with Boot subclass (1) and Mouse protocol (2);
 *   - report without a Report ID (required by the boot format);
 *   - GET_REPORT / GET_PROTOCOL / GET_IDLE return real data and SET_IDLE
 *     reads the rate from the high byte of wValue (HID 1.11, 7.2.4).
 */
#include "MouseEx.h"

static const uint8_t _mouseExDescriptor[] PROGMEM = {
    0x05, 0x01,              // USAGE_PAGE (Generic Desktop)
    0x09, 0x02,              // USAGE (Mouse)
    0xA1, 0x01,              // COLLECTION (Application)
    0x09, 0x01,              //   USAGE (Pointer)
    0xA1, 0x00,              //   COLLECTION (Physical)
    // 5 buttons + 3 padding bits  -> byte 0
    0x05, 0x09,              //     USAGE_PAGE (Button)
    0x19, 0x01,              //     USAGE_MINIMUM (Button 1)
    0x29, 0x05,              //     USAGE_MAXIMUM (Button 5)
    0x15, 0x00,              //     LOGICAL_MINIMUM (0)
    0x25, 0x01,              //     LOGICAL_MAXIMUM (1)
    0x95, 0x05,              //     REPORT_COUNT (5)
    0x75, 0x01,              //     REPORT_SIZE (1)
    0x81, 0x02,              //     INPUT (Data,Var,Abs)
    0x95, 0x01,              //     REPORT_COUNT (1)
    0x75, 0x03,              //     REPORT_SIZE (3)
    0x81, 0x03,              //     INPUT (Cnst,Var,Abs)
    // X, Y, wheel  -> bytes 1..3
    0x05, 0x01,              //     USAGE_PAGE (Generic Desktop)
    0x09, 0x30,              //     USAGE (X)
    0x09, 0x31,              //     USAGE (Y)
    0x09, 0x38,              //     USAGE (Wheel)
    0x15, 0x81,              //     LOGICAL_MINIMUM (-127)
    0x25, 0x7F,              //     LOGICAL_MAXIMUM (127)
    0x75, 0x08,              //     REPORT_SIZE (8)
    0x95, 0x03,              //     REPORT_COUNT (3)
    0x81, 0x06,              //     INPUT (Data,Var,Rel)
    // horizontal scroll (AC Pan)  -> byte 4
    0x05, 0x0C,              //     USAGE_PAGE (Consumer)
    0x0A, 0x38, 0x02,        //     USAGE (AC Pan)
    0x15, 0x81,              //     LOGICAL_MINIMUM (-127)
    0x25, 0x7F,              //     LOGICAL_MAXIMUM (127)
    0x75, 0x08,              //     REPORT_SIZE (8)
    0x95, 0x01,              //     REPORT_COUNT (1)
    0x81, 0x06,              //     INPUT (Data,Var,Rel)
    0xC0,                    //   END_COLLECTION
    0xC0                     // END_COLLECTION
};

MouseEx_::MouseEx_()
    : PluggableUSBModule(1, 1, _epType),
      _buttons(0), _protocol(HID_REPORT_PROTOCOL), _idle(0) {
  _epType[0] = EP_TYPE_INTERRUPT_IN;
  // Ensures a fixed interface order regardless of the static initialization
  // order: first the keyboard's HID interface, then this one.
  HID();
  PluggableUSB().plug(this);
}

void MouseEx_::begin() { _buttons = 0; }

// ------------------------------------------------------------ PluggableUSB

int MouseEx_::getInterface(uint8_t* interfaceCount) {
  *interfaceCount += 1;
  HIDDescriptor d = {
      D_INTERFACE(pluggedInterface, 1, USB_DEVICE_CLASS_HUMAN_INTERFACE,
                  HID_SUBCLASS_BOOT_INTERFACE, HID_PROTOCOL_MOUSE),
      D_HIDREPORT(sizeof(_mouseExDescriptor)),
      D_ENDPOINT(USB_ENDPOINT_IN(pluggedEndpoint), USB_ENDPOINT_TYPE_INTERRUPT,
                 MOUSEEX_EP_SIZE, MOUSEEX_INTERVAL_MS)};
  return USB_SendControl(0, &d, sizeof(d));
}

int MouseEx_::getDescriptor(USBSetup& setup) {
  if (setup.bmRequestType != REQUEST_DEVICETOHOST_STANDARD_INTERFACE) return 0;
  if (setup.wValueH != HID_REPORT_DESCRIPTOR_TYPE) return 0;
  if (setup.wIndex != pluggedInterface) return 0;
  // Re-enumeration: back to the report protocol (the host must not assume anything).
  _protocol = HID_REPORT_PROTOCOL;
  return USB_SendControl(TRANSFER_PGM, _mouseExDescriptor, sizeof(_mouseExDescriptor));
}

bool MouseEx_::setup(USBSetup& setup) {
  if (setup.wIndex != pluggedInterface) return false;
  const uint8_t request = setup.bRequest;
  const uint8_t requestType = setup.bmRequestType;

  if (requestType == REQUEST_DEVICETOHOST_CLASS_INTERFACE) {
    if (request == HID_GET_REPORT) {
      // Current state: buttons, no movement.
      uint8_t r[MOUSEEX_REPORT_LEN] = {_buttons, 0, 0, 0, 0};
      USB_SendControl(0, r, _protocol == HID_BOOT_PROTOCOL ? MOUSEEX_BOOT_LEN
                                                           : MOUSEEX_REPORT_LEN);
      return true;
    }
    if (request == HID_GET_PROTOCOL) {
      uint8_t p = _protocol;
      USB_SendControl(0, &p, 1);
      return true;
    }
    if (request == HID_GET_IDLE) {
      uint8_t i = _idle;
      USB_SendControl(0, &i, 1);
      return true;
    }
  }

  if (requestType == REQUEST_HOSTTODEVICE_CLASS_INTERFACE) {
    if (request == HID_SET_PROTOCOL) {
      _protocol = setup.wValueL;   // 0 = boot, 1 = report
      return true;
    }
    if (request == HID_SET_IDLE) {
      _idle = setup.wValueH;       // rate in 4 ms units (0 = infinite)
      return true;
    }
  }
  return false;  // unsupported request -> STALL (correct behavior)
}

uint8_t MouseEx_::getShortName(char* name) {
  name[0] = 'M';
  name[1] = '0' + (pluggedInterface % 10);
  return 2;
}

// ------------------------------------------------------------ reports

void MouseEx_::sendReport(int8_t x, int8_t y, int8_t wheel, int8_t pan) {
  uint8_t r[MOUSEEX_REPORT_LEN];
  r[0] = _buttons;
  r[1] = (uint8_t)x;
  r[2] = (uint8_t)y;
  r[3] = (uint8_t)wheel;
  r[4] = (uint8_t)pan;
  const int len = (_protocol == HID_BOOT_PROTOCOL) ? MOUSEEX_BOOT_LEN : MOUSEEX_REPORT_LEN;
  // Returns -1 without blocking if the device has not been configured by the
  // host yet; with the host active, USB_Send waits at most ~250 ms for the endpoint.
  USB_Send(pluggedEndpoint | TRANSFER_RELEASE, r, len);
}

void MouseEx_::move(int8_t x, int8_t y, int8_t wheel, int8_t pan) {
  sendReport(x, y, wheel, pan);
}

void MouseEx_::press(uint8_t mask) {
  uint8_t nb = _buttons | (mask & MOUSEEX_ALL);
  if (nb != _buttons) {
    _buttons = nb;
    sendReport(0, 0, 0, 0);
  }
}

void MouseEx_::release(uint8_t mask) {
  uint8_t nb = _buttons & ~(mask & MOUSEEX_ALL);
  if (nb != _buttons) {
    _buttons = nb;
    sendReport(0, 0, 0, 0);
  }
}

void MouseEx_::releaseAll() {
  _buttons = 0;
  sendReport(0, 0, 0, 0);
}

MouseEx_ MouseEx;
