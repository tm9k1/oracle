# Oracle runtime state → ~/.local/oracle

**Convention (2026-12-01):** every file Oracle's runtime creates or mutates —
session routing, dispatch logs, curiosity/routine/audit state, any future
runtime-maintained file — lives in `~/.local/oracle/`, NOT in the `~/.ai` repo.
The repo holds only version-controlled code, docs and the KB.

Resolved in each script as:
`STATE_DIR = Path(os.environ.get("ORACLE_STATE_DIR") or Path.home()/".local/oracle")`
(override with `ORACLE_STATE_DIR`; default `~/.local/oracle`). When adding a new
runtime file, put it under `STATE_DIR`, never under `AI_DIR`. Current residents:
sessions.json, dispatches_sent.json, dispatches_confirmed.json,
curiosity_state.json, routine_state.json, docker_audit_state.json.
