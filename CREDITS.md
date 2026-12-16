# Credits

Thanks to the ESP32 firmware authors below. I built LxveOS to complement their
projects. I reuse code directly only under permissive licenses. Ideas and
concepts aren't copyrightable. See [`THIRD-PARTY-LICENSES.md`](THIRD-PARTY-LICENSES.md)
for the projects and their licenses.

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
- **Evil-M5Project** (MIT): master/slave swarm coordination + detectors.
- Thanks to Alex Lynd / HakCat for **WiFi Nugget** (MIT). It informed the hardware abstraction layer and the first-run experience.

## Ideas only, clean-room (copyleft, no code copied into this MIT core)
- **GhostESP** (GPL-3.0), **Bruce** (AGPL-3.0), **M5Stick-NEMO** (GPL) and
  **minigotchi** (GPL) inspired the interface, detectors, scripting and pet mode.
  I implemented those ideas independently.
- **Spacehuhn deauther** (CC BY-NC) influenced the project's outlook only.

## Stance
- I use names like "Marauder", "GhostESP", "Bruce" and "NEMO" only to identify
  compatibility. LxveOS doesn't use those trademarks as its product name.
  No affiliation or endorsement is implied.
- Clean-room clears copyright, not patents (e.g. MIFARE Crypto1, FIDO2), documented where relevant.
- **No jammer, ever.** LxveOS authors no RF-jamming / deauth-flood / DoS transmit frames; Wi-Fi deauth ships as
  detection only. The labelled offensive ops (evil-portal, BLE HID, sub-GHz replay, nRF24 MouseJack, NFC clone) are
  retained but compiled behind a two-factor `arm` gate, for owned/authorized hardware only. See `RESPONSIBLE-USE.md`.
- Not legal advice; a lawyer reviews before any commercial or copyleft (GPL/AGPL) distribution.
