# AppDeck

**Read in:** [Русский](README.md) | **English** | [简体中文](README.zh-CN.md)

A Windows utility written in Python that gathers installed applications into
one list. Tick the ones you need and press **START** — only the selected
applications will launch. **STOP** closes only the checked running
applications.

Interface in Russian, English and Chinese, dark and light themes, five accents.

## Screenshots

| Dark theme | Light theme |
| --- | --- |
| ![Main window, dark theme](docs/screenshots/main-dark.png) | ![Main window, light theme](docs/screenshots/main-light.png) |

![Settings](docs/screenshots/settings.png)

![Profile editor](docs/screenshots/profile-editor.png)

![Tray menu](docs/screenshots/tray-menu.png)

## Features

- **Application list.** Automatic search across Start menu, desktop and
  taskbar shortcuts, installed-programs registry, Microsoft Store (UWP) and
  portable folders. Manual `.exe` adding and import from running processes and
  open windows.
- **Search and filters.** Search by name, path and processes with operators
  `is:running`, `is:favorite`, `is:hidden`, `is:system`. Chips: “All”,
  “Running”, “Favorites”, “System”, “Protected”, “Administrator”, “Hidden”.
- **START and STOP.** Only checked applications launch; already running ones
  are not duplicated. STOP closes only checked running applications; unchecked
  applications are left untouched.
- **Profiles.** Ready-made application sets with closing rules: close nothing,
  close selected, close all others, or close everything except selected. A
  profile launches from the second row of the window or from the tray.
- **Undo and redo.** `Ctrl+Z` / `Ctrl+Y` for up to 50 status and checkbox
  changes.
- **Log and summary.** The bottom panel shows found and running applications,
  session events and the action plan before launching.
- **Tray and launcher.** Close to tray, start minimized, autostart with Windows,
  global `Ctrl+Alt+Space` hotkey. Launching AppDeck again activates the
  already running window.
- **Process protection.** AppDeck itself and critical system processes are
  never closed; system tools and consoles are protected by default. User
  protection can be enabled per row. The `never_close_processes` exclusion
  list is configured in `apps.json`.
- **State persistence.** Selection, statuses, profiles, filters, sorting,
  column widths and dialog sizes are remembered between launches.
- **Performance.** The list is prefilled from cache before the first frame,
  search and process snapshots run in the background, settings are saved with
  debounce.

## Installation

Ready builds are published on
[GitHub Releases](https://github.com/cyberpunknora/appdeck/releases). Download
the installer `AppDeck-Setup-<version>-win64.exe` (recommended) or the
portable archive `AppDeck-<version>-win64-portable.zip`: extract the whole
folder and run `AppDeck.exe`.

Run from source:

```powershell
git clone https://github.com/cyberpunknora/appdeck.git
Set-Location appdeck
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Requirements: Windows 10/11, Python 3.14 (3.13 works), packages from
`requirements.txt` (`PySide6-Essentials`, `psutil`, `pywin32`).

Command-line flags:

| Flag | Purpose |
| --- | --- |
| `--fresh` | Temporary data folder and default settings, like a new user; real files are not changed. |
| `--profile` | Startup and operation timings to `stderr`. |
| `--elevated-close` | Service mode of the administrator close helper. |

## User data

Files live in `%APPDATA%\AppDeck`:

- `settings.json` — settings, profiles, selection and application states;
- `apps.json` — manual entries, exclusion patterns and `never_close_processes`;
- `apps_cache.json` — auto-discovery cache;
- `icons_cache/` — application icon cache;
- `app.log` — log;
- `strings_override.tsv` — user overrides of interface strings.

On first launch, files from the application folder (or the legacy
`%APPDATA%\apps-opener`) are copied to `%APPDATA%\AppDeck`; existing files
are never overwritten.

## Hotkeys

| Keys | Action |
| --- | --- |
| `Enter` | Launch the current row |
| `Space` | Toggle the current row |
| `Ctrl+A` | Select all visible applications |
| `Ctrl+F` | Focus search |
| `Esc` | Clear search or selection; close dialog |
| `F2` | Rename the row |
| `Delete` | Remove a manually added application |
| `F5` | Refresh the list |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo a change |
| `Ctrl+L` | Toggle close protection for the current row |
| `Ctrl+H` | Hide or show the application |
| `Ctrl+Shift+A` | Toggle running as administrator |
| `F1` | Help |
| `Ctrl+,` | Settings |
| `Ctrl+Alt+Space` | Show or hide the window from any application |

`Ctrl+Alt+Space` is registered as a global hotkey and can be disabled in
settings. In dialogs `Enter` confirms and `Esc` closes the window.

## Security

- Only applications from the managed list are closed; AppDeck itself and
  `PROTECTED_PROCESSES` are always protected.
- Consoles and system tools (`cmd.exe`, `powershell.exe`, `pwsh.exe`,
  `windowsterminal.exe` and others) are visible and can be launched, but are
  not closed by default.
- Allowing their closing requires an explicit switch on the “Security” tab; it
  asks for confirmation and writes a warning to the log and summary.
- Related processes are matched by name and folder; one `.exe` with different
  arguments produces separate rows in one group.
- Profiles respect system protection and ignore the per-row user lock.

## `apps.json`

```json
{
  "manual_apps": [
    {
      "name": "Portable tool",
      "target": "C:\\Tools\\portable.exe",
      "args": [],
      "processes": ["portable.exe"]
    }
  ],
  "never_close_processes": ["opencode.exe"],
  "exclude_name_patterns": [],
  "exclude_target_patterns": [],
  "exclude_aumid_patterns": []
}
```

- `manual_apps` — manually added applications; they always stay in the list.
- `processes` — optional process name refinement.
- `never_close_processes` — processes shown in the list but protected from
  closing by default.
- `exclude_*_patterns` — exclusion patterns for auto-discovery.

## Building

The icon and exe are built into `dist\AppDeck` (`--onedir`):

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\tools\build_exe.ps1
```

The script rebuilds locales, the icon from `tools/build_icon.py`, then runs
PyInstaller with `AppDeck.spec`. The full release set (exe, Inno Setup installer,
portable zip and `SHA256SUMS.txt` in `dist\release`) is built by
`.\tools\build_release.ps1 -Clean`; the installer requires Inno Setup 6.
Release artifacts and checklist are described in
[docs/RELEASE.md](docs/RELEASE.md).

## Development and tests

```powershell
.\.venv\Scripts\python.exe -m py_compile main.py gui_qt.py discovery.py app_control.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Full `unittest discover` is long; for small changes run the required modules
and classes, e.g. `tests.test_strings`, `tests.test_storage`,
`tests.test_launcher`, `tests.test_controller`, `tests.test_perf`.

Project structure:

- `main.py` — entry point, DPI-awareness, single instance;
- `gui_qt.py` — Qt interface without business logic;
- `ui/` — theme, icons, widgets;
- `controller.py` — state and scenarios;
- `app_control.py` — launching, closing, process protection;
- `discovery.py` — application discovery, cache, `apps.json`;
- `storage.py` — settings and profiles;
- `i18n.py`, `locales/`, `docs/strings.tsv` — localization (ru/en/zh);
- `paths.py`, `version.py` — data paths and metadata;
- `elevation.py`, `autostart.py`, `hotkey.py`, `shortcut.py`,
  `single_instance.py`, `window_activation.py` — system integrations;
- `docs/` — architecture, UI, release and GitHub guides;
- `tools/` — building locales, icon and exe.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
[docs/UI.md](docs/UI.md).

## License

Released under the MIT License (see `LICENSE`).
