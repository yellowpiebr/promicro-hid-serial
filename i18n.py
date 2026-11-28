"""Interface languages: Brazilian Portuguese ("pt") and English ("en").

Every text the user sees goes through ``t(key, **values)``. The language is, in
order of priority:
  1. the PROMICRO_LANG environment variable ("pt" or "en");
  2. the choice saved from the interface (settings.json in the data folder);
  3. the Windows display language (Portuguese -> "pt", anything else -> "en").

To add a text, add a key to MESSAGES with both languages and the same
``{placeholders}``; tests/test_i18n.py checks this.
"""
from __future__ import annotations

import json
import locale
import os
import string
import sys
from pathlib import Path
from typing import Optional

LANGUAGES = {"pt": "Português (Brasil)", "en": "English"}
DEFAULT = "en"
_current: Optional[str] = None

MESSAGES: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------ general
    "app_language": {"pt": "Idioma", "en": "Language"},
    "no_board": {"pt": "nenhuma placa reconhecida", "en": "no board recognized"},
    "unknown": {"pt": "desconhecida", "en": "unknown"},
    "this_project": {"pt": "este projeto", "en": "this project"},
    "mhz_16": {"pt": "16 MHz (5 V)", "en": "16 MHz (5 V)"},
    "mhz_8": {"pt": "8 MHz (3,3 V)", "en": "8 MHz (3.3 V)"},

    # ------------------------------------------------------------ stages
    "stage_detect": {"pt": "Identificar a placa", "en": "Identify the board"},
    "stage_boot1": {"pt": "Entrar no modo de gravação", "en": "Enter programming mode"},
    "stage_backup": {"pt": "Salvar cópia do programa atual", "en": "Save a copy of the current program"},
    "stage_check": {"pt": "Conferir a cópia", "en": "Check the copy"},
    "stage_boot2": {"pt": "Entrar de novo no modo de gravação", "en": "Enter programming mode again"},
    "stage_write": {"pt": "Gravar e verificar", "en": "Write and verify"},
    "stage_confirm": {"pt": "Confirmar o novo modo", "en": "Confirm the new mode"},

    # ------------------------------------------------------------ flashing (fwflash)
    "success_hid": {"pt": "Arduino no modo HID com sucesso!", "en": "Arduino is now in HID mode!"},
    "success_cdc": {"pt": "Arduino no modo Serial com sucesso!", "en": "Arduino is now in Serial mode!"},
    "arduino_ready": {"pt": "Arduino pronto.", "en": "Arduino ready."},
    "recovery_hint": {
        "pt": "Para recuperar a placa: marque 'Reset manual', clique em um dos modos e, quando "
              "pedido, encoste o RST no GND duas vezes. O bootloader nunca é apagado.",
        "en": "To recover the board: check 'Manual reset', click one of the modes and, when "
              "asked, touch RST to GND twice. The bootloader is never erased."},
    "mhz_blocked": {
        "pt": "Esta placa é de {mhz} MHz e não há versão do programa para essa frequência; gravar "
              "outra deixaria o USB da placa sem funcionar. Gravação proibida: nada foi alterado.",
        "en": "This board runs at {mhz} MHz and there is no program build for that clock; writing "
              "another one would leave the board's USB not working. Write blocked: nothing was "
              "changed."},
    "board_8mhz": {"pt": "Placa de 3,3 V (8 MHz) identificada: será gravada a versão de 8 MHz.",
                   "en": "3.3 V (8 MHz) board identified: the 8 MHz build will be written."},
    "board_16mhz": {"pt": "Placa de 5 V (16 MHz) identificada.", "en": "5 V (16 MHz) board identified."},
    "log_boot_hid": {"pt": "-> comando BOOT pelo USB HID", "en": "-> BOOT command over USB HID"},
    "log_boot_refused": {"pt": "   o firmware não aceitou o BOOT", "en": "   the firmware did not accept BOOT"},
    "log_touch_1200": {"pt": "-> toque de 1200 bps em {port}", "en": "-> 1200-baud touch on {port}"},
    "log_port_open_failed": {"pt": "   não foi possível abrir {port}: {err}", "en": "   could not open {port}: {err}"},
    "port_busy": {
        "pt": "A porta {port} está em uso por outro programa (feche o Monitor Serial ou outro "
              "aplicativo) ou a placa não respondeu.",
        "en": "Port {port} is in use by another program (close the Serial Monitor or other "
              "application) or the board did not respond."},
    "log_tap_rst_now": {"pt": ">>> Dê DOIS toques rápidos de RST no GND do Pro Micro AGORA "
                              "(Leonardo/Micro: aperte reset duas vezes).",
                        "en": ">>> Tap RST to GND on the Pro Micro TWICE, quickly, NOW "
                              "(Leonardo/Micro: press reset twice)."},
    "tap_rst_now": {"pt": "Encoste o pino RST no GND duas vezes, rapidamente.",
                    "en": "Touch the RST pin to GND twice, quickly."},
    "log_waiting_bootloader": {"pt": "   aguardando o bootloader...", "en": "   waiting for the bootloader..."},
    "cancelled_nothing_written": {"pt": "Operação cancelada. Nada foi gravado.",
                                  "en": "Operation cancelled. Nothing was written."},
    "log_bootloader_missing": {"pt": "O bootloader não apareceu.", "en": "The bootloader did not show up."},
    "no_bootloader": {"pt": "O Arduino não entrou no modo de gravação. Tente de novo marcando "
                            "'Reset manual'.",
                      "en": "The Arduino did not enter programming mode. Try again with "
                            "'Manual reset' checked."},
    "file_not_found": {"pt": "Arquivo do programa não encontrado: {name}",
                       "en": "Program file not found: {name}"},
    "file_invalid": {"pt": "O arquivo {name} não é um firmware válido: {err}",
                     "en": "The file {name} is not a valid firmware: {err}"},
    "log_file_warning": {"pt": "aviso ({name}): {warning}", "en": "warning ({name}): {warning}"},
    "searching": {"pt": "Procurando o Arduino...", "en": "Looking for the Arduino..."},
    "log_board_found": {"pt": "   {label}  [frequência: {mhz}, placas: {count}]",
                        "en": "   {label}  [clock: {mhz}, boards: {count}]"},
    "many_boards": {"pt": "Há mais de um Arduino conectado. Deixe conectado só o que vai ser "
                          "gravado e tente de novo.",
                    "en": "More than one Arduino is connected. Leave only the one to be written "
                          "connected and try again."},
    "board_found": {"pt": "Arduino encontrado.", "en": "Arduino found."},
    "board_unknown_manual": {"pt": "Arduino não reconhecido. Será preciso fazer o reset manual.",
                             "en": "Arduino not recognized. A manual reset will be needed."},
    "attention": {"pt": "Atenção: {warning}.", "en": "Warning: {warning}."},
    "restore_refused": {"pt": "Restauração recusada: {errors}. Nada foi alterado.",
                        "en": "Restore refused: {errors}. Nothing was changed."},
    "how_boot_hid": {"pt": "comando BOOT pelo HID", "en": "BOOT command over HID"},
    "how_touch": {"pt": "toque de 1200 bps em {port}", "en": "1200-baud touch on {port}"},
    "how_in_bootloader": {"pt": "já está no bootloader", "en": "already in the bootloader"},
    "how_manual": {"pt": "reset duplo manual", "en": "manual double reset"},
    "log_simulation": {"pt": "== Simulação ==\n   entraria no bootloader por: {how}\n   nada foi alterado.",
                       "en": "== Simulation ==\n   would enter the bootloader by: {how}\n   nothing was changed."},
    "mhz_confirm_later": {"pt": "A frequência da placa será confirmada durante a gravação.",
                          "en": "The board's clock will be confirmed during the write."},
    "sim_done": {"pt": "Simulação concluída. Nada foi alterado.", "en": "Simulation finished. Nothing was changed."},
    "no_avrdude": {"pt": "A ferramenta de gravação (avrdude) não foi encontrada. Use o .exe ou "
                         "instale o Arduino IDE com 'Arduino AVR Boards'.",
                   "en": "The flashing tool (avrdude) was not found. Use the .exe or install "
                         "the Arduino IDE with 'Arduino AVR Boards'."},
    "preparing": {"pt": "Preparando o Arduino para a gravação...", "en": "Preparing the Arduino for writing..."},
    "unknown_bootloader": {"pt": "bootloader desconhecido", "en": "unknown bootloader"},
    "log_bootloader_at": {"pt": "   bootloader: {desc} em {port}{usb}", "en": "   bootloader: {desc} on {port}{usb}"},
    "mhz_unconfirmed": {"pt": "Não foi possível confirmar a frequência desta placa (16 ou 8 MHz). "
                              "Gravação proibida por segurança: nada foi alterado.",
                        "en": "Could not confirm this board's clock (16 or 8 MHz). Write blocked "
                              "for safety: nothing was changed."},
    "saving_backup": {"pt": "Salvando uma cópia do programa atual...", "en": "Saving a copy of the current program..."},
    "action_backup": {"pt": "A cópia de segurança", "en": "The backup"},
    "backup_not_created": {"pt": "O avrdude terminou, mas a cópia não foi criada.",
                           "en": "avrdude finished, but the copy was not created."},
    "nothing_written_program_kept": {"pt": "Nada foi gravado: o programa atual continua na placa.",
                                     "en": "Nothing was written: the current program is still on the board."},
    "backup_check_failed": {"pt": "A cópia de segurança não passou na conferência ({problems}). "
                                  "Nada foi gravado.",
                            "en": "The backup did not pass the check ({problems}). Nothing was written."},
    "backup_saved": {"pt": "Cópia do programa atual salva e conferida ({name}).",
                     "en": "Copy of the current program saved and checked ({name})."},
    "cancelled_after_backup": {"pt": "Operação cancelada depois da cópia. Nada foi gravado.",
                               "en": "Operation cancelled after the copy. Nothing was written."},
    "rebooting_to_bootloader": {"pt": "Reiniciando o Arduino no modo de gravação...",
                                "en": "Restarting the Arduino in programming mode..."},
    "other_identity": {"pt": "O modo de gravação apareceu com outra identidade USB (outra placa?). "
                             "Nada foi gravado.",
                       "en": "Programming mode showed up with another USB identity (another "
                             "board?). Nothing was written."},
    "file_prepare_failed": {"pt": "O arquivo não pôde ser preparado: {err}. Nada foi gravado.",
                            "en": "The file could not be prepared: {err}. Nothing was written."},
    "log_build_chosen": {"pt": "   versão escolhida: {name} ({used} bytes de programa, {mhz} MHz)",
                         "en": "   build chosen: {name} ({used} program bytes, {mhz} MHz)"},
    "writing": {"pt": "Gravando o novo programa... não desconecte a placa.",
                "en": "Writing the new program... do not disconnect the board."},
    "action_write": {"pt": "A gravação", "en": "The write"},
    "not_verified": {"pt": "O avrdude não confirmou a verificação da gravação.",
                     "en": "avrdude did not confirm the verification of the write."},
    "backup_can_restore": {"pt": " A cópia do programa anterior está salva e pode ser restaurada "
                                 "na aba Backups.",
                           "en": " The copy of the previous program is saved and can be restored "
                                 "in the Backups tab."},
    "write_done": {"pt": "Gravação concluída e conferida ({count} bytes verificados).",
                   "en": "Write finished and checked ({count} bytes verified)."},
    "restarting": {"pt": "Reiniciando o Arduino...", "en": "Restarting the Arduino..."},
    "log_now": {"pt": "   agora: {label}", "en": "   now: {label}"},
    "wrong_mode": {"pt": "A gravação foi verificada, mas o Arduino voltou de um jeito diferente do "
                         "esperado. ",
                   "en": "The write was verified, but the Arduino came back differently than "
                         "expected. "},
    "backup_not_restorable": {"pt": "Este backup não pode ser restaurado: {problems}.",
                              "en": "This backup cannot be restored: {problems}."},
    "invalid": {"pt": "inválido", "en": "invalid"},

    # ------------------------------------------------------------ avrdude (programmer)
    "avrdude_not_found": {
        "pt": "avrdude não encontrado. Instale 'Arduino AVR Boards' no Arduino IDE (Ferramentas > "
              "Placa > Gerenciador de placas) ou use o .exe, que já o traz.",
        "en": "avrdude not found. Install 'Arduino AVR Boards' in the Arduino IDE (Tools > Board > "
              "Boards Manager) or use the .exe, which already includes it."},
    "avrdude_start_failed": {"pt": "não foi possível iniciar o avrdude: {err}", "en": "could not start avrdude: {err}"},
    "diag_cancelled": {"pt": "{action} cancelada pelo usuário. A placa volta ao programa anterior em ~8 s.",
                       "en": "{action} was cancelled by the user. The board returns to the previous "
                             "program in ~8 s."},
    "diag_timeout": {"pt": "{action} demorou demais e foi interrompida. Desconecte e reconecte a placa "
                           "e tente de novo.",
                     "en": "{action} took too long and was stopped. Disconnect and reconnect the board "
                           "and try again."},
    "diag_wrong_chip": {"pt": "O chip respondeu com a assinatura {sig}: não é um ATmega32U4. Nada foi gravado.",
                        "en": "The chip answered with signature {sig}: it is not an ATmega32U4. "
                              "Nothing was written."},
    "diag_port_gone": {"pt": "A porta da placa sumiu ou está em uso (placa desconectada ou bootloader encerrado).",
                       "en": "The board's port disappeared or is in use (board disconnected or "
                             "bootloader exited)."},
    "diag_not_responding": {"pt": "O bootloader parou de responder (placa desconectada ou reiniciada).",
                            "en": "The bootloader stopped responding (board disconnected or restarted)."},
    "diag_verify_failed": {"pt": "A verificação falhou: o conteúdo gravado não confere com o arquivo.",
                           "en": "Verification failed: the written content does not match the file."},
    "diag_failed": {"pt": "{action} falhou (avrdude terminou com código {rc}).",
                    "en": "{action} failed (avrdude exited with code {rc})."},

    # ------------------------------------------------------------ Intel HEX (hexfile)
    "hex_unreadable": {"pt": "{name}: não foi possível ler como texto ({err})",
                       "en": "{name}: could not be read as text ({err})"},
    "hex_after_eof": {"pt": "{name}:{line}: dados depois do registro de fim de arquivo",
                      "en": "{name}:{line}: data after the end-of-file record"},
    "hex_no_colon": {"pt": "{name}:{line}: linha HEX inválida (não começa com ':')",
                     "en": "{name}:{line}: invalid HEX line (does not start with ':')"},
    "hex_not_hex": {"pt": "{name}:{line}: caracteres não hexadecimais",
                    "en": "{name}:{line}: non-hexadecimal characters"},
    "hex_length": {"pt": "{name}:{line}: tamanho do registro não confere",
                   "en": "{name}:{line}: record length does not match"},
    "hex_checksum": {"pt": "{name}:{line}: checksum HEX inválido", "en": "{name}:{line}: invalid HEX checksum"},
    "hex_beyond_flash": {"pt": "{name}:{line}: endereço 0x{addr:X} além dos 32 KB do ATmega32U4",
                         "en": "{name}:{line}: address 0x{addr:X} beyond the ATmega32U4's 32 KB"},
    "hex_record_type": {"pt": "{name}:{line}: tipo de registro 0x{typ:02X} desconhecido",
                        "en": "{name}:{line}: unknown record type 0x{typ:02X}"},
    "hex_no_eof": {"pt": "{name}: falta o registro de fim de arquivo (arquivo incompleto?)",
                   "en": "{name}: missing end-of-file record (incomplete file?)"},
    "hex_empty": {"pt": "{name}: não contém dados", "en": "{name}: contains no data"},
    "fw_boot_region": {
        "pt": "o arquivo tem dados a partir de 0x{start:04X} (área do bootloader): o programa passa "
              "dos {max} bytes disponíveis ou o arquivo inclui um bootloader; não será gravado",
        "en": "the file has data from 0x{start:04X} on (bootloader area): the program exceeds the "
              "{max} bytes available or the file includes a bootloader; it will not be written"},
    "fw_empty": {"pt": "não há programa na área do aplicativo (tudo vazio)",
                 "en": "there is no program in the application area (all empty)"},
    "fw_no_vectors": {"pt": "o endereço 0 não tem a tabela de vetores de um programa AVR (0x{word:04X})",
                      "en": "address 0 does not hold the vector table of an AVR program (0x{word:04X})"},
    "fw_boot_ignored": {"pt": "o arquivo tem dados na área do bootloader (0x7000+); essa parte é "
                              "ignorada e o bootloader é preservado",
                        "en": "the file has data in the bootloader area (0x7000+); that part is "
                              "ignored and the bootloader is preserved"},
    "fw_no_app": {"pt": "{name} não tem dados na área do aplicativo",
                  "en": "{name} has no data in the application area"},

    # ------------------------------------------------------------ backups (backup)
    "bk_hex_missing": {"pt": "arquivo .hex do backup não existe", "en": "the backup's .hex file does not exist"},
    "bk_meta_missing": {"pt": "metadados (.json) do backup não existem", "en": "the backup's metadata (.json) does not exist"},
    "bk_meta_corrupt": {"pt": "metadados (.json) corrompidos", "en": "corrupted metadata (.json)"},
    "bk_sha_mismatch": {"pt": "SHA-256 não confere: o arquivo foi alterado ou corrompido",
                        "en": "SHA-256 does not match: the file was changed or corrupted"},
    "bk_no_mhz": {"pt": "frequência da placa não registrada nos metadados",
                  "en": "board clock not recorded in the metadata"},
    "bk_partial": {"pt": "a leitura não cobre a área do aplicativo inteira",
                   "en": "the read does not cover the whole application area"},
    "bk_bad_hex": {"pt": "HEX inválido: {err}", "en": "invalid HEX: {err}"},
    "bk_empty_board": {"pt": "backup íntegro, mas sem programa válido (placa vazia?): não restaurável",
                       "en": "intact backup, but without a valid program (empty board?): cannot be restored"},
    "bk_invalid": {"pt": "backup inválido", "en": "invalid backup"},
    "bk_nothing_to_restore": {"pt": "este backup não tem um programa para restaurar",
                              "en": "this backup has no program to restore"},
    "bk_mhz_mismatch": {"pt": "o backup é de uma placa de {mhz} MHz e a placa conectada é de {board} MHz",
                        "en": "the backup is from a {mhz} MHz board and the connected board runs at {board} MHz"},
    "bk_mhz_later": {"pt": "a frequência da placa será confirmada pelo bootloader (o backup é de {mhz} MHz)",
                     "en": "the board's clock will be confirmed by the bootloader (the backup is for {mhz} MHz)"},
    "bk_other_board": {"pt": "o backup foi feito em outra placa (nº de série {saved}; esta é {current})",
                       "en": "the backup was made on another board (serial number {saved}; this one is {current})"},

    # ------------------------------------------------------------ detection (usbdetect)
    "if_keyboard": {"pt": "teclado", "en": "keyboard"},
    "if_mouse": {"pt": "mouse", "en": "mouse"},
    "if_control": {"pt": "controle (0xFF00)", "en": "control (0xFF00)"},
    "label_hid": {"pt": "{version} (USB HID, sem porta COM)", "en": "{version} (USB HID, no COM port)"},
    "if_bootloader_port": {"pt": "porta {port} (bootloader)", "en": "port {port} (bootloader)"},
    "label_bootloader": {"pt": "bootloader {desc} em {port}", "en": "bootloader {desc} on {port}"},
    "if_port": {"pt": "porta {port}", "en": "port {port}"},
    "firmware_with_cdc": {"pt": "firmware com CDC", "en": "firmware with CDC"},
    "label_cdc": {"pt": "{version} (porta {port}, USB {usb})", "en": "{version} (port {port}, USB {usb})"},
    "unknown_error": {"pt": "erro desconhecido", "en": "unknown error"},

    # ------------------------------------------------------------ operation log (oplog)
    "log_result": {"pt": "# resultado: código {code} - {message}", "en": "# result: code {code} - {message}"},

    # ------------------------------------------------------------ interface (promicro_gui)
    "mode_hid": {"pt": "Modo HID - sem porta COM", "en": "HID mode - no COM port"},
    "mode_cdc": {"pt": "Modo Serial (HID + CDC)", "en": "Serial mode (HID + CDC)"},
    "mode_bootloader": {"pt": "Bootloader (modo gravação)", "en": "Bootloader (programming mode)"},
    "mode_none": {"pt": "Nenhuma placa reconhecida", "en": "No board recognized"},
    "res_0": {"pt": "Concluído com sucesso.", "en": "Finished successfully."},
    "res_1": {"pt": "Cancelado. Nada foi gravado.", "en": "Cancelled. Nothing was written."},
    "res_2": {"pt": "O arquivo do programa não foi encontrado ou não é um firmware válido.",
              "en": "The program file was not found or is not a valid firmware."},
    "res_3": {"pt": "O Arduino não entrou no modo de gravação. Tente de novo marcando 'Reset manual' "
                    "e encoste o RST no GND duas vezes quando for pedido.",
              "en": "The Arduino did not enter programming mode. Try again with 'Manual reset' "
                    "checked and touch RST to GND twice when asked."},
    "res_4": {"pt": "Gravação proibida: não foi possível confirmar uma versão compatível com a "
                    "frequência desta placa. Nada foi alterado.",
              "en": "Write blocked: could not confirm a build compatible with this board's clock. "
                    "Nothing was changed."},
    "res_5": {"pt": "Não foi possível gravar ou verificar. ", "en": "Could not write or verify. "},
    "res_6": {"pt": "A gravação foi verificada, mas o Arduino voltou de um jeito diferente do esperado.",
              "en": "The write was verified, but the Arduino came back differently than expected."},
    "res_7": {"pt": "Há mais de um Arduino conectado. Deixe conectado só o que vai ser gravado e "
                    "tente de novo.",
              "en": "More than one Arduino is connected. Leave only the one to be written "
                    "connected and try again."},
    "res_8": {"pt": "A cópia de segurança falhou, então nada foi gravado. O programa atual continua "
                    "na placa.",
              "en": "The backup failed, so nothing was written. The current program is still on "
                    "the board."},
    "res_9": {"pt": "A operação demorou demais e foi interrompida. Desconecte e reconecte a placa.",
              "en": "The operation took too long and was stopped. Disconnect and reconnect the board."},
    "res_10": {"pt": "O chip da placa não é um ATmega32U4. Nada foi gravado.",
               "en": "The board's chip is not an ATmega32U4. Nothing was written."},
    "res_11": {"pt": "O backup não é compatível com a placa conectada. Nada foi alterado.",
               "en": "The backup is not compatible with the connected board. Nothing was changed."},
    "res_12": {"pt": "A placa foi desconectada ou parou de responder durante a operação. ",
               "en": "The board was disconnected or stopped responding during the operation. "},
    "res_13": {"pt": "A ferramenta de gravação (avrdude) não foi encontrada.",
               "en": "The flashing tool (avrdude) was not found."},
    "res_unknown": {"pt": "Não foi possível concluir.", "en": "Could not finish."},
    "tab_board": {"pt": "Placa", "en": "Board"},
    "tab_backups": {"pt": "Backups", "en": "Backups"},
    "tab_history": {"pt": "Histórico", "en": "History"},
    "tab_log": {"pt": "Registro", "en": "Log"},
    "board_now": {"pt": "Placa agora", "en": "Current board"},
    "checking": {"pt": "verificando...", "en": "checking..."},
    "querying": {"pt": "consultando...", "en": "querying..."},
    "query_board": {"pt": "Consultar placa", "en": "Query board"},
    "f_firmware": {"pt": "Firmware", "en": "Firmware"},
    "f_usb": {"pt": "VID:PID", "en": "VID:PID"},
    "f_manufacturer": {"pt": "Fabricante", "en": "Manufacturer"},
    "f_product": {"pt": "Produto", "en": "Product"},
    "f_serial": {"pt": "Nº de série", "en": "Serial number"},
    "f_mhz": {"pt": "Frequência", "en": "Clock"},
    "f_interfaces": {"pt": "Interfaces", "en": "Interfaces"},
    "f_connection": {"pt": "Conexão", "en": "Connection"},
    "btn_hid": {"pt": "Ativar modo HID", "en": "Enable HID mode"},
    "btn_serial": {"pt": "Ativar modo Serial", "en": "Enable Serial mode"},
    "btn_cancel": {"pt": "Cancelar", "en": "Cancel"},
    "opt_manual": {"pt": "Reset manual (RST no GND)", "en": "Manual reset (RST to GND)"},
    "opt_simulate": {"pt": "Só simular (não grava)", "en": "Simulate only (no write)"},
    "always_backup": {"pt": "Backup automático antes de gravar: sempre", "en": "Automatic backup before writing: always"},
    "banner_tap_rst": {"pt": "⚠  Dê DOIS toques rápidos de RST no GND do Pro Micro AGORA",
                       "en": "⚠  Tap RST to GND on the Pro Micro TWICE, quickly, NOW"},
    "stages": {"pt": "Etapas", "en": "Stages"},
    "backups_info": {"pt": "Cópias da flash feitas antes de cada gravação. O bootloader nunca é "
                           "restaurado (a área dele é ignorada).",
                     "en": "Flash copies made before each write. The bootloader is never restored "
                           "(its area is ignored)."},
    "col_date": {"pt": "Data", "en": "Date"},
    "col_saved_program": {"pt": "Programa salvo", "en": "Saved program"},
    "col_mhz": {"pt": "MHz", "en": "MHz"},
    "col_program": {"pt": "Programa", "en": "Program"},
    "col_status": {"pt": "Situação", "en": "Status"},
    "btn_restore_selected": {"pt": "Restaurar backup selecionado", "en": "Restore selected backup"},
    "btn_check_again": {"pt": "Verificar de novo", "en": "Check again"},
    "btn_open_folder": {"pt": "Abrir pasta", "en": "Open folder"},
    "col_start": {"pt": "Início", "en": "Start"},
    "col_operation": {"pt": "Operação", "en": "Operation"},
    "col_result": {"pt": "Resultado", "en": "Result"},
    "col_duration": {"pt": "Duração", "en": "Duration"},
    "btn_view_log": {"pt": "Ver log completo", "en": "View full log"},
    "btn_refresh": {"pt": "Atualizar", "en": "Refresh"},
    "btn_open_logs": {"pt": "Abrir pasta dos logs", "en": "Open logs folder"},
    "btn_clear_log": {"pt": "Limpar registro", "en": "Clear log"},
    "boards_connected": {"pt": "{count} placas conectadas", "en": "{count} boards connected"},
    "not_reported": {"pt": "não informado pelo Windows", "en": "not reported by Windows"},
    "not_identified": {"pt": "ainda não identificada", "en": "not identified yet"},
    "connected": {"pt": "conectada", "en": "connected"},
    "connected_port": {"pt": "conectada · porta {port}", "en": "connected · port {port}"},
    "no_compatible_board": {"pt": "nenhuma placa compatível encontrada", "en": "no compatible board found"},
    "detect_error": {"pt": "erro na detecção: {err}", "en": "detection error: {err}"},
    "bk_ok": {"pt": "íntegro", "en": "intact"},
    "bk_ok_empty": {"pt": "íntegro, sem programa", "en": "intact, no program"},
    "bk_problem": {"pt": "com problema", "en": "has a problem"},
    "bk_count": {"pt": "{count} backup(s) em {folder}", "en": "{count} backup(s) in {folder}"},
    "bk_details": {"pt": "{file} · placa: {board} · USB {usb} · nº {serial} · SHA-256 {sha}…",
                   "en": "{file} · board: {board} · USB {usb} · no. {serial} · SHA-256 {sha}…"},
    "choose_operation": {"pt": "Escolha uma operação na lista.", "en": "Choose an operation in the list."},
    "log_open_failed": {"pt": "Não foi possível abrir o log: {err}", "en": "Could not open the log: {err}"},
    "confirm_write": {"pt": "{title}\n\n{details}\n\nAntes de gravar, a flash atual será salva e "
                            "conferida.\nNão desconecte a placa durante o processo.\n\nContinuar?",
                      "en": "{title}\n\n{details}\n\nBefore writing, the current flash will be saved "
                            "and checked.\nDo not disconnect the board during the process.\n\nContinue?"},
    "simulation_suffix": {"pt": " (simulação)", "en": " (simulation)"},
    "unexpected_error": {"pt": "Ocorreu um erro inesperado. Os detalhes estão no log desta operação "
                               "(aba Histórico).",
                         "en": "An unexpected error occurred. The details are in this operation's "
                               "log (History tab)."},
    "freq_8": {"pt": "⚠ Placa de 3,3 V (8 MHz) identificada.\nSerá gravada a versão de 8 MHz, "
                     "própria para esta placa.",
               "en": "⚠ 3.3 V (8 MHz) board identified.\nThe 8 MHz build, made for this board, "
                     "will be written."},
    "freq_16": {"pt": "Placa de 5 V (16 MHz) identificada.", "en": "5 V (16 MHz) board identified."},
    "freq_unknown": {"pt": "A frequência da placa (16 ou 8 MHz) ainda não foi identificada: ela será "
                           "confirmada antes de gravar, e a versão certa será escolhida. Se não for "
                           "possível confirmar, a gravação será cancelada.",
                     "en": "The board's clock (16 or 8 MHz) has not been identified yet: it will be "
                           "confirmed before writing, and the right build will be chosen. If it "
                           "cannot be confirmed, the write will be cancelled."},
    "op_restore_backup": {"pt": "Restaurar backup", "en": "Restore backup"},
    "choose_backup": {"pt": "Escolha um backup na lista.", "en": "Choose a backup in the list."},
    "restore_blocked": {"pt": "Este backup não pode ser restaurado nesta placa:\n\n- {errors}",
                        "en": "This backup cannot be restored on this board:\n\n- {errors}"},
    "restore_details": {"pt": "Restaurar: {what}\nFeito em: {when}\nFrequência: {mhz} MHz",
                        "en": "Restore: {what}\nMade on: {when}\nClock: {mhz} MHz"},
    "restore_warnings": {"pt": "\n\nAtenção:\n- {warnings}", "en": "\n\nWarning:\n- {warnings}"},
    "cancelling": {"pt": "Cancelando... (a operação para na próxima etapa segura)",
                   "en": "Cancelling... (the operation stops at the next safe stage)"},
    "busy_close": {"pt": "Há uma gravação em andamento. Aguarde terminar para não deixar a placa no "
                         "meio da gravação.",
                   "en": "A write is in progress. Wait for it to finish so the board is not left "
                         "half-written."},
    "idle_connect": {"pt": "Conecte o Arduino na USB para começar.",
                     "en": "Connect the Arduino to USB to start."},
    "idle_ready": {"pt": "Pronto. Clique em \"Ativar modo HID\" ou \"Ativar modo Serial\" para trocar o firmware.",
                   "en": "Ready. Click \"Enable HID mode\" or \"Enable Serial mode\" to switch the firmware."},
    "idle_bootloader": {"pt": "A placa está no modo de gravação: clique em um dos modos para gravar.",
                        "en": "The board is in programming mode: click one of the modes to write."},
    "busy_language": {"pt": "Aguarde a operação terminar para trocar o idioma.",
                      "en": "Wait for the operation to finish to change the language."},
    "fatal_error": {"pt": "Erro inesperado (detalhes em erro.log):\n\n{err}",
                    "en": "Unexpected error (details in erro.log):\n\n{err}"},
}


def _system_language() -> str:
    """'pt' if the Windows display language (or the locale) is Portuguese, else 'en'."""
    try:
        if sys.platform == "win32":
            import ctypes
            langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "pt" if (langid & 0x3FF) == 0x16 else "en"      # LANG_PORTUGUESE
    except (OSError, AttributeError):
        pass
    loc = (locale.getlocale()[0] or os.environ.get("LANG", "")).lower()
    return "pt" if loc.startswith(("pt", "portuguese")) else "en"


def _settings_file() -> Path:
    import oplog          # local import: oplog uses i18n for its own texts
    return oplog.data_dir() / "settings.json"


def _saved_language() -> Optional[str]:
    try:
        lang = json.loads(_settings_file().read_text(encoding="utf-8")).get("language")
    except (OSError, ValueError):
        return None
    return lang if lang in LANGUAGES else None


def get_language() -> str:
    global _current
    if _current is None:
        env = os.environ.get("PROMICRO_LANG", "").lower()[:2]
        _current = env if env in LANGUAGES else (_saved_language() or _system_language())
    return _current


def set_language(lang: str, save: bool = False) -> None:
    """Changes the language now; with ``save``, it is remembered for the next runs."""
    global _current
    if lang not in LANGUAGES:
        raise ValueError(f"unsupported language: {lang}")
    _current = lang
    if save:
        f = _settings_file()
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data["language"] = lang
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def t(key: str, **values) -> str:
    """Text ``key`` in the current language, with ``{placeholders}`` filled in."""
    entry = MESSAGES[key]
    text = entry.get(get_language()) or entry[DEFAULT]
    return text.format(**values) if values else text


def placeholders(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}
