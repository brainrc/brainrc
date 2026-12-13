---
bump: patch
---
- Guard: an MCP SQL call is a read only if it reads under every dialect (`#` as a comment or an
  operator, a backslash as an escape or not); a leading `;`, a `#` comment or an invisible
  character no longer hides a write, and every string under a SQL key on a database tool is
  checked. Functions that reach out or run SQL (`net.http_post`, `pg_notify`,
  `run_command_on_workers`, `SYSTEM$...`) aren't reads, and a whole-server allow trusts only
  functions known to read. On other tools, SQL in `native`, `text` and `body` is checked too.
  (#441, #442, #443)
- Guard: interpreters match by family (`python3.13t`, `python3-dbg`, `node22`), program names drop
  their folder and Windows suffix (`npm.cmd`), and npm install spellings, `npm link`, `bundle add`,
  remote shells (`heroku run`, `gcloud compute ssh`), process runners (`nodemon`, `pm2`), HTTP writes
  by any field and more people fields are covered. (#444, #445)
