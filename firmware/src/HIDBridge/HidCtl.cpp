/*
 * HidCtl.cpp - implementação do canal de controle HID (ver HidCtl.h).
 */
#include "HidCtl.h"
#include "UsbIdentity.h"
#include <avr/boot.h>

// Tipos de relatório no byte alto de wValue (HID 1.11, 7.2.1)
#define HIDCTL_REPORT_INPUT    1
#define HIDCTL_REPORT_FEATURE  3

static const uint8_t _hidCtlDescriptor[] PROGMEM = {
    0x06, 0x00, 0xFF,        // USAGE_PAGE (Vendor Defined 0xFF00)
    0x09, 0x01,              // USAGE (0x01)  - canal HIDBridge
    0xA1, 0x01,              // COLLECTION (Application)
    0x15, 0x00,              //   LOGICAL_MINIMUM (0)
    0x26, 0xFF, 0x00,        //   LOGICAL_MAXIMUM (255)
    0x75, 0x08,              //   REPORT_SIZE (8)
    // ---- Report ID 1: comando / resposta (Feature, 63 bytes + ID = 64)
    0x85, HB_FEATURE_ID,     //   REPORT_ID (1)
    0x09, 0x02,              //   USAGE (0x02)
    0x95, HB_REPORT_LEN - 1, //   REPORT_COUNT (63)
    0xB1, 0x02,              //   FEATURE (Data,Var,Abs)
    // ---- Report ID 2: eventos (Input, 15 bytes + ID = 16)
    0x85, HB_EVENT_ID,       //   REPORT_ID (2)
    0x09, 0x03,              //   USAGE (0x03)
    0x95, HB_EVENT_LEN - 1,  //   REPORT_COUNT (15)
    0x81, 0x02,              //   INPUT (Data,Var,Abs)
    0xC0                     // END_COLLECTION
};

static const char _strManufacturer[] PROGMEM = HB_USB_MANUFACTURER;
static const char _strProduct[] PROGMEM = HB_USB_PRODUCT;
static const char _strSerial[] PROGMEM = HB_USB_SERIAL;

HidCtl_::HidCtl_()
    : PluggableUSBModule(1, 1, _epType),
      _onSet(nullptr), _response(nullptr), _idle(0), _lastActivity(0),
      _serialReady(false) {
  _serial[0] = 0;
  _epType[0] = EP_TYPE_INTERRUPT_IN;
  // Ordem fixa: interface HID do teclado primeiro (Keyboard usa HID()).
  HID();
  PluggableUSB().plug(this);
}

void HidCtl_::begin(HidCtlSetHandler onSet, const uint8_t *response) {
  uint8_t sreg = SREG;
  cli();
  _onSet = onSet;
  _response = response;
  SREG = sreg;
}

unsigned long HidCtl_::lastActivityMs() const {
  uint8_t sreg = SREG;
  cli();
  unsigned long v = _lastActivity;
  SREG = sreg;
  return v;
}

uint8_t HidCtl_::configuration() { return USBDevice.configured() ? 1 : 0; }

void HidCtl_::buildSerial() {
  // Chamado com interrupções desligadas (ISR ou bloco atômico).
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

const char *HidCtl_::serialNumber() {
  uint8_t sreg = SREG;
  cli();
  buildSerial();
  SREG = sreg;
  return _serial;
}

int HidCtl_::sendEvent(const uint8_t *report) {
  // -1 sem bloquear se o host ainda não configurou o dispositivo; com o host
  // ativo, USB_Send espera no máximo ~250 ms pelo endpoint.
  return USB_Send(pluggedEndpoint | TRANSFER_RELEASE, report, HB_EVENT_LEN);
}

// ------------------------------------------------------------ PluggableUSB

int HidCtl_::getInterface(uint8_t *interfaceCount) {
  *interfaceCount += 1;
  HIDDescriptor d = {
      D_INTERFACE(pluggedInterface, 1, USB_DEVICE_CLASS_HUMAN_INTERFACE,
                  HID_SUBCLASS_NONE, HID_PROTOCOL_NONE),
      D_HIDREPORT(sizeof(_hidCtlDescriptor)),
      D_ENDPOINT(USB_ENDPOINT_IN(pluggedEndpoint), USB_ENDPOINT_TYPE_INTERRUPT,
                 HIDCTL_EP_SIZE, HIDCTL_INTERVAL_MS)};
  return USB_SendControl(0, &d, sizeof(d));
}

int HidCtl_::sendDeviceDescriptor() {
  // Classe 0 = "definida nas interfaces" (dispositivo composto só de HID).
  DeviceDescriptor d = D_DEVICE(0x00, 0x00, 0x00, 64, HB_USB_VID, HB_USB_PID,
                                HB_USB_BCD_DEVICE, IMANUFACTURER, IPRODUCT, ISERIAL, 1);
  return USB_SendControl(0, &d, sizeof(d));
}

int HidCtl_::sendStringDescriptor(const char *s, bool pgm) {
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

int HidCtl_::getDescriptor(USBSetup &setup) {
  // Descritor de relatório desta interface
  if (setup.bmRequestType == REQUEST_DEVICETOHOST_STANDARD_INTERFACE) {
    if (setup.wValueH == HID_REPORT_DESCRIPTOR_TYPE && setup.wIndex == pluggedInterface)
      return USB_SendControl(TRANSFER_PGM, _hidCtlDescriptor, sizeof(_hidCtlDescriptor));
    return 0;
  }
  // Identidade do dispositivo (Device Descriptor e strings 1..3)
  if (setup.bmRequestType == (REQUEST_DEVICETOHOST | REQUEST_STANDARD | REQUEST_DEVICE)) {
    if (setup.wValueH == USB_DEVICE_DESCRIPTOR_TYPE) return sendDeviceDescriptor();
    if (setup.wValueH == USB_STRING_DESCRIPTOR_TYPE) {
      switch (setup.wValueL) {
        case IMANUFACTURER: return sendStringDescriptor(_strManufacturer, true);
        case IPRODUCT:      return sendStringDescriptor(_strProduct, true);
        case ISERIAL:       buildSerial(); return sendStringDescriptor(_serial, false);
        default:            return 0;  // 0 = idiomas: o core responde
      }
    }
  }
  return 0;
}

bool HidCtl_::setup(USBSetup &setup) {
  if (setup.wIndex != pluggedInterface) return false;
  const uint8_t request = setup.bRequest;
  const uint8_t requestType = setup.bmRequestType;

  if (requestType == REQUEST_DEVICETOHOST_CLASS_INTERFACE) {
    if (request == HID_GET_REPORT) {
      if (setup.wValueH == HIDCTL_REPORT_FEATURE && setup.wValueL == HB_FEATURE_ID) {
        _lastActivity = millis();
        uint16_t n = setup.wLength < HB_REPORT_LEN ? setup.wLength : HB_REPORT_LEN;
        if (_response) {
          USB_SendControl(0, _response, n);
        } else {
          uint8_t z[HB_REPORT_LEN] = {HB_FEATURE_ID};
          USB_SendControl(0, z, n);
        }
        return true;
      }
      if (setup.wValueH == HIDCTL_REPORT_INPUT && setup.wValueL == HB_EVENT_ID) {
        uint8_t z[HB_EVENT_LEN] = {HB_EVENT_ID};  // sem evento pendente
        USB_SendControl(0, z, setup.wLength < HB_EVENT_LEN ? setup.wLength : HB_EVENT_LEN);
        return true;
      }
      return false;
    }
    if (request == HID_GET_IDLE) {
      uint8_t i = _idle;
      USB_SendControl(0, &i, 1);
      return true;
    }
    return false;
  }

  if (requestType == REQUEST_HOSTTODEVICE_CLASS_INTERFACE) {
    if (request == HID_SET_REPORT) {
      if (setup.wValueH != HIDCTL_REPORT_FEATURE || setup.wValueL != HB_FEATURE_ID)
        return false;
      _lastActivity = millis();
      uint8_t buf[HB_REPORT_LEN];
      memset(buf, 0, sizeof(buf));
      uint16_t total = setup.wLength;
      uint16_t first = total < HB_REPORT_LEN ? total : HB_REPORT_LEN;
      if (first) USB_RecvControl(buf, first);
      // Descarta excesso (não deve ocorrer: o Windows envia exatamente 64).
      while (total > first) {
        uint8_t scratch[HB_REPORT_LEN];
        uint16_t chunk = (total - first) < HB_REPORT_LEN ? (total - first) : HB_REPORT_LEN;
        USB_RecvControl(scratch, chunk);
        first += chunk;
      }
      if (_onSet) _onSet(buf);
      return true;
    }
    if (request == HID_SET_IDLE) {
      _idle = setup.wValueH;
      return true;
    }
  }
  return false;  // pedido não suportado -> STALL
}

uint8_t HidCtl_::getShortName(char *name) {
  // Não é usado como número de série (servimos ISERIAL acima), mas o core
  // concatena os nomes curtos dos módulos; mantém um valor estável.
  name[0] = 'C';
  return 1;
}

HidCtl_ HidCtl;
