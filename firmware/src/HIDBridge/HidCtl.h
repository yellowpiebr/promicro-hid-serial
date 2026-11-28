/*
 * HidCtl.h - canal de controle PC <-> firmware por USB HID (vendor-defined).
 *
 * Substitui a porta serial CDC. É um módulo PluggableUSB próprio (o mesmo
 * mecanismo do MouseEx e da biblioteca HID do core), com:
 *
 *   Interface HID genérica (classe 3, subclasse 0, protocolo 0)
 *     Coleção de aplicação Usage Page 0xFF00 (vendor), Usage 0x01
 *       Report ID 1: Feature 63 bytes  -> comandos (SET) e respostas (GET)
 *       Report ID 2: Input   15 bytes  -> eventos espontâneos
 *     Endpoint IN de interrupção, 16 bytes, bInterval 2 ms (exigido pela
 *     especificação HID; usado para os eventos)
 *
 * Os Feature Reports trafegam pelo endpoint de controle (EP0). O core trata
 * os pedidos de setup na interrupção USB_COM_vect, então SET/GET_FEATURE são
 * atendidos mesmo enquanto o loop() executa um comando longo - é assim que a
 * parada de emergência chega na hora.
 *
 * O módulo também serve o Device Descriptor e as strings de fabricante,
 * produto e número de série a partir de UsbIdentity.h (o core consulta os
 * módulos PluggableUSB antes de usar os seus próprios descritores).
 *
 * Por que não a biblioteca HID do core: HID_::setup() não implementa
 * GET_REPORT/SET_REPORT (estão como "TODO" no core AVR 1.8.x).
 */
#pragma once
#include <Arduino.h>
#include <HID.h>
#include "Protocol.h"

#if !defined(_USING_HID)
#error "Placa sem USB nativo. Use Pro Micro, Leonardo ou Micro (ATmega32U4)."
#endif

#define HIDCTL_EP_SIZE      16
#define HIDCTL_INTERVAL_MS  2

/**
 * Chamado DENTRO da interrupção USB com o Feature Report recebido
 * (HB_REPORT_LEN bytes, report[0] = Report ID). Deve ser rápido e não
 * enviar relatórios USB.
 */
typedef void (*HidCtlSetHandler)(const uint8_t *report);

class HidCtl_ : public PluggableUSBModule {
 public:
  HidCtl_();
  /**
   * @param onSet      tratador dos comandos (contexto de interrupção)
   * @param response   buffer de HB_REPORT_LEN bytes devolvido no GET_FEATURE.
   *                   Quem o altera fora da interrupção deve fazê-lo com as
   *                   interrupções desligadas (ATOMIC_BLOCK).
   */
  void begin(HidCtlSetHandler onSet, const uint8_t *response);
  /** Envia um Input Report de evento (HB_EVENT_LEN bytes). Só fora da ISR. */
  int sendEvent(const uint8_t *report);
  /** millis() do último pedido de classe recebido nesta interface. */
  unsigned long lastActivityMs() const;
  uint8_t interfaceNumber() const { return pluggedInterface; }
  uint8_t endpointNumber() const { return pluggedEndpoint; }
  /** Configuração USB ativa (0 = ainda não configurado pelo host). */
  static uint8_t configuration();
  /** Número de série anunciado (RAM, terminado em zero). */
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
