---
bump: patch
---
- The secrets guard judges a search with no path from the call's folder: `Grep` with no path, `rg x`, `grep -r x`, `fd` and `find -name k` run in the settings home or above it are refused like the same search of `.` (#470).
- It follows `cd`, `pushd` and `popd` from segment to segment, so `cd .. && cd .. && grep -r x .` is judged from the folder it ends in, and `$PWD` reads as the call's folder rather than the hook's (#471).
- Wrappers (`command`, `nice`, `timeout`, `env`, `xargs`) and variables the command sets (`D=../..; cd $D`) are followed, an empty `popd` leaves the folder as it was, and `cd $UNSET` counts as `cd ~`. After a `cd` the guard can't follow, a search with no path or a relative one asks.
- `rg`, `fd` and `ag` in `~` are allowed again: they skip hidden folders, so they only reach a settings home under `~/.config` with `--hidden`, `-u`, `fd -H` or a ripgrep config file.
