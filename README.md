# explain-block

Point it at a block of code — a whole function, a selection, or a single line — and it
prints a short, plain-language explanation of what that code does and what is not obvious
about it. Rust, Go, Python, and JavaScript/TypeScript are supported.

It is packaged as a Zed task (spawn the **explain block** task; binding a key to it is a
one-liner), and the same command runs from a shell for testing.

What sets it apart from pasting code into a chat window: before calling the model it asks
the project's language server for the facts — inferred types, hover summaries, and
diagnostics for the exact range — and puts them in the prompt. The explanation is anchored
to what the compiler and type checker actually see, not to a guess from the source text.

## Requirements

- Python 3 (standard library only).
- A model backend: `pi` on `PATH` (default when available; needs Node >= 22, located
  automatically by `find_node()` in `explain_block/model.py`), **or** an OpenAI-compatible
  chat API (OpenRouter, OpenAI, local Ollama). Easiest setup: `explain-block --configure` —
  see "Model call" for the settings, env vars and config file.
- A language server for the file's language, discovered in this order:

| Language | Server | Where it is found |
| --- | --- | --- |
| Rust | rust-analyzer | Zed's download (`.../Zed/languages/rust-analyzer/rust-analyzer-*`, newest by mtime), then `rust-analyzer` on `PATH` |
| Go | gopls | `PATH` / `~/go/bin/gopls` |
| Python | basedpyright | Zed's download, run with Zed's bundled Node; then `basedpyright-langserver` / `pyright-langserver` on `PATH` |
| JavaScript / TypeScript | vtsls | Zed's download, run with Zed's bundled Node; then `typescript-language-server` / `vtsls` on `PATH` |

Optional: [lspmux](https://codeberg.org/p2502/lspmux) to share one server instance with
Zed (see "Sharing the language server with Zed").

## Usage

In Zed: run the task **explain block** (or bind a key to it). Zed exports `ZED_FILE`,
`ZED_ROW`, `ZED_SYMBOL`, `ZED_SELECTED_TEXT`, and `ZED_WORKTREE_ROOT`; the script reads
those, or the equivalent flags for testing:

```sh
# 1-based row, no selection
explain-block --file path/to/file.rs --row 42 --symbol 'fn parse_config'

# selection mode
explain-block --file path/to/file.rs --selected 'x?.y ?? z'
```

Flags: `--file`, `--row`, `--symbol`, `--selected`, `--root`. Each falls back to the
matching `ZED_*` environment variable.

### What gets explained

1. **Selection present** (`ZED_SELECTED_TEXT` non-empty after strip) → the exact
   selection. If it can be located in the file, its enclosing item is sent as context only.
2. **No selection, cursor inside an item** → the whole item: function/method, struct, enum,
   trait, union, impl block, type alias, const, static, mod (Rust); func, type, var, const
   (Go); `def` / `async def` / `class` (Python, indentation-delimited, with contiguous
   decorators and `#` comments above); function / arrow const / class / method / interface /
   type / enum (JS/TS, brace-matched, with JSDoc and `//` comments above). Preceding doc
   comments and attributes are included.
3. **No selection, cursor not inside any item** (e.g. a `use`/`import` line, an attribute,
   a `mod` declaration) → the current line.
4. Blank line → `nothing to explain here`.

On the no-selection path, if `ZED_SYMBOL` (the breadcrumb, e.g. `mod tests > fn foo`) does
not match the item at the row, the script prints `save the file and retry (...)` and exits
1 — this catches a stale or unsaved buffer.

### Output

- Header: `selection`, the item name, or `line`, plus the file path, line range, and elapsed
  time.
- Styled gist: accent `Not obvious:` / `Types:` headings, coloured bullet markers, inline
  `code` spans in cyan (backticks removed), `guess:` bullets in yellow, wrapped to the
  terminal width with hanging indents.
- `Docs:` block: up to five links for the matched glossary entries that have an official
  documentation URL in `docs.json` (Rust 47/50, Go 42/42, Python 50/50, JavaScript 37/37,
  TypeScript 14/14; Rust's `unwrap()`/`expect(`/`unwrap_or(` are left unlinked because they
  exist on both Option and Result). Deterministic — the model never supplies URLs. An entry
  renders as `key — url` when it fits the width, otherwise key and URL go on separate lines;
  URLs are never wrapped or split so they stay clickable.
- While waiting, a one-line spinner shows progress (`reading types from the language
  server`, then `asking the model`), erased before the result prints.
- `NO_COLOR=1` disables colours (wrapping stays); `NO_SPINNER=1` disables the spinner.

### Environment variables

| Variable | Effect |
| --- | --- |
| `ZED_FILE` | File to explain (fallback for `--file`) |
| `ZED_ROW` | 1-based cursor row (fallback for `--row`) |
| `ZED_SYMBOL` | Breadcrumb used to detect a stale buffer (fallback for `--symbol`) |
| `ZED_SELECTED_TEXT` | Selection to explain (fallback for `--selected`) |
| `ZED_WORKTREE_ROOT` | Project root hint (fallback for `--root`) |
| `NO_COLOR` | Disable ANSI colours |
| `NO_SPINNER` | Disable the progress spinner |
| `EXPLAIN_BLOCK_USE_LSPMUX` | `1`/`true`/`yes`/`on` shares the language server with Zed where supported |
| `EXPLAIN_BLOCK_BACKEND` / `_PROVIDER` / `_MODEL` / `_BASE_URL` / `_API_KEY` / `_COMMAND` | model backend settings — see "Model call" |
| `EXPLAIN_BLOCK_CONFIG` | path to the config file (default `~/.config/explain-block/config.json`) |

## Language-server fact sheet

Before calling the model, the script starts the language server for the file's language
and builds a `Fact sheet (from the language server)` section for the target range:

- **Rust** — rust-analyzer: `textDocument/inlayHint` (inferred types for bindings and call
  arguments), `textDocument/hover` on up to 16 identifiers (calls/methods first, then
  types), and `publishDiagnostics` for the range.
- **Go** — gopls: hover and diagnostics. gopls returns no inlay hints, so there is no types
  list.
- **Python** — basedpyright: inlay hints, hover, and diagnostics. Always a direct server
  inside the warm daemon: basedpyright is not lspmux-compatible (it emits
  `window/logMessage` before the initialize response, which lspmux rejects with "first
  server message was not initialize response").
- **JavaScript / TypeScript** — vtsls: inlay hints, hover, diagnostics when present. vtsls
  returns no inlay hints unless TypeScript settings are supplied, so the tool answers its
  `workspace/configuration` request with `typescript.inlayHints.*` enabled
  (`LSP_CONFIGURATION` in `explain_block/languages/javascript.py`). vtsls does not publish
  diagnostics for clean files, so readiness uses a hover probe (`PROBE_READINESS`); the
  `Diagnostics:` section is omitted when none arrive. Language ids: `.js/.mjs/.cjs` →
  `javascript`, `.jsx` → `javascriptreact`, `.ts/.mts/.cts` → `typescript`, `.tsx` →
  `typescriptreact`.

### Project root

The language server is rooted at the nearest project marker walking up from the file, or at
`ZED_WORKTREE_ROOT` when that is a project root. Markers:

- Rust: `Cargo.toml`
- Go: `go.mod`
- Python: `pyproject.toml`, `pyrightconfig.json`, `setup.py`, `setup.cfg`,
  `requirements.txt`
- JS/TS: `tsconfig.json`, `jsconfig.json`, `package.json`

A monorepo worktree root may have no manifest; rust-analyzer then fails with
`FetchWorkspaceError` and never publishes diagnostics. JS/TS (`WORKTREE_ROOT_OK`) accept any
existing `ZED_WORKTREE_ROOT`, because vtsls handles a monorepo root fine and using the same
root as Zed is what lets lspmux share one vtsls instance.

### Readiness

After `textDocument/didOpen` the client waits until diagnostics for the file arrive **and**
all `$/progress` work is idle. rust-analyzer primes its cache, and fetching hints during
priming returns partial results (observed 0 → 5 → 0 → 29). Typical cold start: ~5 s Rust,
~1–2 s Go; that time is added to the model call.

### Warm daemon

Starting rust-analyzer per call costs ~5 s cold, and more while Zed's own rust-analyzer is
busy. So the script keeps one language server alive in a detached background daemon per
(language, workdir):

- Socket: `$TMPDIR/explain-block-<uid>/<lang>-<hash(workdir)>.sock`. The first call spawns
  the daemon; later calls reuse it.
- Responses include the fact sheet cached by file text, so re-asking the same block is
  instant; editing the file triggers `didClose`/`didOpen` plus a fresh diagnostics wait.
- The daemon disables rust-analyzer's flycheck (`initializationOptions: {checkOnSave: false,
  check: {command: "off"}}`) — cargo check is slow and contends for the cargo lock.
- It exits after 30 minutes idle (`DAEMON_IDLE_S`).
- A document is marked open as soon as `didOpen` is sent, so a retry after a timeout waits
  again instead of sending a second `didOpen` (rust-analyzer logs
  `duplicate DidOpenTextDocument` and then never publishes diagnostics).
- If the daemon can't be reached at all, the script falls back to a one-shot server.

If no server answers (missing binary, server crash, 60 s timeout), the script prints
`language server unavailable: <reason> — not explaining`, with details (waited time,
whether diagnostics arrived, active progress tokens, server stderr tail), and exits 1. It
does not fall back to a model-only answer. Typical warm call: ~0.1 s facts plus the model
call (~3–7 s); the first call for a project pays the server load once.

### Sharing the language server with Zed (opt-in)

Set `EXPLAIN_BLOCK_USE_LSPMUX=1` (in the Zed task's `env`) to share the language server with
Zed instead of spawning a private one:

- **Rust** — through **lspmux** (formerly `ra-multiplex`), a proxy that lets several LSP
  clients share one rust-analyzer instance per workspace.
- **JavaScript / TypeScript** — also through lspmux. The `zed-vtsls` wrapper
  (`bin/zed-vtsls`) resolves Zed's bundled node and `…/languages/vtsls/…/bin/vtsls.js`
  dynamically, so Zed updates don't break the `--server-path`. Zed's `lsp.vtsls.binary`
  uses the same lspmux client and wrapper string, and `lsp.vtsls.settings` carry the same
  TypeScript inlay-hint settings so a Zed-created shared instance also returns hints.
  Shared readiness uses the same probe as Rust (hover probes / diagnostics; the
  `didOpen` + `didChange` workaround for lspmux's suppressed duplicate opens).
- **Go** — gopls' own daemon mode, `gopls -remote=auto`, on both sides: one shared daemon,
  each client gets its own session (documents and diagnostics behave normally). If gopls
  lacks `-remote`, it falls back to a private gopls.
- **Python** — always direct (basedpyright does not survive lspmux's handshake).

If the env var is unset, lspmux is missing or its server is not running (Rust/JS/TS), or
gopls has no `-remote` (Go), the tool falls back to the direct server path. The daemon
socket key includes the full server command, so `direct`, `lspmux`, and `gopls -remote`
daemons never collide.

#### Setup for sharing

- Install lspmux (`cargo install lspmux`) and run `lspmux server` (e.g. as a LaunchAgent).
  Its config (`~/Library/Application Support/lspmux/config.toml`) should set
  `pass_environment = []` so the GUI (Zed) and the login-shell task produce the same
  `(workspace, env)` signature and share one instance.
- Symlink the wrappers into `~/.local/bin`:
  `zed-rust-analyzer` → `bin/zed-rust-analyzer` and `zed-vtsls` → `bin/zed-vtsls`. Each
  wrapper execs the newest binary Zed downloaded, so **Zed updating its server does not
  break anything** — no path is pinned to a dated binary.
- In Zed, set `lsp.rust-analyzer.binary` to `~/.cargo/bin/lspmux` with args
  `client --server-path ~/.local/bin/zed-rust-analyzer`, and `lsp.vtsls.binary` to
  `~/.cargo/bin/lspmux` with args `client --server-path ~/.local/bin/zed-vtsls`.
  explain-block passes the *same* `--server-path` wrapper string; lspmux keys instances on
  `(workspace, env, server command)`, so a mismatched string spawns a second server.
- For Go, set Zed's `lsp.gopls.binary` to `~/go/bin/gopls` with args `["-remote=auto"]`.
  explain-block runs the same command; the daemon socket lives in `$TMPDIR`
  (`gopls-<hash>-daemon.<user>`), and Zed's GUI env and the task shell share `TMPDIR`, so
  they find the same daemon.
- lspmux behaviour to know: when another client (Zed) already has a file open, lspmux
  suppresses our `didOpen`; rust-analyzer does not republish unchanged diagnostics, and
  vtsls does not publish diagnostics for clean files at all. So in lspmux mode the daemon
  sends a full-text `didChange` after `didOpen` and treats a non-empty `inlayHint` answer
  or a hover answer as readiness; the `Diagnostics:` section is omitted when no diagnostics
  notification was seen (rather than claiming "none").

## Wiring into Zed

Symlink the entry point onto `PATH`:

```sh
ln -s ~/Projects/explain-block/explain-block ~/.local/bin/explain-block
```

Add the task to `~/.config/zed/tasks.json`:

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

and bind a key in `~/.config/zed/keymap.json` (for example `alt-shift-e` in the `Workspace`
context) to `["task::Spawn", { "task_name": "explain block", "reveal_target": "dock" }]`.

`save: "current"` makes Zed save the active buffer before the task runs. No `$ZED_*`
variables appear in the task template, which avoids Zed's "tasks with unavailable variables
are filtered out" behaviour and shell-quoting of multi-line selections.

## Files

```
explain-block              entry shim (the command)
explain_block/             the package (Python 3, stdlib only)
  cli.py                   main(), args/env, target resolution, prompt assembly
  model.py                 model backends (pi or OpenAI-compatible HTTP), settings, node/pi discovery
  setup.py                 --configure wizard, --show-config
  render.py                ANSI styling, word-wrap, spinner
  servers.py               language-server discovery + shared-server commands
  lsp_client.py            LspClient + readiness waits
  lsp_facts.py             hover/inlay-hint/diagnostics fact sheet
  daemon.py                warm LSP daemon (unix socket)
  languages/               per-language support: rust.py, go.py, python.py,
                           javascript.py, scanner.py, base.py
tests/                     python3 -m unittest discover -s tests -v
prompt.md                  system prompt / output contract
glossary.json              per-language glossary, starts as {}
docs.json                  glossary key -> official docs URL (Docs: links)
bin/zed-rust-analyzer      execs the newest rust-analyzer Zed downloaded
bin/zed-vtsls              execs vtsls with Zed's bundled node
README.md                  this file
PLAN.md                    design notes, decisions, verification log, roadmap
```

The command name is hyphenated (`explain-block`, what `PATH` and `tasks.json` call) while
the Python package is `explain_block` (Python identifiers can't contain hyphens) — the shim
is the single place the two meet.

## Model call

Two backends, the same prompt contract either way (`prompt.md` as the system prompt, the
assembled message as the user turn) and a 90 s timeout (`TIMEOUT_S` in
`explain_block/model.py`). No model tools are enabled, so a run cannot touch files.

1. **Pi** (the default when `pi` is on `PATH`) — spawns:

   ```
   pi -p --no-session --no-builtin-tools --no-context-files \
      --provider <provider> --model <model> \
      --append-system-prompt <script_dir>/prompt.md -- "<message>"
   ```

2. **HTTP** (fallback when `pi` is absent, or `--backend http`) — a direct
   OpenAI-compatible `POST <base_url>/chat/completions` with
   `messages: [{role: system, content: prompt.md}, {role: user, content: <message>}]` and
   `Authorization: Bearer <api_key>` (no header for localhost base URLs). Works with
   OpenRouter, OpenAI, or local Ollama (`provider=ollama` → `http://localhost:11434/v1`).

Settings resolve as **CLI flags > environment variables > config file > defaults**:

| Setting | Flag | Env var | Config key |
| --- | --- | --- | --- |
| backend (`auto`/`pi`/`http`) | `--backend` | `EXPLAIN_BLOCK_BACKEND` | `backend` |
| provider | `--provider` | `EXPLAIN_BLOCK_PROVIDER` | `provider` |
| model | `--model` | `EXPLAIN_BLOCK_MODEL` | `model` |
| API base URL | `--base-url` | `EXPLAIN_BLOCK_BASE_URL` | `base_url` |
| API key | – | `EXPLAIN_BLOCK_API_KEY`, else `OPENROUTER_API_KEY` / `OPENAI_API_KEY` | `api_key`, or `api_key_env` naming the variable that holds it |
| pi executable | – | `EXPLAIN_BLOCK_COMMAND` | `command` |

`auto` picks `pi` when it is on `PATH`, otherwise HTTP. Defaults: provider `openrouter`,
model `deepseek/deepseek-v4.1-flash-1214` (only for openrouter — other providers need an
explicit model), base URLs `openrouter` → `https://openrouter.ai/api/v1`, `openai` →
`https://api.openai.com/v1`, `ollama` → `http://localhost:11434/v1`. The config file is
`~/.config/explain-block/config.json` (or `$XDG_CONFIG_HOME`/`$EXPLAIN_BLOCK_CONFIG`):

```json
{
  "provider": "openrouter",
  "model": "deepseek/deepseek-v4.1-flash-1214",
  "api_key_env": "OPENROUTER_API_KEY"
}
```

When no backend is usable the tool prints an actionable error (install `pi`, or run
`explain-block --configure`).

**First-time setup:**

- `explain-block --configure` — asks which backend (Ollama — models are auto-detected from a
  running daemon, OpenRouter, OpenAI, another OpenAI-compatible endpoint, or Pi), then asks
  for the model and API key and writes the config file (mode `600`; an API key can be pasted
  or left to an env var via `api_key_env`).
- `explain-block --show-config` — prints the config file path, the effective backend
  (`auto -> pi` / `auto -> http` / `none` with the reason), provider, model, base URL and
  whether a key is set (never the key itself).

`prompt.md` fixes the output contract: a 1–3 sentence gist, up to five `Not obvious:`
bullets for this reader (a learner with no prior knowledge of the language being explained,
so its constructs are introduced as concepts), an optional `Types:` line drawn only from
the fact sheet, and a hard 200-word limit.

The message carries: language, file path, instruction, imports from the top of the file,
matching glossary entries, the fact sheet, the code (fenced), and — for selections — the
enclosing item as context.

## Testing

```sh
python3 -m unittest discover -s tests -v
```

From the shell, without Zed:

```sh
explain-block --file path/to/file.rs --row 42 --symbol 'fn parse_config'
explain-block --file path/to/file.rs --selected 'x?.y ?? z'
```

## Glossary

`glossary.json` is keyed by language, then construct text:

```json
{ "rust": { "?": "unwrap Ok or Some, or return Err/None from the function early" } }
```

An entry is included in the prompt only when its key appears in the block being explained
as a standalone token, per language: a key starting or ending with an identifier character
must not be glued to another one, so `use ` fires on `use std::fs::File;` but not on
`because `. Comments and string/char literals are blanked before matching
(`mask_non_code` in `languages/scanner.py`), so a key cannot fire from prose in a comment
or a string; a longer matched key suppresses a shorter one it contains (`&mut ` hides
`mut ` unless `mut ` also occurs on its own). Seeded so far: Rust (50 entries), Go (42),
Python (50), JavaScript (37) and TypeScript (14); add one each time an explanation leaves
something unexplained. The seed is capped at 50 entries per bucket in `glossary.json`
(`tests/test_glossary.py`); `GLOSSARY_FAMILIES` in `cli.py` makes JSX read the JavaScript
bucket and TSX/TS read the JavaScript plus TypeScript buckets (so a TSX file can match up
to 51 entries). Keys that only ever occur inside string literals - Go's `%w` error verb
or a `json:"name"` struct tag - cannot be matched, by design: strings are blanked before
matching.

### Provenance

Seed entries are **paraphrased** from the official language documentation, not copied
verbatim:

| Language | Consulted | Upstream license |
| --- | --- | --- |
| Rust | [The Rust Reference](https://doc.rust-lang.org/reference/), [The Rust Book](https://doc.rust-lang.org/book/) | MIT OR Apache-2.0 |
| Go | [The Go Programming Language Specification](https://go.dev/ref/spec), [Effective Go](https://go.dev/doc/effective_go) | CC BY 4.0 (docs) |
| Python | [The Python Documentation](https://docs.python.org/3/) (glossary, language reference, tutorial, dataclasses) | PSF License 2.0 |
| JavaScript | [MDN Web Docs](https://developer.mozilla.org/en-US/docs/Web/JavaScript) (expressions and operators, nullish coalescing, optional chaining, Promise.all, Array.map) | CC BY-SA 2.5 or later |
| TypeScript | [TypeScript Handbook](https://www.typescriptlang.org/docs/handbook/intro.html) (everyday types, narrowing, utility types, enums) | CC BY 4.0 |

Raw extracts of the docs live in `sources/` (gitignored) and are regenerated on demand by
`tools/build_sources.py` (`python3 tools/build_sources.py rust go python javascript typescript`); only the curated,
paraphrased `glossary.json` is committed. If verbatim text is ever shipped, its upstream
license and attribution must come with it.

## License

MIT — see [`LICENSE`](LICENSE).


## Notes and limits

- Unsupported extensions print an unsupported-type error.
- The tokenisers are pragmatic: braces inside comments and strings are ignored by a small
  hand-written scanner (line comments, block comments, quoted strings, char literals, Go
  backtick strings, Rust raw strings; JS/TS template literals are treated as opaque and
  single-quoted strings as strings — regex literals are a known gap).
- JS/TS item extraction is a pragmatic subset: a function-like pattern inside a string or
  unusual syntax may fall back to the current-line explanation.
- Glossary masking is lexical, not a parser: JS/TS regex literals are recognised only where
  a regex can start (after an operator or a keyword such as `return`); a `/` elsewhere is
  read as division. Python 3.12+ f-strings that reuse the enclosing quote
  (`f"{"use ?"}"`) leak their inner text, so a glossary key inside one can still match.
  Rust and Go are fully covered; Python is covered apart from the 3.12 f-string case above.
  When in doubt the masker blanks more rather than less (a missed entry is harmless, a wrong
  one is not).
- There is no fallback to a model-only answer when the language server is unavailable.
