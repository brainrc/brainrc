---
bump: patch
---
- The guard's hard ask on `brainrc gate approve` and `brainrc guard mode` also covers code that reaches
  brainrc's gate or guard module or its CLI (`from brainrc import gate`, `from brainrc.cli import main`,
  `importlib.import_module('brainrc.' + 'gate')`), a program run from a variable (`$b gate approve`)
  and `xargs brainrc` with its words from the input (#451).
- The secrets guard refuses a command that writes the guard's settings through a glob
  (`sed -i … $BRAINRC_HOME/guard-rules.js*`), as it already did for the gate files (#451). Only a
  glob that can reach the settings folder counts, so `rm -f tests/guard*` still runs.
