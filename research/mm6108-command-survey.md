# MM6108 SDK and firmware command survey (SDR-oriented)

Static reading of the SDK, driver and CLI sources and disassembly of the two firmware images. Paths beginning `work/` are relative to a local working folder of source checkouts and firmware images, not part of this repository. Where a hardware result in [capabilities.md](capabilities.md) differs from an inference here, the hardware result wins. Example: the firmware does reject SET_CHANNEL centres below 750 MHz and above 950 MHz, which this static survey did not find.

Read-only static survey. No serial port was opened and nothing was flashed. Everything below comes from source/header reading and from disassembling the firmware ELFs (`riscv32-esp-elf-objdump -b binary -m riscv:rv32`, plus small Python ELF/table parsers). Statements marked **(inference)** are interpretations of disassembly and have not been checked on hardware.

## 0. Sources, versions, path abbreviations

| Abbrev | Path | Version / identity |
|---|---|---|
| `SDK` | `work/esp-halow-src/halow/components/mm-iot-sdk/framework/morselib` | mm-iot-sdk 2.12.3 (submodule 88606f9). Full morselib **source** is present, not only `.a`. |
| `ESPML` | `work/esp-halow-src/halow/components/morselib/CMakeLists.txt` | esp-halow 4e9ba9b build glue |
| `DRV` | `work/mm-driver-source` | Linux morse_driver "mm8108-2.2.3" (270da47), cmd API 57.20.0 |
| `CLI` | `work/morse-cli` | morse_cli mm8108-2.2.3 (f7b9293), cmd API 57.20.0 |
| `SEEED` | a local mm-iot-esp32 checkout (Seeed) | MM-IOT-SDK 2.6.4-esp32 (b8b7452). Ships only precompiled `libmorse.a`, no morselib source |
| `FW117` | `work/esp-halow-src/.../morse-firmware/firmware/mm6108.bin` (ea18605) | `rel_1_17_9_2026_Apr_20`, SHA-256 b4824f2d... **This is the image actually running.** |
| `FW222` | `work/mm6108.bin` | `rel_mm6108_2_2_2_2026_Sep_23`, SHA-256 aeacb187... It belongs to the Linux release line and was built later than FW117. |

The embedded SDK header `SDK/src/common/morse_commands.h:11-13` is API 57.0.0 and contains only a subset of IDs. The DRV and CLI headers are 57.20.0.

Both firmware ELFs have **no function symbols**. `.symtab` has 36 entries: only section and `incbin_*_start` markers (`readelf -s`). Printable strings are almost all 10-hex-digit log tokens such as `5446b18cc6`. Useful names come only from `.{host,mac,uphy}_offchip_stats`, from a few host strings and from dispatch-table decoding (section 1c).

---

## 1. Host-to-firmware command IDs

### 1a. Union of IDs and who sends or handles each one

Columns:
- **Hdr**: where the ID is defined. E = SDK `morse_commands.h:18-92`, D = `DRV/morse_commands.h:31-196`, C = `CLI/morse_commands.h:35-130`.
- **SDK sender**: the morselib function that sends it (all in `SDK/src/driver/driver.c` unless noted).
- **FW117 core**: which on-chip core's dispatcher handles it, decoded from the jump tables in 1c. "EINVAL" means it falls through all four cores, and LPHY returns -22.

| ID | Name | Hdr | SDK sender | FW117 core | Relevance |
|---|---|---|---|---|---|
| 0x0001 | SET_CHANNEL | EDC | `mmdrv_set_channel` driver.c:701-772 | MAC | tuning; see section 2 |
| 0x0002 | GET_VERSION | EDC | driver.c:131 | HOST | |
| 0x0003 | SET_TXPOWER | EDC | `mmdrv_set_txpower` driver.c:504-531 (clamps >30 dBm to 30 at :512) | UPHY (0x1F2D72) | TX power |
| 0x0004 / 0x0005 | ADD/REMOVE_INTERFACE | EDC | `mmdrv_add_if` driver.c:533-584 (STA/AP only, default case returns INVALID_ARGUMENT, :558) | MAC (0x13771A) | **monitor type 3** (section 3) |
| 0x0006 | BSS_CONFIG | EDC | driver.c:858 | MAC | |
| 0x0009 | RPG | DC | - | HOST | |
| 0x000A / 0x000B | INSTALL/DISABLE_KEY | EDC | driver.c:937/1007 | MAC | |
| 0x0010 | SCAN_CONFIG | EDC | driver.c:622 | MAC | |
| 0x0011 / 0x0012 | SET/GET_QOS_PARAMS | E(11) D | driver.c:1153 | MAC | |
| 0x0013 / 0x001C / 0x001D | GET_CHANNEL_FULL / _DTIM / GET_CHANNEL | EDC | - | MAC | read back the tuned channel |
| 0x0014-0x0016 | STA_STATE / BSS_COLOR / CONFIG_PS | EDC | driver.c:888,1193 | MAC | |
| 0x0017 | BLOCKACK (deprecated) | DC | - | EINVAL | |
| 0x0018 | TURBO_MODE (deprecated) | ED | - | MAC | |
| 0x0019 | HEALTH_CHECK | EDC | driver.c:1232 | LPHY | |
| 0x001A / 0x001B | CTS_SELF_PS / DTIM_CHANNEL_ENABLE | DC | - | MAC | |
| **0x001F** | **CFG_ACI_SCAN (deprecated)** | DC | - | **EINVAL (removed)** | adjacent-channel scan: not available |
| 0x0020-0x0024 | ARP_OFFLOAD, LONG_SLEEP, SET/GET_DUTY_CYCLE, GET_MAX_TXPOWER | EDC | driver.c:426-502 (duty), 1217 | HOST(0x20) MAC(0x21-0x23) LPHY(0x24) | duty cycle, max TX power |
| 0x0025 | GET_CAPABILITIES | EDC | driver.c:1329 | HOST | |
| 0x0026/27/36 | TWT install/remove/validate | ED | driver.c:646-694 | MAC | |
| 0x0028 / 0x0029 | GET_TSF / MAC_ADDR | DC | - | MAC / HOST | |
| 0x0030-0x0035 | MPSW, STANDBY, DHCP, KEEPALIVE, OUI_FILTER, IBSS | ED | driver.c:791,836 | MAC/HOST | |
| **0x0038** | **OCS** (off-channel scan) | D | - | MAC (0x137DAC) | completion event `EVT_OCS_DONE` reports `time_listen,time_rx,noise,metric`, DRV morse_commands.h:3055-3061 |
| 0x0039 / 0x003A | MESH_CONFIG / SET_OFFSET_TSF | D | - | MAC | |
| **0x003B** | **GET_CHANNEL_USAGE** | D | - | MAC (0x137BEA) | busy/listen time + noise, DRV morse_commands.h:1610-1618 |
| 0x003C / 0x003D | MCAST_FILTER / BSS_BEACON_CONFIG | D | - | MAC | |
| 0x003E | GET_SET_GENERIC_PARAM | EDC | `mmdrv_set_param` driver.c:413-424 | HOST then MAC | param IDs: CLI morse_commands.h:2108-2149 |
| 0x0040-0x0043 | UAPSD, PV1, PAGE_SLICING | D | - | MAC | |
| **0x0044** | **HW_SCAN** | EDC | `mmdrv_hw_scan` driver.c:1513 | HOST | **SURVEY flag** (section 5/6) |
| 0x0045-0x0047 | WHITELIST, ARP_REFRESH, TCP_KEEPALIVE | EDC | - | HOST | |
| 0x0048 | FORCE_POWER_MODE | DC | - | UPHY | |
| 0x0049 / 0x004A / 0x004B | LI_SLEEP / GET_DISABLED_CHANNELS / SEQ_NUM_SPACES | ED | driver.c:1481,1457 | MAC/HOST/MAC | 0x004A may return the BCF-disabled list (not tested) |
| 0x004D / 0x004E | NET_IP / TCP_PERIODIC | C | - | HOST | |
| 0x004F | SET_CQM_RSSI | ED | driver.c:1377 | MAC | |
| 0x0050-0x0054 | APF caps/rw, BSSID_SET, BEACON/PROBE offload | D | - | HOST/MAC | |
| 0x0055 | RTC | C | - | **EINVAL** (above the MAC table bound of 82) | |
| 0x0780-0x0787 | HMI_* | C | - | EINVAL | |
| 0x0801-0x0809 | FullMAC (scan, connect, ...) | D | - | 0x0805 only (MAC) | |
| 0x0806 | GET_RC_STATS | C | - | EINVAL | |
| **0x1000** | SET_MODULATION (deprecated) | D | - | **MAC (0x136BE8)** | still handled |
| **0x1002** | **GET_RSSI** (`rssi0..rssi7`) | D | - | **EINVAL** | DRV morse_commands.h:2837-2848; not in 1.17.9 |
| 0x1003 / 0x1004 | SET_IFS / (undocumented) | D / - | - | HOST | |
| **0x1005** | **SET_FEM_SETTINGS** (tx/rx antenna, lna_enabled, pa_enabled) | D | - | **EINVAL** | DRV :2876-2882 |
| 0x1008 / 0x1009 | SET_TXOP / SET_CONTROL_RESPONSE | D / ED | driver.c:1505 | MAC | |
| **0x100A** | **SET_PERIODIC_CAL** (`periodic_cal_en_mask`) | D | - | **UPHY (0x1F2EFA)** | RF calibration control |
| 0x100B / 0x100C | BCN_RSSI_THRESHOLD / TX_PKT_LIFETIME | DC | - | MAC | |
| **0x100D** | SET_PHYSM_WATCHDOG | DC | - | **EINVAL** | |
| **0x100E** | **TX_POLAR** | DC | - | **EINVAL** | polar/cartesian TX mode: not commandable in 1.17.9 |
| 0x2007/08, 0x200C/0D, 0x200E/0F | HOST/MAC/UPHY STATS LOG/RESET | EDC | `mmdrv_get_stats` driver.c:1247 / reset :1300 | HOST/MAC/UPHY | telemetry already used |
| 0x4001-0x4018 | events (chip to host) | ED | `SDK/src/driver/morse_driver/event.c:112-195` | - | SDK handles only 0x4002, 0x4004, 0x4011, 0x4013, 0x4015; all others are logged `"Mac EVT 0x%04x LEN %u"` (event.c:193) and dropped. **0x4003 SIG_FIELD_ERROR** (start/end timestamps, DRV :3016-3020) and **0x4012 CHANNEL_USAGE** are among the dropped |
| **0x8002 / 0x8003** | **START/STOP_SAMPLE_PLAY (deprecated)** | DC | - | **EINVAL** | the only "waveform playback" IDs; removed |
| 0x8004 | SEND_PACKET_AS_AMPDU (deprecated) | DC | - | EINVAL | |
| 0x8005 / 0x8006 | (undocumented) | - | - | HOST | unknown |
| 0x8007 | SET_RESPONSE_INDICATION | E | - | MAC | |
| 0x8008 | SET_MAC_ACK_TIMEOUT (deprecated) | DC | - | EINVAL | |
| **0x8009** | **SET_TRANSMISSION_RATE** (mcs, bw, format, traveling pilots, SGI, NSS, LDPC, STBC) | ED | public: `mmwlan_ate_override_rate_control` mmwlan.h:3015 | MAC | fixed-rate TX |
| 0x800A | (undocumented) | - | - | MAC | |
| 0x800C | SET_NDP_PROBE_SUPPORT | E | driver.c:1394 | MAC | |
| 0x800E | FORCE_ASSERT (hart_id 0-3) | ED | `mmdrv_trigger_core_assert` driver.c:1355 | all four cores | crash/coredump trigger |
| **0x800F** | (undocumented) | - | - | **UPHY (0x1F29A6)**: one enable byte at +12 stored to gp+677 and gp+1088 | candidate PHY test switch |
| **0x8010** | **SPOOF_MANAGED_CALIBRATION (deprecated)** | DC | - | **EINVAL** | |
| 0x8011 / 0x8013 | (undocumented) | - | - | MAC | |
| **0x8012** | (undocumented) | - | - | **LPHY (0x158766)**: returns two u32 values (LPHY globals gp-64 and gp-1776) | unknown getter |
| **0x8014** | **OTP** (read; `write_otp` field exists) | C | - | **HOST (0x10539C)**, length check == 7 | read OTP banks. **Writes are irreversible: do not set `write_otp`** |
| **0x8015** | (undocumented) | - | - | **UPHY (0x1F28FA)**: u32 at +12, passed to 0x1F7318 and stored | candidate PHY parameter set |
| 0x8016 | MAX_AMPDU_LENGTH | C | - | MAC | |
| **0x8017** | (undocumented) | - | - | **UPHY (0x1F29E8)**: enable byte at +12 stored to gp+1000 | candidate PHY test switch |
| 0x8018 | (undocumented) | - | - | MAC (acknowledges without action) | |
| **0x8019** | (undocumented) | - | - | **UPHY (0x1F29BE)**: byte at +12 stored to gp+1001; if bit0 is clear, rewrites **MMIO 0x10088000[19:17] = 0b011** (`&0xFFF1FFFF \| 0x60000`) | **touches the same register block as the detector ring** |
| **0x8023** | (undocumented) | - | - | **UPHY (0x1F2A02)**: payload u16@+12, u8@+14, u8@+15, s16@+16. Calls 0x1F64A0(0x8030B500, ring_len) and 0x1F9F44(u16, u8, ...); returns a u32 at resp+12. If +15 == 0, latches s16 into gp+552 and sets flag gp-1628 | **reads the medium-eval output array 0x8030B500**; capture/analysis-related (inference) |
| 0x8118 | SET_CAPABILITIES | D | - | HOST | |
| **0x8119** | (undocumented) | - | - | **LPHY (0x158694)**: subcommand byte at +12. 1 = dump a large LPHY struct (gp-80 pointer), 2 = write u32 from +13 | candidate LPHY calibration/config get/set |
| 0x811B | GPIO_CONTROL | C | - | EINVAL | |
| **0x811C** | **MEDIUM_EVAL** (enable u8) | C | - | **UPHY (0x1F2E16)** | **spectrum-ish analysis using the sample ring** (section 6) |
| 0x811D | (undocumented) | - | - | HOST and UPHY (UPHY 0x1F1D70 reads u32@+12 and u8@+17) | unknown |
| 0xA000-0xA022 | driver-only (COREDUMP 0xA006, CONFIG_RAW 0xA021, ...) | DC | - | never reach chip (Linux driver-side) | RAW = Restricted Access Window (MAC scheduling), not raw samples |
| 0xB000-0xBF01 | IOT_* ATE (interop, addba, reassoc, dump/read UMAC stats) | E | handled **host-side** in `SDK/src/umac/ate/umac_ate.c:136-167` | - | |

Generic parameters (0x003E): `SDK/src/internal/mmdrv.h:43-72` lists 0-22. `CLI/morse_commands.h` (lines 2097 to 2140) lists up to 37 (`AMPDU_FEEDBACK`). None of them are RF or PHY knobs (CTS_TO_SELF, CHANNELIZATION, TX_BLOCK, HOST_TX_BLOCK, etc.). The 1.17.9 MAC calls 0x134C14 for 0x003E: it searches an 11-entry table (12-byte stride at MAC gp-408) keyed by `param_id`, so 1.17.9 supports at most 11 IDs.

### 1b. What the embedded SDK actually lets you send

1. **Raw command passthrough (public).** `mmwlan_ate_execute_command(cmd, len, resp, &resp_len)` is declared at `SDK/include/mmwlan.h:3036` and implemented at `SDK/src/umac/umac.c:1771-1788`. It calls `umac_ate_execute_command` (`SDK/src/umac/ate/umac_ate.c:99-174`), which intercepts only 0xB000-0xBF01 and passes **every other ID unchanged** to `mmdrv_execute_command` (`umac_ate.c:173`, `driver.c:1405-1445`), and from there to `morse_cmd_tx`. `morse_cmd_tx` overwrites only `hdr.flags` (REQ) and `hdr.host_id` (`SDK/src/driver/morse_driver/command.c:71,92`). Any ID in 1a can be issued this way. An unimplemented ID comes back as `MMWLAN_COMMAND_ERROR` with fw status -22 (LPHY default, `0x158718`). `MORSE_CMD_NOT_HANDLED = -32757` (`CLI/morse_error.h:93`) is the internal host/MAC status that triggers forwarding to the next core.
2. **Internal `mmdrv_*` calls.** All are listed in `SDK/src/internal/mmdrv.h:142-691`. The esp-halow build mangles every non-protected symbol to `mmint_<name>`: `ESPML:120-175` runs `librarymangler.py` without `-u`, and `_mangle_symbol_name` is at `SDK/../tools/buildsystem/librarymangler.py:42-44`. The protected patterns are only `mmwlan* mmhal* mmosal* mmpkt* mmint* ...` (`tools/metadata/protected_syms.txt:1-20`). So `mmint_mmdrv_execute_command`, `mmint_mmdrv_hw_scan`, `mmint_morse_cmd_tx`, `mmint_morse_trns_read_multi_byte` / `write_multi_byte` / `read_le32` / `write_le32` (`SDK/src/driver/transport/morse_transport.h:34-49`) are all linkable. This is how [listen.c](../firmware/xiao-listen/main/listen.c) already reaches `mmdrv_set_channel`. The SEEED 2.6.4 `.a` uses the hash variant `mmint_<sha256(name)[:8]>`. Checked: `mmdrv_set_channel = mmint_280057be`, `mmdrv_execute_command = mmint_a7fd4613`, `morse_cmd_tx = mmint_1eb76655`, `morse_trns_read_multi_byte = mmint_12d6ed1e`, `mmdrv_add_if = mmint_3331b0b6` are present. SEEED also exports `mmwlan_get_rssi` and `mmwlan_get_morse_stats`.
3. **Notable `mmdrv` entry points**:
   - `mmdrv_set_channel(op_chan_freq_hz, pri_1mhz_chan_idx, op_bw_mhz, pri_bw_mhz, is_off_channel)` (`mmdrv.h:216-220`). Argument order: primary index first, then op_bw, then pri_bw.
   - `mmdrv_hw_scan(vif, {flags, dwell_ms, tlvs, tlvs_len})` (`mmdrv.h:559-572`). Flags are passed through verbatim (`driver.c:1531`).
   - `mmdrv_set_duty_cycle(duty 1..10000, omit_ctrl, mode)` (`mmdrv.h:161-167`).
   - `mmdrv_set_txpower` (`mmdrv.h:176`).
   - `mmdrv_trigger_core_assert(core)` (`mmdrv.h:394`).
   - `mmdrv_get_stats(core 0..2)` (`driver.c:1247-1290`).
   - `mmdrv_cfg_mpsw` (packet spacing / airtime, `driver.c:769`).
   - `mmdrv_set_control_response_bw` (`mmdrv.h:578`).
   - Public `mmwlan_override_max_tx_power(dBm)` (`mmwlan.h:405`).
   - Internal `mmwlan_tx_mgmt_frame(mmpkt)` (`SDK/src/internal/mmwlan_internal.h:110`).

### 1c. FW117 command dispatch chain (decoded)

Commands enter the HOST core and are forwarded HOST to MAC to UPHY to LPHY whenever a core does not handle them:

- **HOST** dispatcher `0x105264`.
  - It reads `message_id` from header bytes 2-3 (`lbu 3(a0); lbu 2(a0)`).
  - IDs 0x02-0x54 go through a jump table at host-dmem `0x8010054C` (gp-696). The handled entries are 0x02 0x09 0x20 0x25 0x29 0x31 0x32 0x33 0x3E 0x44 0x45 0x46 0x47 0x4A 0x4D 0x4E 0x50 0x51 0x53 0x54.
  - A compare tree handles 0x1003 0x1004 0x2007 0x2008 0x8005 0x8006 0x800E 0x8014 0x8118 0x811D.
  - The default sets `-32757`. The caller at `0x106514` then forwards: `j 0x101AA0` with a0=1 (hart MAC).
- **MAC** dispatcher around `0x136886`:
  - Table A at mac-rodmem `0x150538`: IDs 1..82, default `0x136A52`.
  - Table B at `0x150684`: 0x8007..0x8018; handled 0x8007 0x8009 0x800A 0x800C 0x800E 0x8011 0x8013 0x8016 0x8018.
  - Table C at `0x1506CC`: 0x1000..0x100C; handled 0x1000 0x1008 0x1009 0x100B 0x100C.
  - Single compares: 0x0805, 0x200C, 0x200D.
  - The default forwards with `jal 0x120FCC`, a0=2 (UPHY).
- **UPHY** dispatcher at `0x1F0A22`:
  - Compares 0x0003, 0x0048, 0x100A, 0x200E, 0x200F, 0x811C, 0x811D.
  - Table at uphy-dmem `0x803024EC` covers 0x800E..0x8023; handled 0x800E 0x800F 0x8015 0x8017 0x8019 0x8023.
  - The default forwards with `jal 0x1F3C62`, a0=3 (LPHY).
- **LPHY** dispatcher at `0x1585D2`:
  - Handles 0x0019 0x0024 0x800E 0x8012 0x8119.
  - The default writes status **-22** at `0x158718`.

FW222 was **not** decoded the same way, so its dispatch tables may differ.

---

## 2. Frequency range: what limits SET_CHANNEL

- **Host SDK: no range check.**
  - `mmdrv_set_channel` builds `morse_cmd_req_set_channel{op_chan_freq_hz (u32 Hz), op_bw, pri_bw, pri_1mhz_idx, dot11_mode=AH, is_off_channel}` (`driver.c:701-727`; struct at SDK morse_commands.h:174-191).
  - The only interpretation of the response is that firmware status **`MORSE_EPERM` (-1) is mapped to `MMWLAN_CHANNEL_INVALID`** (`driver.c:753-756`). `MMWLAN_CHANNEL_INVALID` means "not in the regulatory database or not supported" (`mmwlan.h:69-70`).
  - The SDK regdb (`SDK/src/umac/regdb/umac_regdb.c:40-96`) is consulted only by the UMAC (association/scan); `mmdrv_set_channel` bypasses it.
- **morse_cli** distinguishes a second firmware error, `MORSE_SET_INVALID_CHAN_CONFIG = -32755` (`CLI/morse_error.h:91`, handled at `CLI/channel.c:171-180`), meaning a bad bw/primary/index combination.
- **BCF regdom is an exclusion/limit list, not an allow list.**
  - The SDK writes `board_config` and then **only the regdom TLV whose 2-letter code matches the country** to the chip at the `.fw_info` BCF address (`SDK/src/driver/morse_driver/firmware_mbin.c:455-557`; TLV types at `SDK/include/mbin.h:30-33`, header at :74-81). In FW117 `.fw_info`, `BCF_ADDR = 0x8011FA80` (host DMEM).
  - The firmware host core validates it: strings `bcf_regdom_validate`, `BCF regdom invalid`, `BCF regdom parse failed`, `# Morse Micro regulatory domain #` sit in host_dmem at `0x801002E8 / 0x80100274 / 0x801002A8 / 0x801002C4`.
  - Decoded regdom bodies use 6-byte TLVs: `0x04C9` = centre kHz, `0x04CA` = bw MHz, `0x04CB` = 1 (disable), `0x04CC` = power limit (looks like qdBm).
    - `bcf_fgh100mhaamd.bin` (Quectel) `.regdom_US`: disables 902.5/1, 927.5/1, 903/2 and 927/2 MHz. Power limits: 926/4: 0x47, 908/8: 0x54, 924/8: 0x48.
    - `work/bcf_HC01P-V2.bin` `.regdom_US` is header-only (no exclusions).
  - The SDK documentation says a BCF without regdom entries "is treated as supporting every domain" (`framework/doc/html/BCF_REGDOM_SUPPORT.html`).
  - **(inference)** EPERM comes from this exclusion list. A centre outside 902-928 is not listed, so the BCF check should not reject it. That fits the arbitrary quarter-MHz retunes that already work on hardware.
- **No synthesizer or range constants were found in FW117.**
  - Searched all four cores' disassembly for `lui/addi` immediates equal to 700/750/755/780/800/850/860/863/868/902/902.5/915/916.5/920/927.5/928/940/950/960/1000 MHz (Hz and kHz forms). The only hit is a **915 MHz default channel initializer** at MAC `0x144792`.
  - Scanned all DMEM/rodata for u32 values between 700 MHz and 1 GHz. The only real table is a **JP channel table** at MAC rodata `0x1501C0-0x15021C`: (921..927 MHz, 1 MHz), (923.5..926.5, 2 MHz), (924.5/925.5, 4 MHz).
  - The PLL limit is therefore not visible statically. Watch UPHY telemetry `adpll_current_kdco` (0x305F), `adpll_acq_data` (0x3060) and `adpll_deglitch_needs_reset` (0x3061) as lock-health indicators while sweeping, and confirm `current_rf_freq_hz` (0x3007) / `tx_subband_centre_freq_hz` (0x303B) read back what you set.
- **Host-side range hints from the other sources:**
  - `MORSE_S1G_FREQ_MIN_KHZ 750000`, `MORSE_S1G_FREQ_MAX_KHZ 950000` ("S1G frequency range", `DRV/dot11ah/dot11ah.h:258-261`). Used only to classify ECSA input (`DRV/dot11ah/tx_11n_to_s1g.c:481`); not sent to firmware.
  - The Linux monitor radiotap path anticipates <=700 / <=800 / 900 MHz channel flags (`DRV/monitor.c:376-382`).
- **Encoding limits:**
  - SET_CHANNEL frequency is u32 Hz (no limit).
  - HW_SCAN channel entries carry **20-bit kHz** (`HW_SCAN_CH_FREQ_KHZ_MASK = 0xFFFFF`, `SDK/src/umac/scan/hw_scan.c:61-63`), so the maximum is 1,048.575 MHz.
  - RX status `freq_100khz` is u16 (`SDK/src/driver/morse_driver/skb_header.h:155`).
  - OCS config uses u32 Hz (`DRV/morse_commands.h:1509-1516`).

---

## 3. Receive-path metadata and monitor/raw frames

- **What the firmware sends per RX frame** (`struct morse_skb_rx_status`, `SDK/src/driver/morse_driver/skb_header.h:150-161`):
  - `flags`, `morse_rc` (rate code: MCS, BW, NSS, SGI, preamble), `rssi`, `freq_100khz`, `bss_color`, `noise_dbm`, `rx_timestamp_us` (u64).
  - Flags (`skb_header.h:50-63`): `ERROR`, `DECRYPTED`, **`FCS_INCLUDED`**, `EOF`, `AMPDU`, `NDP`, `UPLINK`, `RI`, `NDP_TYPE`, **`CRC_ERROR`**, `VIF_ID`.
  - **No CFO, SNR, EVM or CSI field.**
- **What the SDK keeps:**
  - `morse_skbq_process_rx` (`SDK/src/driver/morse_driver/skbq.c:265-306`) copies only `rssi`, `freq_100khz`, `bw` (from the rate code), `DECRYPTED`, `noise_dbm` and `vif_id` into `struct mmdrv_rx_metadata` (`SDK/src/internal/mmdrv.h:592-608`).
  - It **drops MCS, NSS, SGI, bss_color, rx_timestamp_us and the CRC_ERROR/FCS flags**.
  - The header bytes still sit just before `mmpkt` data start (`mmpkt_remove_from_start`, skbq.c:270), so a patched/hooked `morse_skbq_process_rx` (`mmint_morse_skbq_process_rx`) can read them.
- **Callbacks:**
  - Public data callbacks `mmwlan_register_rx_cb / _rx_pkt_cb / _rx_pkt_ext_cb` (`mmwlan.h:2490-2560`) deliver 802.3 frames with `{vif, tid, ta}` only (`SDK/src/umac/datapath/umac_datapath.c:573-588`).
  - The internal `mmwlan_register_rx_frame_cb(filter, cb, arg)` (`SDK/src/internal/mmwlan_internal.h:113-156`, exported because of the `mmwlan*` prefix) delivers **raw 802.11 management frames** (assoc, probe, beacon, auth, action, ...) with `freq_100khz, rssi_dbm, bw_mhz` (`umac_datapath.c:1070-1081`). Control frames are logged and ignored (`umac_datapath.c:1093-1094`).
  - There is **no sniffer/promiscuous API** in the SDK (searched `monitor|sniff|promisc` across `SDK/include` and `SDK/src`).
- **Monitor mode at the firmware level:**
  - `MORSE_CMD_INTERFACE_TYPE_MON = 3` exists in the SDK header (`SDK/src/common/morse_commands.h:285`).
  - `mmdrv_add_if` refuses it (`driver.c:547-560`).
  - In the FW117 MAC ADD_INTERFACE handler (`0x13771A`), `interface_type` is read at payload offset 18, range-checked 1..5, with special paths for 4 (ADHOC at 0x138E64), 5 (MESH at 0x138F64) and 2 (AP). Types **1 and 3 share the path at 0x139522**, which stores the type in the VIF table (`0x802040A4`). So MON is not rejected at add time.
  - **(unverified)** whether RX filtering then becomes promiscuous. Linux uses exactly this: `ADD_INTERFACE(NL80211_IFTYPE_MONITOR)` (`DRV/mac.c:4180-4187`), then passes every frame with radiotap, setting `IEEE80211_RADIOTAP_F_BADFCS` from `CRC_ERROR` (`DRV/monitor.c:318-322`; dispatch at `DRV/mac.c:7084-7090`).
  - To try it on ESP: send a raw ADD_INTERFACE with type 3 via `mmwlan_ate_execute_command`, then hook `morse_skbq_process_rx`. The UMAC asserts on DATA frames in `umac_datapath_process_rx_other_frame` (`umac_datapath.c:1098-1099`) and drops unknown VIFs, so the hook must take the frames before the UMAC sees them.
- **Firmware counters that indicate filtering** (MAC stats, FW117): `rx_invalid_fcs` 0x1069, `rx_mpdu_not_for_us` 0x106E, `rx_ndp_not_for_us` 0x1063, `rx_signal_field_errors` 0x1022, `total_rx_packets_w_correct_fcs` 0x1021.
- **SIG-field-error events** (`EVT_SIG_FIELD_ERROR` 0x4003, start/end us timestamps) give "collision/garbled preamble" timing. The SDK drops them at `event.c:193`.

---

## 4. Firmware ELF names (symbols, strings, offchip stats) by core

- **Symbols**: none useful (36 section/incbin markers only). Same in FW117 and FW222.
- **Strings**: no keyword hits for iq/adc/capture/sample/csi/fft/spectral/cca/rssi/snr/cfo/tone/cw/test/calib/dpd/lna/eval/monitor/sniff/raw among the non-hash strings in either image. The non-hash strings worth noting are:
  - host_dmem: `Booting from MM610%d%s chip %s 0x%x %s`, BCF validation strings (section 2), `hsc_eval` (`0x801006F8`), `sm_eval` (`0x80100704`), `headless-hif-retry`, `scheduled scan`, `tcp_keepalive`, `busy_pin_on_wake`, `mcu_wake`.
  - mac_rodmem: `Unsupported frame to TX. Frame control: 0x%04x`, `Long ACKs are not supported`, `Normal CTS not yet supported`.
  - The meaning of `hsc_eval` / `sm_eval` is unknown.
- **`.fw_info` (FW117)**:
  - BCF address `0x8011FA80`.
  - Assert-info regions: `0x80101750`, `0x80204E58`, `0x80303140`, `0x80400E80` (0x28 bytes each).
  - **Coredump register windows** (a free MMIO map), among them `0x1008802C+0x190` (covers the ring registers 0x10088044/48/50/68), `0x10088000+0x28`, `0x10089000+0x54`, `0x10054000/0x10054084`, `0x100A0000-0x100AC6xx` (many small blocks), `0x0C000004+0x118`, `0x02000000`, `0x0200BFF8`.
  - Full DMEMs: host 0x20000, MAC 0x10000, UPHY 0x10000, LPHY 0x8000.
- **UPHY offchip stats, FW117** (tag / name). The parser record is 206 bytes, per `CLI/offchip_statistics.h:47-54`.
  - Format 14 = `MORSE_STATS_FMT_ARRAY_S16` (`offchip_statistics.h:36`), so **0x3072-0x3074 are lists**.
  - Full list: 3001 temperature; 3002 vbat; 3003 pmu_vbat_config; 3004 rccal_hz; 3005 vbuck_trim; 3006 channel_metric; **3007 current_rf_freq_hz**; 3008 current_op_bw_mhz; 3009 current_primary_channel_bw_mhz; 300a medium_went_busy_after_clear_to_send; 300b medium_went_busy_during_dcf_program; 300c dcf_time_in_past; 300d mpe_rx_overflow; 300e mpe_rx_underflow; 300f rx_detected_less_than_guard_ifs; 3010 tx_scrambler_init_value; 3011 rx_scrambler_decoded_byte; 3012 sig_field_error; **3013 stf_pd_fired; 3014 ltf_pd_fired; 3015 pd_rx_timestamp**; 3016 non_ndp_psdu_rx; **3017 coarse_frequency_offset; 3018 final_frequency_offset; 3019 freq_offset_hz**; 301a detected_sub_band; **301b agc_gain**; 301c fem_state; **301d inband_power_dB; 301e received_pwr**; 301f channel_bandwidth; 3020 stfStatus; 3021 detcted_rx_mode; 3022 bandwidth_indicator; **3023 corr2SEnergy; 3024 corr4SEnergy; 3025 noise_metric_2; 3026 signal_metric_2**; 3027 RangeSelect; 3028 tx_abort; 3029 tx_stale; 302a tx_underflow; 302b rx_filtered; 302c tx_traveling_pilots; 302d max_stack_used; **302e min_nsest; 302f DC_lock_state_I; 3030 DC_lock_state_Q; 3031 dc_cal_abort; 3032 dc_cal_rescheduled**; 3033 ltf_correlator_pwr; 3034 num_peaks; 3035 avg_ring_osc_freq_mhz; 3036-303a ring_osc0..4_count; **303b tx_subband_centre_freq_hz**; 303c tx_subband_op_bw_mhz; 303d tx_subband_primary_bw_mhz; 303e tx_subband_primary_index; 303f tx_subband_channel_changed; 3040 number_tx_subband_packets; 3041 bad_stf; 3042 bad_ltf; 3043 crc_error; 3044 servo_gain; **3045 i_trim; 3046 q_trim; 3047 energy_meter_reading; 3048 energy_meter_threshold**; 3049 rssi_counter_3; 304a rssi_sat_counter; 304b dc_auto_lock_fired; 304c boundry_idx; 304d cpu_busy_fraction; 304e cpu_instructions_per_cycle; 304f stf_early_detection; 3050 phy_noise_state_reset; **3051 energy_mode; 3052 cca_ed_threshold_dbm; 3053 cca_correction_freq_db**; 3054-305a rx_diversity_*; 305b tx_diversity_antenna; **305c energy_detect_triggered; 305d tx_is_polar_enabled; 305e tx_num_switches_polar; 305f adpll_current_kdco; 3060 adpll_acq_data; 3061 adpll_deglitch_needs_reset**; 3062 sifs_us; 3063 packet_duration_us; 3064 tx_thermal_mitigation_count; 3065 dc_cal_failure; 3066 dc_cal_redone; **3067 lna_status; 3068 lna_bypass; 3069 interference_detected_agc; 306a non_wlan_energy_detected; 306b non_wlan_energy_reading; 306c nb_intrf_detected; 306d nb_intrf_peak_freq_khz; 306e nb_intrf_power; 306f nb_intrf_sir; 3070 noise_dbm; 3071 intrf_overall_presence_ratio; 3072 intrf_freq[] (kHz from LO); 3073 intrf_ratio[] (%); 3074 intrf_pwr[] (dBm); 3075 energy_meter_dBm; 3076 cca_disabled_jammer**.
- **UPHY names only in FW222**: dtim_early_wake, tx_init_failed, tx_power_qdbm, gain_code_nsest, **snr_est**, mcs_max_est, mcs_min_est, phy_rate_max/min_kbps, **oob_blocker_detected**, nb_intrf_sir_db, nb_intrf_peak_subc_idx_mag_corr / _temp_corr, nb_intrf_power_dbm, **nb_intrf_bw_hz**, nb_intrf_notch_alpha / cos_omega / sin_omega, energy_meter_dbm.
  - **Tag numbers shift between images**: FW222 has 0x3008 = current_rf_freq_hz, 0x305E = noise_dbm and 0x3070 = nb_intrf_power_dbm. Decode 1.17.9 TLVs only with FW117. The FW222 names nb_intrf_power_dbm and nb_intrf_bw_hz listed for the 2.2.2 image in [mm6108-memory.md](mm6108-memory.md) **do not exist in 1.17.9**.
- **UPHY names only in FW117**: dc_cal_abort/rescheduled, i_trim, q_trim, noise_metric_2, signal_metric_2, ring_osc0-4_count, rssi_counter_3, tx_subband_*, nb_intrf_power, nb_intrf_sir.
- **MAC (FW117) keyword hits**: 0x1004 dcf_stf_fired, 0x1005 dcf_ltf_fired, **0x1006 dcf_energy_detect_fired**, 0x1009 dcf_medium_already_busy, 0x100D beacon_rssi_changed, 0x1020/21 total_rx_packets(_w_correct_fcs), 0x1022 rx_signal_field_errors, 0x1062/63 rx_ndps / rx_ndp_not_for_us, 0x1069 rx_invalid_fcs, 0x106E rx_mpdu_not_for_us, 0x1072 raw (RAW struct, fmt 9), **0x1073 calibration (managed_calibration_stats_t, fmt 10)**, 0x1074 duty_cycle (fmt 11), 0x1075-77 dc_burst_*.
- **HOST (FW117) keyword hits**: 0x200F aon_long_cal, 0x2010 aon_clk, 0x2053 hwscan_no_channels_on_start. Nothing RF-related.
- **LPHY**: no offchip stats section in either image.

---

## 5. Debug facilities: Linux driver vs embedded SDK

| Linux facility | Linux source | Embedded SDK equivalent |
|---|---|---|
| debugfs `morse/` files: `fw_hostif_log`, `reset`, `restart`, `watchdog`; per-STA `signal`, `last_rx_rate`, `traffic_stats`; `mmrc_feedback_csv`, `fixed_rate` | `DRV/debug.c:1084-1166`, `debugfs_sta.c:563-579`, `mmrc_debugfs.c:681-685` | none. Closest are `mmwlan_get_umac_stats` (mmwlan.h:2941), `mmwlan_get_serialized_umac_stats` (mmwlan_internal.h:159), `mmdrv_get_stats` |
| `mem_access` (chip-side gate on host memory reads) | `DRV/mem_access.c:133-252` | **not needed on MM6108**: `DRV/mm6108.c:440 .mem_access_cfg = NULL`, used only by MM81xx (`mm81xx.c:956-971`). The SDK has raw `morse_trns_read/write_multi_byte`, `read/write_le32` (`morse_transport.h:34-49`) with no gating |
| `hw_trace` | `DRV/hw_trace.c:12-73` | host-GPIO toggle markers only, not chip tracing. Embedded: `mmtrace_register_channel/printf` (`SDK/include/mmtrace.h`) and `DRV_TRACE` macros (host-side) |
| `coredump` (userspace script or bus dump of `.fw_info` regions; module params `enable_coredump`, `coredump_method`, `coredump_include` at `DRV/coredump.c:39-51`) | `DRV/coredump.c` | partial. `SDK/src/driver/morse_driver/coredump.c:23-75` reads only `ASSERT_INFO` regions (type 2) and prints `"FW assert %.*s:%d (hart:%d)"`. It is triggered on the chip stop notification (`SDK/src/driver/driver_task.c:156-160`). Region list parsed in `firmware_mbin.c:163-210`. A full dump can be done manually with `morse_trns_read_multi_byte` over the `.fw_info` list (section 4) |
| `bus_test` | `DRV/bus_test.c:107` | none (searched `bus_test` in SDK: not found) |
| `uaccess` char device | `DRV/uaccess.c:43-334` | none. Use the ATE passthrough instead |
| `test_mode` module param (download-only, bus test, bus profile) | `DRV/init.c:14-18`, `DRV/firmware.c:1201-1240` | none (bus/boot tests only, no RF test modes) |
| morse_cli `medium_eval`, `tx_polar`, `otp`, `gpio_control`, `stats`, `channel` | `CLI/medium_eval.c:25-58`, `tx_polar.c:36-64`, `otp.c:52-58`, `gpio.c:737` | all reachable through `mmwlan_ate_execute_command`; FW117 implements medium_eval, otp, stats, channel; tx_polar and gpio_control return EINVAL |

---

## 6. Most promising concrete hooks (by goal)

**Raw I/Q capture**
- No host command returns samples. `START/STOP_SAMPLE_PLAY` (0x8002/0x8003, `DRV/morse_commands.h:187-188`) are deprecated and return EINVAL in FW117. No `adc/iq/capture` names anywhere.
- The 1800-word ring **is the medium-eval/interference analysis input (inference)**:
  - UPHY `0x1F5D40(base, len)` stops the engine (0x10088000 bit0 = 0), writes 0x10088004 = 1, writes **base to 0x10088044** and **len to 0x10088048**, checks **0x10088068 == base** (write pointer reset), then arms 0x1008804C bits 0-1, sets 0x10080008 bit0, and toggles 0x10054070 bit4.
  - The default arming is `0x1FABA4`: base 0x8030932C, len 1800 (`0x1F5DCC`).
  - Medium eval calls it at `0x1F11C8`, which calls `0x1F7914(state 0x8030B3A0, ..., out 0x8030B500, ring 0x8030932C, len *(gp-1568))`. That routine arms the ring, **sets 0x1008804C bit1**, busy-waits about 40 timer ticks, analyses with `0x1F75B4`, then restores (0x8030932C, 1800) and clears bit1.
  - `0x1F75B4` calls `0x1FCFDC` and `0x1FEE4C`. These execute **custom-1 opcode instructions** (`.insn 0x...ffab`), which look like a DSP/FFT accelerator, and then call peak-search code (`0x1F7470`).
  - A buffer fed to an FFT-like engine is strong circumstantial evidence for complex baseband, but it is not proof.
- Test plan:
  1. Enable MEDIUM_EVAL via ATE and verify stats 0x3071-0x3074 change.
  2. Snapshot 0x8030932C and 0x8030B500.
  3. Optionally send UPHY 0x8019 or 0x8023, or poke 0x1008804C bit1 directly, to force a capture window.

**Out-of-band tuning**
- `mmint_mmdrv_set_channel` or raw SET_CHANNEL via ATE. The only firmware rejection seen is EPERM (BCF exclusion list) or -32755 (bad bw combo).
- The HC01P BCF has an empty US regdom. With the Quectel BCF, avoid 902.5/903/927/927.5.
- For HW_SCAN, frequencies must stay below 1048.575 MHz (20-bit kHz field).
- Watch `adpll_*` (0x305F-0x3061) and readback 0x3007 for lock problems. No PLL limit was found statically.

**CSI / channel estimate**
- Not found. Searched headers and stats for csi/chan_est/channel_est/sounding/ndp_report; only beamforming capability bits exist (`mmdrv.h:411-460`, `DRV/morse_commands.h:935-944`).
- Nearest proxies: `coarse/final_frequency_offset`, `freq_offset_hz`, `corr2S/corr4SEnergy`, `ltf_correlator_pwr`, `noise/signal_metric_2`, and `i_trim/q_trim/DC_lock_state_I/Q` (IQ-imbalance/DC calibration state).

**Monitor / raw frames**
1. `mmwlan_register_rx_frame_cb` (internal, exported) gives raw management frames with rssi/freq/bw.
2. ADD_INTERFACE type 3 via ATE is accepted by the FW117 MAC range check; promiscuous behaviour is unverified.
3. Hook `mmint_morse_skbq_process_rx` to recover `CRC_ERROR`, `FCS_INCLUDED`, MCS and the u64 timestamp, which the SDK discards.
4. Catch 0x4003 SIG_FIELD_ERROR events by hooking `mmint_morse_mac_event_recv`.

**Spectrum sensing / energy detect / power meter**
- MEDIUM_EVAL (0x811C, UPHY) feeds interference lists `intrf_freq[] / intrf_ratio[] / intrf_pwr[]` (0x3072-0x3074, s16 arrays) and `intrf_overall_presence_ratio` (inference: the medium-eval state struct is reset with a -110 floor at +320, `0x1F76B8`).
- `GET_CHANNEL_USAGE` (0x003B, MAC) returns `time_listen, busy_time, freq_hz, noise, bw` (`DRV/morse_commands.h:1610-1618`).
- `HW_SCAN` with `MORSE_CMD_HW_SCAN_FLAGS_SURVEY` (BIT2, SDK morse_commands.h:990) plus a CHAN_LIST TLV (`hw_scan.c:111-131` packing) produces per-channel `EVT_CHANNEL_USAGE` (0x4012). That is a firmware-driven multi-frequency noise survey; hook event.c to keep the events.
- `OCS` (0x0038) returns noise and metric in `EVT_OCS_DONE`.
- Stats: `energy_meter_reading/threshold/dBm`, `cca_ed_threshold_dbm`, `energy_mode`, `energy_detect_triggered`, `non_wlan_energy_*`, `nb_intrf_*`, `inband_power_dB`, `received_pwr`, `noise_dbm`, `agc_gain`, `lna_status/bypass`.
- No CCA-threshold set command exists (searched cca/ed_thresh/energy_det in all headers: not found).

**CW / custom-waveform TX (facts only)**
- No CW or tone command exists. Sample play (0x8002/0x8003) returns EINVAL. TX_POLAR (0x100E) returns EINVAL in FW117, though stats 0x305D/0x305E exist. SET_FEM_SETTINGS (0x1005) and SPOOF_MANAGED_CALIBRATION (0x8010) return EINVAL.
- Present TX controls:
  - SET_TXPOWER (UPHY; SDK clamps to at most 30 dBm at `driver.c:512`).
  - `mmwlan_override_max_tx_power`.
  - SET_TRANSMISSION_RATE (MAC; MCS/BW/format/SGI/LDPC/STBC/traveling pilots, SDK morse_commands.h:1293-1305; public `mmwlan_ate_override_rate_control` mmwlan.h:3015).
  - SET_DUTY_CYCLE / MPSW.
  - HW_SCAN POWER_LIST TLV (per-channel qdBm, `hw_scan.c:88-93`).
  - SET_PERIODIC_CAL (UPHY).
- Undocumented UPHY/LPHY IDs 0x800F/0x8015/0x8017/0x8019/0x8023/0x8012/0x8119 are unidentified. Some may be TX test switches, so probe them only with the RF output terminated or shielded.

---

## 7. Searched and not found

- **Embedded SDK** (`SDK/src`, `SDK/include`): `sniff`, `promisc`, monitor RX API, `bus_test`, `hw_trace`, `debugfs`, `mem_access`, `csi`, `chan_est`, `spectral`, `fft`, `cca` set command, `sample_play`, `aci`.
- **All three headers**: CCA/ED threshold command, CSI/channel-estimate export, CW/tone command, ADC/IQ capture command.
- **Firmware (both)**: function symbols; non-hash strings matching iq/adc/capture/sample/csi/fft/spectral/cca/rssi/snr/cfo/tone/cw/test/calib/dpd/lna; frequency-limit immediates (list in section 2).
- **Not done**: FW222 dispatch decoding; semantics of the undocumented IDs beyond operand shape; the SET_CHANNEL handler's internal checks; the UPHY SET_TXPOWER clamp logic; runtime confirmation of any inference above.
