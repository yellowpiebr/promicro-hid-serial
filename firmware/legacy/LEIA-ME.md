# Firmware antigo (só binário)

`HIDBridge-1.1.0-cdc-16MHz.hex` é o modo Serial 1.1.0 (16 MHz, `1209:0001`,
bcdDevice `0x0110`). Foi lido da placa original e teve a área do bootloader removida.

**O código-fonte desta versão se perdeu.** Por isso o programa **não usa** este
arquivo: o modo Serial agora é o **1.2.0**, compilado de `firmware/src/HIDBridge_CDC`,
que reconstrói as funções do 1.1.0:

- o comando `USB`;
- o número de série do chip;
- o produto "HIDAutomation Bridge".

O arquivo fica aqui só como referência e para quem quiser voltar exatamente ao
binário antigo. Para isso, restaure um backup na aba **Backups** ou grave este
arquivo com o avrdude, sempre numa placa de **16 MHz**.

Diferenças conhecidas entre o 1.1.0 e o 1.2.0, tiradas dos binários: ver
[docs/FIRMWARE.md](../../docs/FIRMWARE.md).
