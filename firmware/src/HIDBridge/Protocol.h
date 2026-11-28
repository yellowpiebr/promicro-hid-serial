/*
 * Protocol.h - HIDBridge v2 protocol over USB HID Feature Reports.
 *
 * Keep in sync with hidproto.py and docs/PROTOCOL.md (the test
 * tests/test_firmware_src.py compares the constants).
 *
 * ---------------------------------------------------------------------------
 * Feature Report ID 1 (64 bytes, including the Report ID) - both directions
 *
 *   SET_FEATURE (PC -> device) = command
 *   GET_FEATURE (device -> PC) = state/response of the last command
 *
 *   byte  field
 *   0     Report ID (= 1)
 *   1     protocol version (= 2)
 *   2     command           (CMD_*)
 *   3     subcommand
 *   4-5   sequence (uint16, little-endian; 0 = no deduplication)
 *   6     status            (ST_*; 0 in commands)
 *   7     data length (0..55)
 *   8-62  data (55 bytes; the rest is zero)
 *   63    CRC-8 (polynomial 0x07, initial value 0) of bytes 1..62
 *
 * Input Report ID 2 (16 bytes) - spontaneous events (interrupt endpoint)
 *
 *   0     Report ID (= 2)
 *   1     protocol version
 *   2     event (EVT_*)
 *   3     argument (e.g. source of the emergency)
 *   4-5   related sequence (0 if none)
 *   6-14  short ASCII text (zero-padded)
 *   15    CRC-8 of bytes 1..14
 * ---------------------------------------------------------------------------
 */
#pragma once
#include <stdint.h>

#define HB_PROTO_VERSION   2

#define HB_FEATURE_ID      1
#define HB_EVENT_ID        2
#define HB_REPORT_LEN      64      // Feature Report, including the Report ID
#define HB_EVENT_LEN       16      // event Input Report, including the Report ID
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

// ---- commands
#define CMD_PING           0x01
#define CMD_STAT           0x02    // sub 0 = state, 1 = counters
#define CMD_USB            0x03    // sub 0 = ids, 1 = manufacturer, 2 = product, 3 = serial number
#define CMD_VERSION        0x04
#define CMD_RESET          0x05    // sub 0 = release all, 1 = keyboard only, 2 = full logical state
#define CMD_CONFIG         0x06    // sub 1 = HOLD ms (u32), 2 = LINK ms (u32)
#define CMD_KEY            0x10
#define CMD_MOUSE          0x20
#define CMD_BOOT           0x7E    // data = "BOOT": restarts into the bootloader (flashing)
#define CMD_EMERGENCY      0x7F    // handled immediately, inside the USB interrupt

// CMD_KEY subcommands
#define KEY_DOWN           1       // u8 code
#define KEY_UP             2       // u8 code
#define KEY_PRESS          3       // u32 hold_ms + n x u8 code (combination)
#define KEY_TYPE           4       // u16 press_ms + u16 gap_ms + n x (u8 mods, u8 HID usage)

// CMD_MOUSE subcommands
#define MOUSE_DOWN         1       // u8 mask
#define MOUSE_UP           2       // u8 mask
#define MOUSE_CLICK        3       // u8 mask, u16 n, u32 interval_ms, u32 hold_ms
#define MOUSE_MOVE         4       // i16 dx, i16 dy
#define MOUSE_SMOOTH       5       // i16 dx, i16 dy, u16 duration_ms
#define MOUSE_WHEEL        6       // i16 vertical, i16 horizontal, u16 interval_ms

// ---- status (byte 6 of the response)
#define ST_NONE            0x00    // no command since power-up
#define ST_QUEUED          0x01    // accepted, waiting to run (same as the old ACK)
#define ST_BUSY            0x02    // running
#define ST_OK              0x03
#define ST_BADARGS         0x10
#define ST_UNKNOWN         0x11
#define ST_ABORTED         0x12
#define ST_SAFEMODE        0x13
#define ST_KEYFULL         0x14
#define ST_BADCRC          0x15    // corrupted report -> PC retransmits
#define ST_BADVERSION      0x16    // different protocol version

// ---- events (Input Report 2)
#define EVT_ABORT          1       // arg = source (SRC_*)
#define EVT_TIMEOUT        2       // HOLD auto-release
#define EVT_LINK           3       // connection watchdog: PC stopped talking

#define SRC_HOST           1
#define SRC_BUTTON         2

/** CRC-8, polynomial x^8 + x^2 + x + 1 (0x07), initial value 0. */
static inline uint8_t hbCrc8(const uint8_t *p, uint8_t n) {
  uint8_t crc = 0;
  while (n--) {
    crc ^= *p++;
    for (uint8_t b = 0; b < 8; b++)
      crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
  }
  return crc;
}
