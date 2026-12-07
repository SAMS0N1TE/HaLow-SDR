# Running our own program on the MM6108 host core

A 20-byte RV32I program runs on the MM6108 host (application) core, loaded over SPI by the ESP before any wireless firmware starts. It ran twice on each radio: the XIAO/Quectel MM6108A1 and the P4/Heltec MM6108A2.

## Findings

- The ESP host loads the instructions over SPI at the application boot address, 0x00100000.
- The input and output words live at 0x80100000 and 0x80100004.
- No wireless firmware or BCF is required.
- The memory statistics call this core "host". [mm6108-memory.md](mm6108-memory.md) lists its instruction region as "Host instructions".

~~~asm
    lui  t0, 0x80100
loop:
    lw   t1, 0(t0)
    xori t1, t1, -1
    sw   t1, 4(t0)
    jal  zero, loop
~~~

| Host action | Expected output | Observed on both revisions |
| --- | --- | --- |
| Stage first input and wait 20 ms before starting core | Sentinel stays at 0x55AA1234 | 0x55AA1234 |
| Write 1 to the software-interrupt register at 0x02000000, with input 0x197B5EA3 | 0xE684A15C | 0xE684A15C |
| Change only the input to 0x6D02C8F1 while the program is running | 0x92FD370E | 0x92FD370E |

## Method

The ESP compares the third mailbox word to its saved value on each response. It resets the radio to stop the loop, restores and reads back all five instruction words and both mailbox words, then repeats the experiment. The post-test ID and clock-control reads matched the baseline. The experiment used the reset clock setting 0xE1 throughout. [Morse register definitions](https://github.com/MorseMicro/morse_driver/blob/270da4733cd4dc62e78e897746f98f6dfb3bef80/mm6108.c)

## Commands

Send **core** on the P4 probe console ([firmware/p4-probe](../firmware/p4-probe/main/main.c)) to repeat it. See [docs/hardware.md](../docs/hardware.md) for wiring.

## Data files

- [mm6108-core-transcripts.json](mm6108-core-transcripts.json): hardware transcripts from both radios.

## Limitations

Host-core execution gives a way to sample changing registers or copy a suspected buffer to a mailbox on the radio's own clock. Each physical-layer core has separate program and data memory. Running code on those cores, and identifying a source of RF I/Q, need separate experiments. The program was not tried alongside running wireless firmware.
