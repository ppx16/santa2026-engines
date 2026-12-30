# jone520 value-set population search (Apache-2.0)

Source: `jone520/santa-2026-123731-programs-and-search-source` (Kaggle dataset),
`source/engine/long.cpp` and its headers. Upstream algorithm: fleongg Slow Cooling
Engine v2 / jone520's adaptation. See `NOTICE.md` and `LICENSE.txt`.

Local modifications for this fork's x86-64 runner compatibility:

- Completed the AVX2/BMI2 fallback path (`avx2.h`) that upstream marked experimental:
  added the C++ operators used by `PairTable`, unsigned mask comparison helpers,
  `zAny`/`zPopcount` reductions, and a BMI2 `_pdep_u64`-based `byteMask`.
- Added `#include <cassert>` to `engine.h` and replaced AVX-512-only reductions in
  two places with the portable helpers above.
- No algorithmic or scoring changes.  If the host has AVX-512, the original AVX-512
  code paths are selected automatically; otherwise the AVX2 fallback runs.

The farm driver (`farm/cli.py`) feeds the current best and near-length alternative
lineage value sets into `long.cpp`, parses emitted `PLAN` lines, and exact-replays
them through `farm.common.replay` before accepting any improvement.
