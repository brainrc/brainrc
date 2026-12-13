---
bump: patch
---
- Guard: an MCP SQL call is a read only if it reads under every dialect (`#` as a comment or an
  operator, a backslash as an escape or not); a leading `;`, a `#` comment or an invisible
  character no longer hides a write, and every string under a SQL key on a database tool is
  checked. Functions that reach out or run SQL (`net.http_post`, `pg_notify`,
  `run_command_on_workers`, `SYSTEM$...`) aren't reads, quoted or not, and a whole-server allow
  trusts only functions known to read, unqualified or from `pg_catalog`. On other tools, SQL in
  `native`, `text` and `body` is checked too, with more write statements (`CALL`, `EXEC`, `MERGE`,
  `REFRESH`, `UNLOAD`, …). (#441, #442, #443)
- Guard: interpreters match by family with any build before or after the name (`python3.13t`, `py3`,
  `ipython`, `node-22`, `php-cgi`), program names drop their folder, version and Windows suffix
  (`npm.cmd`, `pip3.12`), `exec`, `ssh`, `shell`, `console`, `attach` and `run-command` open a shell
  on any program, a package manager's first word that installs, updates or links packages is an
  install, a call with a body, file, upload or GraphQL mutation writes, and a call that names users,
  assignees or channels, or holds an email address or phone number anywhere, reaches people.
  (#444, #445)
