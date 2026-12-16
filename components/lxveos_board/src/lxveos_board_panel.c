#include "lxveos_board_panel.h"

const char *lxveos_panel_from_probe_d3(const uint8_t d3[3])
{
    // RDDID already confirmed a panel is present. On these CYDs, any
    // RDID4 response other than the ILI9341 signature means ST7789.
    if (d3[0] == 0x00 && d3[1] == 0x93 && d3[2] == 0x41) {
        return "ILI9341";
    }
    return "ST7789";
}
