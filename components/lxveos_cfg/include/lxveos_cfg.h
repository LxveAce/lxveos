#pragma once
// NVS access stays in the CLI so host tests can check the codec alone.
// Rows use key<TAB>value<LF>. Escape backslashes, tabs and newlines as
// \\, \t and \n. A bad escape, raw control byte, missing separator or
// oversized field invalidates the entire input.
#include <stdbool.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define LXVEOS_CFG_KEY_MAX   16   // key buffer incl. NUL (NVS keys are capped at 15 chars)
#define LXVEOS_CFG_VAL_MAX   64   // value buffer incl. NUL
#define LXVEOS_CFG_ROWS_MAX  24   // rows per blob

// A buffer of this size always holds the serialization of up to LXVEOS_CFG_ROWS_MAX rows: every key/value
// byte can escape to two, plus the two separators per row and the final NUL.
#define LXVEOS_CFG_BLOB_MAX \
    (LXVEOS_CFG_ROWS_MAX * (2 * LXVEOS_CFG_KEY_MAX + 2 * LXVEOS_CFG_VAL_MAX + 2) + 1)

typedef struct {
    char key[LXVEOS_CFG_KEY_MAX];    // NUL-terminated
    char value[LXVEOS_CFG_VAL_MAX];  // NUL-terminated
} lxveos_cfg_row_t;

// Serialize the first `n` rows into out[cap] (NUL-terminated). Returns the byte count written (excluding the
// NUL), or 0 if rows/out is NULL, cap is 0, `n` exceeds LXVEOS_CFG_ROWS_MAX, or the escaped text does not fit.
size_t lxveos_cfg_serialize(const lxveos_cfg_row_t *rows, size_t n, char *out, size_t cap);

// Parse an escaped blob (length `len`) back into rows[0..max). Returns the row count recovered (<= max and
// <= LXVEOS_CFG_ROWS_MAX). Returns 0 for an empty blob OR a malformed one (a bad escape, a raw control byte,
// a row with no key/value separator, or an over-long key/value) — so a corrupt import applies nothing.
size_t lxveos_cfg_parse(const char *blob, size_t len, lxveos_cfg_row_t *rows, size_t max);

#ifdef __cplusplus
}
#endif
