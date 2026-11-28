/*
 * HIDBridge.ino - USB HID mouse and keyboard automation firmware
 * Board: Arduino Pro Micro (ATmega32U4) - also Leonardo/Micro
 *
 * Version 2: communication EXCLUSIVELY over USB HID (no CDC / COM port).
 *
 *   Interface 0  HID   keyboard (Keyboard library, Report ID 2)
 *   Interface 1  HID   boot mouse, 5 buttons + H/V scroll    (MouseEx)
 *   Interface 2  HID   vendor control channel 0xFF00         (HidCtl)
 *                      Feature Report 1 = command/response, Input Report 2 = events
 *   (the order of 1/2 may change between builds; the USB command reports the numbers)
 *
 * Flow of a command (details in docs/PROTOCOL.md and Protocol.h):
 *   1. PC: SET_FEATURE(ID 1) with <cmd, sub, seq, data, CRC-8>
 *   2. USB interrupt: checks CRC/version, deduplicates by seq and puts the
 *      command in the inbox -> response = QUEUED  (the old "ACK")
 *   3. loop(): takes the command -> BUSY, runs it, response = OK/error + data
 *   4. PC: GET_FEATURE(ID 1) until it sees its seq with a final status
 *
 * EMERGENCY (CMD_EMERGENCY): handled right in the USB interrupt - aborts the
 * running command, cancels an accepted command that has not started yet and
 * requests releasing everything (done by the loop/waits within microseconds).
 *
 * Safety (equivalent to the serial version):
 *   - optional physical button between SAFE_PIN and GND = emergency; held =
 *     safe mode (mouse/keyboard commands refused with SAFEMODE);
 *   - HOLD: something pressed and no request from the PC for HOLD ms -> release all;
 *   - LINK: connection watchdog set by the PC when it connects; if the PC stops
 *     talking (program closed/hung) -> release all. Replaces the serial port's
 *     DTR detection.
 *
 * FLASHING: without CDC there is no automatic 1200-baud reset. Use the BOOT
 * command (Pro Micro HID Serial does everything) or tap RST to GND twice. The
 * Caterina bootloader stays intact and shows up as a COM port for ~8 s.
 *
 * Build with the "HIDBridge - Pro Micro (USB HID, sem CDC)" board (folder
 * firmware/src/hardware), which defines CDC_DISABLED for the core. The script
 * tools/build_firmware.py does this and checks the result.
 */
#include <Keyboard.h>
#include <avr/wdt.h>
#include <util/atomic.h>
#include "UsbIdentity.h"
#include "Protocol.h"
#include "MouseEx.h"
#include "HidCtl.h"

#ifdef CDC_ENABLED
#error "CDC (USB serial port) is enabled. Select the board 'HIDBridge - Pro Micro (USB HID, sem CDC)' - see docs/FIRMWARE.md."
#endif

#define FW_NAME     "HIDBridge"
#define FW_VERSION  "2.0.0"

#define MAX_HELD    10          // tracked keys (KEY_DOWN without KEY_UP)
#define MAX_COMBO   12          // keys in a KEY_PRESS combination
#define MAX_WAIT_MS 600000UL    // 10 min - longest wait accepted in a command
#define SAFE_PIN    2           // emergency button (optional) to GND
#define BOOT_DELAY_MS 250       // time for the PC to read the OK before the reset

#ifdef LED_BUILTIN
#define BUSY_LED LED_BUILTIN
#endif

// Command inbox states (declared before any function: the Arduino IDE inserts
// automatic prototypes before the first function).
enum DevState : uint8_t { DS_IDLE = 0, DS_QUEUED, DS_BUSY };

// ---------------------------------------------------------------- state
// Shared with the USB interrupt (volatile; accessed outside the ISR in an
// ATOMIC_BLOCK when wider than one byte).
static uint8_t inbox[HB_REPORT_LEN];          // accepted command, not started yet
static uint8_t response[HB_REPORT_LEN];       // returned by GET_FEATURE
static volatile uint8_t devState = DS_IDLE;
static volatile uint16_t lastSeq = 0;
static volatile bool haveLastSeq = false;
static volatile bool abortFlag = false;       // aborts the running command
static volatile bool releaseRequest = false;  // release everything as soon as possible
static volatile uint8_t abortSource = SRC_HOST;

// counters (diagnostics: STAT 1)
static volatile uint16_t cntAbort = 0, cntCrc = 0, cntRejected = 0;
static uint16_t cntTimeout = 0, cntLink = 0;
static uint32_t cntCommands = 0;

// configuration
static unsigned long holdTimeoutMs = 30000UL;  // 0 disables
static unsigned long linkTimeoutMs = 0;        // 0 disables (the PC enables it on connect)
static bool linkLost = false;
static bool bootPending = false;

static uint8_t heldKeys[MAX_HELD];
static uint8_t heldCount = 0;

static char outText[HB_DATA_MAX + 1];          // text data of the OK
static uint8_t outLen = 0;

// ---------------------------------------------------------------- utilities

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

/** Releases all keys and mouse buttons. Only outside the interrupt. */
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

/** Builds the response (call with interrupts disabled or inside the ISR). */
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

/** Sends an event through the interrupt endpoint (outside the ISR only). */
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

// ---------------------------------------------------------------- USB interrupt

/**
 * Feature Report received (interrupt context). Equivalent to the old
 * serviceSerial()+processLine() up to the ACK: validates, deduplicates, queues.
 */
static void onFeatureSet(const uint8_t *r) {
  if (r[HB_OFF_ID] != HB_FEATURE_ID) return;
  const uint8_t cmd = r[HB_OFF_CMD];
  const uint8_t sub = r[HB_OFF_SUB];
  const uint16_t seq = rd16(r + HB_OFF_SEQ);

  if (hbCrc8(r + 1, HB_OFF_CRC - 1) != r[HB_OFF_CRC]) {
    cntCrc++;
    // Report it only when idle: must not overwrite the state of an active command.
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
      // Accepted but not started yet: cancel without running it.
      devState = DS_IDLE;
      setResponse(inbox[HB_OFF_CMD], inbox[HB_OFF_SUB], rd16(inbox + HB_OFF_SEQ),
                  ST_ABORTED, nullptr, 0);
    }
    return;
  }

  // Retransmission of a command already accepted/run: do not run it again.
  if (seq != 0 && haveLastSeq && seq == lastSeq) return;

  if (devState != DS_IDLE) {
    cntRejected++;  // the PC is stop-and-wait; this means misuse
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

// ---------------------------------------------------------------- emergency / waits

/** Performs the release requested by the interrupt (emergency from the PC). */
static void serviceRelease() {
  if (!releaseRequest) return;
  releaseRequest = false;
  releaseEverything();
  sendEvent(EVT_ABORT, abortSource, 0, abortSource == SRC_HOST ? "HOST" : "BUTTON");
}

/** Local emergency (physical button). */
static void emergencyButton() {
  releaseEverything();
  abortFlag = true;
  cntAbort++;
  sendEvent(EVT_ABORT, SRC_BUTTON, 0, "BUTTON");
}

/** Handles releases/button; returns true if the current command must abort. */
static bool checkAbort() {
  serviceRelease();
  if (!abortFlag && safePinActive()) emergencyButton();
  return abortFlag;
}

/** Precise wait (micros) that does not block the emergency. */
static bool waitMs(unsigned long ms) {
  if (ms > MAX_WAIT_MS) ms = MAX_WAIT_MS;
  unsigned long start = micros();
  unsigned long total = ms * 1000UL;
  while ((unsigned long)(micros() - start) < total) {
    if (checkAbort()) return false;
  }
  return !checkAbort();
}

/** Waits until an absolute instant (micros) - used for smooth movements. */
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

/** Valid key code for Keyboard.press(): 128..255. */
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
  long steps = dur / 2;                        // one report every ~2 ms
  if (steps > dist) steps = dist;              // no point in > 1 px/step
  long minSteps = (dist + 126) / 127;          // limit of 127 px per report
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
  return doMouseMove(dx - sentX, dy - sentY);  // fixes the rounding remainder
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

// ---------------------------------------------------------------- keyboard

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

/** Typing: (modifiers, HID usage) pairs; layout mapping is done on the PC. */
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

// ---------------------------------------------------------------- commands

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
      // if=<mouse>,<control>  ep=<control IN endpoint>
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
    case 0: releaseEverything(); return ST_OK;                     // old RA
    case 1: Keyboard.releaseAll(); heldCount = 0; return ST_OK;    // old KR
    case 2:                                                        // full logical state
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

/** Runs a command taken from the inbox. */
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
 * Restarts into the Caterina bootloader (same mechanism as the core's 1200-baud
 * reset: magic key in RAM + watchdog reset). The bootloader stays active for
 * ~8 s as its own COM port for avrdude.
 */
static void enterBootloader() {
  releaseEverything();
  delay(20);
  UDCON |= (1 << DETACH);                 // detach from the USB bus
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

/** Takes and runs the next command, if any. */
static void runPending() {
  uint8_t cmdBuf[HB_REPORT_LEN];
  bool have = false;
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    if (devState == DS_QUEUED) {
      memcpy(cmdBuf, inbox, HB_REPORT_LEN);
      abortFlag = false;                  // from here on, an emergency aborts this command
      devState = DS_BUSY;
      setResponse(cmdBuf[HB_OFF_CMD], cmdBuf[HB_OFF_SUB], rd16(cmdBuf + HB_OFF_SEQ),
                  ST_BUSY, nullptr, 0);
      have = true;
    } else {
      abortFlag = false;                  // emergency received while idle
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
    // let the PC read the BOOT command's OK before leaving the bus
    unsigned long t0 = millis();
    while (millis() - t0 < BOOT_DELAY_MS) serviceRelease();
    enterBootloader();
  }

  // physical emergency button while idle
  static bool safeWas = false;
  bool safeNow = safePinActive();
  if (safeNow && !safeWas) emergencyButton();
  safeWas = safeNow;

  unsigned long now = millis();
  unsigned long silent = now - HidCtl.lastActivityMs();

  // auto-release: something pressed and the PC silent for HOLD ms
  bool anyHeld = heldCount > 0 || MouseEx.buttons() != 0;
  if (anyHeld && holdTimeoutMs > 0 && silent > holdTimeoutMs) {
    releaseEverything();
    cntTimeout++;
    sendEvent(EVT_TIMEOUT, 0, 0, "released");
  }

  // connection watchdog: the PC stopped talking (program closed/hung)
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
