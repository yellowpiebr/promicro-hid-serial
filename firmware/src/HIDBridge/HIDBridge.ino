/*
 * HIDBridge.ino - firmware de automação de mouse e teclado USB HID
 * Placa: Arduino Pro Micro (ATmega32U4) - também Leonardo/Micro
 *
 * Versão 2: comunicação EXCLUSIVAMENTE por USB HID (sem CDC / porta COM).
 *
 *   Interface 0  HID   teclado (biblioteca Keyboard, Report ID 2)
 *   Interface 1  HID   mouse boot, 5 botões + rolagem H/V   (MouseEx)
 *   Interface 2  HID   canal de controle vendor 0xFF00       (HidCtl)
 *                      Feature Report 1 = comando/resposta, Input Report 2 = eventos
 *   (a ordem 1/2 pode trocar entre compilações; o comando USB informa os números)
 *
 * Fluxo de um comando (detalhes em docs/PROTOCOL.md e Protocol.h):
 *   1. PC: SET_FEATURE(ID 1) com <cmd, sub, seq, dados, CRC-8>
 *   2. Interrupção USB: valida CRC/versão, deduplica por seq e coloca o
 *      comando na caixa de entrada -> resposta = QUEUED  (o antigo "ACK")
 *   3. loop(): retira o comando -> BUSY, executa, resposta = OK/erro + dados
 *   4. PC: GET_FEATURE(ID 1) até ver o seu seq com status final
 *
 * EMERGÊNCIA (CMD_EMERGENCY): tratada já na interrupção USB - aborta o
 * comando em execução, cancela um comando aceito que ainda não começou e
 * pede a liberação de tudo (feita pelo loop/esperas em microssegundos).
 *
 * Segurança (equivalente à versão serial):
 *   - botão físico opcional entre SAFE_PIN e GND = emergência; mantido =
 *     modo seguro (comandos de mouse/teclado recusados com SAFEMODE);
 *   - HOLD: algo pressionado e nenhum pedido do PC por HOLD ms -> solta tudo;
 *   - LINK: vigia de conexão configurado pelo PC ao conectar; se o PC parar de
 *     se comunicar (programa fechado/travado) -> solta tudo. Substitui a
 *     detecção de DTR da porta serial.
 *
 * GRAVAÇÃO: sem CDC não existe o reset automático por 1200 bps. Use o
 * comando BOOT (o Pro Micro HID Serial faz tudo) ou dois toques de RST no
 * GND. O bootloader Caterina continua intacto e aparece como COM por ~8 s.
 *
 * Compile com a placa "HIDBridge - Pro Micro (USB HID, sem CDC)" (pasta
 * firmware/src/hardware), que define CDC_DISABLED para o core. O script
 * tools/build_firmware.py faz isso e confere o resultado.
 */
#include <Keyboard.h>
#include <avr/wdt.h>
#include <util/atomic.h>
#include "UsbIdentity.h"
#include "Protocol.h"
#include "MouseEx.h"
#include "HidCtl.h"

#ifdef CDC_ENABLED
#error "CDC (porta serial USB) esta habilitado. Selecione a placa 'HIDBridge - Pro Micro (USB HID, sem CDC)' - ver docs/FIRMWARE.md."
#endif

#define FW_NAME     "HIDBridge"
#define FW_VERSION  "2.0.0"

#define MAX_HELD    10          // teclas acompanhadas (KEY_DOWN sem KEY_UP)
#define MAX_COMBO   12          // teclas numa combinação KEY_PRESS
#define MAX_WAIT_MS 600000UL    // 10 min - maior espera aceita num comando
#define SAFE_PIN    2           // botão de emergência (opcional) para GND
#define BOOT_DELAY_MS 250       // tempo para o PC ler o OK antes do reset

#ifdef LED_BUILTIN
#define BUSY_LED LED_BUILTIN
#endif

// Estados da caixa de comandos (declarados antes de qualquer função: a IDE
// do Arduino insere protótipos automáticos antes da primeira função).
enum DevState : uint8_t { DS_IDLE = 0, DS_QUEUED, DS_BUSY };

// ---------------------------------------------------------------- estado
// Compartilhado com a interrupção USB (volatile; acesso fora da ISR em
// ATOMIC_BLOCK quando ocupa mais de um byte).
static uint8_t inbox[HB_REPORT_LEN];          // comando aceito, ainda não iniciado
static uint8_t response[HB_REPORT_LEN];       // devolvido no GET_FEATURE
static volatile uint8_t devState = DS_IDLE;
static volatile uint16_t lastSeq = 0;
static volatile bool haveLastSeq = false;
static volatile bool abortFlag = false;       // aborta o comando em execução
static volatile bool releaseRequest = false;  // soltar tudo assim que possível
static volatile uint8_t abortSource = SRC_HOST;

// contadores (diagnóstico: STAT 1)
static volatile uint16_t cntAbort = 0, cntCrc = 0, cntRejected = 0;
static uint16_t cntTimeout = 0, cntLink = 0;
static uint32_t cntCommands = 0;

// configuração
static unsigned long holdTimeoutMs = 30000UL;  // 0 desativa
static unsigned long linkTimeoutMs = 0;        // 0 desativa (o PC liga ao conectar)
static bool linkLost = false;
static bool bootPending = false;

static uint8_t heldKeys[MAX_HELD];
static uint8_t heldCount = 0;

static char outText[HB_DATA_MAX + 1];          // dados de texto do OK
static uint8_t outLen = 0;

// ---------------------------------------------------------------- utilidades

static inline bool safePinActive() { return digitalRead(SAFE_PIN) == LOW; }

static void setBusy(bool on) {
#ifdef BUSY_LED
  digitalWrite(BUSY_LED, on ? HIGH : LOW);
#endif
}

static bool isHeld(uint8_t code) {
  for (uint8_t i = 0; i < heldCount; i++)
    if (heldKeys[i] == code) return true;
  return false;
}

static void addHeld(uint8_t code) {
  if (isHeld(code) || heldCount >= MAX_HELD) return;
  heldKeys[heldCount++] = code;
}

static void removeHeld(uint8_t code) {
  for (uint8_t i = 0; i < heldCount; i++) {
    if (heldKeys[i] == code) {
      heldKeys[i] = heldKeys[--heldCount];
      return;
    }
  }
}

/** Solta todas as teclas e botões do mouse. Somente fora da interrupção. */
static void releaseEverything() {
  Keyboard.releaseAll();
  MouseEx.releaseAll();
  heldCount = 0;
}

static inline uint16_t rd16(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
static inline int16_t rdi16(const uint8_t *p) { return (int16_t)rd16(p); }
static inline uint32_t rd32(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/** Monta a resposta (chamar com interrupções desligadas ou dentro da ISR). */
static void setResponse(uint8_t cmd, uint8_t sub, uint16_t seq, uint8_t status,
                        const char *data, uint8_t len) {
  memset(response, 0, HB_REPORT_LEN);
  response[HB_OFF_ID] = HB_FEATURE_ID;
  response[HB_OFF_VER] = HB_PROTO_VERSION;
  response[HB_OFF_CMD] = cmd;
  response[HB_OFF_SUB] = sub;
  response[HB_OFF_SEQ] = (uint8_t)(seq & 0xFF);
  response[HB_OFF_SEQ + 1] = (uint8_t)(seq >> 8);
  response[HB_OFF_STATUS] = status;
  if (len > HB_DATA_MAX) len = HB_DATA_MAX;
  response[HB_OFF_LEN] = len;
  if (len) memcpy(response + HB_OFF_DATA, data, len);
  response[HB_OFF_CRC] = hbCrc8(response + 1, HB_OFF_CRC - 1);
}

/** Envia um evento pelo endpoint de interrupção (só fora da ISR). */
static void sendEvent(uint8_t code, uint8_t arg, uint16_t seq, const char *text) {
  uint8_t r[HB_EVENT_LEN];
  memset(r, 0, sizeof(r));
  r[0] = HB_EVENT_ID;
  r[1] = HB_PROTO_VERSION;
  r[HB_EVT_OFF_CODE] = code;
  r[HB_EVT_OFF_ARG] = arg;
  r[HB_EVT_OFF_SEQ] = (uint8_t)(seq & 0xFF);
  r[HB_EVT_OFF_SEQ + 1] = (uint8_t)(seq >> 8);
  if (text) {
    for (uint8_t i = 0; i < HB_EVT_TEXT_MAX && text[i]; i++) r[HB_EVT_OFF_TEXT + i] = text[i];
  }
  r[HB_EVT_OFF_CRC] = hbCrc8(r + 1, HB_EVT_OFF_CRC - 1);
  HidCtl.sendEvent(r);
}

static void setText(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void setText(const char *fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(outText, sizeof(outText), fmt, ap);
  va_end(ap);
  if (n < 0) n = 0;
  outLen = (uint8_t)(n > HB_DATA_MAX ? HB_DATA_MAX : n);
}

static void setTextP(const char *pgm) {
  strncpy_P(outText, pgm, HB_DATA_MAX);
  outText[HB_DATA_MAX] = 0;
  outLen = (uint8_t)strlen(outText);
}

// ---------------------------------------------------------------- interrupção USB

/**
 * Feature Report recebido (contexto de interrupção). Equivale ao antigo
 * serviceSerial()+processLine() até o ACK: valida, deduplica e enfileira.
 */
static void onFeatureSet(const uint8_t *r) {
  if (r[HB_OFF_ID] != HB_FEATURE_ID) return;
  const uint8_t cmd = r[HB_OFF_CMD];
  const uint8_t sub = r[HB_OFF_SUB];
  const uint16_t seq = rd16(r + HB_OFF_SEQ);

  if (hbCrc8(r + 1, HB_OFF_CRC - 1) != r[HB_OFF_CRC]) {
    cntCrc++;
    // Só informa se estiver ocioso: não pode apagar o estado de um comando ativo.
    if (devState == DS_IDLE) setResponse(cmd, sub, seq, ST_BADCRC, nullptr, 0);
    return;
  }
  if (r[HB_OFF_VER] != HB_PROTO_VERSION) {
    if (devState == DS_IDLE) setResponse(cmd, sub, seq, ST_BADVERSION, nullptr, 0);
    return;
  }

  if (cmd == CMD_EMERGENCY) {
    abortFlag = true;
    releaseRequest = true;
    abortSource = SRC_HOST;
    cntAbort++;
    if (devState == DS_QUEUED) {
      // Aceito mas ainda não iniciado: cancela sem executar.
      devState = DS_IDLE;
      setResponse(inbox[HB_OFF_CMD], inbox[HB_OFF_SUB], rd16(inbox + HB_OFF_SEQ),
                  ST_ABORTED, nullptr, 0);
    }
    return;
  }

  // Retransmissão de um comando já aceito/executado: não executa de novo.
  if (seq != 0 && haveLastSeq && seq == lastSeq) return;

  if (devState != DS_IDLE) {
    cntRejected++;  // o PC é pare-e-espere; isto indica uso indevido
    return;
  }
  memcpy(inbox, r, HB_REPORT_LEN);
  devState = DS_QUEUED;
  if (seq != 0) {
    lastSeq = seq;
    haveLastSeq = true;
  }
  setResponse(cmd, sub, seq, ST_QUEUED, nullptr, 0);
}

// ---------------------------------------------------------------- emergência / esperas

/** Executa a liberação pedida pela interrupção (emergência do PC). */
static void serviceRelease() {
  if (!releaseRequest) return;
  releaseRequest = false;
  releaseEverything();
  sendEvent(EVT_ABORT, abortSource, 0, abortSource == SRC_HOST ? "HOST" : "BUTTON");
}

/** Emergência local (botão físico). */
static void emergencyButton() {
  releaseEverything();
  abortFlag = true;
  cntAbort++;
  sendEvent(EVT_ABORT, SRC_BUTTON, 0, "BUTTON");
}

/** Atende liberações/botão; retorna true se o comando atual deve abortar. */
static bool checkAbort() {
  serviceRelease();
  if (!abortFlag && safePinActive()) emergencyButton();
  return abortFlag;
}

/** Espera precisa (micros) sem bloquear a emergência. */
static bool waitMs(unsigned long ms) {
  if (ms > MAX_WAIT_MS) ms = MAX_WAIT_MS;
  unsigned long start = micros();
  unsigned long total = ms * 1000UL;
  while ((unsigned long)(micros() - start) < total) {
    if (checkAbort()) return false;
  }
  return !checkAbort();
}

/** Espera até um instante absoluto (micros) - usada em movimentos suaves. */
static bool waitUntil(unsigned long startUs, unsigned long offsetUs) {
  while ((unsigned long)(micros() - startUs) < offsetUs) {
    if (checkAbort()) return false;
  }
  return true;
}

static inline int8_t clamp127(long v) {
  if (v > 127) return 127;
  if (v < -127) return -127;
  return (int8_t)v;
}

/** Código de tecla válido para Keyboard.press(): 128..255. */
static inline bool validKey(uint8_t code) { return code >= 128; }

// ---------------------------------------------------------------- mouse

static uint8_t doMouseMove(long dx, long dy) {
  while (dx != 0 || dy != 0) {
    int8_t sx = clamp127(dx), sy = clamp127(dy);
    MouseEx.move(sx, sy, 0, 0);
    dx -= sx;
    dy -= sy;
    if (checkAbort()) return ST_ABORTED;
  }
  return ST_OK;
}

static uint8_t doMouseSmooth(long dx, long dy, long dur) {
  if (dur <= 0) return doMouseMove(dx, dy);
  long adx = labs(dx), ady = labs(dy);
  long dist = adx > ady ? adx : ady;
  long steps = dur / 2;                        // um relatório a cada ~2 ms
  if (steps > dist) steps = dist;              // não faz sentido > 1 px/passo
  long minSteps = (dist + 126) / 127;          // limite de 127 px por relatório
  if (steps < minSteps) steps = minSteps;
  if (steps < 1) steps = 1;
  long sentX = 0, sentY = 0;
  unsigned long start = micros();
  unsigned long durUs = (unsigned long)dur * 1000UL;
  for (long i = 1; i <= steps; i++) {
    long tx = (dx * i) / steps;
    long ty = (dy * i) / steps;
    MouseEx.move(clamp127(tx - sentX), clamp127(ty - sentY), 0, 0);
    sentX += clamp127(tx - sentX);
    sentY += clamp127(ty - sentY);
    if (!waitUntil(start, (unsigned long)((durUs / steps) * i))) return ST_ABORTED;
  }
  return doMouseMove(dx - sentX, dy - sentY);  // corrige resto de arredondamento
}

static uint8_t doScroll(long v, long h, long gap) {
  while (v != 0 || h != 0) {
    int8_t sv = v > 0 ? 1 : (v < 0 ? -1 : 0);
    int8_t sh = h > 0 ? 1 : (h < 0 ? -1 : 0);
    MouseEx.move(0, 0, sv, sh);
    v -= sv;
    h -= sh;
    if ((v != 0 || h != 0) && !waitMs(gap)) return ST_ABORTED;
  }
  return ST_OK;
}

static uint8_t doClick(uint8_t mask, long n, unsigned long interval, unsigned long hold) {
  for (long i = 0; i < n; i++) {
    MouseEx.press(mask);
    bool ok = waitMs(hold);
    MouseEx.release(mask);
    if (!ok) return ST_ABORTED;
    if (i < n - 1 && !waitMs(interval)) return ST_ABORTED;
  }
  return ST_OK;
}

// ---------------------------------------------------------------- teclado

static uint8_t doKeyCombo(unsigned long hold, const uint8_t *codes, uint8_t n) {
  uint8_t pressed[MAX_COMBO];
  uint8_t np = 0;
  uint8_t r = ST_OK;
  for (uint8_t i = 0; i < n; i++) {
    if (!validKey(codes[i])) { r = ST_BADARGS; break; }
    if (Keyboard.press(codes[i]) == 0) { r = ST_KEYFULL; break; }
    pressed[np++] = codes[i];
  }
  if (r == ST_OK && !waitMs(hold)) r = ST_ABORTED;
  while (np > 0) {
    uint8_t c = pressed[--np];
    if (!isHeld(c)) Keyboard.release(c);
  }
  return r;
}

/** Digitação: pares (modificadores, uso HID); mapeamento de layout feito no PC. */
static uint8_t doType(unsigned long pressMs, unsigned long gapMs, const uint8_t *pairs, uint8_t n) {
  for (uint8_t i = 0; i < n; i++)
    if (pairs[2 * i + 1] > 0x77) return ST_BADARGS;
  for (uint8_t i = 0; i < n; i++) {
    uint8_t mods = pairs[2 * i], usage = pairs[2 * i + 1];
    for (uint8_t b = 0; b < 8; b++)
      if (mods & (1 << b)) Keyboard.press(128 + b);
    if (usage) Keyboard.press(136 + usage);
    bool ok = waitMs(pressMs);
    if (usage) Keyboard.release(136 + usage);
    for (uint8_t b = 0; b < 8; b++)
      if ((mods & (1 << b)) && !isHeld(128 + b)) Keyboard.release(128 + b);
    if (!ok) return ST_ABORTED;
    if (i + 1 < n && !waitMs(gapMs)) return ST_ABORTED;
  }
  return ST_OK;
}

// ---------------------------------------------------------------- comandos

static const char TXT_VERSION[] PROGMEM = FW_NAME " " FW_VERSION " proto=2";
static const char TXT_PONG[] PROGMEM = "PONG";
static const char TXT_MFR[] PROGMEM = HB_USB_MANUFACTURER;
static const char TXT_PROD[] PROGMEM = HB_USB_PRODUCT;

static uint8_t cmdStat(uint8_t sub) {
  if (sub == 0) {
    setText("keys=%u btn=%u safe=%d hold=%lu link=%lu up=%lu", heldCount,
            MouseEx.buttons(), safePinActive() ? 1 : 0, holdTimeoutMs, linkTimeoutMs,
            millis() / 1000UL);
    return ST_OK;
  }
  if (sub == 1) {
    uint16_t a, c, rj;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { a = cntAbort; c = cntCrc; rj = cntRejected; }
    setText("cmd=%lu ab=%u crc=%u rej=%u tmo=%u lnk=%u", cntCommands, a, c, rj,
            cntTimeout, cntLink);
    return ST_OK;
  }
  return ST_BADARGS;
}

static uint8_t cmdUsb(uint8_t sub) {
  switch (sub) {
    case 0:
      // if=<mouse>,<controle>  ep=<endpoint IN do controle>
      setText("vid=%04X pid=%04X bcd=%04X cfg=%u if=%u,%u ep=%u", HB_USB_VID, HB_USB_PID,
              HB_USB_BCD_DEVICE, HidCtl_::configuration(), MouseEx.interfaceNumber(),
              HidCtl.interfaceNumber(), HidCtl.endpointNumber());
      return ST_OK;
    case 1: setTextP(TXT_MFR); return ST_OK;
    case 2: setTextP(TXT_PROD); return ST_OK;
    case 3: setText("%s", HidCtl.serialNumber()); return ST_OK;
  }
  return ST_BADARGS;
}

static uint8_t cmdReset(uint8_t sub) {
  switch (sub) {
    case 0: releaseEverything(); return ST_OK;                     // antigo RA
    case 1: Keyboard.releaseAll(); heldCount = 0; return ST_OK;    // antigo KR
    case 2:                                                        // estado lógico completo
      releaseEverything();
      holdTimeoutMs = 30000UL;
      linkTimeoutMs = 0;
      linkLost = false;
      ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { cntAbort = cntCrc = cntRejected = 0; }
      cntTimeout = cntLink = 0;
      cntCommands = 0;
      return ST_OK;
  }
  return ST_BADARGS;
}

static uint8_t cmdConfig(uint8_t sub, const uint8_t *d, uint8_t n) {
  if (n != 4) return ST_BADARGS;
  uint32_t v = rd32(d);
  if (sub == 1) { holdTimeoutMs = v; return ST_OK; }
  if (sub == 2) { linkTimeoutMs = v; linkLost = false; return ST_OK; }
  return ST_BADARGS;
}

static uint8_t cmdKey(uint8_t sub, const uint8_t *d, uint8_t n) {
  switch (sub) {
    case KEY_DOWN:
    case KEY_UP: {
      if (n != 1 || !validKey(d[0])) return ST_BADARGS;
      if (sub == KEY_DOWN) {
        if (Keyboard.press(d[0]) == 0) return ST_KEYFULL;
        addHeld(d[0]);
      } else {
        Keyboard.release(d[0]);
        removeHeld(d[0]);
      }
      return ST_OK;
    }
    case KEY_PRESS: {
      if (n < 5 || n - 4 > MAX_COMBO) return ST_BADARGS;
      return doKeyCombo(rd32(d), d + 4, n - 4);
    }
    case KEY_TYPE: {
      if (n < 4 || ((n - 4) & 1)) return ST_BADARGS;
      return doType(rd16(d), rd16(d + 2), d + 4, (n - 4) / 2);
    }
  }
  return ST_UNKNOWN;
}

static uint8_t cmdMouse(uint8_t sub, const uint8_t *d, uint8_t n) {
  switch (sub) {
    case MOUSE_DOWN:
    case MOUSE_UP: {
      if (n != 1 || d[0] == 0 || d[0] > MOUSEEX_ALL) return ST_BADARGS;
      if (sub == MOUSE_DOWN) MouseEx.press(d[0]); else MouseEx.release(d[0]);
      return ST_OK;
    }
    case MOUSE_CLICK: {
      if (n != 11) return ST_BADARGS;
      uint8_t m = d[0];
      uint16_t cnt = rd16(d + 1);
      if (m == 0 || m > MOUSEEX_ALL || cnt < 1 || cnt > 10000) return ST_BADARGS;
      return doClick(m, cnt, rd32(d + 3), rd32(d + 7));
    }
    case MOUSE_MOVE: {
      if (n != 4) return ST_BADARGS;
      long dx = rdi16(d), dy = rdi16(d + 2);
      if (labs(dx) > 30000 || labs(dy) > 30000) return ST_BADARGS;
      return doMouseMove(dx, dy);
    }
    case MOUSE_SMOOTH: {
      if (n != 6) return ST_BADARGS;
      long dx = rdi16(d), dy = rdi16(d + 2), dur = rd16(d + 4);
      if (labs(dx) > 30000 || labs(dy) > 30000 || dur > 60000) return ST_BADARGS;
      return doMouseSmooth(dx, dy, dur);
    }
    case MOUSE_WHEEL: {
      if (n != 6) return ST_BADARGS;
      long v = rdi16(d), h = rdi16(d + 2), gap = rd16(d + 4);
      if (labs(v) > 1000 || labs(h) > 1000) return ST_BADARGS;
      return doScroll(v, h, gap);
    }
  }
  return ST_UNKNOWN;
}

/** Executa um comando retirado da caixa de entrada. */
static uint8_t execute(uint8_t cmd, uint8_t sub, const uint8_t *d, uint8_t n) {
  outLen = 0;
  if ((cmd == CMD_KEY || cmd == CMD_MOUSE) && safePinActive()) {
    releaseEverything();
    return ST_SAFEMODE;
  }
  switch (cmd) {
    case CMD_PING:    setTextP(TXT_PONG); return ST_OK;
    case CMD_VERSION: setTextP(TXT_VERSION); return ST_OK;
    case CMD_STAT:    return cmdStat(sub);
    case CMD_USB:     return cmdUsb(sub);
    case CMD_RESET:   return cmdReset(sub);
    case CMD_CONFIG:  return cmdConfig(sub, d, n);
    case CMD_KEY:     return cmdKey(sub, d, n);
    case CMD_MOUSE:   return cmdMouse(sub, d, n);
    case CMD_BOOT:
      if (n != 4 || memcmp(d, "BOOT", 4) != 0) return ST_BADARGS;
      bootPending = true;
      return ST_OK;
  }
  return ST_UNKNOWN;
}

/**
 * Reinicia no bootloader Caterina (mesmo mecanismo do reset por 1200 bps do
 * core: chave mágica na RAM + reset por watchdog). O bootloader fica ~8 s
 * ativo como porta COM própria para o avrdude.
 */
static void enterBootloader() {
  releaseEverything();
  delay(20);
  UDCON |= (1 << DETACH);                 // desconecta do barramento USB
  uint16_t pos = MAGIC_KEY_POS;
#if MAGIC_KEY_POS != (RAMEND - 1)
  if (pgm_read_word(FLASHEND - 1) == NEW_LUFA_SIGNATURE) pos = RAMEND - 1;
#endif
  cli();
  *(volatile uint16_t *)pos = MAGIC_KEY;
  wdt_enable(WDTO_120MS);
  for (;;) {
  }
}

/** Retira e executa o próximo comando, se houver. */
static void runPending() {
  uint8_t cmdBuf[HB_REPORT_LEN];
  bool have = false;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    if (devState == DS_QUEUED) {
      memcpy(cmdBuf, inbox, HB_REPORT_LEN);
      abortFlag = false;                  // emergência a partir daqui aborta este comando
      devState = DS_BUSY;
      setResponse(cmdBuf[HB_OFF_CMD], cmdBuf[HB_OFF_SUB], rd16(cmdBuf + HB_OFF_SEQ),
                  ST_BUSY, nullptr, 0);
      have = true;
    } else {
      abortFlag = false;                  // emergência recebida em repouso
    }
  }
  if (!have) return;

  const uint8_t cmd = cmdBuf[HB_OFF_CMD], sub = cmdBuf[HB_OFF_SUB];
  const uint16_t seq = rd16(cmdBuf + HB_OFF_SEQ);
  uint8_t n = cmdBuf[HB_OFF_LEN];
  if (n > HB_DATA_MAX) n = HB_DATA_MAX;

  setBusy(true);
  uint8_t st = execute(cmd, sub, cmdBuf + HB_OFF_DATA, n);
  setBusy(false);
  cntCommands++;

  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    if (abortFlag && st == ST_OK) st = ST_ABORTED;
    abortFlag = false;
    setResponse(cmd, sub, seq, st, st == ST_OK ? outText : nullptr, st == ST_OK ? outLen : 0);
    devState = DS_IDLE;
  }
}

// ---------------------------------------------------------------- setup/loop

void setup() {
  pinMode(SAFE_PIN, INPUT_PULLUP);
#ifdef BUSY_LED
  pinMode(BUSY_LED, OUTPUT);
  digitalWrite(BUSY_LED, LOW);
#endif
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { setResponse(0, 0, 0, ST_NONE, nullptr, 0); }
  HidCtl.begin(onFeatureSet, response);
  Keyboard.begin();
  MouseEx.begin();
  releaseEverything();
}

void loop() {
  serviceRelease();
  runPending();

  if (bootPending) {
    // deixa o PC ler o OK do comando BOOT antes de sair do barramento
    unsigned long t0 = millis();
    while (millis() - t0 < BOOT_DELAY_MS) serviceRelease();
    enterBootloader();
  }

  // botão físico de emergência em repouso
  static bool safeWas = false;
  bool safeNow = safePinActive();
  if (safeNow && !safeWas) emergencyButton();
  safeWas = safeNow;

  unsigned long now = millis();
  unsigned long silent = now - HidCtl.lastActivityMs();

  // auto-liberação: algo pressionado e o PC em silêncio por HOLD ms
  bool anyHeld = heldCount > 0 || MouseEx.buttons() != 0;
  if (anyHeld && holdTimeoutMs > 0 && silent > holdTimeoutMs) {
    releaseEverything();
    cntTimeout++;
    sendEvent(EVT_TIMEOUT, 0, 0, "released");
  }

  // vigia de conexão: o PC parou de se comunicar (programa fechado/travado)
  if (linkTimeoutMs > 0) {
    if (silent > linkTimeoutMs) {
      if (!linkLost) {
        linkLost = true;
        releaseEverything();
        cntLink++;
        sendEvent(EVT_LINK, 0, 0, "lost");
      }
    } else {
      linkLost = false;
    }
  }
}
