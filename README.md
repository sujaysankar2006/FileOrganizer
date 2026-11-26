# Aura Smart Organizer

A local-first Python CLI for macOS that previews file organization, optionally analyzes images and documents with Ollama or Codex CLI, and records recoverable file movements in SQLite. **Dry-run is the default. No folders are monitored automatically.** Ollama is optional. Offline rules require no model; Codex requires an existing login and is subject to account usage limits. Aura does not download models.

## Run with the repaired local environment

The project `.venv` now uses Python 3.9 with access to the existing system/user packages. This is an explicit offline fallback, not a fully isolated or reproducible dependency installation. The earlier empty Python 3.12 environment is retained in `.venv-incomplete`. Core imports and tests work with:

```bash
.venv/bin/python main.py --help
.venv/bin/python main.py doctor --check-codex
.venv/bin/python -m pytest -q
.venv/bin/python scripts/smoke_test.py
```

`doctor` reports missing dependencies and returns a nonzero status when required packages or the requested AI provider is unavailable. It is also usable with a bare Python interpreter before Pydantic is installed. No files are scanned by this command.

The latest local check found Codex CLI 0.172.0 and an Ollama executable. pypdf, Watchdog, pillow-heif, PyMuPDF and Tesseract are missing in this environment. PDF/HEIC/OCR integration tests therefore need those dependencies. A live Codex check with a synthetic image was blocked by the surrounding sandbox during app-server initialization (`Operation not permitted`); live inference is unverified. Aura does not bypass that restriction. The diagnostic does not download models or start services.

Monitoring now uses periodic polling automatically when Watchdog cannot be imported. Use `--watch-backend polling` to select it explicitly or `--watch-backend watchdog` to require native events. Polling uses the same safety, duplicate, history and undo engine. A dashboard can pass a stop event for cooperative shutdown.

When internet access is restored, install the declared dependencies with:

```bash
UV_CACHE_DIR="$PWD/.uv-cache" uv sync --extra test --extra heic
```

Add `--extra ocr` only if you want PyMuPDF OCR; Tesseract is a separate prerequisite. A local Ollama model still needs explicit installation. Do not interpret a successful core smoke test as verification of model accuracy or missing optional features.

## Install

Python 3.9+ is supported; Python 3.12 is recommended. From this directory:

```bash
uv sync --extra test --extra heic
uv run python main.py --help
uv run pytest -q
```

If uv cannot write its default cache, set `UV_CACHE_DIR` to a writable directory. An alternative is `python3 -m venv .venv`, then `.venv/bin/python -m pip install -e '.[test,heic]'`. Network access to PyPI is required for the first installation. HEIC support is optional; omit `--extra heic` if unnecessary. No administrator privileges are needed.

This development environment could not resolve PyPI. Tests ran using the existing Python environment; Watchdog, pypdf, pillow-heif and PyMuPDF were unavailable. See validation below before relying on unattended operation.

## Preview and organize

Choose one explicit folder. Scanning is shallow unless `--recursive` is supplied. Never select your entire home folder.

```bash
uv run python main.py scan --folder ~/Downloads
uv run python main.py preview --folder ~/Downloads --provider ollama
uv run python main.py organize --folder ~/Downloads --provider ollama
# Explicit approval for this invocation to move eligible files:
uv run python main.py organize --folder ~/Downloads --provider ollama --apply
uv run python main.py history
uv run python main.py review
uv run python main.py duplicates --folder ~/Downloads
uv run python main.py status
```

`scan` and `preview` both produce full proposals, without moving files. `organize` also previews unless `--apply` is supplied. Previews update the local observation database and logs; they do not change input files or create Organized folders. Output is JSON with source, destination, SHA-256, analysis, action, and reason. Apply prints a session ID and individual operation IDs. Errors produce nonzero exit status; review decisions are normal outcomes.

All commands default to `.aura` in the current working directory. Use the **same `--state /absolute/path/to/state`** on all commands, including background jobs. SQLite stores paths and classification metadata locally with restrictive permissions. Descriptions may contain model-generated text; do not publish the database. Logs rotate at 1 MB with three backups. Background stdout/stderr logs do not rotate automatically and need occasional maintenance.

Only approved input folders are traversed; output is `<input>/Organized`. Folders are created when a move needs them. Images go to Random Photos or Screenshots and their validated subcategories. PDFs and Documents use the document taxonomy in `aura/models.py`; remaining types retain the original category mapping, with Design Files added. Unknown types go to Others. Uncertain, corrupt, unsupported, oversized, or unsafe files **remain at their original locations**, with review reasons available through `review`; there is intentionally no automatic move into Needs Review.

Duplicates are never deleted or moved. `duplicates` compares SHA-256 within the approved scan and revalidates recorded destinations from this state database. It reports identical locations, not visually similar images. It does not claim to search the entire disk. Optional perceptual matching and approved duplicate relocation are not implemented.

## Organize all ordinary file types without AI

Use explicit type mode when you want images, PDFs, documents and installers filed immediately without content-based renaming:

```bash
.venv/bin/python main.py preview --folder ~/Downloads --mode type --max-bytes 2147483648
.venv/bin/python main.py organize --folder ~/Downloads --mode type --max-bytes 2147483648 --apply
```

This example permits files up to 2 GiB, including larger DMG installers. JPG/JPEG/PNG/HEIC/WEBP go to Random Photos, filename-recognized screenshots go to Screenshots, PDFs go to PDFs, and DMG/PKG/IMG/ISO disk images/installers go to Installers. Original filenames and bytes are preserved; collisions receive a numeric suffix. No AI confidence or content classification is claimed in this mode. The default remains AI mode. Meaningfully named, valid images/documents use local rules and preserve names; ambiguous names require analysis or remain for review. Duplicate, cloud, project, database, symlink and incomplete-download protections still apply. Type mode does not validate file contents or traverse directories unless `--recursive` is explicitly requested.

## Optional Codex CLI analysis

Aura checked the installed `codex-cli 0.172.0`, `codex exec --help`, root command help, and feature flags before implementation. `doctor --check-codex` repeats capability checks without sending file content. Unsupported safety flags fail closed to local rules during analysis. No CLI installation, account login, or model download is performed automatically.

```bash
# Fully local preview; no network requests or model required:
.venv/bin/python main.py preview --folder /path/to/approved-folder --provider rules

# Codex selected but no content permitted: uses offline rules only:
.venv/bin/python main.py preview --folder /path/to/approved-folder --provider codex

# Explicitly permit this file's content to be sent to Codex for this invocation:
.venv/bin/python main.py preview --folder /path/to/approved-folder --provider codex \
  --allow-remote-file /path/to/approved-folder/IMG_001.png
```

**Dry-run prevents file movement, not approved AI transmission.** Treat every image, screenshot and document as potentially private. There is no automatic “safe to upload” detector or blanket folder consent. Repeat `--allow-remote-file PATH` for each file you explicitly permit, including any sensitive material it contains. Consent is bound to the exact path and SHA-256 at invocation start; changed bytes require a new invocation and permission. The actual extraction snapshot must also match that hash. Consent is checked before both transmission and cached-result reuse. `--allow-icloud` and `--apply` do not grant remote-analysis permission.

Codex receives a metadata-free JPEG copy resized to at most 1024 pixels, plus non-identifying screenshot hints; PDF/DOCX/TXT/Markdown input is extracted locally and limited to 16,000 characters. Original documents are not attached. PDF extraction requires pypdf, DOCX requires python-docx, HEIC decoding requires pillow-heif, and optional scanned-PDF OCR requires PyMuPDF/Tesseract. Unsupported or corrupt content stays for review. Screenshot understanding uses the attached image, including when an ambiguous filename has no screenshot hint. Meaningful filenames skip AI, so those images receive only local classification.

Python invokes `codex --no-daemon exec` with an argument list and stdin prompt, never a shell command. Each request runs in a disposable directory using `--sandbox read-only`, `--ephemeral`, `--ignore-user-config`, `--strict-config`, an output schema, and a separate final-response file. It sets approval policy to `never`, disables web search, shell tools, local-image reading tools, hooks, apps, plugins, memories, browser/computer use and delegation features, and does not load project instructions. No sandbox bypass, rule bypass, extra writable directories, or trust grant is used. Existing authentication is used; personal model configuration is ignored. Use `--model` to explicitly select an image-capable Codex model if needed; otherwise Codex chooses its built-in default. Ollama retains its separate `gemma3:4b` default.

The schema requires all response fields and rejects extra fields. Pydantic strictly validates types, confidence, taxonomy and text limits; the engine checks image/document category consistency and safe generated names. Model output supplies no filesystem destinations. Only the Python engine can approve destinations and perform journaled moves/renames. Content is marked as untrusted data; tool restrictions and sandboxing are enforced independently of the prompt. CLI errors are sanitized so document text and raw model diagnostics are not stored in review reports.

`--ai-timeout 120` bounds each Codex process attempt (including startup); timed-out process groups are terminated. `--ai-retries 2` permits at most three attempts. Only transient failures are retried, with exponential backoff. Rate-limit retry delays are honored when reported numerically; a delay above 60 seconds defers to a later preview rather than holding the scan. Exhaustion starts a cooldown (30 seconds minimum, one hour maximum). Authentication, sandbox and schema failures are not retried. `--ai-min-interval 2` spaces requests. Successful validated results use a bounded, 256-entry in-memory cache keyed by content hash and classification context; it lasts only for the provider instance. Failure/fallback results are not cached, allowing recovery after cooldown. No content cache is written to disk.

The `rules` provider works offline, validates supported content, recognizes screenshot filenames/metadata and a small set of document markers, and preserves original names. It cannot caption arbitrary photographs or understand arbitrary screenshots; uncertainty leaves the file in place. It is also the fallback for Codex and Ollama failures. Apple Vision is not required or implemented.

Codex is restricted to foreground scan/preview/organize work. `watch` and `start` reject Codex; launchd generation rejects remote consent. This prevents per-invocation upload permission from becoming persistent automation. File movement still requires the separate `organize --apply` option; review the dry-run proposals first.

See the official [non-interactive CLI guide](https://developers.openai.com/codex/noninteractive) and [configuration reference](https://developers.openai.com/codex/config-reference). Synthetic tests cover a fake CLI through a real subprocess, attachment/schema handling, extracted DOCX/text, consent and changed bytes, retries/cooldowns, timeout termination, malformed responses, dry runs, movement and undo. No personal files are used as test fixtures.

## Local AI

Install Ollama separately and, only when you are ready for the model download, run:

```bash
ollama pull gemma3:4b
# If Ollama is not already serving locally:
ollama serve
```

Aura does not run those commands for you. Use `--provider ollama --model gemma3:4b` to enable inference. The default provider is `none`: ambiguously named images and documents remain for review. Meaningfully named, valid images/documents use local rules; other recognized categories use their extensions.

Gemma 3 4B is a practical initial vision-language choice: its published Ollama artifact is approximately 3.4 GB and supports text and images. **That is download size, not runtime RAM.** An 8 GB M1 may experience memory pressure; actual speed and accuracy require local measurement. Inference is sequential, images are resized in memory to at most 1024 pixels, context is bounded, and the model unload timeout is two minutes. Original image bytes, extensions, metadata and quality are preserved by file movement. 1B/270M Gemma 3 variants are text-only and cannot replace the vision model.

The provider sends validated-schema requests exclusively to `127.0.0.1:11434`. Environment proxies and redirects are disabled. It has no tools, shell access, cloud fallback, or download behavior. File text is explicitly treated as untrusted data. Responses must pass Pydantic type, confidence and category validation; arbitrary model paths never become destinations. AI confidence is a heuristic, not a calibrated probability. The default threshold is 0.85 (`--threshold`). AI failure falls back to local rules. Rules preserve names and leave uncertain content for review.

Filename generation rejects numeric identifiers, credential terms, email-like names, and generic image/photo names. The prompt forbids personal identity inference and sensitive information. These controls cannot prove semantic correctness or detect every possible sensitive string; review proposals before enabling unattended renaming. Meaningful image and document filenames skip AI and are preserved. Ambiguously named images/documents can receive short content names when confident. Collisions receive numeric suffixes, which are collision identifiers rather than invented content names.

Screenshot detection combines filename patterns, macOS Spotlight capture metadata, image dimensions/flat-region evidence, and the vision model's content judgment. Flat regions are weak hints, not a deterministic screenshot classifier. Renamed screenshots can still be detected visually. macOS metadata availability varies with Spotlight indexing.

### Technology choices

- **Ollama + vision-language model:** generates open-ended names and structured categories behind the abstract `Provider` base class; models are replaceable without modifying the engine.
- **Apple Vision:** useful for local OCR/image labels with low integration overhead at runtime, but requires platform-specific bindings and does not directly supply an equivalent open-ended captioning interface. Not implemented in this release.
- **CLIP/MobileCLIP:** useful for choosing among predefined labels; a separate caption/name strategy is needed. No additional model downloads are introduced here.
- **pypdf + python-docx:** default PDF/DOCX extraction. TXT/Markdown are decoded locally. PDF extraction uses the first eight pages; document input is bounded before inference. Unsupported legacy DOC/RTF/ODT files remain for review.
- **Optional PyMuPDF OCR:** install with `uv sync --extra ocr`; supply `--ocr`. Requires a separately installed Tesseract and language data. OCR is attempted on the first three pages when extracted PDF text is insufficient. PyMuPDF has AGPL/commercial licensing; review its license if redistributing. Default extraction uses pypdf.
- **Pillow + optional pillow-heif:** validates/decodes supported images; oversized images and unsupported codecs remain for review.

Official references: [Ollama structured outputs](https://ollama.com/blog/structured-outputs), [Gemma 3 model details](https://ollama.com/library/gemma3), [PyMuPDF licensing](https://pymupdf.io/licensing).

## Safety, history and undo

```bash
uv run python main.py undo --folder ~/Downloads --last
uv run python main.py undo --folder ~/Downloads --last --apply
uv run python main.py undo --folder ~/Downloads --session SESSION_ID --apply
uv run python main.py undo --folder ~/Downloads --id OPERATION_ID --apply
uv run python main.py recover --folder ~/Downloads
uv run python main.py recover --folder ~/Downloads --apply
```

Undo is preview-only without `--apply`. It verifies the recorded SHA-256, restores the exact original path/name, and refuses to overwrite an occupied path or undo an edited file. Session undo runs newest-first. Use the original approved folder and the same state directory. `--last` means the latest completed operation, not the whole session.

SQLite uses WAL and FULL synchronous mode. Before moving, the engine journals a `prepared` intent, creates an exclusive destination hard link, syncs its directory, verifies identity and bytes, journals `linked`, removes the source directory entry, syncs the source directory, and records completion. Hard links preserve the inode and all bytes/metadata. No destination is overwritten. Same-volume movement is required; cross-device operations fail safely instead of falling back to copy-and-delete. The application never permanently deletes user content; completing a move removes one directory entry after a verified second entry exists.

Recovery is conservative and explicit. It can finalize a completed move when only the verified destination exists or recognize an aborted move when only the source exists. If both paths exist or hashes differ, it retains every file and marks manual review. Undo has an equivalent journal. Recovery does not guess which copy to remove. Do not delete the SQLite database or its WAL files while operating; they are needed for history and undo.

A process-level file lock serializes movement per state directory. Watchdog callbacks only set a wake-up event; one worker owns SQLite and inference. Every apply rechecks stat identity and SHA-256, so a stale proposal is rejected. Stability requires a minimum file age and an unchanged observation interval (default 3 seconds, configurable with `--stable-seconds`). This is a best-effort check: no portable mechanism guarantees an unrelated application will not begin editing immediately afterward. Do not use Aura for actively edited files or untrusted directories with concurrent path mutations.

Excluded inputs include symlinks and symlink ancestors, existing hard links, hidden paths, Applications/System/Library, database extensions and sidecars, incomplete downloads, code files, virtual environments, node_modules, and folders under common programming-project markers. Recursive scans prune protected directories. Home-level package manifests (for example, `~/package.json`) do not make Downloads or Desktop programming projects. Actual project ancestors below home and VCS repositories, including a home-level repository, remain protected; selecting the home directory itself is still forbidden. Default maximum file size is 100 MiB (`--max-bytes`); empty files are held. Cloud placeholders, known cloud paths and available cloud metadata are blocked unless `--allow-icloud` explicitly approves that input. Cloud detection is conservative but cannot identify every third-party sync client. Opt-in cloud moves may trigger sync changes; ordinary local folders are the recommended starting point.

Validation checks decoded image/document content. Other categories use extensions and filesystem checks; Aura is not a universal media validator or malware scanner. Custom/unmarked programming projects and unknown database formats cannot always be recognized, so approve folders deliberately.

## Monitoring and scheduling

```bash
# Foreground monitoring, dry-run:
uv run python main.py watch --folder ~/Downloads --provider ollama
# Explicit movement approval:
uv run python main.py watch --folder ~/Downloads --provider ollama --apply
```

Ctrl-C stops monitoring. Watchdog handles events; periodic reconciliation retries unfinished downloads and catches missed events (`--interval`, default 60 seconds). Events under output/state are ignored. Dry-run output is deduplicated, but periodic scans still hash eligible inputs and cache up to 256 successful analysis results in memory per provider; new processes repeat inference for ambiguous names; large folders can consume CPU. Start with a small input folder and increase the interval for battery-sensitive use. Notifications are opt-in with `--notify`.

```bash
# Inspect a launchd plist; no service is installed or started:
uv run python main.py start --folder ~/Downloads --provider ollama
# Explicit approval to install/start a dry-run agent:
uv run python main.py start --folder ~/Downloads --provider ollama --approve-service
# Add --apply separately to approve automatic movement.
# Add --login to explicitly approve installation in ~/Library/LaunchAgents.
# Scheduled reconciliation instead of a continuous watcher:
uv run python main.py start --folder ~/Downloads --schedule-seconds 3600 --approve-service
uv run python main.py status
uv run python main.py stop
```

A schedule runs on the next interval unless login RunAtLoad is requested. Minimum schedule interval is 60 seconds. Installation refuses to overwrite an existing plist. To change service settings, stop the agent, inspect/remove its old plist, then install the replacement. `stop` unloads the agent but leaves its plist. To disable login startup permanently, also remove `~/Library/LaunchAgents/local.aura.smart-organizer.plist` after stopping. Non-login plists live in the selected state directory and are not loaded at the next login. No service was installed during development. macOS may require granting the terminal/Python access to the specifically chosen Downloads/Desktop folder in Privacy & Security; administrator/root access is not required.

## Architecture and validation

The original extension category mapping is retained in `aura/classifier.py`. Its `shutil.move` implementation was replaced because it did not provide durable recovery or atomic collision protection.

- `models.py`: configuration, validated analysis and operation plans.
- `safety.py`: scope, exclusions, stability, stat identity and SHA-256.
- `classifier.py`: extension routing, generic filename detection and sanitization.
- `ai.py`: abstract provider contract, loopback Ollama, extraction, screenshot evidence.
- `providers.py`: offline rules, provider factory, retries, pacing, cooldowns and memory-only cache.
- `codex_provider.py`: per-file consent, snapshot extraction, CLI capability checks, read-only subprocess and structured output.
- `engine.py`: planning, duplicates, safe movement, recovery and undo.
- `database.py`: SQLite journal, pending observations and process lock.
- `watcher.py`: event coalescing, polling fallback and sequential reconciliation.
- `macos.py`: notifications and launchd generation/explicit installation.
- `cli.py`: command interface and rotating logs; `main.py` is a minimal entry point.

A future PySide6 dashboard can call the engine/provider interfaces and read history/observations without rewriting file movement. A desktop GUI is not included.

Tests use temporary directories, generated images and synthetic bytes only. Run `python3 -m pytest -q` in an environment with pytest, Pydantic and Pillow. Optional integration tests skip missing extractors/Watchdog. Development result: **92 passed, 3 skipped** (missing pypdf, pillow-heif and Watchdog). DOCX extraction was tested with a generated document. Current unit coverage includes routing, filename privacy, screenshots, structured response transport, AI uncertainty/failure, corrupted images, hash duplicates, collision preservation, dry runs, undo, permissions, symlinks, cloud metadata, recursive exclusions, concurrent operations, interrupted movement and launchd plist generation.

**Release boundary:** This is an implemented, tested application foundation, not a claim of production certification. Live Ollama accuracy/performance, real PDF/HEIC/OCR extraction, Watchdog operation and launchd installation need validation on the target Mac after dependencies/model installation. A synthetic live Codex attempt was blocked at app-server initialization by the surrounding sandbox. Model output was not obtained; macOS service mutation was not performed. No personal files were scanned, moved or used as fixtures.
