# Santa 2026 search farm — entry fork notes

This public repository is a fork/copy of the Apache-2.0 search farm by
`AlfredChaos` (`santa2026-engines`). It is used as a parallel search worker for our
Santa 2026 entry.

Changes from upstream:

- `base/submission.csv` is our verified current best program portfolio
  (123,590 instructions at the time this fork was prepared, including the
  `scored_0850` 163 -> 162 cut found in `codzze/santa-2026-elf-calculator`).
- `base/seeds.jsonl.gz` is a seed bank built from public Apache-2.0 / CC0
  program-lineage datasets (primarily `xaxipirulazo/santa-2026-frontier-lineage-bank`,
  `georgymamarin/santa-2026-two-program-lineages`, and `codzze`'s fresh lineages).
  Every seed was replayed and validated against the official puzzles before
  inclusion.
- `farm/fetch.sh` uses the pinned base/seeds and fetches recent frontier movement
  metadata (`cuts.csv`, `lens_history.csv`) from
  `ghazarosbarseghyan91/santa-2026-program-pool`.
- `farm/cli.py` distributes the "hot" puzzles across matrix slices rather than
  duplicating the whole hot pass on every slice.

All improved programs emitted by a farm run are still independently replayed by
the farm's referee (`farm/common.py::replay`) before being counted. Attribution
for the upstream engines and public program sources is retained in the
`third_party/` directories and their NOTICE files.
