#pragma once
// This host fixture covers built-in, optional and unavailable capabilities
// so the menu tests exercise all four status glyphs. Firmware builds use
// the generated Kconfig header.
#define CONFIG_LXVEOS_HAS_WIFI 1
#define CONFIG_LXVEOS_ADDON_SUBGHZ 1
