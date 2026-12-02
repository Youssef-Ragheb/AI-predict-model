# ROB RUN Intelligence — Backup and Recovery

## Backups

A backup is one ZIP file that holds the database and the badge pictures, with a checksum. Each
backup is opened and fully checked right after it is written.

| Kind | When it is made | How many are kept |
| :--- | :--- | :--- |
| `auto` | Once a day, at the first start of the day | The newest 14 |
| `safety` | Before every data upgrade and before every restore | All |
| `manual` | When you press **Back up now** on Data Management | All |

They are in `%LOCALAPPDATA%\RobRunIntelligence\backups`.

**These backups are on the same disk as the data.** They protect against mistakes and damaged
files, not against a broken disk or a lost computer. From time to time, copy a backup ZIP to
another drive.

## Restore a backup

1. Open **Data Management**.
2. Select a backup in the list and press **Restore the selected backup…**, or press **Restore
   from a file…** for a ZIP stored elsewhere.
3. Confirm.

What happens: the backup is checked first. If it is damaged or not a backup of this program,
nothing changes and you are told why. Otherwise the current data is saved as a `safety` backup,
then replaced. A restore can therefore be undone by restoring that safety backup.

After a restore, running sessions are paused. When you resume one, the program asks whether
spins were missed.

## If the program says the database cannot be used

The program then opens only **Data Management** and **Settings**. Nothing has been changed.

1. Read the reason shown at the top of Data Management.
2. Select the newest backup and press **Restore the selected backup…**.
3. The unusable database is not deleted. It is moved to a folder
   `%LOCALAPPDATA%\RobRunIntelligence\data\damaged-<date and time>`, and the message tells you
   where.

Results recorded after the restored backup was made are not in it. If they matter, keep the
`damaged-…` folder; it may be possible to read them from it later.

## If the program does not start

- **"already running"** — another copy is open. Close it, or look for `RobRunIntelligence.exe`
  in the Task Manager and end it. Only one copy may use the data at a time.
- **Nothing happens, or it closes at once** — run the self-test described in
  [INSTALL.md](INSTALL.md). If it fails, copy the program folder again from the original; a
  file may be missing.
- **After a power failure** — just start it again. Results that were recorded are kept, and the
  sessions that were running are paused.

## Check the data

**Data Management → Check the database** runs the full check: file structure, references
between records, and the protection rules that keep results and forecasts from being changed.

## Move to another computer

1. On the old computer: **Data Management → Back up now**. Copy the newest `manual` ZIP from the
   `backups` folder to a USB stick.
2. On the new computer: install the program ([INSTALL.md](INSTALL.md)) and start it once.
3. **Data Management → Restore from a file…** and choose the ZIP.

Trained models are restored only for the same program version. If a newer version refuses one,
train it again on the Model Training screen; the history it learns from is in the backup.

## Report a problem

**Data Management → Write a diagnostics file…** creates a ZIP with versions, counts and logs,
with your Windows user name removed. It contains no results, pictures or names, and the program
never sends it anywhere — you decide whether to pass it on.

## What can never be recovered by the program

- Data deleted from `%LOCALAPPDATA%\RobRunIntelligence` by hand, if no backup exists elsewhere.
- Results that were never recorded (for example spins missed while the program was closed).
  Record them as missed spins or a gap; do not reconstruct numbers from memory.
