---
bump: patch
---
- Guard: an MCP SQL call is a read only if it reads under every dialect (`#` as a comment or an
  operator, a backslash as an escape or not); a leading `;`, a `#` comment or an invisible
  character no longer hides a write, and every string under a SQL key on a database tool is
  checked. Functions that reach out or run SQL (`net.http_post`, `pg_notify`,
  `run_command_on_workers`, `SYSTEM$...`) aren't reads, quoted or not, and a whole-server allow
  trusts only functions known to read, unqualified or from `pg_catalog`. On other tools, SQL in
  `native`, `text` and `body` is checked too, and once a string starts with a statement word and
  doesn't read as English under every dialect reading (English words in comments, strings
  or names don't count), only a plain read passes. A comment between a quoted name and its
  bracket no longer hides a call. (#441, #442, #443)
- Guard: interpreters match by family with any build before or after the name (`python3.13t`, `py3`,
  `ipython`, `node-22`, `php-cgi`), program names drop their folder, version and Windows suffix
  (`npm.cmd`, `pip3.12`), more runners count (`irb`, `ghci`, `wsl`, `ansible`, `tmux`), `exec`,
  `ssh`, `shell`, `attach` and the like open a shell where a subcommand goes (not in `grep exec` or
  `make shell`), a package manager's subcommand that installs or updates packages is an install,
  after an option too, a fetch call with a body under a key named for one, a method override or
  a GraphQL mutation in any field writes, and a call that names users, channels, chats, threads
  or owners, or has a field that is only addresses or numbers (`Bob <bob@acme.example>`, `tel:`),
  reaches people; an address inside free text no longer does. (#444, #445)
