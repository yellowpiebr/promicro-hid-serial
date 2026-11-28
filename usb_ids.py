"""Tabela central de identificação USB e de memória do ATmega32U4.

Este é o ÚNICO lugar com VID/PID e parâmetros de hardware. Documentação e
auditoria dos identificadores: docs/USB.md.

Identificadores próprios (firmwares deste projeto):
    VID 0x1209 = pid.codes. PID 0x0001 e 0x0002 são "Test PIDs": reservados
    pelo pid.codes para TESTES PRIVADOS, não são únicos e não devem ser usados
    em dispositivos distribuídos. Ver docs/USB.md.

Identificadores de terceiros (Arduino, SparkFun, Adafruit): usados SOMENTE para
RECONHECER placas e bootloaders que já existem; nenhum firmware deste projeto
se apresenta com eles.
"""

# ---------------------------------------------------------------- firmwares deste projeto
FIRMWARE_VID = 0x1209
FIRMWARE_PIDS = {0x0001: 16, 0x0002: 8}      # PID -> frequência da versão (MHz)

# Canal de controle do firmware HID 2.x (coleção HID vendor-defined)
VENDOR_USAGE_PAGE = 0xFF00
VENDOR_USAGE = 0x01

# ---------------------------------------------------------------- reconhecimento de terceiros
# Bootloaders Caterina: (VID, PID) -> (descrição, MHz)
BOOTLOADERS = {
    (0x2341, 0x0036): ("Arduino Leonardo (Caterina)", 16),
    (0x2A03, 0x0036): ("Arduino Leonardo (Caterina)", 16),
    (0x2341, 0x0037): ("Arduino Micro (Caterina)", 16),
    (0x1B4F, 0x9205): ("SparkFun Pro Micro 5V (Caterina)", 16),
    (0x1B4F, 0x9203): ("SparkFun Pro Micro 3,3V (Caterina)", 8),
}

# Frequência indicada pela identidade USB do firmware em execução. Um firmware que
# funciona no USB prova que o cristal tem a frequência para a qual foi compilado.
SKETCH_MHZ = {
    (0x1209, 0x0001): 16,          # HIDBridge 1.1.0 (CDC) / 2.0 (HID), 16 MHz
    (0x1209, 0x0002): 8,           # HIDBridge 1.0.1 (CDC) / 2.0 (HID), 8 MHz (3,3 V)
    (0x2341, 0x8036): 16, (0x2A03, 0x8036): 16,   # Arduino Leonardo
    (0x2341, 0x8037): 16, (0x2A03, 0x8037): 16,   # Arduino Micro
    (0x1B4F, 0x9206): 16,          # SparkFun Pro Micro 5V
    (0x1B4F, 0x9204): 8,           # SparkFun Pro Micro 3,3V
}

# VIDs cujas portas COM são aceitas como "placa compatível" (Arduino, Arduino.org,
# SparkFun, Adafruit e o VID deste projeto)
COMPATIBLE_VIDS = {0x1209, 0x2341, 0x2A03, 0x1B4F, 0x239A}

VENDOR_NAMES = {0x1209: "pid.codes (este projeto)", 0x2341: "Arduino", 0x2A03: "Arduino.org",
                0x1B4F: "SparkFun", 0x239A: "Adafruit"}

# ---------------------------------------------------------------- ATmega32U4 / Caterina
SIGNATURE = "1E 95 87"             # assinatura do ATmega32U4 informada pelo avrdude
FLASH_SIZE = 0x8000                # 32 KB
BOOT_START = 0x7000                # Caterina de 4 KB: 0x7000..0x7FFF (nunca gravado)
APP_MAX = BOOT_START               # maior firmware possível: 28 672 bytes
