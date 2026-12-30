# Attribution and changes

The local work in this release is licensed under Apache 2.0. Copyright 2026 jone520. Upstream works retain their licenses and credits. This is a community-derived portfolio. Reference datasets are identified per row in provenance.csv. The identified publisher may differ from the first author of an individual solution.

## Program sources

- [Ertuğrul Özer / ozertuu, SOTA Portfolio](https://www.kaggle.com/datasets/ozertuu/santa-2026-sota-portfolio-programs), Apache 2.0. The archive preserves the initial and later contributor ledgers. These ledgers describe the history of the upstream portfolios.
- [sefacicek46, HYPERWALK](https://www.kaggle.com/datasets/sefacicek46/santa-2026-hyperwalk-programs-127988), Apache 2.0. Original descriptions with community credits are included, including v545 and v547.
- [Alex Chilton, Rudolph programs](https://www.kaggle.com/datasets/alexchilton/santa-2026-rudolph-programs), CC0, including v1018 and v1019.
- [leoprovorov, Ice and Fire](https://www.kaggle.com/datasets/leoprovorov/santa-2026-ice-and-fire-programs) and [viktorbarbarich, Value Graph LNS](https://www.kaggle.com/datasets/viktorbarbarich/santa-2026-value-graph-lns-programs), CC0 per the selected releases.

Local processing included selecting programs, changing value sets, rebuilding arithmetic dependencies, changing register schedules and rewriting individual register definitions with their readers. The labels in provenance.csv distinguish the reference, modifications and final lengths. For the oldest inputs with no version number recorded, the digest identifies the source CSV. On puzzle 0964, the reference is the ancestor of one starting graph. Other starts came from separate local runs and their combinations.

## Algorithms and credits

The archive includes modified source from [fleongg, Slow Cooling Engine and Programs v2](https://www.kaggle.com/datasets/fleongg/santa-2026-slow-cooling-engine-and-programs/versions/2), Apache 2.0. Changes include Apple Clang vector operations, a temporary veto on returning to removed branches, an extracted engine interface, a two-trajectory controller, shared-value cuts and register scheduling calls. Original credits and documentation are in source/credits. The upstream credits CSV concerns the upstream release.

Earlier runs also used the Apache 2.0 Triwalk engine by [goodpjw2008](https://www.kaggle.com/datasets/goodpjw2008/santa-2026-dag-lns-programs). Thanks to kirilltym, siemmebrahtu, zikuanqi, xaxipirulazo, all authors in the archived credits, and the Santa 2026 community. The archived upstream documents describe their respective releases. Their scores, filenames and statements of authorship refer to those works.

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) is included as LICENSE.txt. [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) continues to apply to CC0 contributions.
