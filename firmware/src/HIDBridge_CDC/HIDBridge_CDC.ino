/*
 * HIDBridge_CDC.ino - firmware 1.2.0 (protocolo serial, COM via USB CDC)
 * Placas: Arduino Pro Micro (16 MHz 5 V ou 8 MHz 3,3 V), Leonardo, Micro
 *
 * Modo Serial do Pro Micro HID Serial, para 16 e 8 MHz a partir deste fonte.
 * Histórico:
 *   1.0.1  versão serial antes da migração para USB HID;
 *   1.1.0  1.0.1 + comando USB + identidade USB própria (bcdDevice 0x0110 e
 *          número de série do chip) via patch no core. O fonte se perdeu; só
 *          existe o binário (firmware/legacy);
 *   1.2.0  reconstrução do 1.1.0 a partir do 1.0.1, sem patch no core
 *          (módulo CdcIdentity), bcdDevice 0x0120.
 *
 * O PC envia comandos de texto pela serial USB (CDC). O firmware responde:
 *   ACK <id>                    comando recebido e válido (antes de executar)
 *   OK <id> [dados]             executado com sucesso
 *   ERR <id> <CODIGO> [texto]   falhou (não executado ou abortado)
 *   NAK <id>                    linha corrompida (checksum) -> PC retransmite
 *   EVT <tipo> [dados]          eventos espontâneos (READY, ABORT, TIMEOUT...)
 *
 * Formato da linha recebida:   <id> <CMD> [args...]*<XX>\n
 *   <XX> = XOR (hex, 2 dígitos) de todos os bytes antes do '*'.
 *   O sufixo "*XX" é opcional (facilita testes no Monitor Serial).
 *   id = 0 desativa a deduplicação (uso manual).
 *
 * Byte especial '!' (fora de uma linha ou durante uma execução):
 *   PARADA DE EMERGÊNCIA -> solta tudo imediatamente e aborta o comando atual.
 *   Uma linha recebida antes do '!' e ainda não executada é cancelada (1.0.1).
 *
 * Comandos:
 *   PING | INFO | USB | STAT | CFG HOLD <ms> | RA | KR
 *   (USB -> "OK <id> 1209:0001 rev=0120 sn=<número de série>")
 *   MD <btn> | MU <btn> | MC <btn> <n> <intervalo> <hold>
 *   MM <dx> <dy> | MS <dx> <dy> <duracao> | MW <v> <h> [gap]
 *   KD <code> | KU <code> | KP <hold> <code...> | KT <press> <gap> <hex>
 *
 * Segurança: botão opcional no pino 2 (GND = emergência / modo seguro);
 * auto-liberação após HOLD ms sem comunicação; solta tudo se o PC fechar a
 * porta (DTR baixo).
 *
 * Compile com a placa "HIDBridge - Pro Micro (serial CDC, porta COM)" (pasta
 * firmware/src/hardware); o script tools/build_firmware.py faz isso.
 */
#include <Keyboard.h>
#include "MouseEx.h"
#include "UsbIdentity.h"
#include "CdcIdentity.h"

#define FW_NAME     "HIDBridge"
#define FW_VERSION  "1.2.0"
#define PROTO_VER   1

#define LINE_MAX    200     // tamanho máximo de uma linha de comando
#define MAX_ARGS    12
#define MAX_HELD    10      // teclas acompanhadas (KD sem KU)
#define MAX_WAIT_MS 600000UL  // 10 min - maior espera aceita em um comando
#define SAFE_PIN    2       // botão de emergência (opcional) para GND

#ifdef LED_BUILTIN
#define BUSY_LED LED_BUILTIN
#endif

// Resultado de um comando. Declarado antes de qualquer função: a IDE do
// Arduino insere protótipos automáticos antes da primeira função do .ino.
enum Result : uint8_t {
  R_OK = 0, R_BADARGS, R_UNKNOWN, R_ABORTED, R_SAFEMODE, R_KEYFULL
};

// ---------------------------------------------------------------- estado
static char lineBuf[LINE_MAX + 1];
static uint8_t lineLen = 0;
static bool lineOverflow = false;
static bool lineReady = false;
static bool cancelLine = false;       // '!' chegou depois de uma linha ainda não executada

static bool abortFlag = false;        // emergência durante a execução
static long lastId = -1;              // último id executado (deduplicação)
static char lastResp[72];             // resposta guardada do último id
static unsigned long lastRxMs = 0;    // último byte recebido
static unsigned long holdTimeoutMs = 30000UL;
static bool hostOpen = false;         // DTR ativo
static unsigned long lastDtrCheck = 0;

static uint8_t heldKeys[MAX_HELD];
static uint8_t heldCount = 0;

static char respBuf[72];              // resposta em construção

// ---------------------------------------------------------------- utilidades

/** Retorna true se o botão físico de emergência estiver pressionado. */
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

/** Solta todas as teclas e botões do mouse. */
static void releaseEverything() {
  Keyboard.releaseAll();
  MouseEx.releaseAll();
  heldCount = 0;
}

/** Parada de emergência: solta tudo e sinaliza o comando em execução. */
static void emergency(const char *source) {
  releaseEverything();
  abortFlag = true;
  Serial.print(F("EVT ABORT "));
  Serial.println(source);
}

/**
 * Lê os bytes disponíveis da serial, montando a próxima linha.
 * Processa '!' imediatamente (emergência). Pode ser chamada durante a
 * execução de um comando: assim a emergência é atendida em < 1 ms.
 */
static void serviceSerial() {
  while (Serial.available()) {
    int c = Serial.peek();
    if (c == '!') {
      Serial.read();
      lastRxMs = millis();
      emergency("HOST");
      // O PC escreveu uma linha (completa ou parcial) antes do '!': ela ainda
      // não começou a executar e é cancelada (responde ERR <id> ABORTED).
      if (lineLen > 0 || lineReady) cancelLine = true;
      continue;
    }
    if (lineReady) break;  // a próxima linha espera o loop principal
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

/** Verifica o botão físico; retorna true se for preciso abortar. */
static bool checkAbort() {
  serviceSerial();
  if (!abortFlag && safePinActive()) emergency("BUTTON");
  return abortFlag;
}

/**
 * Espera precisa (micros) sem bloquear a emergência.
 * Retorna false se a espera foi interrompida por uma parada.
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

static int hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}

/** Converte "L", "R", "M", "B4", "B5" ou número em máscara de botões. */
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

/** Código de tecla válido para Keyboard.press(): 128..255. */
static bool validKey(long code) { return code >= 128 && code <= 255; }

// ---------------------------------------------------------------- resultado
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

static char okData[48];  // dados opcionais anexados ao OK

// ---------------------------------------------------------------- mouse

/** Movimento relativo de qualquer tamanho, dividido em passos de ±127. */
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

/** Movimento linear suave de (dx,dy) em 'dur' ms, com agenda absoluta. */
static Result doMouseSmooth(long dx, long dy, long dur) {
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
    if (!waitUntil(start, (unsigned long)((durUs / steps) * i))) return R_ABORTED;
  }
  return doMouseMove(dx - sentX, dy - sentY);  // corrige resto de arredondamento
}

/** Rolagem: um "clique" de roda por relatório, com 'gap' ms entre eles. */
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

/** Cliques: n vezes, segurando 'hold' ms, com 'interval' ms entre cliques. */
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

// ---------------------------------------------------------------- teclado

/** Pressiona as teclas na ordem, segura 'hold' ms e solta na ordem inversa. */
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
 * Digitação: 'hex' contém pares MMUU (modificadores + uso HID) por tecla.
 * O mapeamento de caracteres (ABNT2/US, acentos com teclas mortas) é feito
 * no PC; aqui só se reproduzem os toques com tempos exatos.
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

// ---------------------------------------------------------------- despacho

static bool isHidCommand(const char *cmd) {
  return cmd[0] == 'M' || cmd[0] == 'K';
}

/** Executa um comando já separado em argumentos. */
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

  // ---- teclado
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

/** Valida checksum, separa argumentos, responde ACK/OK/ERR. */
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

  // checksum opcional "*XX"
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

  // separa tokens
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

  // emergência recebida depois desta linha e antes de ela executar
  if (cancel) {
    Serial.print(F("ACK "));
    Serial.println(id);
    Serial.print(F("ERR "));
    Serial.print(id);
    Serial.println(F(" ABORTED"));
    return;
  }

  // retransmissão de um comando já executado: devolve a resposta guardada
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
  if (abortFlag) abortFlag = false;  // emergência recebida em repouso
  if (lineReady) processLine();

  unsigned long now = millis();

  // botão físico de emergência em repouso
  static bool safeWas = false;
  bool safeNow = safePinActive();
  if (safeNow && !safeWas) emergency("BUTTON");
  safeWas = safeNow;
  abortFlag = false;

  // auto-liberação: algo pressionado e o PC ficou em silêncio
  bool anyHeld = heldCount > 0 || MouseEx.buttons() != 0;
  if (anyHeld && holdTimeoutMs > 0 && (now - lastRxMs) > holdTimeoutMs) {
    releaseEverything();
    Serial.println(F("EVT TIMEOUT released"));
  }

  // PC fechou a porta? (operator bool tem delay(10): checa só a cada 500 ms)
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
