/*
 * MouseEx.h - Mouse USB HID em interface própria (boot mouse), 5 botões,
 *             roda vertical e rolagem horizontal.
 *
 * O mouse NÃO compartilha a interface HID do teclado. Ele é um módulo
 * PluggableUSB separado, como em mouses comerciais. Desde o firmware 2.0
 * (sem CDC):
 *
 *   Interface 0    HID genérico, Report ID 2 = teclado           [Keyboard]
 *   Interface 1/2  HID Boot Mouse (subclasse 1, protocolo 2)     [MouseEx]
 *                  endpoint IN interrupção, 8 bytes, bInterval 1 ms
 *   Interface 2/1  HID vendor - canal de controle com o PC       [HidCtl]
 *
 * Relatório (sem Report ID, 5 bytes) - os 3 primeiros bytes são idênticos ao
 * formato "boot" da especificação HID 1.11 (Apêndice B.2):
 *   [0] botões (bit0=esq, bit1=dir, bit2=meio, bit3=voltar, bit4=avançar)
 *   [1] X   relativo (-127..127)
 *   [2] Y   relativo (-127..127)
 *   [3] roda vertical   (+ = para cima)           (só no protocolo "report")
 *   [4] roda horizontal (+ = para a direita, AC Pan, só no protocolo "report")
 *
 * Quando o host seleciona o protocolo boot (BIOS/UEFI) via SET_PROTOCOL(0),
 * só os 3 primeiros bytes são enviados.
 */
#pragma once
#include <Arduino.h>
#include <HID.h>

#if !defined(_USING_HID)
#error "Placa sem USB nativo. Use Leonardo, Micro ou Pro Micro (ATmega32U4)."
#endif

#define MOUSEEX_LEFT    0x01
#define MOUSEEX_RIGHT   0x02
#define MOUSEEX_MIDDLE  0x04
#define MOUSEEX_BACK    0x08
#define MOUSEEX_FORWARD 0x10
#define MOUSEEX_ALL     0x1F

#define MOUSEEX_REPORT_LEN   5
#define MOUSEEX_BOOT_LEN     3
#define MOUSEEX_EP_SIZE      8   // wMaxPacketSize anunciado (o relatório tem 5)
#define MOUSEEX_INTERVAL_MS  1   // bInterval: host consulta a cada 1 ms

class MouseEx_ : public PluggableUSBModule {
 public:
  MouseEx_();
  void begin();
  /** Envia um relatório de movimento/rolagem (valores já limitados a int8). */
  void move(int8_t x, int8_t y, int8_t wheel = 0, int8_t pan = 0);
  /** Pressiona os botões indicados na máscara (mantém os demais). */
  void press(uint8_t mask);
  /** Solta os botões indicados na máscara. */
  void release(uint8_t mask);
  /** Solta todos os botões. */
  void releaseAll();
  /** Máscara dos botões atualmente pressionados. */
  uint8_t buttons() const { return _buttons; }
  /** Protocolo pedido pelo host: 0 = boot, 1 = report. */
  uint8_t protocol() const { return _protocol; }
  /** Número da interface USB atribuída pelo PluggableUSB. */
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
