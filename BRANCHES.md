# Fork branch guide — mobile, automation, HTTP hook

This document describes the feature branches in `pinion05/freelab` in detail: what each one changes, why, how it was verified, how it relates to upstream, and what is left before an upstream contribution. It is written for study and review, not as an upstream file.

## 0. Repository layout and bases

- Upstream: `microsoft/FreeHand` (default branch `main`).
- Fork: `pinion05/freelab` (default branch `main`).
- All four feature branches below are based on **`upstream/main` at `5f69ac9`** (`Show activity when Conversations is collapsed (#702)`).
- The fork's `main` is at `a5e3ebe` and is **6 upstream commits behind** `5f69ac9`. The feature branches therefore include those six upstream commits in addition to their own single commit. An upstream PR compares against `microsoft/FreeHand:main`, so only the branch's own commit shows up there.
- Feature branches each contain exactly one commit and are independent of one another (no feature branch is based on another feature branch).

| Branch | Commit | Base | Files changed | Diff |
|---|---|---|---|---|
| `fix-mobile-zoom` | `bfbc6b5` | `5f69ac9` | 3 | +47 / -1 |
| `mobile-model-picker` | `2bf40f2` | `5f69ac9` | 2 | +49 / -11 |
| `automation` | `990a5ca` | `5f69ac9` | 5 | +617 |
| `httphook` | `d6a5b17` | `5f69ac9` | 5 | +576 |

## 1. `fix-mobile-zoom` — mobile page zoom and keyboard viewport

### Purpose

On mobile browsers, focusing the composer could zoom the page (and leave it zoomed after the keyboard closed), making the header, send button and conversation text clip out of view. Two different browser behaviors were involved:

- **iOS Safari** zooms into a focused form field whose computed font-size is below 16px.
- **Firefox for Android** has a `zoom-to-focused-input` behavior (see Mozilla bug 1746126): it can zoom into a focused field and leave the page zoomed after focus is released. It honors `user-scalable=no` and `touch-action: manipulation` to disable that.
- Opening/closing the on-screen keyboard changes the visual viewport height; without resizing the app, the page scrolls around the composer.

### Changes

- `src/freehand/web/index.html`
  - viewport meta becomes
    `width=device-width, initial-scale=1, minimum-scale=1, maximum-scale=1, user-scalable=no, interactive-widget=resizes-content`
  - loads `/mobile.js` after `/extensions.js` (in this branch only, `/mobile.js` after `/panels.js`).
- `src/freehand/web/app.css`
  - appends a mobile block for `@media (pointer: coarse), (max-width: 760px)`:
    - `input, textarea, select, [contenteditable="true"], [contenteditable=""] { font-size: 16px !important; }`
    - `#next-question { font-size: 16px !important; }`
    - `#input { max-height: min(40vh, calc(var(--vv-height, 100vh) * .4)); }`
    - `* { touch-action: manipulation; }` (disables double-tap zoom everywhere; Firefox also uses it to disable zoom-to-focused-input)
    - `html, body, #app { height: var(--vv-height, 100%); }`
- `src/freehand/web/mobile.js` (new, 33 lines)
  - listens to `visualViewport` `resize`/`scroll` plus window resize/orientation/focus/pointer events
  - sets `--vv-height` to `Math.round(visualViewport.height)` on mobile when the scale is ~1, and resets `window.scrollTo(0, 0)` if the document itself was scrolled
  - does **not** mutate the viewport meta on focus/blur (dynamic meta changes made browser behavior worse)
  - leaves intentional pinch zoom alone (`scale != 1` removes `--vv-height` and stops touching the layout)

### Verified

- Ran through an `fh-flow` verification workflow (`branch-verify`): **31/31 checks PASS**, worktree HEAD `bfbc6b5` (`/tmp/fh_verify/mobile.json`).
- Playwright (Chromium, iPhone 13 emulation):
  - `#input`, `#find`, and dialog `input`/`textarea`/`select` computed `font-size` = `16px`
  - body and `#input` computed `touch-action` = `manipulation`
  - viewport meta identical before/after focus and after blur
  - `--vv-height` = `664px` initially, `500px` after resizing the viewport to 390×500, matching `visualViewport.height`
  - page errors: 0
- Manual API/static checks: `GET /` has the locked viewport meta, no `#automation`/`#hook` nav; `/mobile.js` 200; `/app.css` has all three rules; old `/hook/` paths are unrelated.

### Upstream relation and TODO

- **This branch overlaps open upstream PR #704** ("Prevent mobile input auto-zoom and dock composer flush on mobile viewports" by `veedeo`). Do **not** open a duplicate PR.
- #704 already has: 16px fields, `maximum-scale=1`, `viewport-fit=cover`, `100dvh`, dock/hint spacing cleanup, and `tests/test_web_layout.py` coverage.
- This branch's unique parts relative to #704:
  - `user-scalable=no`, `minimum-scale=1`, global `touch-action: manipulation` (needed for Firefox for Android's zoom-to-focused-input; verified empirically)
  - `mobile.js` visualViewport height fitting and scroll reset while the keyboard is open
- No upstream tests were added to this branch. If a follow-up PR is made after #704, add tests in the style of `tests/test_web_layout.py`.

## 2. `mobile-model-picker` — keep the model picker open without the keyboard

### Purpose

On a phone, tapping the model chip opened the model picker and immediately focused the search input. That opened the keyboard, which shrank the usable viewport and made the model list tiny. Dismissing the keyboard (or releasing focus) closed the picker entirely.

### Changes

- `src/freehand/web/app.js`
  - `watchMenu(pop, anchor, { onResize, keepOnFocusRelease })`
    - optional `onResize` handler: window/visualViewport resize calls it instead of closing the menu; visualViewport listeners are attached only when `onResize` is supplied
    - `keepOnFocusRelease`: `focusin` on `document.body`/`document.documentElement` (what a mobile keyboard's Done/back does) does not close the panel; outside pointerdown and Escape still close it
  - model picker (`pickModelAndEffort`)
    - adds `viewportHeight()` using `visualViewport.height` (guarded by scale ~1) instead of raw `innerHeight`
    - `place()` computes available room above/below the `#model` anchor from that visible height, clamps the list to at least 80px, and adjusts the groups/list budgets
    - on touch devices (`(pointer: coarse)`), focuses the popup container (`pop.tabIndex = -1`) instead of the search input, so the keyboard stays closed; desktop still autofocuses the search field
    - `replace()` re-runs `place()` on resize plus rAF/120ms/350ms to follow the keyboard animation
    - passes `{ onResize: replace, keepOnFocusRelease: true }` to `watchMenu`
- `src/freehand/web/app.css`
  - standalone mobile block (works without `mobile.js`):
    - `.pop.models { max-height: calc(var(--vv-height, 100dvh) - 16px); overflow: hidden; }`
    - `.pop.models .model-list, .pop.models .model-groups { min-height: 0; }`
    - `.pop.models input[type="search"] { font-size: 16px; }` (the upstream rule for this selector sets 13px and has higher specificity; included so this branch does not depend on `fix-mobile-zoom` for iOS zoom prevention)

### Verified

- Standalone branch tested in a temporary server and Playwright (Chromium, iPhone 13 emulation):
  - opening the picker: search input **not focused** (`activeElement` is the `.pop.models` container)
  - model search field computed `font-size` = `16px`
  - focus search → simulate keyboard by setting viewport to 390×420: picker stays open; list `maxHeight` recomputes (observed `292px`)
  - blur search + dispatch `focusin` on `<body>`: picker stays open
  - clicking outside: picker closes
  - desktop (1280×800): search input still autofocuses
  - page errors: 0
- Note: first standalone attempt exposed that `.pop.models input[type="search"]` (0,3,1 specificity) overrode `.pop.models input`; rule updated to the exact selector.

### Upstream relation and TODO

- **Good direct small-PR candidate**; no prior issue is required for a small, self-contained fix, but reference #704 as related (distinct behavior, no overlapping app.js change).
- Add an upstream test (existing browser fixtures in `tests/test_web_model_picker*.py` / `tests/test_web_layout.py`; `chrome_page` fixture requires `chrome_binary`).
- Attach before/after screenshots or a short recording (required by the PR template / hygiene bot).
- Files touched: `src/freehand/web/app.js`, `src/freehand/web/app.css`.

## 3. `automation` — scheduled JavaScript automations in the web UI

### Purpose

Let a person run JavaScript (Node.js) in the running `freehand web` server on a schedule, with a small management page in the sidebar. This is a human-side feature: it does not change what the model sees or how the agent loop works.

### Changes

- `src/freehand/automation.py` (new, 342 lines)
  - schedule parsing / next firing:
    - `parse_schedule(expr)` supports `every 30s`, `every 5m`, `every 1h`, `every 1d` (minimum 5s) and standard 5-field cron (`minute hour day month weekday`), including `*`, `?`, lists, ranges and steps; weekday 0 and 7 are Sunday
    - `next_run(expr, after)` computes the first matching local-time minute after `after`, handling month/day/hour jumps up to 5 years; day-of-month and day-of-week use Vixie-cron OR when both are restricted
  - `_run_js(code, event, timeout_s)` (stdlib only): writes a temp script with a preamble that reads JSON event from stdin into `globalThis.event` / `globalThis.payload`, runs `node run.js` with `cwd=home`, `FREEHAND_HOME` env, captures stdout/stderr (20,000-char tail), timeout handling (`exit_code=-1`, `timed_out=true`)
  - `Automation` class:
    - storage: `$FREEHAND_HOME/automation.json` → `{"automations": [...]}` with atomic temp-file replace
    - `snapshot()` returns automations (including `running` flag for in-flight items), `node` availability and `now`
    - `post()` actions: `save`, `delete`, `toggle` (enables/disables; enabling recomputes `next_run`), `run` (manual run, returns `{result, snapshot}`)
    - `_clean()` validates name, code (non-empty, ≤200 KB), timeout (1–600s, default 30), schedule, enabled; preserves `last_*` fields when editing
    - `_run_item()` guards against overlapping runs, builds event `{trigger, time, iso, automation:{id,name}}`, executes JS, stores `last_run`, `last_duration_ms`, `last_status`, `last_exit`, `last_stdout`, `last_stderr`, `last_trigger`
    - daemon scheduler thread polls every second (`_tick`), advances `next_run` and starts due automations in threads; invalid schedules disable the item and record an error; manual runs don't move the schedule
- `src/freehand/server.py` (+9 lines)
  - imports `automation`, creates `Hub.automation = automation.Automation(self)`
  - `GET /api/automation` → snapshot
  - `POST /api/automation` → `Automation.post(data)`, turning `ValueError` into HTTP 400
- `src/freehand/web/index.html` (+4 lines)
  - links `/automation.css`, adds sidebar nav button `#automation` ("Automation"), loads `/automation.js`
- `src/freehand/web/automation.js` (new, 218 lines)
  - opens an "Automation" dialog via the existing `openDialog` helper
  - lists items (schedule, next run, last status/time/duration/trigger, stdout/stderr preview) and supports New / Edit / Delete / Enable-Pause / Run now
  - editor fields: name, schedule (cron or `every …`), timeout, enabled, Node.js code textarea
  - API calls: `/api/automation` with `{action: save|delete|toggle|run, ...}`
- `src/freehand/web/automation.css` (new, 44 lines)
  - dialog/card/list/editor styles using existing CSS variables

### Verified

- `fh-flow` `branch-verify` node: **20/20 checks PASS**, worktree HEAD `990a5ca` (`/tmp/fh_verify/automation.json`).
  - invalid schedule → 400; empty code → 400
  - cron `*/5 * * * *` next run aligned to a 5-minute boundary, persisted in `automation.json`
  - manual run: `run manual manual-test`, `last_status=ok`, `last_trigger=manual`
  - `every 5s` scheduled run: `tick schedule`, `last_trigger=schedule`, `last_status=ok` after ~7s wait
  - Pause: `last_run` unchanged after 6s wait; Delete removes item; server restart keeps `manual-test`
  - UI: dialog title `Automation`, create/save shows card, Run now output `ui-run manual`, Pause changes button to `Enable`; page errors 0
- Changed files vs `upstream/main` are exactly `automation.py`, `server.py`, `web/automation.css`, `web/automation.js`, `web/index.html`; no `/hook` routes or hook UI.

### Upstream relation and TODO

- No duplicate found in upstream issues/PRs for scheduled JS automation (searched automation/cron/schedule/javascript).
- Large feature → open a **Feature request issue** first ("Web UI: scheduled JavaScript automations"), describe it as person-facing and explicitly note no change to the model prompt/tools.
- **No upstream tests yet.** Add core tests for schedule parsing/next_run and storage/actions plus an optional browser UI test.
- Attach a screenshot/recording of the dialog and a run result.

## 4. `httphook` — HTTP-triggered JavaScript hooks (`/httphook/<slug>`)

### Purpose

Let external services run a JavaScript (Node.js) script in the running `freehand web` server by calling a URL, and let the person manage those hooks from a sidebar page. Named **httphook** explicitly to avoid confusion with Freehand's existing lifecycle hooks (`src/freehand/hooks.py`: `pre_bash`, `post_turn`, etc.).

### Changes

- `src/freehand/httphook.py` (new, 247 lines)
  - storage: `$FREEHAND_HOME/httphook.json` → `{"httphooks": [...]}` (atomic save)
  - validation: slug `[A-Za-z0-9_-]{1,64}` (auto `wh_<8hex>` when blank), method `POST`/`GET`/`ANY`, non-empty code, timeout 1–600s, enabled; duplicate slugs rejected with 400
  - `HTTPHooks.snapshot()`: items plus `running` and `url_path: /httphook/<slug>`, `node` availability, `now`
  - `HTTPHooks.post()` actions: `save`, `delete`, `toggle`, `run` (manual run, `{result, snapshot}`)
  - `HTTPHooks.handle_httphook(path, method, query, headers, raw_body, remote)`:
    - requires prefix `/httphook/` and one slug, finds hook, rejects disabled (409) and method mismatch (409)
    - event passed to JS:
      `{trigger: "httphook", method, path, query, headers (lower-case keys), body (parsed JSON when possible else text), raw_body, remote, time, iso, httphook: {id, name, slug}}`
    - body capped at 1 MB; uses same Node runner preamble (`globalThis.event` / `payload`), 20k stdout/stderr tail
    - returns `{ok, httphook, exit_code, timed_out, stdout, stderr, duration_ms}`
- `src/freehand/server.py` (+43 lines)
  - imports `httphook`, creates `Hub.httphook = httphook.HTTPHooks(self)`
  - intercepts `GET /httphook/…` and `POST /httphook/…` **before** the host/token checks in `do_GET`/`do_POST` (webhook callers are external and unauthenticated)
  - `Handler.httphook_request(method, url)` reads POST body up to `BODY_MAX`, passes client address, maps `HTTPHookNotFound`→404, `HTTPHookError`→409, script failure→500, and returns JSON
  - management API: `GET /api/httphook` and `POST /api/httphook` (Bearer token, same-origin rules as other `/api/*`), `ValueError`→400
- `src/freehand/web/index.html` (+4 lines)
  - links `/httphook.css`, adds sidebar button `#httphook` labelled **HTTP Hook**, loads `/httphook.js`
- `src/freehand/web/httphook.js` (new, 238 lines)
  - "HTTP Hook" dialog: list cards with method + `/httphook/<slug>`, full URL + Copy URL button, last run status/trigger/duration/output
  - editor: name, slug, method, timeout, enabled, Node.js code textarea
  - actions: New HTTP hook / Edit / Delete / Enable-Pause / Run now via `/api/httphook`
- `src/freehand/web/httphook.css` (new, 44 lines)
  - dialog/card/editor styles (same design system as other extension dialog)

### Naming and collision fix

- Upstream already has `src/freehand/hooks.py` (lifecycle hooks) imported by `ui.py`. During development an earlier draft accidentally overwrote that file; the final branch restores it unchanged. The HTTP hook feature lives entirely in `httphook.py` / `/api/httphook` / `/httphook/<slug>` / `httphook.json`.
- Changed files vs `upstream/main` are exactly `httphook.py`, `server.py`, `web/httphook.css`, `web/httphook.js`, `web/index.html`.
- Old `/hook/` path is not registered (request falls through to normal auth check → 403).

### Verified

- Before the rename, an `fh-flow` node verified the hook feature as **32/32 checks PASS** at commit `69a80f5` (`hook` branch; artifact `/tmp/fh_verify/hook.json`), covering:
  - invalid slug/method/empty code → 400; duplicate slug → 400
  - unauthenticated POST `/hook/test-hook?x=7` + JSON body → 200 stdout `POST 7 {"hello":"world"} test-hook`
  - GET → `GET 8 "" test-hook`, `last_trigger=GET`; missing → 404; wrong method → 409; disabled → 409
  - failing script (`process.exit(3)`, stderr `bad`) → HTTP 500, `ok=false`, `exit_code=3`
  - restart persistence (3 hooks preserved)
  - UI: Hook dialog, default POST, URL display, Copy URL button, Run now output `ui manual`, page errors 0
- After renaming to `httphook` (`d6a5b17`), direct temp-server + Playwright checks passed:
  - page has `id="httphook"` (no old `hook` nav), `/httphook.js` and `/httphook.css` 200
  - save via `/api/httphook` returns `url_path=/httphook/rename-test`
  - unauthenticated POST `/httphook/rename-test?x=9` → 200 stdout `POST 9 rename-test {"a":1}`, response has `httphook: renamed`
  - storage file keys `["httphooks"]`
  - UI dialog title `HTTP Hook`, card URL `http://127.0.0.1:8784/httphook/rename-test`, page errors 0
  - old `/hook/…` path → 403

### Upstream relation and TODO

- Searched upstream: no HTTP-triggered webhook feature; there are many lifecycle-hook issues/PRs (#404, #222, #293, #544, #405, #444, #552) — mention in the issue that this is distinct.
- Large feature → open a **Feature request issue** first: "Web UI: HTTP-triggered JavaScript hooks (httphook)".
- **No upstream tests yet.** Add backend tests for validation/storage/hook requests/errors and a browser UI test.
- Attach screenshot/recording and the sample curl response.

## 5. Relationships, conflicts, and merge notes

- All branches share the same base commit `5f69ac9`; none depends on another.
- Shared files between branches:
  - `fix-mobile-zoom` and `mobile-model-picker` both edit `src/freehand/web/app.css`. The zoom branch replaces the mobile block; the picker branch adds its own block at the end. Both can be rebased/applied together with a trivial conflict resolution.
  - `automation` and `httphook` both edit `src/freehand/server.py` and `src/freehand/web/index.html` at very similar anchors (import block, `/api/...` route, `<link rel="stylesheet">`, sidebar nav button, `<script>` after `/panels.js`). Merge in either order and resolve the small hunk conflicts; neither changes the other's files.
  - None of the branches touch `src/freehand/runtime/`, `src/freehand/prompt.md`, tools, or `CHANGELOG.md`.
- Upstream PR hygiene reminders:
  - UI/web file changes require visual evidence in the PR body (screenshots, recording, or a code snippet).
  - Mention AI assistance in the template and keep `CHANGELOG.md` untouched.
  - Required local commands: `uv run pyflakes src tests .github/scripts` and `uv run pytest -q` (or `--suite=core` / `--suite=browser`).
- Open upstream PR #704 overlaps `fix-mobile-zoom`; do not open a duplicate. Use `mobile-model-picker` as the first small PR; use issues first for `automation` and `httphook`.

## 6. Local live installation vs fork branches (appendix)

The running local service (`freehand-web.service`, port 8767, proxied by tailnet-proxy) does **not** run these branches directly. It runs the installed PyPI package (`freehand-ai 0.1.5`) patched in `~/.freehand/patches/`:

- `opengateway-effort.patch` — provider fix sending `reasoning_effort` to OpenGateway.
- `extensions.patch` — combined live version of Automation + HTTP Hook (tabbed dialog, `/api/automation`, `/httphook/<slug>`).
- `mobile.patch` — live combined mobile fixes: viewport/16px/touch-action/mobile.js **plus** the model picker fix (`app.js`/`app.css`).
- `apply.sh` — idempotently reapplies all patches after `freehand update` (chain validated: original package → extensions.patch → mobile.patch reproduces the live files exactly).

The fork branches are the clean, independently reviewable splits intended for upstream contributions; the live patches are for local operation.

## 7. Quick commands used for verification

```bash
# one isolated worktree per branch
git -C ~/freelab worktree add --detach /tmp/fh-verify-mobile fix-mobile-zoom
git -C ~/freelab worktree add --detach /tmp/fh-verify-automation automation
git -C ~/freelab worktree add --detach /tmp/fh-verify-httphook httphook

# start a temporary server from a worktree with an isolated FREEHAND_HOME
FREEHAND_HOME=/tmp/fh-test-home PYTHONPATH=/tmp/fh-verify-automation/src \
  /home/pinion/.local/share/uv/tools/freehand-ai/bin/python -m freehand web --port 8782 --json

# parse the token from the first log line and call the API
TOKEN=$(python3 -c 'import json;print(json.loads(open("/tmp/fh.log").readline())["url"].split("token=")[1])')
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8782/api/automation

# run a hook manually (no auth)
curl -X POST -H 'Content-Type: application/json' -d '{"hello":"world"}' \
  'http://127.0.0.1:8783/httphook/test-hook?x=7'
```

Playwright checks used the system `python3` package with `/usr/bin/google-chrome` (`headless=True`, `args=['--no-sandbox']`); iPhone 13 device emulation came from `pw.devices['iPhone 13']`.
