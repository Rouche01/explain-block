# Explain block — design notes, decisions, and roadmap

> Chronological build log for `explain-block` (originally a local planning note; now scoped to this repo).

## Goal

While reading Rust and Go during exploratory work, get a short plain-language gist of the
function under the cursor — ground truth pulled from the language server where possible —
without leaving the editor and without interrupting the agent chat thread.

- **Who it's for:** the author — a developer fluent in JS and Python, learning Rust and Go, often reading
  unfamiliar code where the gist is clear but the details are opaque.
- **What "done" looks like:** put the cursor in a function, press one key, read a ≤150-word
  gist in Zed's terminal panel: what the function does in order, the few non-obvious
  constructs (grounded in LSP facts + a small glossary), and the types the compiler
  inferred. Nothing about the existing Pi/agent thread changes.
- **Explicitly out of scope:** per-token tutor mode, multi-language generality beyond
  Rust and Go, a marketplace extension, built-in provenance UI. This is a personal tool.

## Decisions taken

1. **Use a Zed task, not an extension.** Zed extensions are sandboxed WASM and can only
   contribute languages, themes, debuggers, snippets, and MCP servers — no custom commands,
   panels, or network calls. A task that runs a script is the only path that gives a
   one-keystroke interaction in Zed. (Routes considered and rejected: A — Pi via ACP,
   rejected because it is a chat turn, not one keystroke, and the user wants to keep the
   current thread; C — MCP context server, more work for a later stage.)
2. **Unit of work = the selection if there is one; else the enclosing item (function,
   method, struct, enum, trait, impl, type, const, static, mod); else the current line.**
   Resolve from `$ZED_ROW`/`$ZED_SYMBOL`/`$ZED_SELECTED_TEXT` so the user can either
   select or just place the cursor. `nothing to explain here` only for a blank line.
3. **Gist, not a lesson.** Answer shape is fixed: 1–3 sentence summary, then at most 5
   non-obvious items, then inferred types. Hard cap ~150 words. A long answer is a failed
   answer.
4. **Ground facts with the language server, let the model do the phrasing.**
   rust-analyzer and gopls are already installed; Zed already runs them for the editor.
   The script spawns its own server instance to build a fact sheet, then passes it to
   Pi (which already has model/keys configured) — the model is not trusted for types or
   symbols.
5. **Gate on evidence.** If the fact sheet comes back empty (server missing/crashed), say
   so and stop. Never silently fall back to model-only guessing.
6. **Glossary grows on demand.** `glossary.json` starts empty. Add one entry each time an
   explanation leaves something unexplained. Target ≤30 entries forever.
7. **Stage v0 → v1 → v2.** Validate the interaction without LSP first, then add the
   fact sheet for Rust, then glossary/cache/daemon.

## What exists today (verified 2026-12-29)

### Environment

- Editor: **Zed** (`~/.config/zed/`). Settings already have `agent_servers.pi-acp` wired
  (model `openrouter/deepseek/deepseek-v4.1-flash-1214`,
  `PI_ACP_ENABLE_EMBEDDED_CONTEXT=true`).
- **No `~/.config/zed/tasks.json`** yet.
- Language servers on PATH: `rust-analyzer` at `~/.cargo/bin/rust-analyzer`,
  `gopls` at `~/go/bin/gopls`.
- Pi **1.11.0**. Installed user packages (`pi list`): `pi-mcp-adapter`, `pi-subagents`,
  `pi-rewind`, `pi-web-access`, `modern-web-guidance`. **`pi-lsp` is not installed.**
- `~/.pi/agent/{AGENTS.md,agents,extensions,prompts,settings.json,skills}` are symlinks
  into the author's dotfiles repo `~/dotfiles/pi/`. This plan document now lives in the
  repo as `PLAN.md`.
- `~/.pi/agent/AGENTS.md` has communication rules: plain words, define jargon on first
  use, keep exact paths/symbols/commands/numbers.

### Prior-art survey (why build it anyway)

Category is crowded but none of it covers this exact shape:

- **Built-in "Explain" in every AI editor** — Copilot smart action / `/explain`, Cursor,
  Continue, JetBrains AI, Amazon Q. Model-first; does not send a structured LSP fact
  sheet; answers "what does this do", weak at "what is this `??=` and why here", and
  cannot tell what the reader doesn't already know.
- **Beginner explainer extensions** — Code Explainer (UXLana, colour-coded annotated
  code + analogy glossary), Code Learner (Open VSX), Code-GPT, Grasp, ExplainDev
  (dormant since ~2022). All model-only, no grounding.
- **Syntax Tutor** (VS Code Marketplace, `MJLHThomassen.syntax-tutor`) — hand-written
  hover dictionary for keywords/operators/built-ins across 11 languages + scope
  highlighting, no model. This is the glossary layer already shipped (~10 installs).
- **Grounding as a technique** — LspRag (arXiv 2510.22210): VS Code extension that
  queries LSP definition/reference per symbol and builds a structured prompt for unit
  test generation. Lanser-CLI (arXiv 2510.22907): LSP as a deterministic oracle for
  coding agents. Pi packages `@spences10/pi-lsp` and `pi-lsp-extension` expose
  diagnostics/hover/definition/references as Pi tools.
- **Zed + Pi** — `pi-acp` exists and is in Zed's ACP registry (`zed.dev/acp/agent/pi`),
  which is how the user already runs Pi in Zed. Not used for this task.

The gap: selection/function → per-token or per-block fact sheet → glossary → constrained
phrasing → for a learner. Pieces exist separately; the assembly does not.

## How it will work

### Files (all new)

```
~/dotfiles/explain-block/explain-block   the script (Python 3, stdlib only)
~/dotfiles/explain-block/prompt.md       system prompt / output contract
~/dotfiles/explain-block/glossary.json   { "rust": { "?": "...", ".await": "..." }, "go": {...} }
~/dotfiles/explain-block/README.md
~/dotfiles/zed/tasks.json                task definition (symlinked -> ~/.config/zed/tasks.json)
~/dotfiles/zed/keymap.json               keybinding (symlinked -> ~/.config/zed/keymap.json)
~/.local/bin/explain-block -> ~/dotfiles/explain-block/explain-block
```

### Pipeline

```
Zed task (reads ZED_FILE, ZED_ROW, ZED_SYMBOL, ZED_SELECTED_TEXT, ZED_WORKTREE_ROOT from
          env; save: "current"; no $VAR references in the template so the task is never
          filtered out)
  → explain-block
      1. resolve enclosing function range (LSP documentSymbol, fallback brace/indent match)
      2. guard: symbol at row must match $ZED_SYMBOL; else "save the file and retry"
      3. fact sheet (v1): signature, inlay hints, hover on ~20 key tokens,
         diagnostics in range        [v0: skipped — code + doc comment + imports only]
      4. glossary: include only entries whose key appears in the block
      5. pi -p with prompt.md as system prompt, block + facts as the message
      6. print to terminal panel
```

### Prompt contract

- Reader profile: fluent JS and Python, new to this language. Analogies to JS/Python are
  welcome; unexplained jargon is not.
- Output: 1–3 sentence gist, in execution order; then ≤5 bullets for only the non-obvious
  constructs (each grounded in a fact or a glossary entry); then inferred types if any.
- Forbid claims not supported by the facts; anything inferential must be marked "guess:".
- Cap: ~150 words.

### Invocation (verified against `pi --help`, v1.11.0)

```
pi -p --no-session --no-builtin-tools --no-context-files \
   --append-system-prompt ~/.config/explain-block/prompt.md \
   "<block + fact sheet>"
```

- `--no-session` keeps these calls out of session history.
- `--no-builtin-tools` keeps extension/custom tools available but disables read/bash/edit/write,
  so the explainer run cannot touch the repo. (pi-lsp is not installed, so effectively no
  tools.) If pi-lsp is installed later and we want Pi to do LSP calls itself, that is a
  different variant (see Open questions).
- `--no-context-files` drops the repo's AGENTS.md so project conventions don't leak into
  a syntax lesson; the prompt file carries the reader profile instead.

### Zed wiring (from Zed docs)

`~/dotfiles/zed/tasks.json` (symlinked to `~/.config/zed/tasks.json`):

```json
[
  {
    "label": "explain block",
    "command": "explain-block",
    "reveal": "always",
    "reveal_target": "dock",
    "hide": "never",
    "use_new_terminal": false,
    "allow_concurrent_runs": true,
    "save": "current"
  }
]
```

`~/dotfiles/zed/keymap.json`:

```json
[
  {
    "context": "Workspace",
    "bindings": {
      "alt-shift-e": ["task::Spawn", { "task_name": "explain block", "reveal_target": "dock" }]
    }
  }
]
```

Keys and env: `$ZED_SELECTED_TEXT` absent from the task template on purpose — Zed filters
out tasks whose variables are not present (no selection) and shell-quotes multi-line text
badly; the script reads the `ZED_*` env vars directly instead. `alt-shift-e` was verified
unbound in Zed's default macOS keymap (`cmd-shift-e` is already `project_panel::ToggleFocus`).
Fallback if the named-task binding misbehaves: `task: spawn` (already bound `opt-shift-t` /
`alt-shift-t`) and pick "explain block" from the modal.

## Approach (staged)

### v0 — no LSP; validate the gist (one sitting)

- Signals read from `$ZED_FILE`, `$ZED_ROW`, `$ZED_SYMBOL` (and `$ZED_WORKTREE_ROOT` for cwd).
- Extract the enclosing function with brace matching (Rust) / indentation (Go), starting
  from the symbol's declaration found by scanning upward.
- Send function + doc comment + imports → `pi -p` with the prompt contract. Print.
- Success test: run it on 3 real functions from current Rust/Go repos. Does a ≤150-word
  gist reduce the "black box" feeling? If Go is enough with v0, keep it and only build
  v1 for Rust.

### v1 — LSP fact sheet (Rust first)

- Add a small JSON-RPC-over-stdio LSP client (~250 lines): `initialize`, `initialized`,
  `textDocument/didOpen`, `textDocument/documentSymbol` (resolve function range),
  `textDocument/inlayHint` (inferred types), `textDocument/hover` (types + docs for key
  tokens), collect pushed `textDocument/publishDiagnostics`.
- Token budget for hover: function calls, type paths, field access, `?`, `.await` —
  dedupe by token text, cap ~20, skip the function's own parameters/locals.
- Server selection: `.rs` → `rust-analyzer`, `.go` → `gopls`; cwd = nearest
  `Cargo.toml` / `go.mod` upward from the file (or `$ZED_WORKTREE_ROOT`).
- Serialize the fact sheet as compact JSON in the prompt; instruct: "facts are
  authoritative; do not state types not present here."
- Add diagnostics to the gist when present ("the compiler says: ...").

### v2 — glossary, cache, warm daemon

- `glossary.json` lookup: include only entries whose key appears in the block.
- Cache gist by sha256(block text + fact sheet + prompt version) in `~/.cache/explain-block/`
  → instant repeat reads.
- If cold-start latency hurts: a small daemon keeps an LSP session alive per project root
  and the script talks to it over a unix socket. Only build if measured.

## Technical notes / gotchas (verified)

- **Task variables** (Zed docs Tasks + PR #8865): `$ZED_FILE`, `$ZED_ROW`, `$ZED_COLUMN`,
  `$ZED_SYMBOL` (enclosing symbol from tree-sitter), `$ZED_SELECTED_TEXT`,
  `$ZED_WORKTREE_ROOT`. The symbol name is the most reliable anchor; the row/file pair
  has a reported stale-context bug (issue #40118, closed) — validate and print a clear
  "save and retry" if they disagree.
- **`task::Spawn` with `task_name`** was reported to open the modal instead in some
  versions (issue #24833, closed) — verify on the installed Zed; fallback is the modal.
- **Unsaved buffers:** tasks read the file from disk. Spawning a task usually moves focus
  and Zed autosaves on focus change, but validate anyway.
- **Cold start:** a one-shot script spawns its own language server; rust-analyzer indexing
  on a real crate can take 10–30 s, gopls a few seconds. Measure before adding the daemon.
- **Node version (fixed 2026-12-30):** pi 1.11.0 needs Node >= 22 (`node:module` export
  `enableCompileCache`). Zed tasks run `/bin/zsh -i -c`, where nvm's default (`~/.nvm/alias/default`
  = 20) puts Node v20.20.0 on PATH — pi then exits 1 with a SyntaxError. `explain-block`
  now prepends the highest Node >= 22 found under `~/.nvm/versions/node` (v26.15.1) to PATH
  for the pi subprocess only. Optional global fix: `nvm alias default 26`. On pi failure
  the script now prints `pi failed: <first error line>` instead of the last stderr line
  (which was just `Node.js v20.x`).
- **Zed extensions cannot do this** — contributing languages/themes/debuggers/snippets/MCP
  servers only; WASM, capability-gated.
- **Pi flags:** `--no-session`, `--no-builtin-tools`, `--no-tools`, `--no-context-files`,
  `--append-system-prompt` (text or file), `--mode json|rpc`, `--prompt-template`,
  `--tools`, `--exclude-tools` (all listed in `pi --help` 1.11.0).
- **Useful Zed bindings already present:** `task: spawn` = `opt-shift-t`/`alt-shift-t`,
  `task: rerun` = `opt-t`/`alt-t`.

## Resolved decisions (2026-12-30)

1. **Location:** `~/dotfiles/explain-block/` + `~/.local/bin/explain-block` symlink;
   `~/dotfiles/zed/tasks.json` symlinked to `~/.config/zed/tasks.json` (dotfiles pattern,
   public repo — nothing sensitive in the prompt/glossary).
2. **Script language:** Python 3 stdlib only (3.14.5 installed).
3. **Model call:** `pi -p --no-session --no-builtin-tools --no-context-files
   --append-system-prompt <script_dir>/prompt.md -- <message>`, cwd = worktree root.
4. **Model:** pinned `--provider openrouter --model deepseek/deepseek-v4.1-flash-1214`
   (same as Zed's pi-acp; verified in `pi --list-models`).
5. **Output:** Zed terminal panel only; markdown tab stays a v2 nicety.
6. **pi-lsp / agentic variant:** deferred; only if v1's fact sheet proves insufficient.
7. **Keybinding:** `alt-shift-e` (unbound in Zed's default macOS keymap; `cmd-shift-e` is
   taken by `project_panel::ToggleFocus`).
8. **Scope / resolution order (revised):** selection if present → else enclosing item
   (function/method, struct, enum, trait, impl, type, const, static, mod) → else the
   current line → else `nothing to explain here` (blank line only).
9. **Prompt context:** unit + doc comment/attributes above it + imports block (cap ~20
   lines). Nothing else.
10. **Failure behaviour:** 90 s timeout; one error line on timeout/non-zero/empty output;
    no partial answers. No-selection path guard: symbol mismatch → `save the file and
    retry (…)`.
11. **Glossary shape:** `{"rust": {"key": "text"}, "go": {…}}`, included when the key is
    a substring of the unit text. Starts `{}`.
12. **`pi -p` cwd:** `--root` / `ZED_WORKTREE_ROOT`, else nearest `Cargo.toml` / `go.mod`
    upward, else the file's directory.


## Todos

- [x] v0: write `~/dotfiles/explain-block/explain-block` (CLI overrides `--file --row
      --symbol --selected --root`, env defaults), Rust/Go item extractor, `prompt.md`,
      `glossary.json`, `README.md`, `pi -p` call, ANSI header.
- [x] v0: create `~/dotfiles/zed/tasks.json` (symlinked to `~/.config/zed/tasks.json`)
      and add the `alt-shift-e` binding to `~/dotfiles/zed/keymap.json`; symlink
      `~/.local/bin/explain-block`.
- [x] v0: shell tests (worker, 2026-12-30): Rust `snapshot.rs` fn → 146 words, 2.7–3.3 s;
      Go `headroom.go` func → 173 words, 2.4–2.8 s; selection mode; guard; use-line
      fallback; blank line; unsupported type — all as specified.
- [x] v0: try from Zed on a real Rust/Go file (`alt-shift-e`): works (tested by user on
      `example-rust-project` selection + `main`; keybinding not flagged; agent thread untouched).
- [x] v0: formatting pass (2026-12-30): header + headings + bullet mark + inline code in
      ANSI, `guess:` in yellow, word-wrap to terminal width, `NO_COLOR` support.
- [x] v0: measured: Go gist 173 words once (cap 150) — tighten prompt wording only if it
      recurs; Rust `main` run ~9–14 s total with LSP, Go ~4 s.
- [x] v1: LSP fact sheet (2026-12-30): `LspClient` (JSON-RPC over stdio) in the script;
      fact sheet = inlay hints (Rust) + hover on ≤16 identifiers + diagnostics in range,
      passed as `Fact sheet (from the language server):` section. Item range still comes
      from the v0 parser (documentSymbol was instant but unnecessary).
- [x] v1: readiness gate: wait for diagnostics + `$/progress` idle (rust-analyzer cache
      priming returns partial hints: 0→5→0→29); server missing/crash/25 s timeout →
      `language server unavailable: <reason> — not explaining`, exit 1.
- **v1 findings (2026-12-30):** `rust-analyzer` on PATH is a rustup proxy with no
      component — use Zed's downloaded binary
      (`~/Library/Application Support/Zed/languages/rust-analyzer/rust-analyzer-*`, newest);
      gopls returns no inlay hints (`null`) so Go facts are hover only. Cold start ~4.8 s
      (rust-analyzer) / ~1.3 s (gopls). No daemon needed yet.
- [x] v2: `glossary.json` + prompt injection (only matching keys).
- [ ] v2: cache by content hash in `~/.cache/explain-block/`.
- [x] v2: warm LSP daemon over unix socket (2026-12-30). Per (lang, workdir) detached
      daemon at `$TMPDIR/explain-block-<uid>/<lang>-<hash>.sock`, reuses one rust-analyzer/
      gopls; didClose/didOpen when file text changes; 30 min idle exit; falls back to
      one-shot if daemon unreachable. Flycheck disabled via initializationOptions.
      Measured: cold 8–12 s, warm 4.4–6.7 s total (facts ~0.1 s; rest is the model call).
- [x] 2026-12-30 fix: 25 s readiness timeout hit under contention (Zed's own RA + ours).
      Timeout now 60 s; failure message includes waited time, diagnostics seen?, active
      progress tokens, server stderr tail; readiness waits for progress idle; LspClient
      captures server stderr.
- [x] README written.
- [x] 2026-12-30 fix (example-workspace failure): `ZED_WORKTREE_ROOT` may be a monorepo folder
      with no Cargo.toml (example-workspace) → rust-analyzer `FetchWorkspaceError` → no
      diagnostics → 30 s timeout. `pick_workdir` now walks up from the file to the nearest
      Cargo.toml/go.mod first (root only as fallback). Daemon marks a doc open at didOpen
      time so retries don't hit `duplicate DidOpenTextDocument`. Added TTY spinner
      (`reading types from the language server` / `asking the model`, NO_SPINNER=1 off).
      Re-tested failing case (example-workspace root, example-crate main.rs:203): exit 0, 5.6 s.
- Decision noted: cannot attach to Zed's own rust-analyzer — Zed owns the LSP stdio pipes;
      LSP is 1 client : 1 server. Sharing would need a multiplexer (ra-multiplex for Rust,
      gopls `-remote`) and reconfiguring Zed's language server — not worth it now that our
      daemon is warm (facts ~0.1 s after first load).
- [ ] v2: model-call latency (~3–7 s; pi startup + provider). Options if it annoys: direct
      API call via `pi auth print-api-key`, or streaming `--mode json` for time-to-first-
      token. Not done.

- [x] v2: lspmux multiplexer (2026-12-30). `cargo install lspmux` (0.3.0); config
      `~/Library/Application Support/lspmux/config.toml` → dotfiles `lspmux/config.toml`
      with `pass_environment = []` (same (workspace, env) signature for Zed GUI vs task
      login shell); `lspmux server` runs as LaunchAgent `dev.lspmux.server`
      (dotfiles `lspmux/dev.lspmux.server.plist`, PATH includes cargo); Zed
      `lsp.rust-analyzer.binary` = `~/.cargo/bin/lspmux` args `client --server-path
      ~/.local/bin/zed-rust-analyzer`; wrapper `dotfiles/bin/zed-rust-analyzer` execs
      newest Zed-downloaded RA (immune to Zed RA updates); `EXPLAIN_BLOCK_USE_LSPMUX=1`
      makes explain-block use the same shim + same wrapper path (daemon socket key includes
      mode). lspmux suppresses didOpen when Zed already has the file open and RA does not
      republish unchanged diagnostics → daemon sends didChange after didOpen and accepts
      non-empty inlayHint as readiness; Diagnostics omitted when unknown. Verified:
      3.9 s total shared run, attached to Zed's instance (2 clients), direct path still
      works when env unset.
- [x] v2: Go shared server via gopls daemon (2026-12-30). Zed `lsp.gopls.binary` =
      `~/go/bin/gopls` args `["-remote=auto"]`; explain-block runs the same when
      `EXPLAIN_BLOCK_USE_LSPMUX=1` and gopls supports `-remote` (checked once via
      `gopls help`), else plain gopls. gopls sessions are per-client, so no lspmux-style
      didOpen suppression/readiness workaround is needed (the lspmux branch is gated to
      lang == "rust"). Daemon socket key = hash(lang, workdir, full server command) so
      direct/lspmux/gopls-remote daemons never collide. Socket dir derives from `$TMPDIR`,
      same for Zed GUI and task shell. Verified: shared Go run 4.3 s total (3.0 s model),
      one gopls daemon, `gopls remote sessions` shows multiple sessions; direct Go still
      works with env unset.
- [x] refactor: shim + package layout (2026-12-30). `explain-block` is now a 10-line
      executable shim (`sys.path` bootstrap → `explain_block.cli.main`) and the code lives
      in `explain_block/` (`cli.py`, `model.py`, `render.py`, `servers.py`, `lsp_client.py`,
      `lsp_facts.py`, `daemon.py`, `languages/{__init__,base,scanner,rust,go}.py`).
      No behavior change: messages, timeouts, constants, ANSI output identical. Config
      paths resolve from the shim's dir (`prompt.md` in model.py, `glossary.json` in
      cli.py); `_spawn_daemon` launches the shim (`.../explain-block`). Languages registry:
      `EXTENSIONS`, `language_for_suffix`, `get(lang)` → module with `KEYWORDS`,
      `ROOT_MARKERS`, `find_items`, `collect_imports`. Added `tests/` (stdlib unittest,
      11 tests: Rust/Go item extraction + imports, render_gist plain output);
      `cd ~/dotfiles/explain-block && python3 -m unittest discover -s tests -v` passes.
      Verification matrix re-run via the `~/.local/bin/explain-block` symlink: Rust direct
      + shared (lspmux), Go shared (gopls -remote) + direct, selection, guard, line
      fallback, blank line, unsupported type, daemon spawn — all as before.

- [x] 2026-12-30 fix: shared-mode probe range was unclamped at EOF. A selection ending on
      the last line (with trailing newline) gives end_line = len(lines), so `end0 + 1` = 266
      pointed past the file; rust-analyzer answered every inlayHint with
      `-32603 Invalid offset LineCol { line: 266, col: 0 }`, `_await_shared_ready` timed out
      after 25 s -> `daemon: shared rust-analyzer did not answer (lspmux)`. Fixed in
      `daemon.py` and `lsp_facts.py` (build_fact_sheet): clamp end to `len(lines) - 1`
      (already done in `_collect_facts`). Re-tested the exact 52-newline selection:
      exit 0, 3.2 s, attached to Zed's lspmux instance, no Invalid-offset errors.

- [x] 2026-12-30 fix (example-workspace 21 s spinner): shared-mode readiness only accepted
      diagnostics or non-empty inlayHints; a range with no inlay hints (e.g. the eprintln!
      block) + shared instance not republishing diagnostics -> 25 s wait -> "daemon: shared
      rust-analyzer did not answer (lspmux)". `_await_shared_ready` now also accepts a
      non-null hover on a candidate token (semantic readiness) or documentSymbol when there
      are no candidates; returns (diags, ready: bool). Monorepo root is NOT the problem:
      `pick_workdir` walks example-workspace -> nearest Cargo.toml (example-crate).
      lspmux caveat seen in its log: a client initializing with MULTIPLE workspace folders
      panics lspmux (`assertion failed: init_params.workspace_folders.is_empty()`); lspmux
      supports single-folder workspaces only. Our client always sends one folder; a
      multi-worktree Zed window loses its own rust-analyzer through lspmux.

- [x] Python support (2026-12-30): new `languages/python.py` (indentation-based item
      extraction: `def`/`async def`/`class`, decorators + `#` comments attached above,
      item ends when indent returns to base; `collect_imports` for `import`/`from` incl.
      parenthesised multi-line; ROOT_MARKERS = pyproject.toml/pyrightconfig.json/setup.py/
      setup.cfg/requirements.txt; KEYWORDS; INLAY_HINTS=True; INIT_OPTIONS={}). Registry
      maps `.py`/`.pyi` -> python. `servers.py`: `_zed_dirs`, `find_zed_node` (Zed's
      bundled node, newest; fallback PATH), `_python_lsp_command` (basedpyright from Zed's
      languages dir: `node .../basedpyright/langserver.index.js --stdio`; fallback
      basedpyright-langserver/pyright-langserver on PATH). `_initialize_lsp(client,
      workdir, lang)` now sends the language module's INIT_OPTIONS; rust keeps
      checkOnSave:false, go/python {}. `_collect_facts` gates inlay hints on INLAY_HINTS
      (rust, python) instead of lang == "rust"; added INLAY_HINTS/INIT_OPTIONS to rust.py
      and go.py. No lspmux sharing for Python (direct server through our warm daemon).
      prompt.md generalized (Python/JS/TS reader is fluent: idioms/runtime semantics, not
      syntax). cli unsupported message now lists Rust, Go, Python. tests: +5 Python parsing
      tests (16 total, OK). Verified on example-monorepo/server/watch_server.py: row 72 def
      redact_tokens -> exit 0 ~7 s (no Types line — annotated, no hints); query_token row
      104 -> exit 0, `Types: token: str ..., query_token -> str | None`; selection -> exit 0;
      import line fallback -> exit 0; wrong symbol guard -> exit 1 save-and-retry; blank line
      -> nothing to explain; README.md -> exit 1 new message; Rust shared (8.4 s) and Go
      shared (6.1 s) regressions exit 0; daemon `--lsp-daemon python /Users/.../example-monorepo`
      spawned (workdir from example-monorepo/pyrightconfig.json).

- [x] 2026-12-30 fix (Python intermittent hangs): warm python daemon's basedpyright
      stopped publishing diagnostics for new files (alive but silent); every later request
      waited 30 s then failed "no diagnostics after didOpen" until the daemon was killed.
      Fresh daemon worked -> looked file-dependent ("deeper nested files") but was daemon
      state. Fix in daemon.py: `_start_client` helper; before a request, restart the client
      if its process died; if `_daemon_handle` returns unavailable, close client, clear
      `opened`, start a fresh server and retry the same request once. Verified: kill -9
      basedpyright child -> next request ok 5.6 s (restarted); SIGSTOP child (silent) ->
      self-heals: 41 s then exit 0. Workdir note: gateway/requirements.txt is a Python
      ROOT_MARKER, so without ZED_WORKTREE_ROOT workdir can be `example-monorepo/gateway`; in Zed
      ZED_WORKTREE_ROOT=example-monorepo (has pyrightconfig.json) so workdir=example-monorepo.

- [x] 2026-12-30 hardening of the Python-daemon silence case (no regressions):
      (1) `_await_ready` gained `liveness_every`/`probe_timeout`: after 3 s of no
      diagnostics ping `documentSymbol` (timeout 4 s) -> `info['unresponsive']` -> daemon
      recycles early. Language flag `LIVENESS_PROBE` (python True, rust/go False) keeps
      rust/gopls paths byte-identical. (2) inlay-hint 3 s retry now Rust-only (python
      answers synchronously; burst of 12 python files 25.0 s -> 3.0 s). (3) failure detail
      now includes the last `window/logMessage`. (4) found cached-diagnostics path skipped
      readiness and hammered a frozen server with 10 s hover timeouts (121 s): added
      `LspUnresponsive` after >=2 request timeouts in `_collect_facts` + a 2 s
      documentSymbol ping before `_collect_facts` (non-shared) -> daemon recycles/retries.
      Verified: SIGSTOP silent server -> cached-diags 8.3 s, new-file 12.7 s, kill -9 1.2 s;
      Rust shared + Go shared still exit 0; unittest 16 OK.

- [x] 2026-12-30: JavaScript / TypeScript support. `languages/javascript.py` (shared by
      javascript/javascriptreact/typescript/typescriptreact): brace-based items (function,
      arrow/function const, class, class methods, class-field arrows, interface, type,
      enum), JSDoc/`//`/`@` doc attach, import/require collection; `LSP_CONFIGURATION` with
      TypeScript inlay-hint settings answered to `workspace/configuration` (new optional
      `LspClient(configuration=...)`; None keeps old [None] reply for other languages);
      `PROBE_READINESS` -> `_await_ready(probe_positions=...)` accepts a non-null hover as
      readiness (vtsls publishes no diagnostics for clean files) with a 1.2 s diagnostics
      grace window; scanner takes `lang` and treats `'` as a JS string; vtsls from Zed's
      download via Zed's Node (fallback typescript-language-server). Verified on
      `example-monorepo/packages/mcp/src/errors.ts` (exit 0, Types from hints, TS daemon spawned),
      selection/import-line/guard/blank checks, `/tmp/tspipe-probe` error file (diagnostics
      surface: `error at line 9: Type 'string' is not assignable to type 'number'.`; clean
      function exit 0, `Diagnostics: none`), `.tsx` (app.tsx App, exit 0, typescriptreact
      daemon), Rust shared / Go shared / Python regressions exit 0, unittest 23 OK.

- [x] 2026-12-31: JS/TS share vtsls with Zed through lspmux; Python stays direct.
      `servers.py`: `LSPMUX_WRAPPERS` + `lspmux_wrapper(lang)` + `uses_lspmux(lang)`;
      `_lsp_command` routes rust/js-ts through `lspmux client --server-path <wrapper>` when
      enabled+reachable, else direct. `daemon._daemon_handle` `shared = uses_lspmux(lang)`
      and `lsp_facts.build_fact_sheet` shared branch generalized (didOpen+didChange
      workaround, shared-ready probes now cover JS/TS). Python unchanged: basedpyright emits
      `window/logMessage` before the initialize response and lspmux's server handshake
      rejects it ("first server message was not initialize response"). JS/TS gained
      `WORKTREE_ROOT_OK = True`; `cli.pick_workdir` accepts any existing `ZED_WORKTREE_ROOT`
      for such languages so the lspmux workspace key equals Zed's window root (vtsls verified
      to work at `…/Projects/example-monorepo`). Zed `lsp.vtsls.binary` = `~/.cargo/bin/lspmux` args
      `client --server-path ~/.local/bin/zed-vtsls` + `settings.typescript.inlayHints.*` so a
      Zed-created instance also returns hints; `dotfiles/bin/zed-vtsls` symlinked to
      `~/.local/bin/zed-vtsls`. Wrapper bug fixed: `for n in $(ls … "$dir"/…)` word-split on
      "Application Support" and fell back to system node (vtsls crashed on node 26); now
      `cand=$(ls -1dt … | head -n 1)` → Zed's node v24.22.1. Verified: shared TS root example-monorepo
      exit 0 first 6.3 s / warm 3.2 s, lspmux instance `path=~/Projects/example-monorepo`
      `server=…/zed-vtsls`, our daemon client attached (id 132); direct TS 1.9 s; Python with
      EXPLAIN_BLOCK_USE_LSPMUX=1 still direct (0 basedpyright lspmux instances); Rust shared
      8.6 s; Go shared 4.9 s; unittest OK; settings.json valid JSONC.

- [x] 2026-12-31 extraction: code moved to its own repo `~/Projects/explain-block` (history
      preserved via clone + `git filter-branch --subdirectory-filter explain-block`; 10
      commits + one chore commit `16c99bd` moving `bin/zed-rust-analyzer`, `bin/zed-vtsls`
      into the new repo, adding `.gitignore`, updating README paths). Origin set to
      `git@github.com:Rouche01/explain-block.git` (repo not created/pushed yet).
      Symlinks re-pointed: `~/.local/bin/explain-block` → `~/Projects/explain-block/explain-block`;
      `zed-vtsls` / `zed-rust-analyzer` → `~/Projects/explain-block/bin/…`. Dotfiles keeps
      `zed/`, `lspmux/` and symlinks; deletion of `explain-block/` + `bin/` left uncommitted
      for review. Smoke after move: TS shared 3.7 s (fresh lspmux instance) / 4.6 s warm,
      Python 3.0 s, unittest 32 OK.

## Follow-ups / roadmap (updated 2026-12-31)

### A. Explanation quality: treat the reader as new to the language

- [x] Currently `prompt.md` assumes "fluent JavaScript/Python, learning Rust/Go". For the owner
      Rust and Go are effectively **new languages** (no beginner tutorial done). Strengthen the
      prompt: for the language being explained, assume the reader has not used it before —
      explain that language's constructs (ownership/borrowing/`mut`/`Option`/`Result`/`?`/`match`/
      traits; Go's `:=`/`defer`/goroutines/channels/interfaces/error handling; …) as new concepts,
      not only "things a JS/Python dev wouldn't guess". Drop the "skip basics like variables,
      loops, if" wording for the target language. (Done: reader is a learner with no prior
      knowledge of the target language; no assumption of JS/Python fluency; universal basics
      still skipped; bullets name the concept.)
- [x] Consider naming the concepts explicitly in the output (e.g. a short `Concepts:` line) so a
      beginner can connect syntax to the concept word and look it up. (Decided against by council
      pass 1, 2026-01-02: the bullets already name the concept and carry the glossary wording; a
      third heading duplicates them and would need `render.py`'s `HEADING_RE` extended.)
- [ ] Seed `glossary.json` with starter entries for the core constructs of each language
      (Rust, Go, Python, JS/TS) so answers are consistent before personal entries accumulate;
      the glossary is the deterministic layer that a beginner-focused prompt should lean on.
      Rust (50), Go (42), Python (50), JavaScript (37) and TypeScript (14) done, paraphrased from the official docs via `tools/build_sources.py`.
- [ ] Progressive learning: track which concepts were already explained (`learned` entries)
      so repeats get shorter and new concepts get the full beginner treatment.
- [x] Keep the ≤150-word gist cap; if beginner framing needs more room, allow slightly more
      but stay a gist (not a tutorial). (Raised to **200** with the learner prompt. Council pass 1
      agreed to keep 200, prompt-only, and re-measure after ~20 runs; sample body counts at the
      time: python 195, rust 185, go 165, ts 134 words. The real defect found was heading drift,
      fixed with a prompt rule plus an inline-heading split in `parse_blocks`.)

### A2. Docs links (pilot done) and deeper explanations

- [x] `Docs:` block: deterministic links for matched glossary keys, stored in `docs.json`
      (Rust 47/50, Go 42/42, Python 50/50, JavaScript 37/37, TypeScript 14/14; every URL
      fetch-verified 200 and anchors kept only when present in the page; Rust's `unwrap()`/
      `expect(`/`unwrap_or(` left unlinked because they exist on both Option and Result);
      rendered by `render_docs` (key — url when it fits, else key and url on separate lines;
      URLs never broken), capped at 5, covered by `tests/test_docs.py`.
- [ ] Optional: a second-pass "explain deeper" action (same block + previous answer → longer
      explanation, one more model call), if links are not enough depth.

### B. Decouple the model backend from Pi

- [x] `model.py` hardcodes `pi -p --provider openrouter --model deepseek/deepseek-v4.1-flash-1214`
      and requires Pi to be installed. Make the backend pluggable:
      - config resolution: CLI flag > env var > config file (e.g.
        `~/.config/explain-block/config.json`): provider, model, api base URL, api key (or the
        name of the env var holding it), command override.
      - default order: `pi -p` when `pi` is on PATH (use the user's Pi config; allow model
        override via env/flag), else a direct OpenAI-compatible `chat/completions` HTTP call
        (OpenRouter / OpenAI / local Ollama base URL) using the configured key/base/model.
      - clear error message when nothing is configured ("install pi, or set
        EXPLAIN_BLOCK_MODEL / EXPLAIN_BLOCK_API_KEY / EXPLAIN_BLOCK_BASE_URL …").
      - `--model` / `--provider` flags for one-off runs.
      (Done: `Settings` + `resolve_settings` in `model.py`; `--model`, `--provider`, `--backend`,
      `--base-url`; env `EXPLAIN_BLOCK_BACKEND/PROVIDER/MODEL/BASE_URL/API_KEY/COMMAND/CONFIG`;
      `api_key_env` indirection; `OPENROUTER_API_KEY`/`OPENAI_API_KEY` fallbacks; `auto` → pi
      else HTTP; actionable error; `tests/test_model.py`.)
- [x] Keep the prompt contract (system prompt file + user message) backend-agnostic so
      `pi -p`, direct HTTP, or any future backend receives the same thing.
- [x] README documents both paths; no Pi requirement for other users.
- [x] Onboarding: `explain-block --configure` (Ollama auto-detected, OpenRouter, OpenAI,
      other OpenAI-compatible, or Pi; writes config with mode 600, key pasted or via
      `api_key_env`) and `explain-block --show-config` (effective settings, key masked);
      `explain_block/setup.py`, `tests/test_setup.py`.

### C. Repo hygiene / distribution

- [ ] `LICENSE` file.
- [ ] GitHub Actions CI: `python3 -m unittest discover -s tests` (stdlib only; Python 3.11–3.14).
- [ ] `install.sh` (symlink shim + wrappers into `~/.local/bin`), or a `pyproject.toml` with a
      console script for `pipx`/`uv` (prompt.md/glossary.json would need to be package data).
- [ ] README: "Requirements / Install / Zed setup" (task + keymap snippets; servers for other
      users: rust-analyzer, gopls, basedpyright-langserver, typescript-language-server).
- [ ] Glossary public decision: keep `glossary.json` tracked, or `.gitignore` it (it records
      what the author has not learned yet). Currently tracked and empty.
- [ ] Optional: VS Code / Cursor extension as a second front-end (query the editor's own LSP via
      `vscode.executeHoverProvider` etc.; `vsce`/Open VSX; can use `vscode.lm`, no Pi needed).
- [ ] Optional: Pi package (`pi install git:…`) exposing an explain tool/command.
- [ ] Known quirk: a wedged lspmux-shared server instance is not recycled by our daemon
      (lspmux keeps the instance alive until its ~5 min idle timeout); kill the instance or wait.

## Guardrails

- Never pass `--tools` that let the `pi -p` explainer edit/write files in the repo.
- Never break the running ACP/agent thread: this tool only runs in a task terminal.
- Fail loudly when facts are missing or the file/symbol don't match; no silent fallback
  to model-only guessing once v1 exists.
- Keep the prompt short; if output exceeds ~150 words, trim the prompt contract, not the
  facts.

## References

- Zed tasks & variables: https://zed.dev/docs/tasks (task variables, `task::Spawn` with
  `task_name`, `$ZED_SYMBOL`), Zed blog "Syntax-Aware Task Spawning With Tree-Sitter"
  (2024-05-21), Zed PR #8865 (`ZED_SELECTED_TEXT`), issues #40118, #24833.
- Zed extension capabilities: https://zed.dev/docs/extensions/developing-extensions ,
  https://zed.dev/docs/extensions/capabilities
- Zed external agents (ACP) & Pi: https://zed.dev/docs/ai/external-agents ,
  https://zed.dev/acp/agent/pi
- Pi CLI flags: `pi --help` (v1.11.0).
- LSP grounding prior art: LspRag arXiv 2510.22210; Lanser-CLI arXiv 2510.22907.
- Pi LSP packages (not installed): `@spences10/pi-lsp`, `pi-lsp-extension`.
- Syntax Tutor: https://marketplace.visualstudio.com/items?itemName=MJLHThomassen.syntax-tutor
