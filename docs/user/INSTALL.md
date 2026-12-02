# ROB RUN Intelligence — Installation

## What you need

- Windows 10, 64-bit.
- About 700 MB of free disk space for the program, plus space for your data and backups.
- No Python, no internet connection and no administrator rights are needed.

## Install

1. Copy the whole folder `RobRunIntelligence` to a place of your choice, for example
   `C:\Programs\RobRunIntelligence`. Do **not** put it inside OneDrive or another synchronised
   folder.
2. Open the folder and double-click `RobRunIntelligence.exe`.
3. Optional: right-click `RobRunIntelligence.exe` → *Send to* → *Desktop (create shortcut)*.

Keep the folder together. The program needs the `_internal` folder beside the `.exe`.

### If Windows shows "Windows protected your PC"

The program is not signed with a paid certificate, so Windows SmartScreen may warn the first
time. Press **More info**, then **Run anyway**. Do this only for a copy you built yourself or
received from someone you trust.

## Check that it works on this computer

Open PowerShell in the program folder and run:

```powershell
.\RobRunIntelligence.exe --self-test "$env:TEMP\rob-run-self-test.txt"; Start-Sleep 20; Get-Content "$env:TEMP\rob-run-self-test.txt"
```

The last line must read `RESULT: PASSED`. The self-test works in a temporary folder and does not
touch your data. It shows that every part of the program is present and works on this computer;
it does not show how well your real screenshots are read.

## Where your data is

`%LOCALAPPDATA%\RobRunIntelligence` (paste that into the Explorer address bar):

| Folder or file | Contents |
| :--- | :--- |
| `data\rob_run.db` | The database: sessions, results, forecasts, scores, models. |
| `evidence\` | The small badge pictures that belong to read results. |
| `backups\` | Backup ZIP files. |
| `logs\` | Log files (no results, pictures or names). |
| `settings.json` | Your settings. |

## Update to a newer version

1. Close the program.
2. Replace the program folder with the new one.
3. Start it. Your data is kept. If the new version needs a newer data format, it first writes a
   backup and then upgrades. If the upgrade fails, nothing is changed and the program opens the
   Data Management screen.

## Uninstall

Delete the program folder. To remove your data as well, delete
`%LOCALAPPDATA%\RobRunIntelligence` — this cannot be undone, so copy the `backups` folder
somewhere else first if you may want the data again.

## Build it yourself from the source

On the development computer (Python 3.13 environment at `M:\venvs\rob-run-intelligence`):

```powershell
.\packaging\build.ps1
```

The script builds `M:\rob-run-build\dist\RobRunIntelligence\` and runs the self-test on the
result.
