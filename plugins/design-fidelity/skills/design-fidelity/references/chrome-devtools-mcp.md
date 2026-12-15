# Chrome DevTools MCP Setup Guide

Browser automation and screenshots for Claude Code's own look at a page. It starts a headless browser of its own with a throwaway profile: it never attaches to the person's own Chrome and never raises Chrome's Allow prompt. Installed on every role (master + lab + prod) by the harness; switched on or off per launch folder with `/mcp`.

## Prerequisites

- Node.js 18+ with npm (provided by harness on master + lab WSL)
- A browser for it to start: Google Chrome where installed, else Playwright's chromium (`python3 -m playwright install chromium`; the master WSL has no Chrome of its own). The harness launcher (`scripts/chrome-devtools-mcp.sh` in the harness that maintains this guide; a plugin copy of this guide does not ship it) picks one at each start, so a Playwright update that removes an old chromium leaves no dead path.

## Connection state

The server starts with Claude Code and opens its browser at the first tool that needs one. "Failed to connect" in `/mcp` means the server process did not start; its log is under `~/.cache/claude-cli-nodejs/<launch folder>/mcp-logs-chrome-devtools/`. Two causes seen:

- A broken npx cache folder (`npm error code ENOTEMPTY` while renaming a folder under `~/.npm/_npx/`): move the named folder aside, then reconnect with `/mcp`.
- No browser to start: the launcher's one stderr line names the fix.

It does not attach to a running Chrome. That needs `--browserUrl`, `--wsEndpoint` or `--autoConnect`, which the launcher never passes. Another site's pages (sign-ins, bot checks) and the person's own Chrome go through the harness's browser-harness skill (a plugin copy of this guide does not ship it), never this server.

## Operator management

```
/mcp       # every configured server and its status; pick one to reconnect it, or to switch it on or off
```

- `/mcp` → chrome-devtools → Enable or Disable. Claude Code keeps the choice per launch folder in `~/.claude.json` (`projects["<folder>"].disabledMcpServers`), so it survives a restart and is not session-local. A session started in another folder has its own choice.
- A server's tools load when the session starts: after switching it on, or after its registered command changes, reconnect with `/mcp` or restart Claude Code.
- `/plugin` manages plugins, not this server.
- To remove it from this user's config: `claude mcp remove chrome-devtools -s user`. To re-add it, re-run the harness MCP installer, which registers the launcher (see Version pinning).

It stays on in every launch folder (the operator's decision, 2026-12-13: nearly every repo uses it). Switch it off only around a secret paste (Best practice below), then back on.

**Fallback when this MCP is disabled or its tools didn't surface this session**: the `playwright` Python lib drives the same headless chromium without needing an MCP server. See `playwright-fallback.md` for the install + script pattern, including the launch without `DISPLAY` / `WAYLAND_DISPLAY` (`env=browser_env()`) that WSLg needs. Canonical example: a repo-local headless-chromium E2E script. The fallback is also the right choice for cheap re-runnable AP #18 regression scripts (one Bash invocation per E2E flow vs 10-20 tool calls via MCP).

## Security note — browser state exposure

Chrome DevTools MCP runs with full browser access. While enabled, it can read and act on (#475):

- Open tabs, page DOM, navigation state
- Network requests including request/response headers (cookies, auth tokens)
- Pasted text in form fields and DevTools console messages
- Cached credentials surfaced via the page (e.g. autofilled passwords)

**Best practice**: switch chrome-devtools off with `/mcp` BEFORE pasting any secret (PAT, API key, master password) into a page its browser has open. Its browser holds only what this session opened (a throwaway profile, removed when the browser closes), never the person's own Chrome's cookies or saved passwords. The off switch stays off in that launch folder until switched on again.

## Version pinning + offline cache

The MCP server is fetched on demand via `npx -y chrome-devtools-mcp@<version>` (#475). For reproducibility:

- The harness launcher (`scripts/chrome-devtools-mcp.sh` in the harness that maintains this guide; a plugin copy of this guide does not ship it) pins `chrome-devtools-mcp@1.16.0`. A floating `@latest` was fetched again on start, and one update interrupted mid-download broke every later start with `npm error code ENOTEMPTY`. To move the pin: read the release (`npm view chrome-devtools-mcp version`), change `VERSION` in the launcher and the version this guide and the harness's MCP configuration guide name (`grep -rn '<old version>' docs/guides`), run the launcher once over stdio (initialize, then a `new_page`: this also fills the npx cache before several sessions start at once), then reconnect with `/mcp`. The harness MCP installer re-registers a `chrome-devtools` entry that is not the launcher and skips one that is.
- For air-gapped / offline-cache scenarios:
  ```bash
  # Pre-bootstrap on a network-connected machine of the same arch:
  npm install -g chrome-devtools-mcp@<version>
  # The package now lives at $(npm root -g)/chrome-devtools-mcp
  # Re-register the MCP server pointing at the local install:
  claude mcp remove chrome-devtools
  # The pinned version's entry point (another version: read "bin" in its package.json);
  # --executablePath where Google Chrome is not installed (the master WSL): the newest
  # Playwright chromium, as the launcher picks it.
  claude mcp add chrome-devtools --scope user \
    --env CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS=1 --env CHROME_DEVTOOLS_MCP_NO_CONFIG_DISCOVERY=1 \
    -- node "$(npm root -g)/chrome-devtools-mcp/out/Default/gen/src/bin/chrome-devtools-mcp.js" \
    --headless --isolated --usageStatistics=false --performanceCrux=false \
    --executablePath "$HOME/.cache/ms-playwright/chromium-<n>/chrome-linux64/chrome"
  ```
  This skips npx and its registry check on every Claude Code start. A later run of the harness MCP installer replaces this entry with the launcher, so on a machine that runs the installer, keep the launcher instead.

## Data leaving the machine

The launcher switches off the two modes that send data off the machine, both on in the package by default; switching either on is the operator's call:

- Google usage statistics: `--usageStatistics=false`.
- CrUX lookups of the URLs in a performance trace: `--performanceCrux=false`.

It also switches off the server's daily update check (`CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS`: it fetches the latest version and urges an install that would undo the pin) and its search for a config file of its own (`CHROME_DEVTOOLS_MCP_NO_CONFIG_DISCOVERY`: a stray `cd4a` config naming a running Chrome would make it attach). What still goes out: npx asks the npm registry at each start whether its cached copy of the pinned version is current, which carries no user data, and the pages it is asked to open.

Files: when the client does not negotiate the MCP roots capability, tools that read or write local files are kept to the OS temp folder (the server's own startup notice). The launcher does not pass `--allow-unrestricted-paths`.

## Usage Examples

### Take Screenshots

For a page review, save a PNG at each declared viewport (default desktop 1440 + phone 390) to a file and Read it, or use `/design-fidelity shoot`: the hook sizes a page's picture by its PNG width, so a JPEG or WebP counts only for a fixed-size output, and an inline MCP screenshot is not counted by the `sst3-page-review` hook (STANDARDS.md "Three-Tier Testing Framework" Run procedure step 3). Width sizing does not apply to a moving page's film files: its film sheets and reduced-motion still come from `shoot.py --film` and are matched by name (`<page>-<viewport>-film-sheet-<k>.png`, `<page>-<viewport>-still.png`).

```
Take a screenshot of https://example.com
```

### Navigate and Interact
```
Navigate to http://localhost:8888 and click the "Login" button
```

### Fill Forms
```
Go to the settings page and fill in the username field with "testuser"
```

### Test Backend Responses
```
Navigate to the dashboard, click refresh, and tell me if any errors appear
```

## Tool Categories

The pinned version lists 37 tools over `tools/list` (a 2026-12-13 probe); the table names the common ones.

| Category | Tools | Description |
|----------|-------|-------------|
| Input Automation | 8 | click, drag, fill, fill_form, handle_dialog, hover, press_key, upload_file |
| Navigation | 6 | close_page, list_pages, navigate_page, new_page, select_page, wait_for |
| Emulation | 2 | emulate, resize_page |
| Performance | 3 | performance_analyze_insight, performance_start_trace, performance_stop_trace |
| Network | 2 | get_network_request, list_network_requests |
| Debugging | 5 | evaluate_script, get_console_message, list_console_messages, take_screenshot, take_snapshot |

## Live computed-CSS via the MCP

`evaluate_script` is the MCP route for reading `getComputedStyle` on the attached
live page — the MCP equivalent of the headless `page.evaluate` read. The full
property-dict pattern lives in `playwright-fallback.md` ("Live computed-CSS reads"
section); do not duplicate it here — call `evaluate_script` with the same
`getComputedStyle` body when driving a live browser via the MCP.

The **design-fidelity SKILL** — visual design-fidelity loop that orchestrates these
mechanics (`SKILL.md`) — defaults to the headless
playwright route (no live browser state); reach for this MCP only for interactive
live inspection.

## Troubleshooting

### MCP Server Not Found
1. Verify server is configured: `claude mcp list`
2. If missing, re-run the harness MCP installer, which registers the launcher (a plugin copy of this guide ships neither; see Version pinning)
3. Restart Claude Code completely
4. See [Claude Code MCP setup](https://code.claude.com/docs/en/mcp) for detailed troubleshooting

### NPX Command Fails
1. Verify Node.js is installed: `node --version`
2. Verify npm is in PATH: `npm --version`
3. `npm error code ENOTEMPTY` in the server's log: move the folder it names under `~/.npm/_npx/` aside, then reconnect with `/mcp`
4. Try a manual install of the pinned version: `npm install -g chrome-devtools-mcp@<version>`

### Browser Doesn't Start
- The launcher runs it headless: no window opens, by design
- `chrome-devtools-mcp: no browser` on stderr: `python3 -m playwright install chromium`
- Run the launcher by hand to see its output: `bash scripts/chrome-devtools-mcp.sh --help`

## Configuration

**File**: `~/.claude.json` (user scope, added via `claude mcp add`)

See [Claude Code MCP setup](https://code.claude.com/docs/en/mcp) for setup instructions.

```bash
# What the harness MCP installer registers (see Version pinning)
claude mcp add chrome-devtools --scope user -- bash <dotfiles>/scripts/chrome-devtools-mcp.sh
```

## Screenshots Location

Screenshots are saved to: `../screenshots/` (a cross-repo folder one level above the repo, at the workspace root)

> Note: this path is for MCP-driven captures. The design-fidelity helper `shoot.py` (the
> default headless route) writes instead to `~/DevProjects/screenshots/<repo>/` (the
> CWD basename), and `pixel-drift.sh` to `~/DevProjects/screenshots/<repo>/diffs/` —
> both outside any git repo. The two routes use different output dirs by design.

## References

- [Chrome DevTools MCP](https://www.npmjs.com/package/chrome-devtools-mcp)
- [Claude Code MCP Docs](https://docs.anthropic.com/en/docs/claude-code/mcp)
- Another site's pages (sign-ins, bot checks) and the person's own Chrome: the harness's browser-harness skill (a plugin copy of this guide does not ship it), never this server
