---
bump: patch
---
- The secrets guard judges a search with no path from the call's folder: `Grep` with no path, `rg x`, `grep -r x`, `fd` and `find -name k` run in the settings home or above it are refused like the same search of `.` (#470).
- It follows `cd`, `pushd` and `popd` from segment to segment, so `cd .. && cd .. && grep -r x .` is judged from the folder it ends in, and `$PWD` reads as the call's folder rather than the hook's (#471).
- Wrappers (`command`, `nice`, `timeout`, `env`, `xargs`) and variables the command sets (`D=../..; cd $D`) are followed, an empty `popd` leaves the folder as it was, and `cd $UNSET` counts as `cd ~` only when the variable is set nowhere; one set to what can't be told (`D=$(...)`) counts as an unknown folder. After a `cd` the guard can't follow, a search with no path or a relative one asks.
- `rg`, `fd` and `ag` in `~` are allowed again: they skip hidden folders, so they only reach a settings home under `~/.config` with `--hidden`, `-u`, `fd -H` or a ripgrep config file, which counts whether the environment, an earlier `export` or the command itself (`RIPGREP_CONFIG_PATH=... rg`, `env RIPGREP_CONFIG_PATH=... rg`) sets it.
- A command substitution, `$(...)` or backticks, is judged as the subshell it is, before the command around it, so `x=$(cd ../..; grep -r k .)` is refused and `D=$(echo .config)` stays one assignment; one that doesn't close is judged as written.
- The secrets guard reads a `#` inside a word (`a#b`) as text, not the start of a comment that hides the rest of the command.
