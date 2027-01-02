#!/usr/bin/env python3
"""Claude Code PreToolUse hook for Bash and MCP tools: require confirmation for outward or
destructive actions.

Reads the hook payload (JSON) on stdin. For risky commands, prints a PreToolUse decision of
"ask" so the harness prompts the user even if the model skipped its own approval step.
Everything else produces no output, leaving the normal permission flow unchanged.

Covers git/GitHub, package and image publishing, Terraform/OpenTofu/Terragrunt, Kubernetes,
Helm, Argo CD, Flux, AWS CLI writes and secret reads, database migrations and SQL against
non-local databases, and host reboot/poweroff. Commands wrapped in
`sh -c '...'`, `eval`, `$(...)`, or backticks are checked too. An MCP tool pinned with annotation
hints (`brainrc pin-mcp`, #413) is decided from them: read-only runs with no prompt, a destructive
or open-world one asks. Any other MCP tool whose name holds a write verb (create, update, send,
merge, ...) is asked about, except on local-only servers.
Dry runs and clearly local-only operations pass through without a prompt.

Packs add rules of their own as [[guard.deny]] and [[guard.ask]] in pack.toml (#141): `brainrc
apply` renders them, each with its pack's [scope], into $BRAINRC_HOME/guard-rules.json, and this
hook matches them against every command it unwraps and every MCP tool name. A deny from a pack
wins over any ask; a rule whose scope doesn't match where the command runs is skipped.

Each finding has a tier (guard_tiers.py, E34): a hard stop always asks; tier 2 asks unless a pack's
or guard.local.toml's [[guard.allow]] covers it; tier 1 (your own branch pushed to origin, a draft
PR) runs with no prompt in balanced mode. The hook says "allow" only when every simple command in
the call is covered or harmless; otherwise it asks, or leaves the call to the tool's own prompts.
A step approved at a Gatework gate with `brainrc gate approve` (guard_gate.py) is covered once, in
any mode; a hard stop never is.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # guard_common sits beside this hook
import guard_common  # noqa: E402
import guard_tiers  # noqa: E402
from guard_tiers import HARD, TIER1, TIER2  # noqa: E402

# Up to the end of the current simple command (don't match across ; && || |).
SAME_CMD = r"[^|;&\n]*"
# Verb not glued to a flag, value, or path (so `plan -destroy` and `-out=apply.tfplan` aren't verbs).
VERB = r"(?<![-\w=./])"
VERB_END = r"(?![\w.=/-])"
# git with optional global options before the subcommand: `git -C dir push`, `git -c k=v push`.
GIT = r"\bgit(?:\s+(?:-[Cc]\s+\S+|--[\w-]+(?:=\S+)?))*\s+"

# (rule id, pattern, reason). `brainrc guard stats` counts decisions by rule id.
RULES: list[tuple[str, str, str]] = [
    # git / GitHub
    ("git-push", GIT + r"push\b", "git push publishes commits"),
    ("git-reset-hard", GIT + r"reset\s+--hard\b", "git reset --hard discards local work"),
    ("git-clean", GIT + r"clean\s+-\w*f", "git clean -f deletes untracked files"),
    ("git-branch-delete", GIT + r"branch\s+-D\b", "git branch -D force-deletes a branch"),
    # Options may come before the subcommand: `gh pr -R acme/app merge 1`.
    (
        "gh-pr",
        r"\bgh\s+pr(?:\s+-\S+(?:\s+[^\s-]\S*)?)*\s+"
        r"(create|merge|close|reopen|comment|edit|review|ready|lock|unlock|update-branch)\b",
        "changes a pull request",
    ),
    ("gh-issue", r"\bgh\s+issue\s+(create|comment|edit|close|reopen|delete|transfer|lock)\b", "changes an issue"),
    ("gh-release", r"\bgh\s+release\s+(create|delete|edit|upload)\b", "changes a release"),
    ("gh-repo", r"\bgh\s+repo\s+(create|delete|edit|rename|archive)\b", "changes a repository"),
    ("gh-secret", r"\bgh\s+(secret|variable)\s+(set|delete)\b", "changes repository secrets or variables"),
    ("gh-workflow", r"\bgh\s+workflow\s+(run|enable|disable)\b", "triggers or changes CI workflows"),
    # publishing
    (
        "publish",
        r"\b(npm|pnpm|yarn|bun)\s+publish\b|\bcargo\s+publish\b|\btwine\s+upload\b|\bdocker\s+(push|login)\b",
        "publishes a package or image",
    ),
    # Terraform family
    (
        "terraform-apply",
        rf"\b(terraform|tofu|terragrunt)\b{SAME_CMD}{VERB}(apply|destroy|import|force-unlock|taint|untaint){VERB_END}",
        "changes infrastructure or Terraform state",
    ),
    (
        "terraform-state",
        rf"\b(terraform|tofu|terragrunt)\b{SAME_CMD}\bstate\s+(rm|mv|push|replace-provider)\b",
        "edits Terraform state",
    ),
    (
        "terraform-workspace",
        rf"\b(terraform|tofu|terragrunt)\b{SAME_CMD}\bworkspace\s+delete\b",
        "deletes a Terraform workspace",
    ),
    # GitOps controllers
    (
        "argocd-app",
        r"\bargocd\s+app\s+(sync|delete|rollback|set|terminate-op|patch|create|edit)\b",
        "changes an Argo CD application",
    ),
    (
        "argocd-config",
        r"\bargocd\s+(cluster|repo|proj|account)\s+(add|rm|delete|create|set|update)\b",
        "changes Argo CD configuration",
    ),
    ("flux", r"\bflux\s+(reconcile|suspend|resume|delete|create|bootstrap|install|uninstall)\b", "changes Flux state"),
    # AWS: reading secret values into context
    ("aws-secret-read", r"\baws\b" + SAME_CMD + r"\bsecretsmanager\s+get-secret-value\b", "reveals secret values"),
    (
        "aws-secret-read",
        r"\baws\b" + SAME_CMD + r"\bssm\s+get-parameters?\b" + SAME_CMD + r"--with-decryption",
        "reveals secret values",
    ),
    # gate approvals (#412) and the guard's mode (#414) are read word by word in _segment_reason
    # hosts (Proxmox and Talos rules: examples/pack-homelab)
    ("host-power", r"(^|[;&|]\s*|\bsudo\s+)(reboot|shutdown|poweroff|halt)\b", "reboots or powers off a host"),
]

KUBECTL_MUTATING = {
    "apply",
    "create",
    "delete",
    "patch",
    "edit",
    "replace",
    "scale",
    "drain",
    "cordon",
    "uncordon",
    "label",
    "annotate",
    "exec",
    "set",
    "expose",
    "run",
    "taint",
    "autoscale",
    "cp",
    "debug",
    "attach",
}
KUBECTL_READ = {
    "get",
    "describe",
    "logs",
    "diff",
    "top",
    "explain",
    "config",
    "version",
    "rollout",
    "api-resources",
    "api-versions",
    "auth",
    "port-forward",
    "wait",
    "events",
    "kustomize",
    "cluster-info",
    "debug",
    "plugin",
    "completion",
}
KUBECTL_ROLLOUT_MUTATING = {"restart", "undo", "pause", "resume"}
HELM_MUTATING = {"install", "upgrade", "uninstall", "delete", "rollback"}
HELM_READ = {
    "template",
    "lint",
    "list",
    "ls",
    "status",
    "history",
    "get",
    "show",
    "search",
    "repo",
    "dependency",
    "dep",
    "package",
    "pull",
    "version",
    "env",
    "diff",
    "plugin",
    "verify",
}
AWS_WRITE_VERB = guard_common.lazy_compile(
    r"^(create|delete|put|update|modify|terminate|run|start|stop|reboot|attach|detach|associate|"
    r"disassociate|remove|add|register|deregister|set|tag|untag|invoke|publish|send|restore|revoke|"
    r"authorize|reset|enable|disable|import|copy|replace|cancel|deploy|execute|admin-|rotate|purge)"
)
AWS_S3_WRITE = {"cp", "mv", "rm", "sync", "mb", "rb"}
AWS_VALUE_FLAGS_BOOLEAN = {
    "--debug",
    "--no-cli-pager",
    "--no-paginate",
    "--no-verify-ssl",
    "--no-sign-request",
    "--no-cli-auto-prompt",
}
MIGRATION_TOOLS = {"migrate", "goose", "atlas", "alembic", "flyway", "dbmate", "sqlx"}
MIGRATION_VERBS = {
    "up",
    "down",
    "apply",
    "upgrade",
    "downgrade",
    "migrate",
    "redo",
    "reset",
    "rollback",
    "drop",
    "force",
    "run",
}
LOCAL_DB = guard_common.lazy_compile(r"localhost|127\.0\.0\.1|\[::1\]|sqlite|:memory:|file:")
SQL_WRITE = guard_common.lazy_compile(r"\b(DROP|TRUNCATE|DELETE|ALTER|UPDATE|INSERT|GRANT|REVOKE)\b", re.I)
GH_API_WRITE_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}
SHELLS = guard_common.SHELLS

# MCP tools: `mcp__<server>__<tool>`. A tool name containing one of these words is a write.
MCP_WRITE_WORDS = {
    "create",
    "update",
    "delete",
    "remove",
    "edit",
    "add",
    "merge",
    "push",
    "send",
    "post",
    "publish",
    "transition",
    "fork",
    "schedule",
    "upload",
    "write",
    "set",
    "assign",
    "close",
    "reopen",
    "approve",
    "archive",
    "rename",
    "move",
    "cancel",
    "trigger",
    "invite",
    "reply",
}
# A tool name with one of these words merges, deletes, publishes, reviews or reaches people: no
# allow covers it. A plural counts too (add_comments, create_replies).
MCP_HARD_WORDS = {
    "merge",
    "delete",
    "remove",
    "destroy",
    "drop",
    "purge",
    "publish",
    "release",
    "send",
    "post",
    "push",
    "approve",
    "transfer",
    "deploy",
    "reply",
    "forward",
    "comment",
    "invite",
    "share",
    "review",
    "message",
    "dm",
    "email",
    "notify",
    "notification",
    "mention",
    "tweet",
    "broadcast",
    "announce",
    "announcement",
    "react",
    "reaction",
    "respond",
    "response",
    "call",
    "sms",
    "escalate",
    "mail",
    "meeting",
}
# Hard words that are only ever verbs: a read word before one doesn't make the tool a read
# (search_send_results sends).
# Words used as nouns too (get_deploy_status, list_drop_zones) stay out.
MCP_HARD_VERBS = {
    "send",
    "delete",
    "remove",
    "destroy",
    "publish",
    "approve",
    "forward",
    "notify",
    "broadcast",
    "announce",
    "respond",
    "dm",
    "escalate",
}
# A tool that names one of these before any other hard word only reads (get_release, list_comments),
# until a word like "and" starts another step (fetch_and_delete_records).
MCP_READ_WORDS = {"get", "list", "search", "read", "fetch", "view", "query", "describe", "find", "show"}
MCP_STEP_WORDS = {"and", "then", "or", "plus"}
# A whole-server allow (mcp__acme__*) covers a tool only when it starts with one of these and no
# word anywhere in its name can change anything, even as a noun (get_update, list_set_flags): name
# those tools in their own allow. query is left out: it can run any SQL.
MCP_SERVER_READ_WORDS = MCP_READ_WORDS - {"query"}
MCP_CHANGE_WORDS = (
    MCP_WRITE_WORDS
    | MCP_HARD_VERBS
    | {
        "replace",
        "insert",
        "upsert",
        "patch",
        "modify",
        "execute",
        "exec",
        "apply",
        "save",
        "clear",
        "reset",
        "toggle",
        "enable",
        "disable",
        "grant",
        "revoke",
        "kill",
        "restart",
        "install",
        "uninstall",
        "revert",
        "rollback",
        "reschedule",
        "submit",
        "unlock",
        "upgrade",
        "migrate",
        "sync",
        "run",
        "rerun",
        "start",
        "stop",
        "import",
        "export",
        "subscribe",
        "unsubscribe",
        "pay",
        "mark",
        "lock",
        "pin",
        "unpin",
        "unstar",
        "follow",
        "unfollow",
        "like",
        "unlike",
        "vote",
        "claim",
        "dismiss",
        "resolve",
        "refresh",
        "rotate",
        "terminate",
        "suspend",
        "resume",
        "pause",
        "unpause",
        "retry",
        "dispatch",
        "invoke",
        "purchase",
        "buy",
        "accept",
        "decline",
        "reject",
        "confirm",
        "unblock",
        "ban",
        "mute",
        "unmute",
        "snooze",
        "allow",
        "deny",
        "enroll",
        "register",
        "unregister",
        "activate",
        "deactivate",
        "restore",
        "recover",
        "scale",
        "provision",
        "spawn",
        "clone",
        "checkout",
        "rebase",
        "reboot",
        "shutdown",
        "halt",
        "rollout",
        "promote",
        "demote",
        "increment",
        "decrement",
        "append",
        "attach",
        "detach",
        "mount",
        "unmount",
        "connect",
        "disconnect",
        "join",
        "kick",
        "unschedule",
        "reopen",
        "unarchive",
        "transfer",
        "refund",
        "void",
        "redeem",
        "hide",
        "unhide",
        "renew",
        "flush",
        "wipe",
        "erase",
        "truncate",
        "reindex",
        "vacuum",
        "authorize",
    }
)
# A call whose input names an HTTP method other than these writes, whatever the tool is called
# (fetch_url with method POST): a whole-server allow never covers it.
MCP_SAFE_METHODS = {"get", "head", "options"}
MCP_WRITE_METHODS = {
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "CONNECT",
    "TRACE",
    "MKCOL",
    "COPY",
    "MOVE",
    "LOCK",
    "UNLOCK",
    "PROPPATCH",
    "PURGE",
    "LINK",
    "UNLINK",
}
# Parts of a key that name a body to send (post_body, bodyJson, payload_json, form-data), and parts
# that make it a setting about the response or a limit instead (max_body_length, output_file).
MCP_BODY_PARTS = {
    "body",
    "data",
    "json",
    "payload",
    "form",
    "formdata",
    "content",
    "file",
    "files",
    "upload",
    "uploads",
    "attachment",
    "attachments",
    "multipart",
}
MCP_BODY_NOT = {
    "max",
    "min",
    "length",
    "size",
    "limit",
    "include",
    "exclude",
    "parse",
    "output",
    "response",
    "return",
    "save",
    "download",
    "type",
    "format",
    "encoding",
    "mode",
    "dir",
    "as",
    "read",
    "accept",
    "disposition",
    "language",
    "location",
    "security",
    "policy",
    "range",
    "md",
}
# Argument names that carry people a call reaches (attendees, requiredAttendees, guest_emails,
# participants), anywhere in a call's input, and the ones that say whether they're told.
MCP_PEOPLE_KEY = guard_common.lazy_compile(
    r"attendee|guest|invit|participant|recipient|member|people|email|contact|send_?to|"
    r"^(to|cc|bcc|with)$|[_-]to$|[_-](cc|bcc)$|^users?$|user_?(ids?|names?|list)$|"
    r"assignee|organi[sz]er|phone|share|collaborat|^channels?$|address(es)?$|reviewer|"
    r"watcher|subscriber|mention|notify|channel|^(chat|room|thread|dm)_?ids?$|"
    r"^spaces?(_?(ids?|names?))?$|owner_?ids?$|(^|_)users?($|_)(?!agent)|user_?ids?$|"
    r"approver|audience|webhook|handles?$|msisdn|mobile|^sms|^tel$|reply_?to|thread_?ts|conversation",
    re.I,
)
MCP_PEOPLE_KEY_CASED = guard_common.lazy_compile(r"[a-z](To|Cc|Bcc|Address|Addresses)$")  # sendTo, replyTo, toAddress
# Values that are a person's address or number, under any key (notify: ["b@acme.example"]).
_ADDR = r"(mailto:)?[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
_ONE = (
    rf"(\"[^\"]*\"|[^<>,;@\"\n]*)\s*<\s*{_ADDR}\s*>|{_ADDR}|(tel:|sms:)\+?\d[\d\s().-]{{5,}}\d|\+\d[\d\s().-]{{6,}}\d"
)
# A value that is one or more addresses or numbers and nothing else ("Bob" <bob@acme.example>,
# a@acme.example; b@acme.example, tel:+14155550100), under any key.
MCP_PERSON_VALUE = guard_common.lazy_compile(rf"\s*({_ONE})(\s*[,;]\s*({_ONE}))*\s*[,;]?\s*")
# A commit trailer with one address (Co-Authored-By: x <x@acme.example>, Signed-off-by: ...) is text,
# not a person to reach, unless a people key holds it (#449). A header line (Bcc: Eve <eve@...>) or an
# address group (Team: Bob <...>, Eve <...>;) still counts.
MCP_TRAILER = guard_common.lazy_compile(rf"\s*[A-Za-z][\w-]*-by:\s*[^<>,;:@\"\n]*<\s*{_ADDR}\s*>\s*", re.I)
# Keys whose plain digits are a phone number (msisdn: "14155550100").
MCP_PHONE_KEY = guard_common.lazy_compile(r"phone|msisdn|mobile|sms|^tel$|(^|_)to($|_)|number$", re.I)
# Key endings that describe a setting, not the people themselves (user_story, channel_type).
MCP_NOT_PEOPLE_KEY = guard_common.lazy_compile(
    r"[_-]?(type|story|stories|friendly|enabled|disabled|count|kind|format|mode|"
    r"style|settings?|template|limit)$",
    re.I,
)
MCP_NOTIFY_KEY = guard_common.lazy_compile(r"notif|send_?updates|send_?invit|send_?email", re.I)
MCP_QUIET = {"none", "false", "0", "no", "off", "never"}
# Changing an event mails its guests unless the call says not to; a booking or appointment
# reaches its people even when it's made.
MCP_BOOKING_WORDS = {"booking", "appointment", "reschedule", "invitation"}
# SQL in a call's input counts as a read only when every statement is a plain read: it starts with
# SELECT, SHOW, DESCRIBE, DESC, VALUES, EXPLAIN (not ANALYZE) or WITH, and no word or function in
# it can write. Arguments named like sql or statement always hold SQL; ones named like query,
# command, script or input do on a database tool, or when they start with a write.
MCP_SQL_KEY = guard_common.lazy_compile(
    r"sql|statement|stmt|quer(y|ies)|command|script|native|^q$|^input$|^code$|^text$|^body$", re.I
)
MCP_SQL_ONLY_KEY = guard_common.lazy_compile(r"sql|statement|stmt", re.I)
MCP_DB_WORDS = {
    "sql",
    "query",
    "queries",
    "db",
    "database",
    "databases",
    "statement",
    "statements",
    "table",
    "tables",
    "postgres",
    "postgresql",
    "pg",
    "mysql",
    "mariadb",
    "sqlite",
    "mssql",
    "oracle",
    "duckdb",
    "clickhouse",
    "snowflake",
    "bigquery",
    "redshift",
    "supabase",
    "neon",
    "turso",
    "cockroach",
    "athena",
    "trino",
    "presto",
    "warehouse",
    "dbt",
    "prisma",
    "metabase",
    "redash",
    "native",
    "citus",
    "timescale",
    "singlestore",
    "vertica",
    "databricks",
    "dremio",
    "hive",
    "spark",
    "cassandra",
    "cql",
    "planetscale",
    "d1",
    "rds",
    "aurora",
}
SQL_START = {
    "SELECT",
    "WITH",
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "UPSERT",
    "REPLACE",
    "DROP",
    "CREATE",
    "ALTER",
    "TRUNCATE",
    "GRANT",
    "REVOKE",
    "COPY",
    "CALL",
    "EXEC",
    "EXECUTE",
    "DO",
    "SET",
    "RESET",
    "LOCK",
    "UNLOCK",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "ANALYZE",
    "ANALYSE",
    "EXPLAIN",
    "SHOW",
    "DESCRIBE",
    "DESC",
    "RENAME",
    "LOAD",
    "COMMENT",
    "BEGIN",
    "START",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
    "USE",
    "VALUES",
    "TABLE",
    "REFRESH",
    "REINDEX",
    "CLUSTER",
    "DECLARE",
    "PREPARE",
    "DEALLOCATE",
    "LISTEN",
    "NOTIFY",
    "UNLISTEN",
    "IMPORT",
    "HANDLER",
    "OPTIMIZE",
    "REPAIR",
    "FLUSH",
    "KILL",
    "SHUTDOWN",
    "INSTALL",
    "UNINSTALL",
    "DISCARD",
    "CHECKPOINT",
    "ABORT",
    "REASSIGN",
    "UNDROP",
    "PUT",
    "REMOVE",
    "UNLOAD",
    "BACKUP",
    "RESTORE",
    "DBCC",
    "BULK",
    "SECURITY",
    "PURGE",
    "EXPORT",
    "GET",
    "LIST",
    "LS",
    "RM",
    "GO",
}
SQL_READ_START = {"SELECT", "WITH", "SHOW", "DESCRIBE", "DESC", "VALUES", "EXPLAIN"}
# Words that make a statement that starts as a read write something (WITH d AS (DELETE ...),
# SELECT ... INTO, EXPLAIN ANALYZE runs the statement).
SQL_WRITE_WORDS = {
    "INTO",
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "UPSERT",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "GRANT",
    "REVOKE",
    "EXEC",
    "EXECUTE",
    "ANALYZE",
    "ANALYSE",
    "CALL",
    "COPY",
}
# Built-in functions that write, reach another server or run SQL handed to them. A function the
# database defines itself can write too, which this can't see.
SQL_WRITE_FUNCS = guard_common.lazy_compile(
    r"^(dblink\w*|lo_\w+|set_config|nextval|setval|load_file|load_extension|readfile|writefile|edit|"
    r"sys_\w+|xp_\w+|sp_\w+|query_to_xml\w*|cursor_to_xml\w*|\w*exec\w*|\w*write\w*|\w*import\w*|"
    r"\w*export\w*|pg_(terminate|cancel|reload|rotate|switch|create|drop|read|ls|stat_reset|file|promote|"
    r"logical|replication|advisory|try_advisory|backup|start|stop|import|export|copy|set|log|notify)\w*|"
    r"http\w*|net\.\w+|run_command\w*|system\$\w*|\w*notify\w*|\w*send\w*|\w*request\w*|\w*url\w*|"
    r"\w*shell\w*|\w*command\w*|\w*eval\w*|\w*query\w*)$",
    re.I,
)
# Functions a whole-server allow trusts in SQL: any other function call asks there. A named allow
# trusts every function the database has, which the docs say.
SQL_READ_FUNCS = {
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "coalesce",
    "nullif",
    "lower",
    "upper",
    "length",
    "char_length",
    "character_length",
    "octet_length",
    "substring",
    "substr",
    "trim",
    "ltrim",
    "rtrim",
    "btrim",
    "concat",
    "concat_ws",
    "replace",
    "round",
    "floor",
    "ceil",
    "ceiling",
    "abs",
    "sign",
    "mod",
    "power",
    "sqrt",
    "now",
    "current_date",
    "current_timestamp",
    "date_trunc",
    "date_part",
    "extract",
    "to_char",
    "to_date",
    "to_timestamp",
    "to_number",
    "cast",
    "convert",
    "greatest",
    "least",
    "array_agg",
    "string_agg",
    "json_agg",
    "jsonb_agg",
    "group_concat",
    "row_number",
    "rank",
    "dense_rank",
    "percent_rank",
    "cume_dist",
    "lag",
    "lead",
    "first_value",
    "last_value",
    "nth_value",
    "ntile",
    "percentile_cont",
    "percentile_disc",
    "stddev",
    "stddev_pop",
    "stddev_samp",
    "variance",
    "var_pop",
    "var_samp",
    "bool_and",
    "bool_or",
    "every",
    "generate_series",
    "unnest",
    "json_build_object",
    "jsonb_build_object",
    "json_build_array",
    "jsonb_build_array",
    "json_extract",
    "json_extract_path_text",
    "jsonb_extract_path_text",
    "to_json",
    "to_jsonb",
    "row_to_json",
    "array_length",
    "cardinality",
    "iif",
    "ifnull",
    "isnull",
    "if",
    "nvl",
    "date",
    "datetime",
    "strftime",
    "julianday",
    "left",
    "right",
    "position",
    "strpos",
    "split_part",
    "regexp_replace",
    "regexp_matches",
    "regexp_like",
    "regexp_substr",
    "format",
    "age",
    "md5",
    "lpad",
    "rpad",
    "reverse",
    "initcap",
    "date_add",
    "date_sub",
    "datediff",
    "dateadd",
    "timestamp",
    "interval",
    "typeof",
    "pg_typeof",
    "pg_size_pretty",
    "pg_relation_size",
    "pg_total_relation_size",
    "pg_column_size",
    "random",
    "uuid",
}
# Words that a bracket follows in plain SQL without being a function call.
SQL_NOT_FUNCS = {
    "in",
    "as",
    "on",
    "over",
    "filter",
    "using",
    "values",
    "exists",
    "any",
    "all",
    "some",
    "select",
    "from",
    "where",
    "and",
    "or",
    "not",
    "join",
    "when",
    "then",
    "else",
    "group",
    "by",
    "lateral",
    "union",
    "intersect",
    "except",
    "between",
    "like",
    "ilike",
    "having",
    "limit",
    "offset",
}
# Read functions whose names look like the families above (parse_url, json_query).
SQL_KNOWN_READS = {
    "parse_url",
    "url_decode",
    "url_encode",
    "urldecode",
    "urlencode",
    "json_query",
    "json_value",
    "jsonb_path_query",
    "jsonb_path_query_array",
    "jsonb_path_query_first",
    "json_exists",
}
SQL_WRITE_TEXT = guard_common.lazy_compile(
    r"\b(DELETE\s+(\S+\s+)?FROM|INSERT\s+(\w+\s+)?INTO|UPDATE\s+\S+.*\bSET\b|DROP\s+\w+|TRUNCATE\s+\w+|"
    r"ALTER\s+\w+\s+\w+|MERGE\s+INTO|COPY\s+\S+.*\b(FROM|TO)\b|CALL\s+[\w.$]+\s*\(|"
    r"ATTACH\s+(DATABASE\s+)?['\"]|DETACH\s+(DATABASE\s+)?\w+|GRANT\s+[\w ,]+\s+(ON|TO)\s|"
    r"REVOKE\s+[\w ,]+\s+(ON|FROM)\s|CREATE\s+(OR\s+REPLACE\s+)?(\w+\s+)?(TABLE|DATABASE|SCHEMA|INDEX|VIEW|"
    r"FUNCTION|PROCEDURE|TRIGGER|SEQUENCE|USER|ROLE|TYPE|EXTENSION|POLICY|SERVER|STAGE|TASK)\b(?!\s+of\b)|VACUUM\b|"
    r"EXEC(UTE)?\s+(sp_|xp_|IMMEDIATE|[\w.$@]+\s*(\(|;|$|USING\b|@|'|\d|\w+\s*,))|DO\s+\$|LOAD\s+DATA|"
    r"PRAGMA\s+\w+|SET\s+(ROLE|SESSION|GLOBAL|LOCAL|\w+\s*(=|TO\b))|RENAME\s+TABLE|LOCK\s+TABLES?|"
    r"CALL\s+[\w.$]+\s*(;|$)|(REPLACE|UPSERT)\s+(\w+\s+)?INTO|MERGE\s+(INTO\s+)?\S+\s+(AS\s+)?(\w+\s+)?USING|"
    r"INSERT\s+OVERWRITE|REFRESH\s+(MATERIALIZED|TABLE|DYNAMIC)|REINDEX\b|CLUSTER\s+([\w.]+\s*)?(USING\b|;|$)|"
    r"COMMENT\s+ON\s+\w+|UNLOAD\s*\()",
    re.I | re.S,
)
# Words that make text English rather than SQL, and SQL words that make it SQL whatever else it has.
ENGLISH_WORDS = {
    "the",
    "a",
    "an",
    "of",
    "me",
    "my",
    "your",
    "our",
    "their",
    "his",
    "her",
    "it",
    "them",
    "us",
    "him",
    "you",
    "please",
    "this",
    "these",
    "those",
    "we",
    "they",
    "i",
    "about",
}
# Words a statement needs after its verb to be SQL (an empty set: it needs a stage or a path, which
# has a symbol or a quote), and words after which a table or routine name goes.
SQL_OBJECTS = {
    "TABLE",
    "TABLES",
    "VIEW",
    "INDEX",
    "DATABASE",
    "SCHEMA",
    "FUNCTION",
    "PROCEDURE",
    "TRIGGER",
    "SEQUENCE",
    "USER",
    "ROLE",
    "TYPE",
    "EXTENSION",
    "POLICY",
    "SERVER",
    "STAGE",
    "TASK",
    "STREAM",
    "COLUMN",
    "CONSTRAINT",
    "MATERIALIZED",
    "TEMP",
    "TEMPORARY",
    "UNIQUE",
    "OR",
    "IF",
    "PIPE",
    "WAREHOUSE",
    "SHARE",
    "INTEGRATION",
    "CATALOG",
    "VOLUME",
    "MODEL",
    "EVENT",
    "PUBLICATION",
    "SUBSCRIPTION",
    "DOMAIN",
    "COLLATION",
    "RULE",
    "TABLESPACE",
    "OWNED",
    "PLUGIN",
    "LOGIN",
    "EXTERNAL",
}
SQL_NEEDS = {
    "UPDATE": {"SET"},
    "INSERT": {"INTO", "VALUES", "SELECT", "OVERWRITE", "DEFAULT"},
    "DELETE": {"FROM", "WHERE", "USING"},
    "CREATE": SQL_OBJECTS,
    "DROP": SQL_OBJECTS,
    "ALTER": SQL_OBJECTS,
    "GRANT": {"ON", "TO"},
    "REVOKE": {"ON", "FROM"},
    "LIST": set(),
    "LS": set(),
    "GET": set(),
    "PUT": set(),
    "REMOVE": set(),
    "RM": set(),
}
SQL_NAME_AFTER = SQL_OBJECTS | {
    "CALL",
    "EXEC",
    "EXECUTE",
    "NOTIFY",
    "LISTEN",
    "UNLISTEN",
    "FROM",
    "INTO",
    "JOIN",
    "UPDATE",
    "TRUNCATE",
    "ANALYZE",
    "OPTIMIZE",
    "VACUUM",
    "PURGE",
    "KILL",
    "DESCRIBE",
    "DESC",
    "USE",
    "ON",
    "TO",
    "LOCK",
    "CLUSTER",
    "REINDEX",
    "REFRESH",
    "BY",
    "USING",
    "AS",
    "EXISTS",
}
SQL_ALIAS_AFTER = {"FROM", "JOIN", "USING", "INTO", "UPDATE"}  # a table name, then maybe an alias (#448)
SQL_KEYWORDS = SQL_NAME_AFTER | {
    "ADD",
    "RENAME",
    "OWNER",
    "IF",
    "NOT",
    "CASCADE",
    "RESTRICT",
    "WITH",
    "FOR",
    "IN",
    "ALL",
    "PARTITION",
    "FULL",
    "VERBOSE",
    "FINAL",
    "WHERE",
    "SET",
    "VALUES",
    "SELECT",
    "RETURNING",
    "LIMIT",
    "GO",
    "AND",
    "OR",
    "COLUMN",
    "IS",
    "NULL",
}
# Characters some tools send before SQL that a database ignores (a byte-order mark, zero-width spaces).
SQL_INVISIBLE = "\ufeff\u200b\u200c\u200d\u2060"


def _sql_next(text: str, i: int, hash_comment: bool) -> str:
    """The first character from i on that isn't blank or inside a comment."""
    pattern = r"(\s|--[^\n]*(\n|$)|/\*.*?(\*/|$)" + (r"|#[^\n]*(\n|$)" if hash_comment else "") + ")*"
    return text[re.match(pattern, text[i:], re.S).end() + i :][:1]  # pyright: ignore[reportOptionalMemberAccess] - typed in #486


def _sql_strip(text: str, hash_comment: bool = True, backslash: bool = True) -> str | None:
    """SQL with its comments, strings and quoted names blanked out, or None when it holds a part
    that runs as SQL anyway (MySQL's /*! ... */) or a dollar-quoted body (DO $$ ... $$). Dialects
    differ on whether # starts a comment (MySQL) or is an operator (Postgres), and on whether a
    backslash escapes a quote, so the caller reads it each way."""
    if "/*!" in text or re.search(r"\$\w*\$", text):
        return None
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if text.startswith("--", i) or c == "#" and hash_comment:
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = len(text) if j < 0 else j + 2
            out.append(" ")
        elif c in "'\"`[":
            close = "]" if c == "[" else c
            j = i + 1
            while j < len(text):
                if text[j] == close and text[j + 1 : j + 2] == close and close != "]":
                    j += 2
                elif text[j] == "\\" and backslash and c in "'\"":
                    j += 2
                elif text[j] == close:
                    break
                else:
                    j += 1
            name = text[i + 1 : j]
            follows = _sql_next(text, j + 1, hash_comment)
            # A quoted name before a bracket or a dot is a function or its schema ("lo_export"(1),
            # "net"."http_post"(...), [xp_cmdshell]): keep it, so the function check sees it.
            out.append(
                f" {name}" if c != "'" and re.fullmatch(r"[A-Za-z_][\w$]*", name) and follows in ("(", ".") else " x "
            )
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def sql_read(text: str, funcs: set[str] | None = None) -> bool:
    """Every statement in this SQL only reads, however a dialect reads # and backslashes. With
    funcs, every function it calls must also be in that set."""
    text = text.strip(SQL_INVISIBLE + " \t\r\n")
    readings = {_sql_strip(text, h, b) for h in (True, False) for b in (True, False)}
    return bool(text) and None not in readings and all(_sql_read_one(r, funcs) for r in readings)  # pyright: ignore[reportArgumentType] - typed in #486


def _sql_read_one(stripped: str, funcs: set[str] | None) -> bool:
    statements = [st for st in stripped.split(";") if st.strip()]
    for st in statements:
        words = re.findall(r"[A-Za-z_][\w$]*", st)
        if not words or words[0].upper() not in SQL_READ_START:
            return False
        if {w.upper() for w in words} & SQL_WRITE_WORDS or re.search(
            r"\bFOR\s+(NO\s+KEY\s+)?(UPDATE|SHARE|KEY\s+SHARE)\b", st, re.I
        ):
            return False
        for m in re.finditer(r"([A-Za-z_][\w$]*(?:\s*\.\s*[A-Za-z_][\w$]*)*)\s*\(", st):
            f = re.sub(r"\s+", "", m.group(1))
            schema, _, last = f.lower().rpartition(".")
            before = re.findall(r"[A-Za-z_]\w*|[^\s\w]", st[: m.start()])
            # A word that a bracket may follow in plain SQL is still a call where a table or a
            # column goes (FROM within(1), JOIN lateral_fn(1), SELECT any(1)).
            keyword = (
                not schema
                and last in SQL_NOT_FUNCS
                and not (before and before[-1].upper() in ("FROM", "JOIN", ",", "SELECT", "DISTINCT"))
            )
            if keyword or not schema and last in SQL_KNOWN_READS:
                continue
            if SQL_WRITE_FUNCS.match(f) or SQL_WRITE_FUNCS.match(last):
                return False
            # A whole-server allow trusts only its read functions unqualified or from pg_catalog
            # (evil.count(*) is someone's own function).
            if funcs is not None and (last not in funcs or schema not in ("", "pg_catalog")):
                return False
    return bool(statements)


def _sql_start(text: str) -> bool:
    """Text that starts, after invisible characters, blank statements, comments and brackets, with
    a word that starts a SQL statement."""
    head = re.sub(r"^([\s;(" + SQL_INVISIBLE + r"]|--[^\n]*\n?|#[^\n]*\n?|/\*.*?\*/)+", "", text, flags=re.S)
    word = re.match(r"[A-Za-z_]+", head)
    return bool(word) and word.group(0).upper() in SQL_START or head.startswith("/*!")


# Added to a tier 2 ask, which an allow can cover (a hard stop's ask never gets it).
ALLOW_HINT = (
    " To let steps like this run with no prompt, add a [[guard.allow]] rule to guard.local.toml "
    "in the settings home (docs/guardrails.md)."
)
# Servers whose writes stay on this machine.
MCP_LOCAL_SERVERS = ("memory", "sequential-thinking", "sequential_thinking", "context7")


def _dry_run(seg: list[str]) -> bool:
    """`--dry-run`, `--dry-run=client|server`; `--dry-run=none` is a real run."""
    return any(t == "--dry-run" or (t.startswith("--dry-run=") and t.split("=", 1)[1] != "none") for t in seg)


def _words(segment: list[str], start: int) -> list[str]:
    return [t for t in segment[start:] if not t.startswith("-")]


def _subcommand(segment: list[str], start: int, known: set[str]) -> tuple[str | None, list[str]]:
    """First known subcommand after `start` (skips global flags and their values), plus what follows."""
    words = _words(segment, start)
    for n, word in enumerate(words):
        if word in known:
            return word, words[n + 1 :]
    return None, []


def _prog(tok: str) -> str:
    return tok.rsplit("/", 1)[-1]


def _name(tok: str) -> str:
    """A program's name as the guard compares it: no folder, lower case, no Windows launcher suffix
    (NPM.CMD, python.exe)."""
    name = _prog(tok.replace("\\", "/")).lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1", ".com"):
        name = name.removesuffix(suffix)
    return name


def _rm_recursive_force(seg: list[str], i: int) -> bool:
    recursive = force = False
    for flag in seg[i + 1 :]:
        if not flag.startswith("-") or flag == "--":
            break
        short = not flag.startswith("--")
        if flag == "--recursive" or (short and set("rR") & set(flag)):
            recursive = True
        if flag == "--force" or (short and "f" in flag):
            force = True
    return recursive and force


def _gh_api_write(seg: list[str], i: int) -> bool:
    rest = seg[i + 2 :]
    if "graphql" in _words(seg, i + 2)[:1]:
        # GraphQL always POSTs with -f; only mutations write. --input hides the body, so ask.
        return any(t == "--input" for t in rest) or any(re.search(r"\bmutation\b", t) for t in rest)
    for j, tok in enumerate(rest):
        if tok in GH_API_WRITE_FLAGS:
            return True
        method = None
        if tok in ("-X", "--method") and j + 1 < len(rest):
            method = rest[j + 1]
        elif tok.startswith("--method="):
            method = tok.split("=", 1)[1]
        elif tok.startswith("-X") and len(tok) > 2:
            method = tok[2:]
        if method and method.upper() != "GET":
            return True
    return False


def _aws_words(seg: list[str], i: int) -> list[str]:
    """The service and operation of `aws ...`, past global options and their values."""
    words, skip = [], False
    for tok in seg[i + 1 :]:
        if skip:
            skip = False
            continue
        if tok.startswith("--"):
            skip = "=" not in tok and tok not in AWS_VALUE_FLAGS_BOOLEAN and not words
            continue
        words.append(tok)
        if len(words) == 2:
            break
    return words


def _aws_write(seg: list[str], i: int) -> bool:
    words = _aws_words(seg, i)
    if len(words) < 2:
        return False
    service, op = words
    if service == "s3":
        return op in AWS_S3_WRITE
    return bool(AWS_WRITE_VERB.match(op))


GATE_APPROVE = (
    "gate-approve",
    "brainrc gate approve lets each step it names run once with no further prompt; check every one",
)
GUARD_MODE = ("guard-mode", "brainrc guard mode changes what the guard lets through with no prompt")
STEP_RULES = (GATE_APPROVE, GUARD_MODE)  # decided on tokens, not by a regex in RULES (#452)
# brainrc's gate or guard module, or its CLI, reached from code (#451): `import brainrc.gate`,
# `from brainrc import gate`, `from brainrc.cli import main`, `import_module('brainrc.' + 'gate')`.
BRAINRC_MODULE = guard_common.lazy_compile(
    r"\bbrainrc\.(gate|guard|cli)\b|\bfrom\s+brainrc\s+import\b[^;\n]*?\b(gate|guard|cli)\b"
    r"|\b(import_module|__import__)\s*\(\s*['\"]brainrc\b"
)
# The two rules' old whole-command patterns (#412, #414). They still apply unless every simple
# command only reads text (#452 round 2): a pipe into sh, an interpreter's -c, a pager or editor
# setting all run what they read, so quoted words there may be a command.
STEP_PATTERNS = (
    (*GATE_APPROVE, guard_common.lazy_compile(r"\bbrainrc\b" + SAME_CMD + r"\bgate\s+approve\b|\bbrainrc\.gate\b")),
    (*GUARD_MODE, guard_common.lazy_compile(r"\bbrainrc\b" + SAME_CMD + r"\bguard\s+mode\s+[^\s-]|\bbrainrc\.guard\b")),
)
# Programs that only read text or paths, so a quoted `brainrc gate approve` there is prose (#452).
# Pagers (less, more, man) and sort (--compress-program) can run commands, so they aren't here.
TEXT_PROGRAMS = {
    "grep",
    "egrep",
    "fgrep",
    "rg",
    "ag",
    "ack",
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "file",
    "stat",
    "tree",
    "echo",
    "printf",
    "diff",
    "du",
    "which",
    "type",
    "uniq",
    "cd",
    "pwd",
    "true",
}
# git counts only with its subcommand first (no `-c` that could set an alias or a hook) and one of these.
GIT_TEXT = {"commit", "log", "grep", "tag", "notes"}
# Options that make a text program run another one: man -P, git grep -O, git log --ext-diff, rg --pre.
# --output writes a file (`git log --output=.git/hooks/pre-commit`), which git may run later (#473).
RUNS_OPTIONS = (
    "-P",
    "-O",
    "--open-files-in-pager",
    "--ext-diff",
    "--textconv",
    "--pre",
    "--pager",
    "--exec",
    "--editor",
    "--output",
)
BRAINRC_PROGRAMS = ("brainrc", "brainrc.py", "brainrc.__main__", "brainrc.cli")


def _text_program(run: list[str]) -> bool:
    """True when the command run only reads text: a program in TEXT_PROGRAMS, or git with a text-only
    subcommand first, and no option that runs another program."""
    if not run:
        return False
    name = _name(run[0])
    if not (name in TEXT_PROGRAMS or (name == "git" and run[1:2] and run[1] in GIT_TEXT)):
        return False
    if name == "uniq" and len([t for t in run[1:] if not t.startswith("-") or t == "-"]) > 1:
        return False  # `uniq IN OUT` writes OUT (#473)
    if name == "tree" and any(
        t == "-o" or (t.startswith("-") and not t.startswith("--") and t.endswith("o")) for t in run[1:]
    ):
        return False  # `tree -o FILE` writes FILE
    return not any(_runs_option(t) for t in run[1:])


def _runs_option(token: str) -> bool:
    """An option that may run another program: -P or -O, also inside a bundle of short options
    (`git grep -nO'cmd'`), or a long one in RUNS_OPTIONS or a prefix of one, since git takes
    unambiguous abbreviations (`--open`, `--ext`) (#452 round 3)."""
    if token.startswith("--"):
        name = token.split("=", 1)[0]
        return len(name) > 2 and any(o.startswith(name) for o in RUNS_OPTIONS if o.startswith("--"))
    return token.startswith("-") and ("P" in token or "O" in token)


# Variables that make a text program run another one (a pager, an editor, git's config from the
# environment, a shell's start-up file), so `GIT_PAGER=x git log` isn't only reading text.
RUNS_VARS = guard_common.lazy_compile(
    r"^(GIT_\w*|\w*PAGER|\w*EDITOR|VISUAL|LESS\w*|RIPGREP_CONFIG_PATH|GREP_\w*|BASH_ENV|ENV|LD_\w+|DYLD_\w+"
    r"|PATH|IFS|SHELL\w*|\w*_COMMAND|\w*_PROGRAM|PS4|PYTHON\w*|PERL\w*|NODE_OPTIONS|RUBYOPT|\w*_TOOL_OPTIONS"
    r"|BROWSER|TERMINAL|MAN\w*|HOME|XDG_\w+|BRAINRC_\w+)="
)


def _reads_text(s: guard_common.Simple) -> bool:
    """The simple command only reads text and runs nothing: its program is in TEXT_PROGRAMS (or git
    with a text-only subcommand) with no option that runs another, no variable set before it that
    makes it run one (GIT_PAGER=...), and no redirect into a file, which may be a git hook it then
    runs (#452 rounds 2 and 3). Its heredoc isn't read: cat prints it, nothing runs it."""
    run = s.run
    prefix = s.words[: len(s.words) - len(run)]
    if not (run and _text_program(run) and not any(RUNS_VARS.match(w) for w in prefix) and not s.writes()):
        return False
    return s.into is None or s.into.fed or _reads_text(s.into)  # `echo x | uniq - .git/hooks/y` writes x


def _step_fallback(s: guard_common.Simple) -> list[tuple[str, str, str]]:
    """gate-approve and guard-mode by their whole-command patterns, unless the simple command only
    reads text, where the words can only be prose (#452 round 2). A command that writes a file, or
    pipes into a program that may, is read whole, prose and heredoc included: the file may be a
    script that runs later."""
    if _reads_text(s):
        return []
    leaks = s.writes() or (s.into is not None and not s.into.fed)  # into a file, or a program that may write one
    hide = set() if leaks else s.prose | s.opened
    texts = [" ".join(guard_common.PROSE if i in hide else w for i, w in enumerate(ws)) for ws in (s.words, s.raws)]
    if s.stdin and not s.fed:
        texts.append(s.stdin)
    return [
        (rule_id, reason, hit.group(0))
        for rule_id, reason, pattern in STEP_PATTERNS
        if (hit := next((m for t in texts if (m := pattern.search(t))), None))
    ]


def _brainrc_step(seg: list[str], i: int) -> tuple[str, str, str] | None:
    """gate-approve or guard-mode when seg[i] runs brainrc (`brainrc`, `scripts/brainrc.py`, or
    `python -m brainrc`, where brainrc is its own word). A quoted argument is one token, so
    `git commit -m 'brainrc gate approve'` and `grep 'brainrc guard mode' docs` never match (#452)."""
    name = _name(seg[i])
    if name not in BRAINRC_PROGRAMS and not name.startswith("$"):  # `$b gate approve` (#451)
        return None
    words = _words(seg, i + 1)
    if (
        name.startswith("$") is False
        and i
        and _name(seg[i - 1]) in ("xargs", "parallel")
        and (not words or words[-1:] == ["gate"] or words[-2:] == ["guard", "mode"] or words[-1:] == ["guard"])
    ):
        return (*GATE_APPROVE, "xargs brainrc")  # its words come from the input (#451)
    for k in range(len(words)):
        if words[k : k + 2] == ["gate", "approve"]:
            return (*GATE_APPROVE, "brainrc gate approve")
        if words[k : k + 2] == ["guard", "mode"] and len(words) > k + 2:
            return (*GUARD_MODE, "brainrc guard mode " + words[k + 2])
    return None


def _brainrc_module(seg: list[str]) -> tuple[str, str, str] | None:
    """Code that imports brainrc.gate or brainrc.guard (`python3 -c 'import brainrc.gate'`), unless
    the program run only takes text (`git commit -m`, `grep`)."""
    run = _command_run(seg)
    if not run or _text_program(run):
        return None
    for tok in run:
        if m := BRAINRC_MODULE.search(tok):
            return (*(GUARD_MODE if "guard" in (m.group(1), m.group(2)) else GATE_APPROVE), m.group(0))  # pyright: ignore[reportReturnType] - typed in #486
    return None


def _segment_reason(seg: list[str], raw: str) -> tuple[str, str, str] | None:
    """(rule id, reason, the words matched) for the first risky command in a simple command."""
    if found := _brainrc_module(seg):
        return found
    for i, tok in enumerate(seg):
        if found := _brainrc_step(seg, i):
            return found
        prog = _prog(tok)
        dry_run = _dry_run(seg)
        if prog == "rm" and _rm_recursive_force(seg, i):
            return "rm-rf", "rm -rf deletes files recursively", "rm -rf"
        if prog == "gh" and seg[i + 1 : i + 2] == ["api"] and _gh_api_write(seg, i):
            return "gh-api-write", "gh api call that writes to GitHub", "gh api"
        if prog == "kubectl" and not dry_run:
            sub, rest = _subcommand(seg, i + 1, KUBECTL_MUTATING | KUBECTL_READ)
            if sub in KUBECTL_MUTATING or (sub == "rollout" and rest[:1] and rest[0] in KUBECTL_ROLLOUT_MUTATING):
                return "kubectl-write", f"kubectl {sub} changes cluster state", f"kubectl {sub}"
        if prog == "helm" and not dry_run:
            sub, _ = _subcommand(seg, i + 1, HELM_MUTATING | HELM_READ)
            if sub in HELM_MUTATING:
                return "helm-write", f"helm {sub} changes a release", f"helm {sub}"
        if prog == "aws" and _aws_write(seg, i):
            return "aws-write", "AWS CLI call that changes resources", "aws " + " ".join(_aws_words(seg, i))
        if prog in MIGRATION_TOOLS and set(_words(seg, i + 1)) & MIGRATION_VERBS and not LOCAL_DB.search(raw):
            verbs = [w for w in _words(seg, i + 1) if w in MIGRATION_VERBS][:1]
            return "db-migration", "runs database migrations against a non-local database", " ".join([prog, *verbs])
        if prog == "psql" and SQL_WRITE.search(raw) and not LOCAL_DB.search(raw):
            return (
                "sql-write",
                "SQL that changes data or schema on a non-local database",
                "psql " + SQL_WRITE.search(raw).group(0).upper(),  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
            )
    return None


def reason_for(command: str, depth: int = 0) -> str | None:
    """Why the guard asks about command, or None."""
    found = rule_for(command, depth)
    return found[1] if found else None


UNREADABLE = ("unreadable", "the guard can't read this command whole")
READ_RULES = (UNREADABLE,)  # decided by the command reader, guard_common.read_command (#511)


def _rule_texts(s: guard_common.Simple) -> tuple[str, str]:
    """(the command from its program on, the whole simple command) as RULES read them: prose words
    and what it hands a shell masked (the shell's own reading of that text is judged instead), the
    program by its name (/usr/bin/git is git), and a heredoc fed to a program that runs it
    (python3 - <<EOF) after the words."""
    masked, run = s.masked(opened=True), s.run
    k = len(masked) - len(run)
    tail = masked[k:] if s.words[k:] == run else run  # `env -S 'x y'` runs words of its own
    run_text = " ".join([_name(tail[0]), *tail[1:]]) if tail else ""
    full = " ".join(masked)
    if s.stdin and not s.fed and (s.leaks or not (run and _text_program(run))):
        full += "\n" + s.stdin
    return run_text, full


def _rule_hits(s: guard_common.Simple):
    """(rule id, reason, the words matched) for each core rule the simple command trips."""
    texts = _rule_texts(s)
    for rule_id, pattern, reason in RULES:
        if m := next((m for t in texts if (m := re.search(pattern, t))), None):
            yield rule_id, reason, m.group(0)
    masked = s.masked(opened=True)
    if found := _segment_reason(masked, " ".join(masked)):
        yield found
    yield from _step_fallback(s)


def rule_for(command: str, depth: int = 0) -> tuple[str, str, str] | None:
    """(rule id, reason, the words matched) for the first core rule command trips, or None. A
    command the guard can't read trips "unreadable". depth is kept for callers; the reader goes
    through every level itself."""
    reading = guard_common.read_command(command)
    for s in reading.commands:
        for found in _rule_hits(s):
            return found
    if reading.unreadable:
        return (*UNREADABLE, reading.unreadable)
    return None


def mcp_reason(tool_name: str) -> str | None:
    """Ask before MCP tools that write to an outside system (create_pull_request, sendMessage, ...)."""
    parts = tool_name.split("__")
    if len(parts) < 3:
        return None
    server, tool = parts[1], parts[-1]
    if server.lower().endswith(MCP_LOCAL_SERVERS):
        return None
    words = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", tool)}
    if words & MCP_WRITE_WORDS:
        return f"MCP tool {tool} writes to {server}"
    return None


# Pack rules (#141). The [scope] evaluator below is a copy of brainrc/scope.py, which this hook can't
# import (it runs without brainrc installed); tests/test_scope.py checks the two agree.
SCOPE_KEYS = ("remotes", "paths", "kube_contexts", "aws_profiles", "tickets")
TICKET = guard_common.lazy_compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]*-\d+)(?![0-9])")
REMOTE_URL = guard_common.lazy_compile(r"^\s*url\s*=\s*(.+?)\s*$", re.I)
SECTION = guard_common.SECTION
WRAPPERS, ASSIGNMENT = guard_common.WRAPPERS, guard_common.ASSIGNMENT  # shared with guard_secrets


settings_home = guard_common.settings_home
normalize_remote = guard_common.normalize_remote
_git_dir = guard_common.git_dir
_read = guard_common.read


def _scope_values(key: str, cwd: Path) -> list[str]:
    if key == "remotes":
        git_dir = _git_dir(cwd)
        if git_dir is None:
            return []
        common = _read(git_dir / "commondir").strip()
        config_dir = (Path(common) if os.path.isabs(common) else git_dir / common) if common else git_dir
        urls, in_remote = [], False
        for line in _read(config_dir / "config").splitlines():
            if sec := SECTION.match(line):
                in_remote = sec.group(1).lower() == "remote"
            elif in_remote and (u := REMOTE_URL.match(line)):
                urls.append(u.group(1).strip('"'))
        return [v for u in urls for v in dict.fromkeys((u, normalize_remote(u)))]
    if key == "paths":
        return [os.path.normcase(str(p)) for p in (cwd, *cwd.parents)]
    if key == "kube_contexts":
        files = [f for f in os.environ.get("KUBECONFIG", "").split(os.pathsep) if f] or [
            str(Path.home() / ".kube" / "config")
        ]
        for f in files:
            for line in _read(Path(os.path.expanduser(f))).splitlines():
                if line.startswith("current-context:"):
                    value = line.split(":", 1)[1].split(" #", 1)[0].strip().strip("'\"")
                    if value:
                        return [value]
        return []
    if key == "aws_profiles":
        return [os.environ.get("AWS_PROFILE") or os.environ.get("AWS_DEFAULT_PROFILE") or "default"]
    if key == "tickets":
        git_dir = _git_dir(cwd)
        head = _read(git_dir / "HEAD").strip() if git_dir else ""
        branch = head[len("ref: refs/heads/") :] if head.startswith("ref: refs/heads/") else ""
        return list(dict.fromkeys(t.upper() for t in TICKET.findall(branch)))
    return []


def _scope_pattern(key: str, glob: str) -> str:
    if key == "paths":
        return os.path.normcase(os.path.normpath(os.path.expandvars(os.path.expanduser(glob))))
    return glob.lower() if key == "remotes" else glob.upper() if key == "tickets" else glob


def scope_applies(scope, cwd: Path, cache: dict) -> bool:
    """True when scope names no globs, or one of them matches where the command runs."""
    if not isinstance(scope, dict) or not any(scope.get(k) for k in SCOPE_KEYS):
        return True
    for key in SCOPE_KEYS:
        globs = scope.get(key)
        for glob in globs if isinstance(globs, list) else []:
            if key not in cache:
                cache[key] = _scope_values(key, cwd)
            pat = _scope_pattern(key, str(glob))
            if any(fnmatch.fnmatchcase(v.lower() if key == "remotes" else v, pat) for v in cache[key]):
                return True
    return False


_command_run, _split = guard_common.command_run, guard_common.split_words


def rule_matches(words: list[str], seg: list[str]) -> bool:
    """The program is words[0] (by name, any directory), and the rest follow it in order, each a glob."""
    run = _command_run(seg)
    if not run or not words or not fnmatch.fnmatchcase(_prog(run[0]), _prog(words[0])):
        return False
    rest = iter(run[1:])
    return all(any(fnmatch.fnmatchcase(tok, w) for tok in rest) for w in words[1:])


# Programs that run a command, file or code handed to them, so an allow never covers them: what they
# run isn't one the guard reads (`ssh host 'kubectl delete ns prod'`, `python3 -c ...`, `java -jar x`).
RUNNERS = {
    "sh",
    "bash",
    "zsh",
    "dash",
    "ksh",
    "fish",
    "csh",
    "tcsh",
    "pwsh",
    "powershell",
    "cmd",
    "eval",
    "exec",
    "xargs",
    "parallel",
    "watch",
    "ssh",
    "su",
    "sudo",
    "doas",
    "env",
    "nohup",
    "nice",
    "time",
    "timeout",
    "command",
    "builtin",
    "script",
    "busybox",
    "osascript",
    "node",
    "nodejs",
    "deno",
    "perl",
    "ruby",
    "php",
    "lua",
    "rscript",
    "r",
    "npx",
    "pnpx",
    "bunx",
    "uvx",
    "pipx",
    "tsx",
    "ts-node",
    "ts-node-esm",
    "esno",
    "vite-node",
    "babel-node",
    "coffee",
    "java",
    "javaw",
    "jshell",
    "jbang",
    "kotlin",
    "groovy",
    "scala",
    "scala-cli",
    "julia",
    "elixir",
    "iex",
    "erl",
    "escript",
    "guile",
    "racket",
    "tclsh",
    "expect",
    "awk",
    "gawk",
    "mawk",
    "nawk",
    "nix-shell",
    "dotnet-script",
    "nodemon",
    "ts-node-dev",
    "pm2",
    "forever",
    "mosh",
    "autossh",
    "sshpass",
    "rsh",
    "telnet",
    "irb",
    "pry",
    "jython",
    "wsl",
    "swift",
    "dart",
    "bb",
    "ghci",
    "runghc",
    "runhaskell",
    "sbcl",
    "clisp",
    "qjs",
    "nu",
    "xonsh",
    "elvish",
    "osh",
    "ysh",
    "gjs",
    "jjs",
    "rhino",
    "ocaml",
    "csi",
    "chez",
    "scheme",
    "ansible",
    "pdsh",
    "pssh",
    "clush",
    "tmux",
    "screen",
    "byobu",
    "nsenter",
    "chroot",
    "unshare",
    "setsid",
    "stdbuf",
    "ionice",
    "chrt",
    "taskset",
    "firejail",
    "bwrap",
    "proot",
    "systemd-run",
    "runuser",
    "sg",
    "strace",
    "ltrace",
    "gdb",
    "valgrind",
    "torsocks",
    "proxychains",
    "proxychains4",
    "distrobox",
    "toolbox",
    "flatpak-spawn",
    "dbus-run-session",
    "faketime",
}
# Interpreter families, with any build before the name (ipython, graalpy, truffleruby, jruby) and
# any version or build after it (python3.13t, python3-dbg, py3, node-22, node_22, php-cgi, bun1).
INTERPRETER = guard_common.lazy_compile(
    r"^(i|b|pt|graal|micro|circuit|truffle|j|iron|rust)?(python|py|pypy|ython|node|nodejs|bun|"
    r"deno|ruby|perl|php|lua|luajit|java|julia|tclsh|wish|pwsh|powershell|bash|zsh|ksh|dash|"
    r"fish|cscript|wscript|mshta|rscript)w?([-_.]?\d[\w.]*([-_][\w.]+)?|[-_](dbg|debug|cgi|cli|fpm))?$"
)
# Programs that run named targets: an allow for one target covers only options after it, never
# another target (`make test` doesn't cover `make test deploy`).
TARGET_RUNNERS = {
    "make",
    "gmake",
    "just",
    "rake",
    "task",
    "npm",
    "pnpm",
    "yarn",
    "bun",
    "invoke",
    "nox",
    "tox",
    "uv",
    "poetry",
    "pdm",
    "hatch",
    "go",
    "cargo",
    "pipenv",
    "conda",
    "mamba",
    "micromamba",
    "rye",
    "pixi",
    "bundle",
    "mise",
    "nix",
    "dotnet",
    "pip",
    "pip3",
    "gem",
    "composer",
    "brew",
}
# Words that make a program fetch and run any package or command (`npm exec`, `pnpm dlx`, `uv tool
# run`, `npm init <pkg>`, `docker exec`): an allow never covers them, wherever they stand
# (`pnpm --filter web exec`, `yarn workspace web dlx`). create and init do so only with a word after.
RUNNER_EXEC = {
    "npm": {"exec", "x", "create", "init"},
    "pnpm": {"exec", "dlx", "create", "init"},
    "yarn": {"exec", "dlx", "create", "init", "node"},
    "bun": {"x", "create", "init"},
    "uv": {"tool"},
    "go": {"tool"},
    "mise": {"exec", "x"},
    "dotnet": {"exec", "tool"},
    "nix": {"shell", "develop"},
    "docker": {"exec"},
    "podman": {"exec"},
    # remote shells, like ssh: heroku run, gcloud compute ssh, az ssh, fly ssh console
    "heroku": {"run", "run:detached", "run:inside", "ps:exec", "console"},
    "gcloud": {"ssh"},
    "az": {"ssh", "run-command"},
    "fly": {"ssh", "console", "exec"},
    "flyctl": {"ssh", "console", "exec"},
    "docker-compose": {"exec", "run"},
    "podman-compose": {"exec", "run"},
    "railway": {"run", "shell"},
    "composer": {"exec", "run", "run-script"},
}
# Words that open a shell or run a command anywhere, on any program (`doctl compute ssh`,
# `multipass exec`, `lxc exec`, `rails console`): an allow never covers them either.
ANY_EXEC = {"exec", "ssh", "shell", "console", "run-command", "attach", "rsh", "enter"}
# Programs whose first words are targets, patterns or paths, never a subcommand that opens a shell.
NOT_SUBCOMMANDS = {
    "make",
    "gmake",
    "just",
    "rake",
    "task",
    "invoke",
    "nox",
    "tox",
    "grep",
    "egrep",
    "fgrep",
    "rg",
    "ag",
    "ack",
    "ls",
    "cat",
    "find",
    "fd",
    "git",
    "head",
    "tail",
    "less",
    "more",
    "wc",
    "file",
    "stat",
    "tree",
    "echo",
    "printf",
    "pytest",
    "jest",
    "vitest",
    "sed",
    "diff",
    "du",
    "which",
    "type",
    "man",
    "touch",
    "mkdir",
    "cp",
    "mv",
    "open",
    "code",
    "vim",
    "nvim",
    "nano",
}
EXEC_WITH_WORD = {"create", "init"}
# Words after which the next word names the file, package, image or program to run (`uv run x.py`,
# `go run /tmp/x`, `bundle exec rspec`, `docker run img`); bun also runs a file named first
# (`bun x.ts`). An allow names that word literally, never a program that runs whatever it's given,
# and every option before it must be one brainrc knows takes no value (`uv run --python 3.12 x`).
RUN_WORDS = {
    "uv": {"run"},
    "go": {"run"},
    "poetry": {"run"},
    "pdm": {"run"},
    "hatch": {"run"},
    "bun": {"run"},
    "pipenv": {"run"},
    "conda": {"run"},
    "mamba": {"run"},
    "micromamba": {"run"},
    "rye": {"run"},
    "pixi": {"run", "exec"},
    "bundle": {"exec"},
    "nix": {"run"},
    "dotnet": {"run"},
    "docker": {"run"},
    "podman": {"run"},
}
# Words after which the next words name packages to install, whose install scripts run as you
# (`npm install <pkg>`, `pip install <pkg>`): an allow names those packages, never a glob or nothing.
NPM_INSTALL = {
    "i",
    "in",
    "ins",
    "inst",
    "insta",
    "instal",
    "install",
    "isnt",
    "isnta",
    "isntal",
    "isntall",
    "add",
    "link",
    "ln",
    "install-test",
    "it",
}
INSTALL_WORDS = {
    "npm": NPM_INSTALL,
    "pnpm": {"add", "install", "i", "link", "ln"},
    "yarn": {"add", "link"},
    "bun": {"add", "install", "i"},
    "pip": {"install", "download"},
    "pip3": {"install", "download"},
    "uv": {"add", "install"},
    "cargo": {"install", "add", "binstall"},
    "go": {"install", "get", "download"},
    "gem": {"install"},
    "poetry": {"add"},
    "pdm": {"add"},
    "pipenv": {"install"},
    "rye": {"add"},
    "conda": {"install"},
    "mamba": {"install"},
    "micromamba": {"install"},
    "pixi": {"add"},
    "brew": {"install"},
    "composer": {"require"},
    "dotnet": {"add"},
    "bundle": {"add", "install"},
}
# Package managers, and the first word that makes any of them fetch, update or link packages
# (`npm up`, `pnpm update`, `yarn up`, `bun link`, `bundle update`, `uv sync`).
PACKAGE_MANAGERS = {
    "npm",
    "pnpm",
    "yarn",
    "bun",
    "pip",
    "uv",
    "cargo",
    "go",
    "gem",
    "poetry",
    "pdm",
    "pipenv",
    "rye",
    "conda",
    "mamba",
    "micromamba",
    "pixi",
    "brew",
    "composer",
    "dotnet",
    "bundle",
    "apt",
    "apt-get",
    "aptitude",
    "dnf",
    "yum",
    "zypper",
    "apk",
    "port",
    "choco",
    "winget",
    "scoop",
    "snap",
    "flatpak",
    "mise",
    "asdf",
    "rustup",
    "volta",
    "nvm",
    "pyenv",
    "rbenv",
    "sdk",
    "nix-env",
    "pkg",
    "pkgin",
    "opam",
    "cabal",
    "stack",
    "luarocks",
    "cpanm",
    "cpan",
    "deno",
    "jbang",
}
PACKAGE_INSTALL = guard_common.lazy_compile(
    r"i|in|ins\w*|isnt\w*|\w*install\w*|add|update|udpate|upgrade|up|link|ln|require|sync|"
    r"download|ci|it|binstall|tap|fetch|pull|use|global|plugin",
    re.I,
)
# Options that point a command at another repository, cluster or account than where it runs, so an
# allow's scope can't vouch for it.
ELSEWHERE = {
    "-R",
    "--repo",
    "--context",
    "--kube-context",
    "--kubeconfig",
    "--cluster",
    "--profile",
    "--git-dir",
    "--work-tree",
    "--server",
    "--hostname",
}


# The options a target runner may take after an allow's words: they change output or speed, never
# which file, folder, shell or code it runs. Any other option needs the allow to name it.
RUNNER_SAFE = {
    "make": {
        "-k",
        "--keep-going",
        "-s",
        "--silent",
        "--quiet",
        "-n",
        "--dry-run",
        "--just-print",
        "-B",
        "--always-make",
        "-w",
        "--print-directory",
        "--no-print-directory",
        "-j",
        "--jobs",
    },
    "just": {"-q", "--quiet", "-n", "--dry-run", "-v", "--verbose"},
    "rake": {"-q", "--quiet", "-s", "--silent", "-t", "--trace", "-n", "--dry-run"},
    "task": {"-s", "--silent", "-v", "--verbose", "-p", "--parallel"},
    "npm": {"-s", "--silent", "-q", "--quiet", "--if-present", "--loglevel"},
    "pnpm": {"-s", "--silent", "--if-present"},
    "yarn": {"-s", "--silent"},
    "bun": {"--silent"},
    "invoke": {"-e", "--echo"},
    "nox": {"-r", "-R", "--reuse-existing-virtualenvs", "--no-install"},
    "tox": {"-q", "-v", "-r", "--recreate"},
    "uv": {"-q", "--quiet", "--frozen", "--locked", "--offline", "--no-sync"},
    "poetry": {"-q", "--quiet"},
    "pdm": {"-q", "--quiet"},
    "hatch": {"-q", "--quiet"},
    "go": {"-v", "-race", "-short", "-count", "-run", "-timeout", "-cover", "-failfast"},
    "cargo": {
        "-q",
        "--quiet",
        "-v",
        "--verbose",
        "--release",
        "--locked",
        "--frozen",
        "--offline",
        "-j",
        "--jobs",
        "--workspace",
        "--all-features",
        "--no-fail-fast",
    },
}
RUNNER_SAFE["gmake"] = RUNNER_SAFE["make"]


def runner_option_safe(prog: str, tok: str) -> bool:
    """An option after a target runner's words that can't point it at other files or code."""
    safe = RUNNER_SAFE.get(prog, set())
    if tok.split("=", 1)[0] in safe:
        return True
    if tok.startswith("--") or prog == "go":
        return False
    if prog in ("make", "gmake") and re.fullmatch(r"-j\d*", tok):
        return True
    return len(tok) > 1 and all(f"-{c}" in safe for c in tok[1:])  # -ks bundles safe letters


def _glob(word: str) -> bool:
    return bool(set(word) & set("*?["))


# Safe options that take a value as the next word: the run-slot scan can't tell that value from
# what runs, so it treats them as unknown there.
RUNNER_SAFE_VALUE = {"-count", "-run", "-timeout", "--loglevel", "-j", "--jobs"}


def hole(words: list[str], open_at: set[int], tail_open: bool = False) -> tuple[str, int] | None:
    """Why these words leave open what a program runs or installs, as (kind, index), or None.
    Word i is open when i is in open_at (a glob, or a word past an allow's own); tail_open means any
    word may follow the last one. Kinds: exec (a word that runs any package or command), option (an
    option before what runs that brainrc can't classify), slot (what runs is open, or a program
    that runs anything), install (packages to install left open)."""
    if not words:
        return None
    prog = _canon(words[0])
    pos = [i for i in range(1, len(words)) if not words[i].startswith("-")]
    # A subcommand stands in the first two plain words, not as an option's value (--bin shell).
    subs = [i for i in pos if not (words[i - 1].startswith("-") and "=" not in words[i - 1])][:2]
    for n, i in enumerate(pos):
        if (
            words[i] in RUNNER_EXEC.get(prog, ())
            and (words[i] not in EXEC_WITH_WORD or n + 1 < len(pos) or tail_open)
            or i in subs
            and words[i] in ANY_EXEC
            and words[i] not in RUN_WORDS.get(prog, ())
            and prog not in NOT_SUBCOMMANDS
        ):
            return "exec", i
    run_at = next((i for i in pos if words[i] in RUN_WORDS.get(prog, ())), None)
    if run_at is not None or (prog == "bun" and pos):
        scan_to = run_at if run_at is not None else pos[0]
        slot = run_at + 1 if run_at is not None else pos[0]
        for i in range(1, scan_to):
            if words[i].startswith("-") and not _safe_flag(prog, words[i]):
                return "option", i
        while slot < len(words) and words[slot].startswith("-"):
            if words[slot] == "--":
                slot += 1
                break
            if not _safe_flag(prog, words[slot]):
                return "option", slot
            slot += 1
        if slot >= len(words):
            if tail_open:
                return "slot", slot
        elif slot in open_at or _glob(words[slot]) or _runs_anything(words[slot]):
            return "slot", slot
    for n, i in enumerate(pos):
        # An option before the subcommand may or may not take a value (npm -g i, npm --prefix x i).
        if (
            words[i] in INSTALL_WORDS.get(prog, ())
            or i in set(subs) | set(pos[:2])
            and prog in PACKAGE_MANAGERS
            and PACKAGE_INSTALL.fullmatch(words[i])
        ):
            later = [j for j in pos[n + 1 :] if words[j] not in INSTALL_WORDS.get(prog, ())]
            if any(j in open_at or _glob(words[j]) for j in later) or tail_open:
                return "install", i
            break
    return None


def _canon(tok: str) -> str:
    """A program's name with its versioned or alias spelling folded (pip3.12 is pip, bundler is bundle)."""
    name = _name(tok)
    if re.fullmatch(r"pip\d[\d.]*", name):
        return "pip"
    return {"bundler": "bundle"}.get(name, name)


def _safe_flag(prog: str, tok: str) -> bool:
    """An option before what runs that takes no value and can't change what runs."""
    return runner_option_safe(prog, tok) and ("=" in tok or tok not in RUNNER_SAFE_VALUE)


def _runs_anything(word: str) -> bool:
    """A word naming a program that runs what it's handed, or runs packages or targets itself."""
    name = _canon(word)
    return runner(name) or name in TARGET_RUNNERS or name in RUN_WORDS or name in RUNNER_EXEC


def runner(prog: str) -> bool:
    name = _name(prog)
    # bun is an interpreter, but `bun test` and `bun run x` are its own targets (see RUN_WORDS).
    return name in RUNNERS or bool(INTERPRETER.match(name)) and name not in TARGET_RUNNERS


def allow_matches(words: list[str], seg: list[str]) -> bool:
    """An allow's words against a simple command run as written: word n of the rule (a glob) matches
    word n of the command, so the rule is a prefix of it. The program is matched by name and is
    never one that runs a command handed to it; after a target runner's words only options follow."""
    if not seg or not words or len(seg) < len(words) or runner(_prog(seg[0])):
        return False
    if not fnmatch.fnmatchcase(_name(seg[0]), _name(words[0])):
        return False
    if not all(fnmatch.fnmatchcase(tok, w) for tok, w in zip(seg[1:], words[1:])):
        return False
    prog = _name(seg[0])
    if hole(seg, {i for i in range(len(seg)) if i >= len(words) or _glob(words[i])}):
        return False  # `uv run *` doesn't cover `uv run /tmp/x.py`; nothing covers `uv run bash`
    if prog in TARGET_RUNNERS:
        # Words the allow spells out are its own choice; a glob word and every word after the
        # allow's must be a safe option (`npm run test --node-options=...` runs other code).
        # A glob word never covers an option or a variable (`make test-*` and `test---eval=x`).
        globbed = [t for t, w in zip(seg[1:], words[1:]) if set(w) & set("*?[") and (t.startswith("-") or "=" in t)]
        return all(t.startswith("-") and runner_option_safe(prog, t) for t in seg[len(words) :]) and all(
            t.startswith("-") and runner_option_safe(prog, t) for t in globbed
        )
    return True


def elsewhere(seg: list[str]) -> bool:
    """The command names another repository, cluster or account with an option (-R acme/x, --context=prod)."""
    return any(t.split("=", 1)[0] in ELSEWHERE or (t.startswith("-R") and not t.startswith("--")) for t in seg[1:])


def tool_matches(tool_name: str, glob: str) -> bool:
    """An MCP tool rule's glob against a tool's full name. Codex names a server's tools with `-`
    turned into `_` (mcp__acme_jira__…), so a rule written as Claude Code names them
    (mcp__acme-jira__…) must match either way."""
    return fnmatch.fnmatchcase(tool_name, glob) or fnmatch.fnmatchcase(
        tool_name.replace("-", "_"), glob.replace("-", "_")
    )


def pack_rule(tool_name: str, command: str, rules: list[dict], cwd) -> dict:
    """{"deny": (pack, reason, words), "ask": ...} for the first rule of each kind that matches this
    call where it runs, words being the rule's own (its match or tool); {} when none does. A command
    rule's scope is checked where each matching simple command runs (after its cd), and a deny or
    ask applies wherever the guard can't follow."""
    where = Path(os.path.abspath(str(cwd))) if cwd else Path.cwd()
    if tool_name == "Bash":
        found_places = _placed(guard_common.read_command(command), where)
        hits = [
            (r, [w for s, w in found_places if rule_matches([str(x) for x in r["match"]], s.words)])
            for r in rules
            if isinstance(r.get("match"), list) and r["match"]
        ]
        hits = [(r, places) for r, places in hits if places]
    else:
        hits = [(r, [where]) for r in rules if isinstance(r.get("tool"), str) and tool_matches(tool_name, r["tool"])]
    found, cache = {}, {}
    for rule, places in hits:
        action = rule["action"]
        if action in found:
            continue
        if any(p is None or scope_applies(rule.get("scope"), p, cache) for p in places):
            words = " ".join(map(str, rule["match"])) if isinstance(rule.get("match"), list) else str(rule.get("tool"))
            found[action] = (str(rule.get("pack", "a")), str(rule.get("reason", "a pack guard rule")), words)
    return found


def _placed(reading: guard_common.Reading, cwd: Path) -> list[tuple[guard_common.Simple, Path | None]]:
    """Each simple command with the folder it runs in: those as written follow their `cd`s, and an
    inner one (sh -c, $(...)) is placed where the hook runs, as the guard has always read it."""
    top = [s for s in reading.commands if s.depth == 0 and s.via != "unread"]
    wheres = dict(zip(map(id, top), _wheres(reading, top, cwd)))
    return [(s, wheres.get(id(s), cwd)) for s in reading.commands]


# Commands that change nothing outside the working tree: a command made only of these, allowed or
# tier 1 steps may run with no prompt (`cd repo && git add -A && git commit -m x && git push`).
INERT = {"cd", "pushd", "popd", "pwd", "true", "echo", "printf", "sleep", "test"}
# git subcommands that change nothing outside the checkout, each with the only options it may carry
# (an option such as fetch --upload-pack or diff --output can run a program or write a file).
INERT_GIT = {
    "status": {"-s", "--short", "-b", "--branch", "--porcelain", "-sb"},
    "add": {"-A", "--all", "-u", "--update", "-N", "--intent-to-add", "--"},
    "commit": {"-m", "-a", "-am", "-q", "--quiet", "-s", "--signoff", "--no-edit", "--amend", "--allow-empty"},
    "fetch": {"-q", "--quiet", "--prune", "-p", "--tags", "--all"},
    "log": {"--oneline", "--stat", "--graph", "--decorate", "--format", "--pretty", "-n", "--max-count", "-p"},
    "diff": {
        "--stat",
        "--cached",
        "--staged",
        "--name-only",
        "--name-status",
        "--quiet",
        "--exit-code",
        "--check",
        "--",
    },
    "show": {"--stat", "--name-only", "--oneline", "--format", "--pretty"},
    "rev-parse": {"--abbrev-ref", "--show-toplevel", "--git-dir", "--verify", "--short", "--is-inside-work-tree"},
}
INERT_GIT_VALUE = {"-m", "-n", "--max-count"}  # options whose value is the next word


class Finding:
    """One risky step: its rule, why, the words matched, its tier and its simple command (None when
    the guard can't tell which command it is in, which never counts as covered)."""

    def __init__(
        self,
        rule: str,
        reason: str,
        words: str,
        tier: str,
        simple: guard_common.Simple | None,
        where: Path | None = None,
    ):
        self.rule, self.reason, self.words, self.tier, self.simple = rule, reason, words, tier, simple
        self.seg = simple.words if simple is not None else None
        self.where = where  # the folder the command runs in; None when the guard can't follow it


def _through_another(s: guard_common.Simple) -> bool:
    """The command runs through a wrapper or a shell it was handed to, or holds a substitution. One
    run for its output alone (`echo $(git push)`) runs as written."""
    return s.run != s.words or (s.depth > 0 and s.via != "$()") or any(guard_common.SUBSTITUTED in w for w in s.words)


def _classify(rule_id: str, reason: str, words: str, s: guard_common.Simple, cwd: Path | None) -> Finding:
    run = s.run
    if rule_id in ("git-push", "gh-pr"):
        if rule_id == "gh-pr":
            level, why = guard_tiers.gh_pr(run)
        elif cwd is None:
            level, why = guard_tiers.TIER2, "git push after a cd the guard can't follow"
        else:
            level, why = guard_tiers.push(run, cwd)
        if s.depth and s.via != "$()":
            level, why = HARD, why + ", in text handed to a shell"  # as when the guard read only the outer command
        elif level == TIER1 and _through_another(s):
            level, why = guard_tiers.TIER2, why + ", run through another command"
        return Finding(rule_id, f"{reason} ({why})", words, level, s, cwd)
    return Finding(rule_id, reason, words, guard_tiers.tier(rule_id), s, cwd)


def _wheres(reading: guard_common.Reading, top: list[guard_common.Simple], cwd: Path) -> list[Path | None]:
    """The directory each simple command as written runs in, following `cd dir` before it; None after
    a cd the guard can't follow (no argument, `cd -`, a variable, pushd and popd, one inside
    parentheses, or one whose folder has a backslash, which may be a bare Windows path)."""
    found, here, grouped = [], cwd, "(" in reading.flow
    for s in top:
        found.append(here)
        if s.words and _prog(s.words[0]) in ("cd", "pushd", "popd"):
            args = [(a, raw) for a, raw in zip(s.words[1:], s.raws[1:]) if not a.startswith("-")]
            plain = (
                _prog(s.words[0]) == "cd"
                and len(args) == 1
                and "$" not in args[0][0]
                and "\\" not in args[0][1]
                and not grouped
            )
            here = here / os.path.expanduser(args[0][0]) if plain and here is not None else None
    return found


def findings(command: str | guard_common.Reading, cwd: Path, depth: int = 0) -> list[Finding]:
    """Every risky step in command, each tied to its simple command. A command the guard can't read
    adds a hard stop, so nothing it missed is ever covered."""
    reading = command if isinstance(command, guard_common.Reading) else guard_common.read_command(command)
    found: list[Finding] = []
    for s, where in _placed(reading, cwd):
        for rule_id, reason, words in _rule_hits(s):
            if rule_id in ("gate-approve", "guard-mode") and any(f.rule == rule_id and f.simple is s for f in found):
                continue
            found.append(_classify(rule_id, reason, words, s, where))
    if reading.unreadable:
        found.append(Finding(*UNREADABLE, reading.unreadable, HARD, None))
    return found


def _plain(s: guard_common.Simple | None) -> bool:
    """A simple command run as written: no VAR=value, wrapper, inner shell or substitution."""
    return (
        s is not None
        and bool(s.words)
        and not _through_another(s)
        and not s.depth
        and not s.opened
        and s.via != "unread"
    )


def _allowed_by(s: guard_common.Simple | None, allows: list[dict], where: Path | None, cache: dict) -> dict | None:
    """The first allow that covers s where it runs. A scoped allow needs the folder the command
    runs in, and never covers a command pointed elsewhere (-R acme/other, --context prod)."""
    if s is None or not _plain(s):
        return None
    seg = s.words
    for r in allows:
        if not (isinstance(r.get("match"), list) and r["match"] and allow_matches([str(w) for w in r["match"]], seg)):
            continue
        if r.get("scope") is not None:
            parsed = guard_tiers.git_args(seg)
            here = where / parsed[1] if where is not None and parsed and parsed[1] else where
            if here is None or elsewhere(seg) or not scope_applies(r.get("scope"), here, cache):
                continue
        return r
    return None


def _inert(s: guard_common.Simple) -> bool:
    if not _plain(s):
        return False
    seg = s.words
    if _prog(seg[0]) in INERT:
        return True
    parsed = guard_tiers.git_args(seg)
    if not (parsed and parsed[0] and parsed[2] and parsed[0][0] in INERT_GIT):
        return False
    args, allowed, skip = parsed[0], INERT_GIT[parsed[0][0]], False
    for a in args[1:]:
        if skip:
            skip = False
        elif a.startswith("-"):
            name = a.split("=", 1)[0]
            if not (name in allowed or (a[1:].isdigit() and parsed[0][0] == "log")):
                return False
            skip = name in INERT_GIT_VALUE and "=" not in a
        elif parsed[0][0] == "fetch" and (":" in a or a.startswith((".", "/", "~")) or "$" in a):
            return False  # a URL, a path or a refspec: fetch from or into somewhere else
    return True


def assess_bash(command: str, conf: dict, cwd: Path) -> tuple[str, str, str, str] | None:
    """(decision, rule, words, message) for a shell command, or None for no opinion. Order: a pack's
    deny, a hard stop, a pack's ask, a step no allow covers, then allow when every simple command
    is allowed, tier 1 or inert."""
    rules = conf["rules"]
    found = pack_rule("Bash", command, rules, cwd) if rules else {}
    if "deny" in found:
        pack, reason, words = found["deny"]
        return (
            "deny",
            f"pack:{pack}",
            words,
            f"brainrc guard ({pack} pack): {reason}. The {pack} pack doesn't allow this.",
        )
    reading = guard_common.read_command(command)
    plain = guard_tiers.plain(reading)
    items = findings(reading, cwd)
    ask = lambda f: (  # noqa: E731 - a one-line verdict shape, read with the code around it
        "ask",
        f.rule,
        f.words,
        f"brainrc guard: {f.reason}. Confirm this is approved.{ALLOW_HINT if f.tier == TIER2 else ''}",
    )
    hard = [f for f in items if f.tier == HARD]
    if hard:  # an approval's own prompt names it, whatever else matched
        return ask(next((f for f in hard if f.rule == "gate-approve"), hard[0]))
    if "ask" in found:
        pack, why, words = found["ask"]
        return "ask", f"pack:{pack}", words, f"brainrc guard: {why} ({pack} pack). Confirm this is approved."
    strict = conf["mode"] == "strict"
    allows = [] if strict else [r for r in rules if r.get("action") == "allow"]
    cache, credit = {}, None
    if items:
        import guard_gate  # only a command with a risky step can need an approval: loading it costs ms (#430)
    gate, taken, trusted = (guard_gate.load() if items else None), [], []
    for f in items:
        if f.tier == TIER1 and not strict:
            continue
        if rule := _allowed_by(f.simple, allows, f.where, cache):
            credit = credit or rule
            continue
        step = gate.find(f.seg, f.where, taken) if gate and f.seg and _plain(f.simple) else None
        if step is not None:
            taken.append(step)
        elif conf["mode"] == "trusted" and gate and f.tier == TIER2 and gate.holds(f.where):
            trusted.append(f)  # trusted mode: a tier 2 step inside a run a person approved today
        else:
            return ask(f)
    if not plain or (strict and not taken):
        return None
    risky = [f.simple for f in items]
    for s, where in _placed(reading, Path(os.path.abspath(str(cwd)))):
        known = any(s is r for r in risky) or _inert(s)
        rule = None if known else _allowed_by(s, allows, where, cache)
        if not (rule or known):
            return None
        credit = credit or rule
    if taken:
        if not gate.use(  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
            taken
        ):  # unrecorded, a step could run twice
            return ask(items[0])
        f = items[0]
        steps = ", ".join(str(i + 1) for i in sorted(taken))
        return (
            "allow",
            "gate-approved",
            f.words,
            f"brainrc guard: {f.reason}, approved at the gate (step {steps} of {len(gate.steps)}, once).",  # pyright: ignore[reportOptionalMemberAccess] - typed in #486
        )
    if trusted:
        f = trusted[0]
        return (
            "allow",
            "trusted-run",
            f.words,
            f"brainrc guard: {f.reason}, allowed (trusted mode, inside a Gatework run approved at its gate).",
        )
    if credit:
        pack = str(credit.get("pack", "a"))
        return (
            "allow",
            f"allow:{pack}",
            " ".join(map(str, credit["match"])),
            f"brainrc guard: allowed by the {pack} rules ({credit.get('reason', '')}).",
        )
    if items:
        f = items[0]
        return "allow", f.rule, f.words, f"brainrc guard: {f.reason}, allowed ({conf['mode']} mode)."
    return None


def pinned_hints(tool_name: str) -> dict | None:
    """The annotation hints `brainrc pin-mcp` recorded for this tool, after the user approved its
    server's tools; None when it has none (or the pins can't be read), so the verb list decides."""
    parts = tool_name.split("__")
    if len(parts) != 3:
        return None
    try:
        data = json.loads((guard_common.settings_home() / "mcp-pins.json").read_text(encoding="utf-8"))
        marks = data["servers"][parts[1]]["annotations"][parts[2]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return marks if isinstance(marks, dict) and marks else None


def _mcp_why(tool_name: str, hints: dict | None = None) -> tuple[str | None, str | None, bool]:
    """(rule, reason, read_only) for an MCP tool: from its pinned hints (or `hints`, the ones
    pin-mcp is about to pin), else from its name. MCP's defaults hold for a missing hint: a write
    is destructive and open-world unless it says not."""
    hints = pinned_hints(tool_name) if hints is None else hints or None
    if hints is None:
        why = mcp_reason(tool_name)
        return ("mcp-write" if why else None), why, False
    server, tool = tool_name.split("__")[1:]
    if hints.get("readOnlyHint") is True:
        return None, None, True
    if hints.get("destructiveHint", True) is not False:
        return "mcp-destructive", f"MCP tool {tool} can delete or overwrite data in {server}, by its annotations", False
    if hints.get("openWorldHint", True) is not False:
        return "mcp-open-world", f"MCP tool {tool} writes to systems outside {server}, by its annotations", False
    return None, None, False


def _stem_in(word: str, words: set[str]) -> str | None:
    """The word of `words` a tool-name word is, plural or not (replies is reply)."""
    for stem in (
        word,
        word.removesuffix("s"),
        word.removesuffix("es"),
        word[:-3] + "y" if word.endswith("ies") else "",
    ):
        if stem in words:
            return stem
    return None


def _hard_word(word: str) -> str | None:
    return _stem_in(word, MCP_HARD_WORDS)


def _tool_words(tool_name: str) -> tuple[list[str], list[str]]:
    """(server, tool) of an MCP tool name, each as lower-case words (slackGetMessages: slack, get, messages)."""
    parts = tool_name.split("__")
    split = lambda text: [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", text)]  # noqa: E731
    return split(parts[1]) if len(parts) > 2 else [], split(parts[-1])


def mcp_read(tool_name: str) -> bool:
    """A tool whose name starts, after the server's own name, with a read word, has one step and
    no word that changes anything (get_update, find_replace, read_write_file): the only kind a
    whole-server allow (mcp__acme__*) covers."""
    server, words = _tool_words(tool_name)
    while words and words[0] in server:
        words = words[1:]
    return (
        bool(words)
        and words[0] in MCP_SERVER_READ_WORDS
        and not set(words) & MCP_STEP_WORDS
        and not any(_stem_in(w, MCP_CHANGE_WORDS) for w in words)
    )


def _walk(value, key: str = ""):
    """Every (key, value) pair in a call's input, nested ones too (event.attendees)."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k), v
            yield from _walk(v, str(k))
    elif isinstance(value, list):
        for v in value:
            if not isinstance(v, (dict, list)):
                yield key, v  # {"queries": ["DELETE FROM t"]}
            yield from _walk(v, key)


def _quiet(value) -> bool:
    return value is False or str(value).strip().lower() in MCP_QUIET


def _people_pair(k: str, v) -> bool:
    """A key that names people with a value set, or a value that is an address or a number."""
    phone = (
        isinstance(v, (str, int))
        and not isinstance(v, bool)
        and MCP_PHONE_KEY.search(k)
        and re.fullmatch(r"\s*\+?\d{10,15}\s*", str(v))
    )
    if isinstance(v, str) and MCP_PERSON_VALUE.fullmatch(v) and not MCP_TRAILER.fullmatch(v) or phone:
        return True
    if (
        not (MCP_PEOPLE_KEY.search(k) or MCP_PEOPLE_KEY_CASED.search(k))
        or MCP_NOT_PEOPLE_KEY.search(k)
        or v in (None, "", [], {})
        or isinstance(v, (bool, float))
    ):
        return False
    if isinstance(v, int):  # a count is no one; an id is someone (chat_id: 123)
        return bool(re.search(r"(^|_)ids?$|[a-z]Ids?$", k))
    return not (MCP_NOTIFY_KEY.search(k) and _quiet(v))


def _mcp_reaches_people(tool_name: str, tool_input) -> bool:
    """A call that reaches people: it names attendees, guests, invitees or participants anywhere in
    its input, or it changes an event or makes or changes a booking or appointment and not every
    notification field in it says none (Google Calendar mails every guest by default). A tool
    named as a plain read (get_event, list_bookings) reaches no one."""
    server, words = _tool_words(tool_name)
    while words and words[0] in server:
        words = words[1:]
    if (
        not isinstance(tool_input, dict)
        or not words
        or words[0] in MCP_READ_WORDS
        and not set(words) & MCP_STEP_WORDS
        and not any(_stem_in(w, MCP_CHANGE_WORDS) for w in words)
    ):
        return False
    pairs = list(_walk(tool_input))
    if any(_people_pair(k, v) for k, v in pairs):
        return True  # adding people reaches them even when no mail goes out
    notify = [v for k, v in pairs if MCP_NOTIFY_KEY.search(k)]
    if notify and all(_quiet(v) for v in notify):
        return False
    event = (
        any(_stem_in(w, {"event"}) for w in words)
        or "calendar" in words
        and bool({"entry", "entries", "item", "items"} & set(words))
    )
    creates = bool(set(words) & {"create", "add", "insert", "new"})
    return any(_stem_in(w, MCP_BOOKING_WORDS) for w in words) or event and not creates


def _db_tool(tool_name: str) -> bool:
    server, words = _tool_words(tool_name)
    return any(w in MCP_DB_WORDS or w.endswith(("db", "sql")) for w in server + words)


def _sql_strings(tool_name: str, tool_input):
    """Every string in the call's input that holds SQL: under a key named like sql or statement,
    or like query or command on a database's tool, every non-empty one; under such a key on
    another tool, one that starts like SQL and reads like a read or holds a write."""
    if not isinstance(tool_input, dict):
        return
    db = _db_tool(tool_name)
    for key, value in _walk(tool_input):
        if not (isinstance(value, str) and value.strip(SQL_INVISIBLE + " \t\r\n") and MCP_SQL_KEY.search(key)):
            continue
        if db or MCP_SQL_ONLY_KEY.search(key):
            yield value
        elif (
            _sql_start(value)
            and not _english(value)
            or SQL_WRITE_TEXT.search(value)
            or any(w.upper() in SQL_START for w in re.findall(r";\s*([A-Za-z_]+)", value))
        ):
            yield value


def _english(text: str) -> bool:
    """Text that starts with a SQL word but reads as English ("update the docs", "call me later"),
    however a dialect reads # and backslashes: in every reading, each statement that starts with a
    SQL word does. Anything else that starts like SQL is SQL, and then only a plain read passes."""
    quoted = bool(re.search(r"['\"`]", text))
    for h in (True, False):
        for b in (True, False):
            stripped = _sql_strip(text, h, b)
            if stripped is None:
                return False
            for st in stripped.split(";"):
                words = re.findall(r"[A-Za-z_][\w$]*", st)
                if words and words[0].upper() in SQL_START and not _english_statement(st, quoted):
                    return False
    return True


def _english_statement(st: str, quoted: bool) -> bool:
    """One statement, comments and strings taken out, that is English: no SQL symbol or dotted
    name, and either its verb lacks the words SQL needs after it (UPDATE with no SET, LIST with no
    stage) or it has a word like the, a or me where no table or routine name goes. A word right
    after the verb or after TABLE, CALL, FROM and the like is a name when nothing or a SQL word
    follows it (CALL it, PURGE TABLE it, NOTIFY us)."""
    if re.search(r"[=*()@\[\]{}<>|$\\`]|\w\s*\.\s*\w", st):
        return False
    tokens = re.findall(r"[A-Za-z_][\w$]*|\d+|[^\s\w]", st)
    words = [w for w in tokens if re.match(r"[A-Za-z_\d]", w)]
    upper = [w.upper() for w in words]
    verb = upper[0]
    # DELETE needs nothing after it in Oracle (`DELETE payroll p` deletes every row), so it is
    # English only by a word like the or a outside a name slot (#448).
    if (
        verb in SQL_NEEDS
        and verb != "DELETE"
        and not set(upper) & SQL_NEEDS[verb]
        and not (quoted and not SQL_NEEDS[verb])
    ):
        return True
    for i, tok in enumerate(tokens[1:], 1):
        if tok.lower() not in ENGLISH_WORDS:
            continue
        prev, nxt = tokens[i - 1].upper(), tokens[i + 1].upper() if i + 1 < len(tokens) else ""
        name_slot = i == 1 or prev in SQL_NAME_AFTER
        # An alias right after DELETE's table or a FROM, JOIN, USING, INTO or UPDATE name
        # (`DELETE payroll a`, `FROM t a`) is a name too (#448); after other verbs it stays English
        # (`Call mom please`).
        name_slot = (
            name_slot
            or i >= 2
            and (i == 2 and verb == "DELETE" or tokens[i - 2].upper() in SQL_ALIAS_AFTER)
            and re.match(r"[A-Za-z_]", tokens[i - 1]) is not None
            and prev not in SQL_KEYWORDS
        )
        if name_slot and (not nxt or nxt in SQL_KEYWORDS or not re.match(r"[A-Z_\d]", nxt)):
            continue
        return True
    return False


def mcp_sql_write(tool_name: str, tool_input) -> bool:
    """SQL in the call's input that isn't a plain read (see sql_read and _sql_strings)."""
    return any(not sql_read(text) for text in _sql_strings(tool_name, tool_input))


def mcp_sql_calls(tool_name: str, tool_input) -> bool:
    """SQL in the call's input that calls a function a whole-server allow doesn't trust."""
    return any(not sql_read(text, SQL_READ_FUNCS) for text in _sql_strings(tool_name, tool_input))


def mcp_method_write(tool_input, tool_name: str = "") -> bool:
    """The call's input writes over HTTP: a method field (method, verb, type) naming a method that
    isn't GET, HEAD or OPTIONS, a body to send under the request's own body fields (raw, input and
    text too on a tool named for fetching), a method override, or a GraphQL mutation in a query."""
    if not isinstance(tool_input, dict):
        return False
    fetching = re.search(r"fetch|http|request|url|curl|webhook|api", tool_name, re.I)
    for k, v in _walk(tool_input):
        key = re.sub(r"[^a-z]", "", k.lower())
        text = v.strip().lstrip("\ufeff") if isinstance(v, str) else ""
        if (
            key in ("method", "verb", "httpmethod", "requestmethod", "httpverb")
            and text
            and text.lower() not in MCP_SAFE_METHODS
            or key in ("type", "kind", "action", "operation")
            and text.upper() in MCP_WRITE_METHODS
        ):
            return True
        parts = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", k)}
        if (
            (parts & MCP_BODY_PARTS and not parts & MCP_BODY_NOT or fetching and key in ("raw", "input", "text"))
            and v not in (None, "", [], {})
            and not isinstance(v, (bool, int, float))
        ):
            return True
        if key in ("xhttpmethod", "xhttpmethodoverride", "xmethodoverride", "method_") or k == "_method":
            return True
        if text and re.search(r"[?&](_method|x-http-method(-override)?|x-method-override)=", text, re.I):
            return True  # a method override in a URL's query
        if text and re.search(
            r"(^|[}\s])mutation(\s+\w+)?\s*(\([^)]*\)\s*)?(@\w+\s*)*\{", re.sub(r"#[^\n]*", "", text), re.I
        ):
            return True  # a GraphQL mutation in any field, not "mutation testing"
    return False


def mcp_hard(tool_name: str, tool_input: dict | None = None) -> str | None:
    """Why no allow may cover this MCP tool (it merges, deletes, publishes, reviews, reaches
    people or writes with SQL), or None. In each step of the name, the first read or hard word
    decides, except that a verb like send always counts; a word like "and" starts a new step, so
    fetch_and_delete_records still deletes."""
    parts = tool_name.split("__")
    if len(parts) < 3 or parts[1].lower().endswith(MCP_LOCAL_SERVERS):
        return None
    _, words = _tool_words(tool_name)
    reading = False
    for word in words:
        hard = _hard_word(word)
        if word in MCP_STEP_WORDS:
            reading = False
        elif word in MCP_READ_WORDS:
            reading = True
        elif hard and (not reading or hard in MCP_HARD_VERBS):
            return f"MCP tool {parts[-1]} can {hard} on {parts[1]}"
    if _mcp_reaches_people(tool_name, tool_input):
        return f"MCP tool {parts[-1]} can mail the people on it on {parts[1]}"
    if mcp_sql_write(tool_name, tool_input):
        return f"MCP tool {parts[-1]} runs SQL that changes data on {parts[1]}"
    return None


def read_glob(glob: str) -> bool:
    """An allow's tool glob that can cover a tool: its literal start is empty or a read word
    (mcp__acme__get_*), and no literal piece of it names a change (mcp__acme__*_create,
    mcp__acme__get_*_and_delete), since a glob covers only reads."""
    tool = glob.split("__", 2)[-1]
    pieces = re.split(r"\*|\?|\[[^\]]*\]?", tool)
    if len(pieces) == 1:
        return True
    server, _ = _tool_words(f"mcp__{glob.split('__')[1] if '__' in glob else ''}__x")
    words = [w for piece in pieces for w in _tool_words(f"mcp__x__{piece}")[1]]
    head = _tool_words(f"mcp__x__{pieces[0]}")[1]
    while head and head[0] in server:
        head = head[1:]
    if head and head[0] not in MCP_SERVER_READ_WORDS:
        return False
    return not any(_stem_in(w, MCP_CHANGE_WORDS) for w in words) and not set(words) & MCP_STEP_WORDS


def one_server(glob: str) -> bool:
    """An MCP tool glob that names one server literally: mcp__<server>__<tool glob>."""
    parts = glob.split("__")
    return len(parts) >= 3 and parts[0] == "mcp" and bool(parts[1]) and not set(parts[1]) & set("*?[]")


def assess_mcp(
    tool_name: str, conf: dict, cwd: Path, tool_input: dict | None = None, hints: dict | None = None
) -> tuple[str, str, str, str] | None:
    rules = conf["rules"]
    # An allow names one server, and one that names its tools by glob covers only reads.
    usable = [
        r
        for r in rules
        if r.get("action") != "allow"
        or one_server(str(r.get("tool", "")))
        and (
            mcp_read(tool_name)
            and not mcp_method_write(tool_input, tool_name)
            and not mcp_sql_calls(tool_name, tool_input)
            or not set(str(r["tool"]).split("__", 2)[-1]) & set("*?[")
        )
    ]
    found = pack_rule(tool_name, "", usable, cwd) if rules else {}
    if "deny" in found:
        pack, reason, words = found["deny"]
        return (
            "deny",
            f"pack:{pack}",
            words,
            f"brainrc guard ({pack} pack): {reason}. The {pack} pack doesn't allow this.",
        )
    rule, why, read_only = _mcp_why(tool_name, hints)
    if "ask" in found:
        pack, own, words = found["ask"]
        return (
            "ask",
            f"pack:{pack}",
            words,
            f"brainrc guard: {why or f'{own} ({pack} pack)'}. Confirm this is approved.",
        )
    if hard := mcp_hard(tool_name, tool_input):
        return "ask", "mcp-hard", tool_name, f"brainrc guard: {hard}. Confirm this is approved."
    strict = conf["mode"] == "strict"
    allowed = found.get("allow") if not strict else None
    if allowed:
        pack, reason, words = allowed
        return "allow", f"allow:{pack}", words, f"brainrc guard: allowed by the {pack} rules ({reason})."
    if why:
        return "ask", rule, tool_name, f"brainrc guard: {why}. Confirm this is approved.{ALLOW_HINT}"  # pyright: ignore[reportReturnType] - typed in #486
    if read_only and not strict:
        return (
            "allow",
            "mcp-read-only",
            tool_name,
            f"brainrc guard: MCP tool {tool_name.split('__')[-1]} is read-only by its pinned annotations, allowed.",
        )
    return None


def evaluate(payload: object) -> tuple[str, str] | None:
    """(decision, reason) for a PreToolUse payload, logged, or None for no opinion. guard_bridge
    calls this in its own process for the other harnesses (#430)."""
    if not isinstance(payload, dict):
        return None
    tool_name = str(payload.get("tool_name", ""))
    tool_input = got if isinstance(got := payload.get("tool_input"), dict) else {}
    if tool_name != "Bash" and not tool_name.startswith("mcp__"):
        return None
    conf = guard_common.settings()
    cwd = Path(os.path.abspath(str(payload["cwd"]))) if payload.get("cwd") else Path.cwd()
    if tool_name == "Bash":
        result = assess_bash(str(tool_input.get("command", "")), conf, cwd)
    else:
        result = assess_mcp(tool_name, conf, cwd, tool_input)
    if result is None:
        return None
    decision, rule, words, message = result
    guard_common.log(decision, rule, words, cwd, conf["log"])
    return decision, message


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0  # malformed payload: defer to the harness's normal permission flow
    found = evaluate(payload)
    return _decide(*found) if found else 0


def _decide(decision: str, reason: str) -> int:
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
