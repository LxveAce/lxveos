# Credits

Thanks to the people behind the ESP32 projects I learned from. I built LxveOS
to complement their work. I reuse code only under permissive licenses.
[`THIRD-PARTY-LICENSES.md`](THIRD-PARTY-LICENSES.md) records the licenses
and notices. The notes below explain what came from each project.

## Direct code reuse (MIT, vendored with notice)
- **ESP32 Marauder**, Just Call Me Koko (MIT), *Copyright (c) 2020 Just Call Me Koko*: Wi-Fi scan/monitor,
  wardrive WiGLE CSV, Evil Portal, serial protocol, a BLE wardrive CSV export, and the passive detectors ported
  from its menus: Pwnagotchi-presence ("Detect Pwnagotchi"), Flipper-Zero ("Flipper Sniff"), Meta / Ray-Ban Meta
  glasses ("Meta Detect"), the card-skimmer default-name heuristic ("Detect Card Skimmers"), and the Flock Safety
  camera heuristic ("Flock Sniff"; LxveOS carries only the specific XUNTONG-mfg BLE signal, not the broad-OUI /
  SSID-substring paths). Full MIT license text retained in `THIRD-PARTY-LICENSES.md`.
- **ESP32-DIV**, CiferTech (MIT): recon/scan/GPS/SD paths (jammer code excluded, by policy).
- **risinek/esp32-wifi-penetration-tool** (MIT): ESP-IDF PMKID / EAPOL-handshake capture approach (LxveOS emits
  hashcat-22000 `WPA*01`/`WPA*02` lines directly; PCAP/HCCAPX export is not shipped).
- **Evil-M5Project** by 7h30th3r0n3 (MIT, in the project README): master/slave swarm coordination + detectors.
- Thanks to Alex Lynd / HakCat for **WiFi Nugget**. It shaped the hardware
  abstraction layer and the first-run experience. Our notice lists MIT.
  I haven't confirmed the exact upstream revision or its license.

## Ideas I implemented independently

I wrote the interface, detectors, scripting and pet mode without copying code
from the projects that inspired them. Thanks to GhostESP-Revival for **GhostESP**
(GPL-3.0), BruceDevices for **Bruce** (AGPL-3.0), Noah Axon (n0xa) for
**M5Stick-NEMO** (GPL-2.0 or GPL-3.0) and dj1ch for **minigotchi-ESP32**
(GPL-3.0).

Spacehuhn's **esp8266_deauther** influenced how I think about responsible use.
I used no code from it. Our notice lists CC BY-NC 4.0. The upstream LICENSE
now contains MIT terms and a separate notice. I haven't matched the earlier
credit to a revision.

## What the build uses

Thanks to Espressif Systems for ESP-IDF and the display and touch components,
to LVGL for the interface toolkit and to Mike Dunston for the XPT2046 driver.
[`scripts/expected_deps.txt`](scripts/expected_deps.txt) lists the component versions.

| Project | Maintainer or author | License | Role |
| --- | --- | --- | --- |
| ESP-IDF, including esp_lcd | Espressif Systems | Apache-2.0 | SDK and display interface |
| cmake_utilities | Espressif Systems | Apache-2.0 | Build helpers |
| esp_lcd_ili9341 and esp_lcd_st7796 | Espressif Systems | Apache-2.0 | Panel drivers |
| esp_lcd_touch | Espressif Systems | Apache-2.0 | Touch interface |
| esp_lcd_touch_xpt2046 | Mike Dunston (atanisoft) | MIT | Touch controller driver |
| esp_lvgl_port | Espressif Systems | Apache-2.0 | Connects LVGL to ESP-IDF |
| lvgl | LVGL Kft | MIT | Interface toolkit |

## Stance
- I use names like "Marauder", "GhostESP", "Bruce" and "NEMO" only to identify
  compatibility. LxveOS doesn't use those trademarks as its product name.
  No affiliation or endorsement is implied.
- Clean-room clears copyright, not patents (e.g. MIFARE Crypto1, FIDO2), documented where relevant.
- **No jammer, ever.** LxveOS authors no RF-jamming / deauth-flood / DoS transmit frames; Wi-Fi deauth ships as
  detection only. The labelled offensive ops (evil-portal, BLE HID, sub-GHz replay, nRF24 MouseJack, NFC clone) are
  retained but compiled behind a two-factor `arm` gate, for owned/authorized hardware only. See `RESPONSIBLE-USE.md`.
- Not legal advice; a lawyer reviews before any commercial or copyleft (GPL/AGPL) distribution.
