# Credits

LxveOS builds on the open ESP32 security-firmware community. Project policy distinguishes direct/adapted reuse
from ideas-only influence; the evidence currently available for each claim is recorded below. The full dependency
and provenance inventory is in [`THIRD-PARTY-LICENSES.md`](THIRD-PARTY-LICENSES.md).

## Locally traceable direct/adapted reuse

- **ESP32 Marauder**, Just Call Me Koko (MIT), *Copyright (c) 2020 Just Call Me Koko*: local source comments
  identify the Pwnagotchi-presence, Flipper-Zero, Meta / Ray-Ban Meta, card-skimmer, and narrow Flock Safety
  detectors, plus BLE wardrive, as Marauder ports/adaptations. LxveOS carries only the specific XUNTONG signal
  from the Flock detector, not the broad-OUI or SSID-substring paths. The retained notice is in
  `THIRD-PARTY-LICENSES.md`.

These local comments establish useful attribution, but not the immutable upstream revision and file/symbol mapping
required by the source-map release gate in `THIRD-PARTY-LICENSES.md`.

## Broader credits and currently unmapped provenance claims

The historical credits below are preserved, but the repository does not yet contain enough immutable per-file
evidence to classify each item as copied code, an adaptation, or an ideas-only influence:

- **ESP32 Marauder**: Wi-Fi scan/monitor, wardrive WiGLE CSV, Evil Portal, and serial-protocol lineage.
- **ESP32-DIV**, CiferTech (MIT): recon/scan/GPS/SD paths (jammer code excluded, by policy).
- **risinek/esp32-wifi-penetration-tool** (MIT): ESP-IDF PMKID / EAPOL-handshake capture approach. LxveOS emits
  hashcat-22000 `WPA*01`/`WPA*02` lines directly; PCAP/HCCAPX export is not shipped.
- **Evil-M5Project** (MIT): master/slave swarm coordination and detector lineage.
- **WiFi Nugget**, Alex Lynd / HakCat (historically recorded as MIT): HAL and onboarding UX influence; exact
  upstream repository/revision and direct-copy boundary remain unresolved.

## Recorded as ideas-only / clean-room

- **GhostESP** (GPL-3.0), **Bruce** (AGPL-3.0), **M5Stick-NEMO** (GPL-2.0 or GPL-3.0), and **minigotchi**
  (historically recorded as GPL-3.0): UX, detectors, scripting, and pet-mode concepts. **Spacehuhn deauther**
  `v2` (MIT): ethos only. These are provenance claims pending the immutable source-map gate, not conclusions
  about a copying boundary.

## Stance
- No endorsement or trademarks: "Marauder", "GhostESP", "Bruce", "NEMO" etc. are used only for factual
  compatibility identification, never as the LxveOS product name; no affiliation implied.
- Clean-room is the project's recorded implementation mode for the rows above; patent and other reviews remain
  separate release questions where relevant (for example, MIFARE Crypto1 and FIDO2).
- **No jammer, ever.** LxveOS authors no RF-jamming / deauth-flood / DoS transmit frames; Wi-Fi deauth ships as
  detection only. The labelled offensive ops (evil-portal, BLE HID, sub-GHz replay, nRF24 MouseJack, NFC clone) are
  retained but compiled behind a two-factor `arm` gate, for owned/authorized hardware only. See `RESPONSIBLE-USE.md`.
- Not legal advice; a lawyer reviews before any commercial or copyleft (GPL/AGPL) distribution.
