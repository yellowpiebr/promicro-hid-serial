/*
 * MouseEx.h - USB HID mouse on its own interface (boot mouse), 5 buttons,
 *             vertical wheel and horizontal scroll.
 *
 * The mouse does NOT share the keyboard's HID interface. It is a separate
 * PluggableUSB module, as in commercial mice. Since firmware 2.0 (no CDC):
 *
 *   Interface 0    generic HID, Report ID 2 = keyboard           [Keyboard]
 *   Interface 1/2  HID Boot Mouse (subclass 1, protocol 2)       [MouseEx]
 *                  interrupt IN endpoint, 8 bytes, bInterval 1 ms
 *   Interface 2/1  vendor HID - control channel with the PC      [HidCtl]
 *
 * Report (no Report ID, 5 bytes) - the first 3 bytes are identical to the
 * "boot" format of the HID 1.11 specification (Appendix B.2):
 *   [0] buttons (bit0=left, bit1=right, bit2=middle, bit3=back, bit4=forward)
 *   [1] relative X (-127..127)
 *   [2] relative Y (-127..127)
 *   [3] vertical wheel   (+ = up)                  ("report" protocol only)
 *   [4] horizontal wheel (+ = right, AC Pan, "report" protocol only)
 *
 * When the host selects the boot protocol (BIOS/UEFI) with SET_PROTOCOL(0),
 * only the first 3 bytes are sent.
 */
#pragma once
#include <Arduino.h>
#include <HID.h>

#if !defined(_USING_HID)
#error "Board without native USB. Use a Leonardo, Micro or Pro Micro (ATmega32U4)."
#endif

#define MOUSEEX_LEFT    0x01
#define MOUSEEX_RIGHT   0x02
#define MOUSEEX_MIDDLE  0x04
#define MOUSEEX_BACK    0x08
#define MOUSEEX_FORWARD 0x10
#define MOUSEEX_ALL     0x1F

#define MOUSEEX_REPORT_LEN   5
#define MOUSEEX_BOOT_LEN     3
#define MOUSEEX_EP_SIZE      8   // advertised wMaxPacketSize (the report is 5 bytes)
#define MOUSEEX_INTERVAL_MS  1   // bInterval: the host polls every 1 ms

class MouseEx_ : public PluggableUSBModule {
 public:
  MouseEx_();
  void begin();
  /** Sends a movement/scroll report (values already limited to int8). */
  void move(int8_t x, int8_t y, int8_t wheel = 0, int8_t pan = 0);
  /** Presses the buttons in the mask (keeps the others). */
  void press(uint8_t mask);
  /** Releases the buttons in the mask. */
  void release(uint8_t mask);
  /** Releases all buttons. */
  void releaseAll();
  /** Mask of the buttons currently pressed. */
  uint8_t buttons() const { return _buttons; }
  /** Protocol requested by the host: 0 = boot, 1 = report. */
  uint8_t protocol() const { return _protocol; }
  /** USB interface number assigned by PluggableUSB. */
  uint8_t interfaceNumber() const { return pluggedInterface; }

 protected:
  // PluggableUSBModule
  bool setup(USBSetup& setup) override;
  int getInterface(uint8_t* interfaceCount) override;
  int getDescriptor(USBSetup& setup) override;
  uint8_t getShortName(char* name) override;

 private:
  uint8_t _epType[1];
  uint8_t _buttons;
  volatile uint8_t _protocol;
  volatile uint8_t _idle;
  void sendReport(int8_t x, int8_t y, int8_t wheel, int8_t pan);
};

extern MouseEx_ MouseEx;
