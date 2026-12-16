#pragma once
// NMEA-0183 fixes can be parsed without a GPS receiver or an ESP-IDF build.
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool    valid;        // the fix is usable: RMC status 'A', or GGA fix_quality > 0
    double  lat;          // decimal degrees, North positive / South negative (0 if the field was empty)
    double  lon;          // decimal degrees, East positive / West negative (0 if the field was empty)
    int     fix_quality;  // GGA fix indicator (0 none, 1 GPS, 2 DGPS, ...); RMC maps status A->1, V->0
    bool    has_time;     // a valid hhmmss UTC time was present
    uint8_t hour, minute, second;  // UTC time of the fix (00:00:00 if !has_time)
} lxveos_nmea_fix_t;

// Verify a NMEA sentence's checksum: the XOR of every byte between '$' and '*' must equal the two hex digits
// after '*'. `s` may start at '$' or the first content byte; `len` is its length. Returns false for a NULL or
// too-short input, a sentence with no '*CS', or a non-hex checksum. Pure, host-tested.
bool lxveos_nmea_checksum_ok(const char *s, size_t len);

// Parse one GxRMC or GxGGA sentence (any talker id: GP / GN / GL / ...) into *out (always zeroed first).
// Verifies the checksum, then pulls out latitude/longitude (decimal degrees), fix quality/validity, and the
// UTC time. Returns true for a recognised, checksum-valid RMC or GGA (out->valid then says whether the FIX is
// usable); false for a bad checksum, an unrecognised sentence, or too few fields.
bool lxveos_nmea_parse(const char *s, size_t len, lxveos_nmea_fix_t *out);

#ifdef __cplusplus
}
#endif
