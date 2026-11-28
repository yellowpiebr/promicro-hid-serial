# Pro Micro HID Serial

**English** | [Português](README.pt-BR.md)

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![Dependencies](https://img.shields.io/badge/dependencies-none%20(stdlib)-success)
![Board](https://img.shields.io/badge/board-ATmega32U4-00979D)
![License](https://img.shields.io/badge/license-GPL--3.0-blue)

A Windows program that switches the firmware of an **Arduino Pro Micro (ATmega32U4)**
between two modes with one click:

| Mode | What the board becomes on the PC |
|---|---|
| **HID mode** | keyboard + mouse + USB HID control channel, **no COM port** |
| **Serial mode** | keyboard + mouse + **COM port** (USB CDC) |

The program identifies the board and its clock (16 MHz / 5 V or 8 MHz / 3.3 V),
**backs up the current program**, puts the board into programming mode by itself and
flashes the right firmware version. The board's bootloader is never modified.

> The program's interface is in **English or Brazilian Portuguese** (chosen in the
> window). The technical documents in `docs/` are in Portuguese; code comments are in
> English.

---

## Contents

- [Features](#features)
- [Supported boards](#supported-boards)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Backup and restore](#backup-and-restore)
- [How flashing works](#how-flashing-works)
- [Safety](#safety)
- [Architecture](#architecture)
- [Tests](#tests)
- [Building the firmware](#building-the-firmware)
- [Building the executable](#building-the-executable)
- [USB identity](#usb-identity)
- [Recovering the board (double reset)](#recovering-the-board-double-reset)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [License](#license)

## Features

- **One-click mode switch:** *Enable HID mode* and *Enable Serial mode*.
- **Two languages:** English and Brazilian Portuguese, switched in the window without
  restarting. On first run, the language follows Windows.
- **Mandatory backup before every write**, with SHA-256 and metadata. If the backup
  fails, nothing is written.
- **Restore** any backup, with integrity and board-compatibility checks.
- **Board identification:** mode (HID or HID + CDC), VID:PID, manufacturer, product,
  serial number, clock, interfaces and connection.
- **Non-intrusive detection:** it does not open the COM port or send keyboard or mouse
  commands, so it does not disturb another program connected to the board.
- **Automatic clock selection**, and the write is **blocked** if the clock cannot be
  confirmed.
- **Automatic bootloader entry:** `BOOT` command over HID, 1200-baud reset on the COM
  port or, if the board does not respond, manual reset (tap RST to GND twice).
- **Write verified** byte by byte by avrdude, with a timeout and failure diagnosis:
  board disconnected, wrong chip, timeout.
- **Stages, progress and cancel** (until the write starts).
- **History** of operations and a **technical log** for each one.
- **Firmware with source code:** every `.hex` written is built from `firmware/src`, and
  a script checks that the build is identical, byte by byte, to the published file.
- **No dependencies:** only the Python standard library (tkinter, ctypes) and Windows
  DLLs. No pyserial, no hidapi.

## Supported boards

| Board | Bootloader (USB) | Clock | Status |
|---|---|---|---|
| Pro Micro 5 V (clone with Leonardo bootloader) | `2341:0036` | 16 MHz | ✅ tested |
| SparkFun Pro Micro 5 V | `1B4F:9205` | 16 MHz | supported, not tested |
| SparkFun Pro Micro 3.3 V | `1B4F:9203` | 8 MHz | supported, **8 MHz builds not tested on hardware** |
| Arduino Leonardo | `2341:0036` / `2A03:0036` | 16 MHz | supported, not tested |
| Arduino Micro | `2341:0037` | 16 MHz | supported, not tested |

Boards without native USB (Uno, Nano, Mega) are **not** compatible.

## Requirements

- **Windows 10 or 11** (64-bit).
- To run from source:
  - **Python 3.10 or newer**, with tkinter (included in the official installer);
  - **avrdude**, the one that ships with the [Arduino IDE](https://www.arduino.cc/en/software)
    in the *Arduino AVR Boards* package (`%LOCALAPPDATA%\Arduino15\packages\arduino\tools\avrdude\`).
    If it is not found, the program says so and does not try to write.
- The executable (see [Building the executable](#building-the-executable)) bundles
  avrdude and needs neither Python nor the Arduino IDE.
- No extra drivers: Windows already includes the HID and COM port drivers.

## Installation

**Easiest:** download **Pro-Micro-HID-Serial.exe** from the
[latest release](https://github.com/yellowpiebr/promicro-hid-serial/releases/latest) and double-click it. It is a single file for Windows 10/11
(64-bit) and needs neither Python nor the Arduino IDE. Windows may warn that the file
is not signed: click **More info → Run anyway**.

**From source:**

```powershell
git clone https://github.com/yellowpiebr/promicro-hid-serial.git
```

```powershell
cd promicro-hid-serial
```

```powershell
py "Pro Micro HID Serial.pyw"
```

Or double-click **`Pro Micro HID Serial.pyw`**: the window opens without a console.

## Usage

The window has four tabs.

**Board**

1. Connect **only the board you are going to flash**. The tab shows the current mode,
   the USB identity and the clock.
2. Click **Enable HID mode** or **Enable Serial mode** and confirm.
3. Follow the stages:

   | Stage | What happens |
   |---|---|
   | Identify the board | mode, clock, number of boards |
   | Enter programming mode | `BOOT`, 1200 baud or manual reset |
   | Save a copy of the current program | read of the whole flash (32 KB) |
   | Check the copy | SHA-256, HEX structure, coverage of the program area |
   | Enter programming mode again | the bootloader exits after each avrdude session |
   | Write and verify | write and byte-by-byte verification |
   | Confirm the new mode | the board comes back and is identified in the requested mode |

| Option | What it does |
|---|---|
| **Cancel** | stops the operation. Disabled during the write, so the board is never left half-written |
| **Manual reset (RST to GND)** | for when the board does not respond to the automatic mode (firmware hung or unknown) |
| **Simulate only (no write)** | shows what would be done, without changing the board |

**Backups:** lists the backups, with the check result of each one, and restores them.
See [Backup and restore](#backup-and-restore).

**History:** every operation, with its result and technical log.

**Log:** the messages of the current session.

**Language:** the box at the top right switches between *English* and *Português
(Brasil)*. The choice is saved in `%LOCALAPPDATA%\ProMicroHIDSerial\settings.json`;
the `PROMICRO_LANG` variable (`en` or `pt`) overrides it.

To test detection without writing anything:

```powershell
py promicro_gui.py --autoteste
```

## Backup and restore

Before **every** write, the program reads the whole flash and saves two files in
`%LOCALAPPDATA%\ProMicroHIDSerial\backups\`:

```
YYYYMMDD-HHMMSS_<firmware>.hex    the flash read (32 KB, Intel HEX)
YYYYMMDD-HHMMSS_<firmware>.json   date, SHA-256, clock, mode, VID:PID,
                                  manufacturer, product, serial number, bootloader
```

- The backup is checked before going on. If the read fails, the file is corrupted or it
  does not cover the program area, **the write is cancelled**.
- A backup is **never overwritten**: if the name already exists, it gets a suffix.
- To restore, use the **Backups** tab. The program checks:
  - integrity (SHA-256 and HEX structure);
  - that the backup contains a program (a backup of an empty board cannot be restored);
  - the clock: a 16 MHz backup is **not** written to an 8 MHz board, and vice versa;
  - the serial number: if the backup is from another board, the program warns first.
- A restore also makes a backup first, and writes only the program area. The bootloader
  part contained in the read is ignored.

The data folder can be changed with the `PROMICRO_DATA_DIR` variable. Logs are kept in
`logs\` and the history in `history.jsonl`, in the same folder.

## How flashing works

```
 detect ─► bootloader ─► backup ─► check ─► bootloader ─► write ─► confirm
           (BOOT/1200/   (flash:r)  (SHA-256,  (again)     (flash:w,  (requested
            manual)                  HEX)                   verify)    mode?)
```

1. **Detection.**
   - In **HID mode**: the vendor collection `0xFF00`, through the Windows HID API; the
     version is read with the `VERSION` command.
   - In **Serial mode**: the COM port's VID:PID, from the Windows registry.
2. **Clock.** PID `0001` means 16 MHz and `0002` means 8 MHz. Factory sketches are
   also recognized. The bootloader's identity has the final word.
3. **Bootloader.** Caterina stays active for about 8 s on its own COM port. Only ports
   of a known bootloader or of a compatible VID are accepted.
4. **Backup and write.** avrdude (`avr109`, 57600 baud, `-D`) reads the flash and then
   writes the file, trimmed to the application area (`< 0x7000`). Each run has a
   timeout (90 s by default, `PROMICRO_AVRDUDE_TIMEOUT` variable).
5. **Confirmation.** The program reports success only after avrdude confirms the
   verification **and** the board comes back in the requested mode.

Result codes (also used by the command line and the history):

| Code | Meaning |
|---|---|
| 0 | done |
| 1 | cancelled |
| 2 | invalid firmware file |
| 3 | bootloader not found |
| 4 | no build for this clock, or clock not confirmed |
| 5 | write or verification failed |
| 6 | the board came back in a different mode than requested |
| 7 | more than one board connected |
| 8 | backup failed (nothing was written) |
| 9 | timeout |
| 10 | chip is not an ATmega32U4 |
| 11 | incompatible board or backup |
| 12 | board disconnected or not responding |
| 13 | avrdude not found |

## Safety

- **The bootloader and fuses are never changed.** Even after a bad write, the board can
  be recovered with the double reset and a backup.
- **No valid backup, no write.**
- **Clock protection.** A 16 MHz firmware on an 8 MHz board, or the other way round,
  leaves USB not working. The program picks the build by clock and **cancels before
  writing** if the clock cannot be confirmed.
- **Chip signature:** if avrdude does not read `1E 95 87` (ATmega32U4), nothing is
  written.
- **One board at a time:** with more than one compatible board connected, the write is
  refused.
- **The write cannot be cancelled** once started, so the flash is never left
  half-written. If it fails, the program explains how to recover the board.
- **No internet:** the program sends nothing outside the computer.

## Architecture

```
promicro-hid-serial/
├─ Pro Micro HID Serial.pyw   launcher without console; --verificar checks the .exe
├─ promicro_gui.py            interface (tkinter): Board, Backups, History, Log tabs
├─ fwflash.py                 orchestration: detect, back up, write, confirm, restore
├─ backup.py                  backups: unique names, metadata, SHA-256, compatibility
├─ programmer.py              avrdude: locate, run with timeout, diagnose
├─ usbdetect.py               detection: Windows registry, HID, COM ports, clock
├─ hidproto.py                control channel protocol (Feature Report 1, CRC-8)
├─ winhid.py                  Windows HID API through ctypes
├─ hexfile.py                 Intel HEX: strict reading, firmware validation
├─ usb_ids.py                 single table of VID/PID and ATmega32U4 parameters
├─ oplog.py                   stages, technical log per operation, history
├─ i18n.py                    interface texts in English and Portuguese
├─ firmware/                  the 4 firmwares written (HID 2.0.0 and Serial 1.2.0, 16 and 8 MHz)
│  ├─ src/                    firmware source code and board definition
│  └─ legacy/                 old Serial 1.1.0 (binary only, not used)
├─ docs/                      technical documents (in Portuguese)
│  ├─ FIRMWARE.md             firmware source, build and audit
│  ├─ PROTOCOL.md             HID protocol of firmware 2.x
│  └─ USB.md                  VID/PID audit and USB identity
├─ tests/                     automated tests (simulated board)
│  └─ hardware/               manual test with the real board
└─ tools/
   ├─ build_exe.py            builds and tests the .exe
   └─ build_firmware.py       builds the firmware and compares it with the .hex files
```

The modules separate what depends on Windows (`winhid`, `usbdetect`) and on avrdude
(`programmer`) from the flashing logic, so the logic can be tested with a simulated
board.

## Tests

Automated tests, without a board (a simulated board replaces USB and avrdude):

```powershell
py -m unittest discover -s tests -v
```

They cover HEX validation, detection, the protocol, backup, restore and failures:
backup read failure, corrupted backup, wrong chip, timeout, cancellation, disconnection,
unconfirmed verification, more than one board and wrong clock.

Test with the **real board**, which writes the board three times and leaves it as it
was:

```powershell
py tests\hardware\hw_roundtrip.py
```

## Building the firmware

With the Arduino IDE 2 and the *Arduino AVR Boards* 1.8.8 core:

```powershell
py tools\build_firmware.py
```

The script builds the four firmwares from `firmware/src` in a temporary folder and
checks that they are **identical** to the published `.hex` files. With `--write`, it
saves the built files to `firmware/`. Versions, building from the IDE and the audit are
in [docs/FIRMWARE.md](docs/FIRMWARE.md) (in Portuguese).

## Building the executable

A single `.exe` that runs without Python, with avrdude bundled:

```powershell
py -m pip install pyinstaller
```

```powershell
py tools\build_exe.py
```

The script finds the Arduino IDE's avrdude, builds `dist\Pro Micro HID Serial.exe` and
tests it alone in an empty folder (`--verificar`): firmware files, bundled avrdude and a
simulation of each mode.

> avrdude is distributed under the GPL. When you distribute the `.exe`, include the
> avrdude license with it.

## USB identity

| Firmware | VID:PID | Clock |
|---|---|---|
| HID mode 2.0.0 and Serial mode 1.2.0 | `1209:0001` | 16 MHz |
| HID mode 2.0.0 and Serial mode 1.2.0 | `1209:0002` | 8 MHz |

The firmware uses VID `0x1209` ([pid.codes](https://pid.codes)) with **Test PIDs**,
reserved for **private testing**: they are not unique and must **not** be used in
devices that are distributed, sold or manufactured. Details and the full audit are in
[docs/USB.md](docs/USB.md) (in Portuguese).

## Recovering the board (double reset)

If a write fails, or the board stops showing up in Windows, **it is not lost**. The
bootloader lives in a memory area that this program never writes, and it always accepts
new firmware through the **double reset**.

**When to use it**

- the board shows up as **"Unknown USB Device"**, or does not show up at all;
- the write stopped halfway (loose cable, PC shut down);
- the program says it could not put the board into programming mode;
- the current firmware is not from this project and does not respond to the automatic
  mode.

**How to do it**

1. Leave the board connected to the PC.
2. In the program, check **Manual reset (RST to GND)**.
3. Click **Enable HID mode** or **Enable Serial mode** and confirm. To go back to a
   previous program, use **Restore selected backup** in the **Backups** tab.
4. When the yellow banner **"Tap RST to GND on the Pro Micro TWICE, quickly, NOW"**
   appears, touch the **RST** pin to the **GND** pin twice in a row,
   within one second. Use a wire or tweezers.
   - On the Pro Micro, the pins are next to each other, labeled `RST` and `GND`.
   - On the Leonardo and the Micro, press the **RESET** button twice.
5. The bootloader stays active for about **8 seconds**, on its own COM port. On many
   boards an LED blinks or pulses during that time. The program waits up to 30 s for
   that port and writes by itself.

```
   Pro Micro (pin side)
   ┌───────────────────────────┐
   │ RAW  GND  RST  VCC  A3 ...│   touch RST to GND
   │       └─┬──┘              │   twice, quickly
   └─────────┼─────────────────┘
             wire
```

> The exact pin position varies between clones. Check the labels printed on the board.

**If it does not work**

| What happens | What to do |
|---|---|
| The program does not find the bootloader | tap **after** the yellow banner appears, not before. If it still fails, the taps may have been too slow or too light: try again, faster and firmer |
| The write finishes, but the board is still "unknown" | the clock may be wrong. Check whether the board is 5 V/16 MHz or 3.3 V/8 MHz. The program writes the build that the bootloader indicates |
| Not even the bootloader shows up after the double reset | the bootloader may have been erased by another tool, for example "Burn Bootloader" in the Arduino IDE or an ISP programmer. This program cannot write the bootloader: you need an ISP programmer |

> This program **never** erases the bootloader or changes the fuses. The double reset
> works after any failure it causes.

## Troubleshooting

| Symptom | What to do |
|---|---|
| "No board recognized" | try another cable (some only charge) or another USB port |
| "More than one Arduino is connected" | disconnect the other compatible boards |
| The board does not enter programming mode | check **Manual reset**, click the button and tap RST to GND twice when asked |
| "The flashing tool (avrdude) was not found" | install the Arduino IDE and the *Arduino AVR Boards* package, or use the `.exe` |
| "Write blocked: could not confirm..." | the board or the bootloader is not recognized. The program does not write, so it cannot break USB |
| The write failed | the board does not lose its bootloader. See [Recovering the board](#recovering-the-board-double-reset) |
| The board does not show up after the write | wait a few seconds; Windows may take a while to install the new device |

The technical log of each operation is in the **History** tab (*View full log*).

## Known limitations

- **Windows only:** detection and HID access use Windows APIs.
- The **8 MHz** builds were compiled and checked, but **not tested** on a 3.3 V board.
- Serial mode 1.2.0 rebuilds the features of 1.1.0, whose source code was lost. The
  original 1.1.0 is kept in `firmware/legacy/` (binary only, not used). See
  [docs/FIRMWARE.md](docs/FIRMWARE.md).
- With an unknown bootloader and an unknown firmware, the clock cannot be confirmed and
  the write is blocked.
- The program switches the firmware, but **does not send keyboard and mouse
  commands**. That is the job of the software that controls the board in each mode.

## License

Copyright (C) 2026 yellowpiebr

The code in this repository (`*.py`, `*.pyw` and the firmware source code in
`firmware/src`) is free software: you can redistribute it and/or modify it under the
terms of the [GNU General Public License version 3](LICENSE), as published by the Free
Software Foundation. Anyone who distributes a modified version must also publish its
source code, under the same license.

This program is distributed in the hope that it will be useful, but **without any
warranty**; see the license for details.

The firmware files in `firmware/` (`*.hex`) include third-party components with their
own licenses, compatible with GPL-3.0:

- the *Arduino AVR* core and the *Keyboard* library, both under LGPL-2.1;
- avrdude, which the program uses but which is **not** part of this repository, under
  GPL-2.0.
