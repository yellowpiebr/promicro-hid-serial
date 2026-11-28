/*
 * Protocol.h - protocolo HIDBridge v2 sobre USB HID Feature Reports.
 *
 * Mantenha em sincronia com hidproto.py e docs/PROTOCOL.md (o teste
 * tests/test_firmware_src.py compara as constantes).
 *
 * ---------------------------------------------------------------------------
 * Feature Report ID 1 (64 bytes, incluindo o Report ID) - nos dois sentidos
 *
 *   SET_FEATURE (PC -> dispositivo) = comando
 *   GET_FEATURE (dispositivo -> PC) = estado/resposta do último comando
 *
 *   byte  campo
 *   0     Report ID (= 1)
 *   1     versão do protocolo (= 2)
 *   2     comando           (CMD_*)
 *   3     subcomando
 *   4-5   sequência (uint16, little-endian; 0 = sem deduplicação)
 *   6     status            (ST_*; 0 nos comandos)
 *   7     tamanho dos dados (0..55)
 *   8-62  dados (55 bytes; o que sobra é zero)
 *   63    CRC-8 (polinômio 0x07, valor inicial 0) dos bytes 1..62
 *
 * Input Report ID 2 (16 bytes) - eventos espontâneos (endpoint de interrupção)
 *
 *   0     Report ID (= 2)
 *   1     versão do protocolo
 *   2     evento (EVT_*)
 *   3     argumento (ex.: origem da emergência)
 *   4-5   sequência relacionada (0 se nenhuma)
 *   6-14  texto curto ASCII (preenchido com zeros)
 *   15    CRC-8 dos bytes 1..14
 * ---------------------------------------------------------------------------
 */
#pragma once
#include <stdint.h>

#define HB_PROTO_VERSION   2

#define HB_FEATURE_ID      1
#define HB_EVENT_ID        2
#define HB_REPORT_LEN      64      // Feature Report, com o Report ID
#define HB_EVENT_LEN       16      // Input Report de eventos, com o Report ID
#define HB_DATA_MAX        55

#define HB_OFF_ID          0
#define HB_OFF_VER         1
#define HB_OFF_CMD         2
#define HB_OFF_SUB         3
#define HB_OFF_SEQ         4
#define HB_OFF_STATUS      6
#define HB_OFF_LEN         7
#define HB_OFF_DATA        8
#define HB_OFF_CRC         63

#define HB_EVT_OFF_CODE    2
#define HB_EVT_OFF_ARG     3
#define HB_EVT_OFF_SEQ     4
#define HB_EVT_OFF_TEXT    6
#define HB_EVT_TEXT_MAX    9
#define HB_EVT_OFF_CRC     15

// ---- comandos
#define CMD_PING           0x01
#define CMD_STAT           0x02    // sub 0 = estado, 1 = contadores
#define CMD_USB            0x03    // sub 0 = ids, 1 = fabricante, 2 = produto, 3 = nº de série
#define CMD_VERSION        0x04
#define CMD_RESET          0x05    // sub 0 = solta tudo, 1 = só teclado, 2 = estado lógico completo
#define CMD_CONFIG         0x06    // sub 1 = HOLD ms (u32), 2 = LINK ms (u32)
#define CMD_KEY            0x10
#define CMD_MOUSE          0x20
#define CMD_BOOT           0x7E    // dados = "BOOT": reinicia no bootloader (gravação)
#define CMD_EMERGENCY      0x7F    // tratado na hora, dentro da interrupção USB

// subcomandos de CMD_KEY
#define KEY_DOWN           1       // u8 código
#define KEY_UP             2       // u8 código
#define KEY_PRESS          3       // u32 hold_ms + n x u8 código (combinação)
#define KEY_TYPE           4       // u16 press_ms + u16 gap_ms + n x (u8 mods, u8 uso HID)

// subcomandos de CMD_MOUSE
#define MOUSE_DOWN         1       // u8 máscara
#define MOUSE_UP           2       // u8 máscara
#define MOUSE_CLICK        3       // u8 máscara, u16 n, u32 intervalo_ms, u32 hold_ms
#define MOUSE_MOVE         4       // i16 dx, i16 dy
#define MOUSE_SMOOTH       5       // i16 dx, i16 dy, u16 duração_ms
#define MOUSE_WHEEL        6       // i16 vertical, i16 horizontal, u16 intervalo_ms

// ---- status (byte 6 da resposta)
#define ST_NONE            0x00    // nenhum comando desde a energização
#define ST_QUEUED          0x01    // aceito, aguardando execução (equivale ao antigo ACK)
#define ST_BUSY            0x02    // em execução
#define ST_OK              0x03
#define ST_BADARGS         0x10
#define ST_UNKNOWN         0x11
#define ST_ABORTED         0x12
#define ST_SAFEMODE        0x13
#define ST_KEYFULL         0x14
#define ST_BADCRC          0x15    // relatório corrompido -> PC retransmite
#define ST_BADVERSION      0x16    // versão de protocolo diferente

// ---- eventos (Input Report 2)
#define EVT_ABORT          1       // arg = origem (SRC_*)
#define EVT_TIMEOUT        2       // auto-liberação por HOLD
#define EVT_LINK           3       // vigia de conexão: PC parou de se comunicar

#define SRC_HOST           1
#define SRC_BUTTON         2

/** CRC-8, polinômio x^8 + x^2 + x + 1 (0x07), valor inicial 0. */
static inline uint8_t hbCrc8(const uint8_t *p, uint8_t n) {
  uint8_t crc = 0;
  while (n--) {
    crc ^= *p++;
    for (uint8_t b = 0; b < 8; b++)
      crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
  }
  return crc;
}
