---
bump: patch
---
- Guard: a step approved with `brainrc gate approve` passes once inside the run's checkout for 24
  hours (HMAC-signed; `gate.key` stays out of tool calls). (#412)
- Guard: pinned MCP annotations decide read-only, destructive and open-world tools. (#413)
- Guard: `guard.mode` strict, balanced and trusted each have their own rules, `brainrc guard mode`
  switches with no apply, `brainrc status` shows the mode, and tool calls can't write the guard's
  settings. (#414)
- Guard: in tools that can't ask (Codex, Copilot, Gemini CLI, Cursor, Devin, Kiro, OpenCode), tier 1
  steps such as a push of your own branch or a draft PR now pass, a tier 2 refusal says how to allow
  it, and hard stops are still refused; docs/guardrails.md has a table per tool. (#415)
