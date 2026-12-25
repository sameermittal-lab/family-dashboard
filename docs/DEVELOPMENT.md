# Development and tests

## Run locally (any OS)

```bash
python3.12 -m venv .venv            # 3.11-3.14
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python app.py             # http://127.0.0.1:5000  (phone UI: /remote)
```

Without a `config.json` the app creates one from `config.example.json`. Volume
and screen controls answer "Windows only" on other systems. Set
`DASHBOARD_HOME=/some/dir` to keep data out of the checkout and
`DASHBOARD_PORT` to change the port.

## Tests

| Suite | Command | Needs |
|---|---|---|
| Python unit/API tests | `.venv/bin/python -m pytest -m "not browser"` | dev requirements |
| Browser tests (wall + phone, screenshots in `artifacts/screenshots/`) | `.venv/bin/python -m playwright install chromium` once, then `.venv/bin/python -m pytest -m browser` | Chromium |
| Everything | `.venv/bin/python -m pytest` | both |
| Lint / security | `.venv/bin/ruff check .` and `.venv/bin/bandit -c pyproject.toml -r app.py dashboard` | dev requirements |
| PowerShell: parse, PS 5.1 syntax, PSScriptAnalyzer, module, update/rollback on real git repos, contract against the real backend | `FD_TEST_PYTHON=.venv/bin/python pwsh -NoProfile -Command "Invoke-Pester -Path tests/windows"` | PowerShell 7, Pester 5, PSScriptAnalyzer, git |
| Supervisor end to end (crash, hang, request, stop) | runs only on Windows (`tests/windows/Supervisor.Integration.Tests.ps1`) | Windows, `.venv` from `install.ps1` |

Browser tests never reach YouTube or the weather, news and traffic services.
`tests/browser/fake_youtube.js` stands in for the YouTube IFrame API (with a
real clock, so progress, pause, mute and volume behave) and
`tests/browser/fixtures.py` routes search and widget data to fixed answers.
Pass them to a page with `open_page(..., setup=...)`.

Tests are offline: `tests/support/netguard.py` blocks non-loopback sockets in
the test process and, through `sitecustomize.py`, in servers the browser tests
start. Browser tests also abort every non-local request and fail on console
errors, so a CSP violation or an accidental CDN dependency fails the build.

Host notes for this repo's Linux dev box: Playwright's bundled Node needs
`libatomic`; if it is missing, set `PLAYWRIGHT_NODEJS_PATH=$(command -v node)`.
PowerShell 7 can run from an extracted tarball with
`DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1`.

## Themes

Edit the `BASE` list in `dashboard/themes.py` (id, name, mood, light or dark,
canvas, text, accent), then regenerate the file the browsers read:

```bash
.venv/bin/python -m dashboard.themes      # writes static/themes.json
```

`tests/test_themes.py` fails if `static/themes.json` is out of date, if a theme
is missing a token, or if any text, muted text or accent falls below its
contrast floor. The browser tests apply every theme to a wall with every widget
showing.

## CI

`.github/workflows/ci.yml` (Ubuntu): hash-checked install, ruff, bandit, pytest,
Pester on pwsh, Playwright. `.github/workflows/windows.yml` (windows-latest):
module import under Windows PowerShell 5.1, `install.ps1` into a real `.venv`,
all Pester suites including the supervisor integration test, pytest on Windows
(including the real Credential Manager round trip), and scheduled-task
registration and removal. Both run on push; neither has run yet for this
branch because it has not been pushed.

## Dependencies

`requirements.txt` pins direct dependencies; `requirements.lock` pins every
transitive dependency with hashes for Windows and Linux, Python 3.11+. After
changing `requirements.txt`:

```bash
.venv/bin/uv pip compile requirements.txt --universal --python-version 3.11 --generate-hashes -o requirements.lock
```

Added in v2 and why: `keyring` (Windows Credential Manager), `segno` (QR code,
pure Python). Fonts and Font Awesome are vendored in `static/vendor` (see
`static/vendor/LICENSES.md`).
