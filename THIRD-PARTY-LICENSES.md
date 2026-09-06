# Third-party licenses and provenance inventory

LxveOS core is MIT. This is an engineering inventory, not a legal-compliance conclusion. Registry component
identities and license records were cross-checked against the primary release pages on 2026-09-06. Dependency
upgrades require a new review of the exact release and its packaged `LICENSE`/`NOTICE` files.

Reuse status has deliberately narrow meanings:

- **Locally traceable direct/adapted**: a local source comment names the upstream feature; the immutable upstream
  revision and line-level mapping are still required by the source-map gate below.
- **Claimed/unmapped**: an earlier project credit claims copying or adaptation, but this repository does not yet
  contain enough immutable per-file evidence to distinguish copied code from an approach or idea.
- **Clean-room / ideas only**: credited inspiration; no copied code is claimed in this MIT core.
- **Registry dependency**: fetched as a separate component by the ESP-IDF Component Manager.

## Upstream firmware

| Project | Author / org | License record | Current provenance status |
|---|---|---|---|
| [ESP32 Marauder](https://github.com/justcallmekoko/ESP32Marauder) | Just Call Me Koko | MIT | Locally traceable direct/adapted detector code; broader claims remain unmapped |
| [ESP32-DIV](https://github.com/cifertech/ESP32-DIV) | CiferTech | MIT | Claimed/unmapped direct/adapted recon paths |
| [esp32-wifi-penetration-tool](https://github.com/risinek/esp32-wifi-penetration-tool) | risinek | MIT | Claimed/unmapped capture approach; copying boundary unresolved |
| [Evil-M5Project](https://github.com/7h30th3r0n3/Evil-M5Project) | 7h30th3r0n3 | MIT | Claimed/unmapped swarm/detector reuse |
| WiFi Nugget | Alex Lynd / HakCat | MIT historically recorded | UX/HAL credit retained; immutable repository, revision, and direct-copy boundary unresolved |
| [GhostESP](https://github.com/GhostESP-Revival/GhostESP) | GhostESP-Revival | GPL-3.0 | Clean-room / ideas only |
| [Bruce](https://github.com/BruceDevices/firmware) | BruceDevices | AGPL-3.0 | Clean-room / ideas only |
| [M5Stick-NEMO](https://github.com/n0xa/m5stick-nemo) | Noah Axon | GPL-2.0 or GPL-3.0 | Clean-room / ideas only |
| minigotchi-ESP32 | Unresolved | GPL-3.0 historically recorded | Clean-room claim; immutable source identity still required |
| [esp8266_deauther](https://github.com/SpacehuhnTech/esp8266_deauther/tree/v2) | Spacehuhn Technologies | MIT | Ethos/UX only; no code claimed |

## Declared and expected build dependencies

The direct versions below are exact in the two `idf_component.yml` files. The two transitive versions are explicit
policy entries in `scripts/expected_deps.txt` and are checked against the generated lock. ESP-IDF-bundled components
are covered by the pinned SDK identity rather than represented as separate registry packages.

| Component | Version | Relationship | License record | Use |
|---|---:|---|---|---|
| [ESP-IDF](https://github.com/espressif/esp-idf/tree/v6.0.2) | 6.0.2 | SDK/toolchain | Apache-2.0 | Build system, radio/network stacks, drivers |
| [lvgl/lvgl](https://github.com/lvgl/lvgl/tree/v9.5.0) | 9.5.0 | Direct registry dependency | MIT | UI toolkit |
| [espressif/esp_lvgl_port](https://components.espressif.com/components/espressif/esp_lvgl_port/versions/2.9.0) | 2.9.0 | Direct registry dependency | Apache-2.0 | LVGL/display/input integration |
| [espressif/esp_lcd_ili9341](https://components.espressif.com/components/espressif/esp_lcd_ili9341/versions/2.0.2) | 2.0.2 | Direct registry dependency | Apache-2.0 | ILI9341 panel driver |
| [espressif/esp_lcd_st7796](https://components.espressif.com/components/espressif/esp_lcd_st7796/versions/1.4.0) | 1.4.0 | Direct registry dependency | Apache-2.0 | ST7796 panel driver |
| [atanisoft/esp_lcd_touch_xpt2046](https://components.espressif.com/components/atanisoft/esp_lcd_touch_xpt2046/versions/1.0.6) | 1.0.6 | Direct registry dependency | MIT | XPT2046 touch driver |
| [espressif/cmake_utilities](https://components.espressif.com/components/espressif/cmake_utilities/versions/0.5.3) | 0.5.3 | Expected transitive dependency | Apache-2.0 | Managed-component build helpers |
| [espressif/esp_lcd_touch](https://components.espressif.com/components/espressif/esp_lcd_touch/versions/1.2.1) | 1.2.1 | Expected transitive dependency | Apache-2.0 | Touch HAL required by XPT2046 driver |

`esp_lcd` and NimBLE (through the ESP-IDF `bt` component) are SDK-bundled, not separately declared registry
dependencies. LxveOS implements an `esp-bsp`-compatible subset but does not depend on `esp-bsp` or
`esp_bsp_generic`. `esp_lcd_axs15231b` is a future/reference panel candidate, not a current dependency.

## Retained MIT notices

Preserved copyright notices associated with the direct/adapted claims and current MIT registry dependencies:

- Copyright (c) 2020 Just Call Me Koko
- Copyright (c) 2023 CiferTech
- Copyright (c) 2021 risinek
- Copyright (c) 2023 7h30th3r0n3
- Copyright (c) 2025 LVGL Kft
- Copyright (c) 2022 Mike Dunston

The exact WiFi Nugget copyright notice remains part of the immutable-source-map TODO rather than being guessed.
The existing MIT grant is retained once for all notices above:

```
MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Immutable per-file source-map release gate (TODO)

Before describing any row as confirmed direct reuse in a release, record an immutable upstream repository and
40-hex commit, upstream license-file hash, upstream file/symbol or line range, corresponding local file/symbol,
reuse mode (`copied`, `adapted`, or `ideas-only`), retained copyright notice, and reviewer/date. The map must cover
both directions: every direct-reuse claim maps to local code, and every locally attributed port maps back to one
immutable upstream source. Until that evidence exists, the rows marked **Claimed/unmapped** remain credits, not
proof of a copying boundary.

## Copyleft handling

Project policy requires any redistributed GPL/AGPL binary (launcher aggregation or an optional `lxveos-gpl`
variant) to ship its corresponding source and build scripts, plus an in-UI source link for AGPL-over-network use.
The current record classifies the copyleft rows above as clean-room/ideas-only; that classification remains a
provenance claim pending the immutable source-map evidence described above.
