/*
 * HIDBridge_CDC.ino - firmware 1.2.0 (serial protocol, COM port over USB CDC)
 * Boards: Arduino Pro Micro (16 MHz 5 V or 8 MHz 3.3 V), Leonardo, Micro
 *
 * Serial mode of Pro Micro HID Serial, for 16 and 8 MHz from this source.
 * History:
 *   1.0.1  serial version before the migration to USB HID;
 *   1.1.0  1.0.1 + USB command + its own USB identity (bcdDevice 0x0110 and
 *          the chip's serial number) through a core patch. The source was
 *          lost; only the binary exists (firmware/legacy);
 *   1.2.0  rebuild of 1.1.0 from 1.0.1, without a core patch (CdcIdentity
 *          module), bcdDevice 0x0120.
 *
 * The PC sends text commands over the USB serial port (CDC). The firmware answers:
 *   ACK <id>                    command received and valid (before running)
 *   OK <id> [data]              run successfully
 *   ERR <id> <CODE> [text]      failed (not run or aborted)
 *   NAK <id>                    corrupted line (checksum) -> PC retransmits
 *   EVT <type> [data]           spontaneous events (READY, ABORT, TIMEOUT...)
 *
 * Format of a received line:   <id> <CMD> [args...]*<XX>\n
 *   <XX> = XOR (hex, 2 digits) of all bytes before the '*'.
 *   The "*XX" suffix is optional (makes testing in the Serial Monitor easier).
 *   id = 0 disables deduplication (manual use).
 *
 * Special byte '!' (outside a line or while a command runs):
 *   EMERGENCY STOP -> releases everything at once and aborts the current command.
 *   A line received before the '!' and not run yet is cancelled (1.0.1).
 *
 * Commands:
 *   PING | INFO | USB | STAT | CFG HOLD <ms> | RA | KR
 *   (USB -> "OK <id> 1209:0001 rev=0120 sn=<serial number>")
 *   MD <btn> | MU <btn> | MC <btn> <n> <interval> <hold>
 *   MM <dx> <dy> | MS <dx> <dy> <duration> | MW <v> <h> [gap]
 *   KD <code> | KU <code> | KP <hold> <code...> | KT <press> <gap> <hex>
 *
 * Safety: optional button on pin 2 (GND = emergency / safe mode); auto-release
 * after HOLD ms without communication; releases everything if the PC closes
 * the port (DTR low).
 *
 * Build with the "HIDBridge - Pro Micro (serial CDC, porta COM)" board (folder
 * firmware/src/hardware); the script tools/build_firmware.py does this.
 */
#include <Keyboard.h>
#include "MouseEx.h"
#include "UsbIdentity.h"
#include "CdcIdentity.h"

#define FW_NAME     "HIDBridge"
#define FW_VERSION  "1.2.0"
#define PROTO_VER   1

#define LINE_MAX    200     // maximum length of a command line
#define MAX_ARGS    12
#define MAX_HELD    10      // tracked keys (KD without KU)
#define MAX_WAIT_MS 600000UL  // 10 min - longest wait accepted in a command
#define SAFE_PIN    2       // emergency button (optional) to GND

#ifdef LED_BUILTIN
#define BUSY_LED LED_BUILTIN
#endif

// Result of a command. Declared before any function: the Arduino IDE inserts
// automatic prototypes before the first function of the .ino.
enum Result : uint8_t {
  R_OK = 0, R_BADARGS, R_UNKNOWN, R_ABORTED, R_SAFEMODE, R_KEYFULL
};

// ---------------------------------------------------------------- state
static char lineBuf[LINE_MAX + 1];
static uint8_t lineLen = 0;
static bool lineOverflow = false;
static bool lineReady = false;
static bool cancelLine = false;       // '!' arrived after a line that has not run yet

static bool abortFlag = false;        // emergency while running
static long lastId = -1;              // last id run (deduplication)
static char lastResp[72];             // stored response of the last id
static unsigned long lastRxMs = 0;    // last byte received
static unsigned long holdTimeoutMs = 30000UL;
static bool hostOpen = false;         // DTR active
static unsigned long lastDtrCheck = 0;

static uint8_t heldKeys[MAX_HELD];
static uint8_t heldCount = 0;

static char respBuf[72];              // response being built

// ---------------------------------------------------------------- utilities

/** Returns true if the physical emergency button is pressed. */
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

/** Releases all keys and mouse buttons. */
static void releaseEverything() {
  Keyboard.releaseAll();
  MouseEx.releaseAll();
  heldCount = 0;
}

/** Emergency stop: releases everything and flags the running command. */
static void emergency(const char *source) {
  releaseEverything();
  abortFlag = true;
  Serial.print(F("EVT ABORT "));
  Serial.println(source);
}

/**
 * Reads the available serial bytes, building the next line.
 * Handles '!' immediately (emergency). Can be called while a command runs:
 * that way the emergency is served in < 1 ms.
 */
static void serviceSerial() {
  while (Serial.available()) {
    int c = Serial.peek();
    if (c == '!') {
      Serial.read();
      lastRxMs = millis();
      emergency("HOST");
      // The PC wrote a line (complete or partial) before the '!': it has not
      // started running yet and is cancelled (answers ERR <id> ABORTED).
      if (lineLen > 0 || lineReady) cancelLine = true;
      continue;
    }
    if (lineReady) break;  // the next line waits for the main loop
    Serial.read();
    lastRxMs = millis();
    if (c == '\r') continue;
    if (c == '\n') {
      if (lineLen > 0 || lineOverflow) lineReady = true;
      continue;
    }
    if (lineLen < LINE_MAX) lineBuf[lineLen++] = (char)c;
    else lineOverflow = true;
  }
}

/** Checks the physical button; returns true if the command must abort. */
static bool checkAbort() {
  serviceSerial();
  if (!abortFlag && safePinActive()) emergency("BUTTON");
  return abortFlag;
}

/**
 * Precise wait (micros) that does not block the emergency.
 * Returns false if the wait was interrupted by a stop.
 */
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

static int hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

/** Converts "L", "R", "M", "B4", "B5" or a number into a button mask. */
static uint8_t parseButton(const char *s) {
  if (!s) return 0;
  if (!strcmp(s, "L")) return MOUSEEX_LEFT;
  if (!strcmp(s, "R")) return MOUSEEX_RIGHT;
  if (!strcmp(s, "M")) return MOUSEEX_MIDDLE;
  if (!strcmp(s, "B4")) return MOUSEEX_BACK;
  if (!strcmp(s, "B5")) return MOUSEEX_FORWARD;
  long v = atol(s);
  if (v < 1 || v > MOUSEEX_ALL) return 0;
  return (uint8_t)v;
}

/** Valid key code for Keyboard.press(): 128..255. */
static bool validKey(long code) { return code >= 128 && code <= 255; }

// ---------------------------------------------------------------- result
static const char *resultCode(Result r) {
  switch (r) {
    case R_BADARGS:  return "BADARGS";
    case R_UNKNOWN:  return "UNKNOWN";
    case R_ABORTED:  return "ABORTED";
    case R_SAFEMODE: return "SAFEMODE";
    case R_KEYFULL:  return "KEYFULL";
    default:         return "OK";
  }
}

static char okData[48];  // optional data appended to the OK

// ---------------------------------------------------------------- mouse

/** Relative movement of any size, split into steps of ±127. */
static Result doMouseMove(long dx, long dy) {
  while (dx != 0 || dy != 0) {
    int8_t sx = clamp127(dx), sy = clamp127(dy);
    MouseEx.move(sx, sy, 0, 0);
    dx -= sx;
    dy -= sy;
    if (checkAbort()) return R_ABORTED;
  }
  return R_OK;
}

/** Smooth linear movement of (dx,dy) over 'dur' ms, with an absolute schedule. */
static Result doMouseSmooth(long dx, long dy, long dur) {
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
    if (!waitUntil(start, (unsigned long)((durUs / steps) * i))) return R_ABORTED;
  }
  return doMouseMove(dx - sentX, dy - sentY);  // fixes the rounding remainder
}

/** Scroll: one wheel "click" per report, with 'gap' ms between them. */
static Result doScroll(long v, long h, long gap) {
  while (v != 0 || h != 0) {
    int8_t sv = v > 0 ? 1 : (v < 0 ? -1 : 0);
    int8_t sh = h > 0 ? 1 : (h < 0 ? -1 : 0);
    MouseEx.move(0, 0, sv, sh);
    v -= sv;
    h -= sh;
    if ((v != 0 || h != 0) && !waitMs(gap)) return R_ABORTED;
  }
  return R_OK;
}

/** Clicks: n times, holding 'hold' ms, with 'interval' ms between clicks. */
static Result doClick(uint8_t mask, long n, long interval, long hold) {
  for (long i = 0; i < n; i++) {
    MouseEx.press(mask);
    bool ok = waitMs(hold);
    MouseEx.release(mask);
    if (!ok) return R_ABORTED;
    if (i < n - 1 && !waitMs(interval)) return R_ABORTED;
  }
  return R_OK;
}

// ---------------------------------------------------------------- keyboard

/** Presses the keys in order, holds 'hold' ms and releases them in reverse order. */
static Result doKeyCombo(long hold, char **codes, uint8_t n) {
  uint8_t pressed[MAX_ARGS];
  uint8_t np = 0;
  Result r = R_OK;
  for (uint8_t i = 0; i < n; i++) {
    long c = atol(codes[i]);
    if (!validKey(c)) { r = R_BADARGS; break; }
    if (Keyboard.press((uint8_t)c) == 0) { r = R_KEYFULL; break; }
    pressed[np++] = (uint8_t)c;
  }
  if (r == R_OK && !waitMs(hold)) r = R_ABORTED;
  while (np > 0) {
    uint8_t c = pressed[--np];
    if (!isHeld(c)) Keyboard.release(c);
  }
  return r;
}

/**
 * Typing: 'hex' holds MMUU pairs (modifiers + HID usage) per key.
 * Character mapping (ABNT2/US, accents with dead keys) is done on the PC;
 * here the keystrokes are only replayed with exact timing.
 */
static Result doType(long pressMs, long gapMs, const char *hex) {
  size_t len = strlen(hex);
  if (len % 4 != 0) return R_BADARGS;
  for (size_t i = 0; i < len; i++)
    if (hexVal(hex[i]) < 0) return R_BADARGS;
  for (size_t p = 0; p < len; p += 4) {
    uint8_t mods = (hexVal(hex[p]) << 4) | hexVal(hex[p + 1]);
    uint8_t usage = (hexVal(hex[p + 2]) << 4) | hexVal(hex[p + 3]);
    if (usage > 0x77) return R_BADARGS;
    for (uint8_t b = 0; b < 8; b++)
      if (mods & (1 << b)) Keyboard.press(128 + b);
    if (usage) Keyboard.press(136 + usage);
    bool ok = waitMs(pressMs);
    if (usage) Keyboard.release(136 + usage);
    for (uint8_t b = 0; b < 8; b++)
      if ((mods & (1 << b)) && !isHeld(128 + b)) Keyboard.release(128 + b);
    if (!ok) return R_ABORTED;
    if (p + 4 < len && !waitMs(gapMs)) return R_ABORTED;
  }
  return R_OK;
}

// ---------------------------------------------------------------- dispatch

static bool isHidCommand(const char *cmd) {
  return cmd[0] == 'M' || cmd[0] == 'K';
}

/** Runs a command already split into arguments. */
static Result execute(const char *cmd, char **a, uint8_t n) {
  okData[0] = 0;

  if (isHidCommand(cmd) && safePinActive()) {
    releaseEverything();
    return R_SAFEMODE;
  }

  if (!strcmp(cmd, "PING")) {
    strcpy(okData, "PONG");
    return R_OK;
  }
  if (!strcmp(cmd, "INFO")) {
    snprintf(okData, sizeof(okData), "%s %s proto=%d", FW_NAME, FW_VERSION, PROTO_VER);
    return R_OK;
  }
  if (!strcmp(cmd, "USB")) {
    snprintf(okData, sizeof(okData), "%04X:%04X rev=%04X sn=%s", HB_USB_VID, HB_USB_PID,
             HB_USB_BCD_DEVICE, CdcIdentity.serialNumber());
    return R_OK;
  }
  if (!strcmp(cmd, "STAT")) {
    snprintf(okData, sizeof(okData), "keys=%u btn=%u hold=%lu safe=%d up=%lu",
             heldCount, MouseEx.buttons(), holdTimeoutMs, safePinActive() ? 1 : 0,
             millis() / 1000UL);
    return R_OK;
  }
  if (!strcmp(cmd, "CFG")) {
    if (n != 2) return R_BADARGS;
    if (!strcmp(a[0], "HOLD")) {
      long v = atol(a[1]);
      if (v < 0) return R_BADARGS;
      holdTimeoutMs = (unsigned long)v;
      return R_OK;
    }
    return R_BADARGS;
  }
  if (!strcmp(cmd, "RA")) { releaseEverything(); return R_OK; }
  if (!strcmp(cmd, "KR")) { Keyboard.releaseAll(); heldCount = 0; return R_OK; }

  // ---- mouse
  if (!strcmp(cmd, "MD") || !strcmp(cmd, "MU")) {
    if (n != 1) return R_BADARGS;
    uint8_t m = parseButton(a[0]);
    if (!m) return R_BADARGS;
    if (cmd[1] == 'D') MouseEx.press(m); else MouseEx.release(m);
    return R_OK;
  }
  if (!strcmp(cmd, "MC")) {
    if (n != 4) return R_BADARGS;
    uint8_t m = parseButton(a[0]);
    long cnt = atol(a[1]), iv = atol(a[2]), hold = atol(a[3]);
    if (!m || cnt < 1 || cnt > 10000 || iv < 0 || hold < 0) return R_BADARGS;
    return doClick(m, cnt, iv, hold);
  }
  if (!strcmp(cmd, "MM")) {
    if (n != 2) return R_BADARGS;
    long dx = atol(a[0]), dy = atol(a[1]);
    if (labs(dx) > 30000 || labs(dy) > 30000) return R_BADARGS;
    return doMouseMove(dx, dy);
  }
  if (!strcmp(cmd, "MS")) {
    if (n != 3) return R_BADARGS;
    long dx = atol(a[0]), dy = atol(a[1]), d = atol(a[2]);
    if (labs(dx) > 30000 || labs(dy) > 30000 || d < 0 || d > 60000) return R_BADARGS;
    return doMouseSmooth(dx, dy, d);
  }
  if (!strcmp(cmd, "MW")) {
    if (n < 2 || n > 3) return R_BADARGS;
    long v = atol(a[0]), h = atol(a[1]), gap = n == 3 ? atol(a[2]) : 10;
    if (labs(v) > 1000 || labs(h) > 1000 || gap < 0) return R_BADARGS;
    return doScroll(v, h, gap);
  }

  // ---- keyboard
  if (!strcmp(cmd, "KD") || !strcmp(cmd, "KU")) {
    if (n != 1) return R_BADARGS;
    long c = atol(a[0]);
    if (!validKey(c)) return R_BADARGS;
    if (cmd[1] == 'D') {
      if (Keyboard.press((uint8_t)c) == 0) return R_KEYFULL;
      addHeld((uint8_t)c);
    } else {
      Keyboard.release((uint8_t)c);
      removeHeld((uint8_t)c);
    }
    return R_OK;
  }
  if (!strcmp(cmd, "KP")) {
    if (n < 2) return R_BADARGS;
    long hold = atol(a[0]);
    if (hold < 0) return R_BADARGS;
    return doKeyCombo(hold, a + 1, n - 1);
  }
  if (!strcmp(cmd, "KT")) {
    if (n != 3) return R_BADARGS;
    long pm = atol(a[0]), gm = atol(a[1]);
    if (pm < 0 || gm < 0) return R_BADARGS;
    return doType(pm, gm, a[2]);
  }
  return R_UNKNOWN;
}

/** Checks the checksum, splits arguments, answers ACK/OK/ERR. */
static void processLine() {
  lineBuf[lineLen] = 0;
  bool overflow = lineOverflow;
  bool cancel = cancelLine;
  lineLen = 0;
  lineOverflow = false;
  lineReady = false;
  cancelLine = false;

  char *line = lineBuf;
  while (*line == ' ') line++;
  if (overflow) {
    Serial.println(F("NAK 0 OVERFLOW"));
    return;
  }

  // optional "*XX" checksum
  char *star = strrchr(line, '*');
  if (star) {
    uint8_t cs = 0;
    for (char *p = line; p < star; p++) cs ^= (uint8_t)*p;
    int h1 = hexVal(star[1]), h2 = hexVal(star[2]);
    *star = 0;
    long idGuess = atol(line);
    if (h1 < 0 || h2 < 0 || star[3] != 0 || ((h1 << 4) | h2) != cs) {
      Serial.print(F("NAK "));
      Serial.println(idGuess);
      return;
    }
  }

  // split tokens
  char *tok[MAX_ARGS + 2];
  uint8_t nt = 0;
  char *p = strtok(line, " ");
  while (p && nt < MAX_ARGS + 2) {
    tok[nt++] = p;
    p = strtok(NULL, " ");
  }
  if (nt < 2) {
    Serial.println(F("ERR 0 BADARGS formato: <id> <CMD> [args]"));
    return;
  }
  long id = atol(tok[0]);
  char *cmd = tok[1];
  for (char *c = cmd; *c; c++) *c = toupper(*c);

  // emergency received after this line and before it ran
  if (cancel) {
    Serial.print(F("ACK "));
    Serial.println(id);
    Serial.print(F("ERR "));
    Serial.print(id);
    Serial.println(F(" ABORTED"));
    return;
  }

  // retransmission of a command already run: return the stored response
  if (id != 0 && id == lastId) {
    Serial.print(F("ACK "));
    Serial.println(id);
    Serial.println(lastResp);
    return;
  }

  Serial.print(F("ACK "));
  Serial.println(id);
  Serial.flush();

  abortFlag = false;
  setBusy(true);
  Result r = execute(cmd, tok + 2, nt - 2);
  setBusy(false);
  if (abortFlag && r == R_OK) r = R_ABORTED;
  abortFlag = false;

  if (r == R_OK) {
    if (okData[0]) snprintf(respBuf, sizeof(respBuf), "OK %ld %s", id, okData);
    else snprintf(respBuf, sizeof(respBuf), "OK %ld", id);
  } else {
    snprintf(respBuf, sizeof(respBuf), "ERR %ld %s", id, resultCode(r));
  }
  Serial.println(respBuf);
  if (id != 0) {
    lastId = id;
    strncpy(lastResp, respBuf, sizeof(lastResp) - 1);
    lastResp[sizeof(lastResp) - 1] = 0;
  }
}

// ---------------------------------------------------------------- setup/loop

void setup() {
  pinMode(SAFE_PIN, INPUT_PULLUP);
#ifdef BUSY_LED
  pinMode(BUSY_LED, OUTPUT);
  digitalWrite(BUSY_LED, LOW);
#endif
  Serial.begin(115200);
  Keyboard.begin();
  MouseEx.begin();
  releaseEverything();
  lastRxMs = millis();
}

void loop() {
  serviceSerial();
  if (abortFlag) abortFlag = false;  // emergency received while idle
  if (lineReady) processLine();

  unsigned long now = millis();

  // physical emergency button while idle
  static bool safeWas = false;
  bool safeNow = safePinActive();
  if (safeNow && !safeWas) emergency("BUTTON");
  safeWas = safeNow;
  abortFlag = false;

  // auto-release: something pressed and the PC went silent
  bool anyHeld = heldCount > 0 || MouseEx.buttons() != 0;
  if (anyHeld && holdTimeoutMs > 0 && (now - lastRxMs) > holdTimeoutMs) {
    releaseEverything();
    Serial.println(F("EVT TIMEOUT released"));
  }

  // did the PC close the port? (operator bool has a delay(10): check only every 500 ms)
  if (now - lastDtrCheck > 500) {
    lastDtrCheck = now;
    bool open = (bool)Serial;
    if (open && !hostOpen) {
      Serial.print(F("EVT READY " FW_NAME " " FW_VERSION "\r\n"));
    } else if (!open && hostOpen) {
      releaseEverything();
      lastId = -1;
    }
    hostOpen = open;
  }
}
