# One-time Windows install

This is the only time the wall PC needs a keyboard and mouse. After it, the
dashboard starts on its own at every sign-in and every setting lives on your
phone.

Time: about 10–30 minutes, depending on which prerequisites need downloading.

## What you need

- Windows 10 or 11 on the wall PC, signed in with the account the dashboard
  will run as. A dedicated **standard (non-administrator) local account** such
  as "Dashboard" is recommended: the dashboard needs no admin rights.
- **App Installer / winget**, included with current Windows 10 and 11. The setup
  script uses it only for missing prerequisites.
- An internet connection for any missing packages and Python dependencies.
- The existing dashboard folder. For a fresh PC, either install Git first and
  clone the repository, or download the branch ZIP and extract it to
  `C:\FamilyDashboard`.

`setup.bat` checks Python 3.11–3.14, Git for Windows, Chrome/Edge and Tailscale.
It logs and skips anything already usable. Missing software is installed with
winget. Edge is accepted, so Chrome is installed only when neither browser is
available.

## Install

1. Open the folder in File Explorer and double-click **`setup.bat`**.
   It runs `windows\bootstrap.ps1`, which:
   - finds and skips working prerequisites;
   - installs missing Python 3.12, Git, Chrome (only if Edge is unavailable)
     and Tailscale through winget;
   - opens Tailscale for sign-in when it is newly installed or disconnected;
   - stops the existing scheduled supervisor, a running `start.bat` loop and
     only this dashboard's Python/browser processes;
   - runs `windows\install.ps1`, which creates `.venv`, installs the
     hash-locked dependencies, migrates configuration and registers the task;
   - restarts the dashboard after a successful installation. If installation
     fails, it re-enables and starts the previous scheduled task;
   - creates `config.json` from `config.example.json` **only if none exists**
     (an existing config is kept and migrated in place, with a backup);
   - moves the old v1 Startup-folder launcher (`FamilyDashboard.vbs`), if any,
     to `run\legacy\FamilyDashboard.vbs.bak`;
   - registers the scheduled task **"FamilyDashboard Supervisor"** for the
     signed-in user (at sign-in, plus a 5-minute repeat that restarts the
     supervisor if it ever stopped), running non-elevated in your desktop
     session;
   - when Tailscale is connected, privately shares the dashboard through
     Tailscale Serve.
2. The screen switches to the dashboard in kiosk mode within about a minute.
3. Optional, as administrator: right-click **`configure-kiosk.bat`** →
   *Run as administrator*. It sets "never sleep / hibernate on mains power" and
   registers the `FamilyDashboard` Windows Event Log source used to report
   repeated recoveries. It does **not** touch passwords, the lock screen or
   sign-in. If you ran the v1 version of this script, run
   `configure-kiosk.bat -RestoreLockDefaults` once: it removes the lock-screen
   and "no password after sleep" policies v1 set (exported first to
   `run\legacy\*.reg`).

Re-running `setup.bat` is safe: prerequisites already present are skipped, the
running dashboard is stopped only after checks finish, the healthy `.venv` is
reused, locked dependencies and the scheduled task are refreshed, and the
dashboard is restarted.

Bootstrap options (pass them to `setup.bat`):

| Option | Effect |
|---|---|
| `-NonInteractive` | Never prompt; a disconnected Tailscale install is left for later sign-in |
| `-SkipPrerequisiteInstall` | Check prerequisites but fail instead of installing missing ones |
| `-SkipTailscale` | Do not check, install or configure Tailscale |
| `-NoTask` | Do not register the scheduled task |
| `-NoStart` | Register but do not start now |

`-ConfigureTailscale` remains accepted, but normal interactive setup configures
Serve automatically after Tailscale is connected.

## Sign-in, lock screen and reboots

The dashboard never disables Windows sign-in or the lock screen. What that
means in practice:

- After a reboot (for example a Windows Update restart) someone must sign in
  once. Use **Windows Hello face** or a **PIN** on a touch screen, so no keyboard
  is needed. Optionally enable *Settings › Accounts › Sign-in options › "Use my
  sign-in info to automatically finish setting up after an update"*, which signs
  in and locks after update restarts so the dashboard is already running.
- While the screen schedule says "on", the wall page holds a browser screen wake
  lock, so the display does not time out. At "off" time it releases the lock and
  asks Windows to turn the monitor off. Windows' own lock policies still apply.
- Anyone at the wall can leave kiosk mode with Alt+F4, the same as any unlocked
  PC. A standard account limits what they can change.

These OS-level steps genuinely need a person at the PC (they are Windows
security decisions, not app settings): the one-time install above, signing in
after a reboot, and administrator approval for `configure-kiosk.bat`.

## Check it worked

- On the PC: Task Scheduler shows "FamilyDashboard Supervisor" as *Running*.
- `logs\installer.log` ends with `Done.`; `logs\watchdog.log` shows
  `backend ready` and `browser started`.
- On your phone (after [MOBILE.md](MOBILE.md)): System › Health says *Healthy*.

## Manual start and stop

- Stop for maintenance: `powershell -ExecutionPolicy Bypass -File windows\supervisor.ps1 -Stop`.
  The scheduled task's 5-minute repeat starts it again; to keep it off, disable
  the task: `schtasks /Change /TN "FamilyDashboard Supervisor" /Disable`
  (re-enable with `/Enable`).
- Run the supervisor in a visible window for debugging:
  `powershell -ExecutionPolicy Bypass -File windows\supervisor.ps1` (add
  `-NoBrowser` to leave the browser alone).
- **Fallback if the task or PowerShell supervisor is broken:** double-click
  `start.bat`. It runs the backend in a console window, restarts it up to 20
  times and opens the browser once. It does not detect hangs.

## Remove

Double-click **`uninstall.bat`**. It stops the dashboard and removes the
scheduled task. Your `config.json`, `notes.json`, music search history,
credentials, Google token, logs and photos are left in place. Options:
`-RemoveVenv` deletes `.venv`; `-RemoveTailscaleServe` turns off the Tailscale
Serve HTTPS listener. Keys saved
in Windows Credential Manager stay until you remove them in *Control Panel ›
Credential Manager › Windows Credentials* (entries named `FamilyDashboard`) or
from the phone before uninstalling. Delete the folder afterwards to remove
everything.
