# Release dev (development release)

### New features since last release

- Added `qp.qblox.pad_short_sync_gaps`. When a sync leaves a bus 1–3 ns behind and that gap can't be added to the bus's previous instruction, the compiler raises an error by default. With this flag set, it adds 4 ns to every bus of that sync instead, which shifts everything after it by 4 ns. It is meant for circuits, where that shift doesn't matter. It isn't supported after a wait on a time variable, where it raises a `NotImplementedError`.
  [#1304](https://github.com/qilimanjaro-tech/qililab/pull/1304)

### Improvements

### Breaking changes

### Deprecations / Removals

### Documentation

### Bug fixes

- Fixed `QbloxCompiler` skipping a sync when its buses had been synced in different groups that ended at different times. The next pulse on the lagging buses then started too early, so two CZs that share a qubit could play at the same time, or compilation failed with `wait: 'duration' must be >= 4`. A sync is now skipped only when its buses are aligned.
  [#1304](https://github.com/qilimanjaro-tech/qililab/pull/1304)

- Fixed `QbloxCompiler` failing with `wait: 'duration' must be >= 4` when the buses of a sync differed by 1–3 ns. The gap is now added to the bus's previous `wait`, `play`, `acquire` or `upd_param`, so the buses line up without extra time. If that isn't possible, the error names the sync's buses and the gap, unless `qp.qblox.pad_short_sync_gaps` is set.
  [#1304](https://github.com/qilimanjaro-tech/qililab/pull/1304)

- `QbloxCompiler.compile()` now raises a `ValueError` when a bus delay is 1–3 ns in absolute value. The delay `wait` can't be shorter than 4 ns, so such a delay would be clamped while the syncs still align the buses on the requested delay, making them drift apart on every iteration.
  [#1304](https://github.com/qilimanjaro-tech/qililab/pull/1304)
