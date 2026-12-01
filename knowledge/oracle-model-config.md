# Oracle AI model — pin + fallback

**Single knob:** `~/.ai/config.json` → `ai.model` (the pin) and `ai.effort`.
Change the model by editing that one field and restarting the bot:
`XDG_RUNTIME_DIR=/run/user/1000 systemctl --user restart oracle-discord.service`.

**Current pin (2026-12-01):** `gemini-4-hydrogen`, effort `high`.

**Self-heal fallback** (`ai.fallback_to_latest`, default true): if the pinned
model is rejected (retired/renamed — an "invalid model selection" class error),
AgyBackend queries `agy models`, picks the latest offering matching the effort
tier, and retries the turn with it (dropping `--effort`, since the pin is never
rewritten). As soon as the pin works again, every turn goes straight back to it.
No config rewrite; `auto_upgrade` is disabled on purpose so the pin stays sticky.

## The 2026-12-01 break (why this exists)
Google retired the `gemini-3.x-flash` series. Oracle was pinned to
`gemini-3.8-flash-high` with `--effort high`. The legacy flash models bake the
tier into the name AND reject a separate `--effort`, so every turn died with:
`--effort is not supported for model "gemini-3.8-flash-high"`. New models are
`gemini-4-hydrogen-{low,medium,high,xhigh}`; the base `gemini-4-hydrogen` +
`--effort <tier>` works, and the suffixed hydrogen models tolerate `--effort`
too (unlike the old flash ones). Fix: repin to gemini-4-hydrogen + add the
runtime fallback above. Code: `scripts/backends/agy.py`
(_resolve_latest_model / _is_model_selection_error / model_override).
