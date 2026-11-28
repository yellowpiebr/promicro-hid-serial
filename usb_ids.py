"""Central table of USB identifiers and ATmega32U4 memory parameters.

This is the ONLY place with VID/PID and hardware parameters. Documentation and
audit of the identifiers: docs/USB.md.

This project's own identifiers (firmwares in this repository):
    VID 0x1209 = pid.codes. PIDs 0x0001 and 0x0002 are "Test PIDs": reserved by
    pid.codes for PRIVATE TESTING, not unique, and must not be used in
    distributed devices. See docs/USB.md.

Third-party identifiers (Arduino, SparkFun, Adafruit): used ONLY to RECOGNIZE
boards and bootloaders that already exist; no firmware in this project
presents itself with them.
"""

# ---------------------------------------------------------------- this project's firmwares
FIRMWARE_VID = 0x1209
FIRMWARE_PIDS = {0x0001: 16, 0x0002: 8}      # PID -> clock of the build (MHz)

# Control channel of the HID 2.x firmware (vendor-defined HID collection)
VENDOR_USAGE_PAGE = 0xFF00
VENDOR_USAGE = 0x01

# ---------------------------------------------------------------- third-party recognition
# Caterina bootloaders: (VID, PID) -> (description, MHz)
BOOTLOADERS = {
    (0x2341, 0x0036): ("Arduino Leonardo (Caterina)", 16),
    (0x2A03, 0x0036): ("Arduino Leonardo (Caterina)", 16),
    (0x2341, 0x0037): ("Arduino Micro (Caterina)", 16),
    (0x1B4F, 0x9205): ("SparkFun Pro Micro 5V (Caterina)", 16),
    (0x1B4F, 0x9203): ("SparkFun Pro Micro 3,3V (Caterina)", 8),
}

# Clock indicated by the USB identity of the running firmware. A firmware that
# works on USB proves the crystal has the frequency it was built for.
SKETCH_MHZ = {
    (0x1209, 0x0001): 16,          # HIDBridge 1.x (CDC) / 2.0 (HID), 16 MHz
    (0x1209, 0x0002): 8,           # HIDBridge 1.x (CDC) / 2.0 (HID), 8 MHz (3.3 V)
    (0x2341, 0x8036): 16, (0x2A03, 0x8036): 16,   # Arduino Leonardo
    (0x2341, 0x8037): 16, (0x2A03, 0x8037): 16,   # Arduino Micro
    (0x1B4F, 0x9206): 16,          # SparkFun Pro Micro 5V
    (0x1B4F, 0x9204): 8,           # SparkFun Pro Micro 3.3V
}

# VIDs whose COM ports are accepted as a "compatible board" (Arduino, Arduino.org,
# SparkFun, Adafruit and this project's VID)
COMPATIBLE_VIDS = {0x1209, 0x2341, 0x2A03, 0x1B4F, 0x239A}

VENDOR_NAMES = {0x1209: "pid.codes (este projeto)", 0x2341: "Arduino", 0x2A03: "Arduino.org",
                0x1B4F: "SparkFun", 0x239A: "Adafruit"}

# ---------------------------------------------------------------- ATmega32U4 / Caterina
SIGNATURE = "1E 95 87"             # ATmega32U4 signature as reported by avrdude
FLASH_SIZE = 0x8000                # 32 KB
BOOT_START = 0x7000                # 4 KB Caterina: 0x7000..0x7FFF (never written)
APP_MAX = BOOT_START               # largest possible firmware: 28,672 bytes
