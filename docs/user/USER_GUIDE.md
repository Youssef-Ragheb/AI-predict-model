# ROB RUN Intelligence — User Guide

ROB RUN Intelligence records roulette results, saves a forecast before each spin, and measures
honestly whether those forecasts were better than chance.

**What to expect.** A wheel that works as designed cannot be predicted. The program does not
promise wins. The line at the top of the window reads `NO STATISTICALLY SUPPORTED EDGE` until
forecasts saved before their results prove an advantage on real spins. For a fair wheel that
line never changes, and that is the correct answer.

The program only looks at pictures of the screen and at what you type. It never reads the game's
memory or network traffic, never sends input to the game, and never places bets. All data stays
on this computer.

---

## 1. The window

The list on the left opens the 14 screens. The line at the top always shows the evidence verdict,
the current session, and how many detected results wait for you.

| Screen | What it is for |
| :--- | :--- |
| Dashboard | Where the current session and wheel stand: accuracy beside chance, the evidence table, the gain chart. |
| Live Session | Create, start, pause, resume and close sessions. Play a recording. |
| Manual Entry | Type results on a number pad; mark missed spins; correct a result. |
| Review Queue | Confirm, correct or dismiss the numbers the program read from pictures. |
| Prediction Center | Save the forecast for the next spin and read it beside the theoretical baseline. |
| Prediction History | Every saved forecast and how it was scored. Nothing here can be edited. |
| Statistical Lab | Does the recorded history look like a fair wheel? Descriptive only. |
| Backtesting Lab | Replay history or simulated wheels through a model. Exploratory only. |
| Model Training | Fit an additional model on the wheel's history. |
| Champion / Challenger | Which model forecasts; fair comparisons; promotion; rollback; drift alarm. |
| ROI (badge position) | Tell the program where the result badge is, and validate the reading. |
| Import | Bring in a CSV file of old results, or a folder of screenshots. |
| Data Management | Backups, restore, database check, export, diagnostics file. |
| Settings | Your name, default game, high-contrast colours, statistics options. |

**Hide and show.** Press **Insert** to hide the window and **Insert** again to bring it back,
from any program. The **Hide (Insert)** button at the top right does the same. Hiding does not
close the program or the session. It hides the window from you only; it does not hide the program
from a game or its anti-cheat. You can switch the key off in Settings.

---

## 2. First use

1. Open **Settings**, type your name and the game's name, and press **Save settings**.
2. Open **Live Session** and press **New session…**. Answer the questions: session name, wheel
   type, game, a name for the wheel or table, and the game version if you know it.
3. Press **Start**.

A *wheel* is the physical wheel or table. Sessions on the same wheel share what the models have
learned. A game update alone does not make a new wheel: if you enter a new game version, the
program asks whether the wheel itself is unchanged. Answer *Yes* to keep the history; answer *No*
and give the wheel a new name only if its pockets or layout really changed.

---

## 3. The three ways of working

There is no mode switch. What the program does follows from which screens you use. All three use
the same session and the same data.

### A. Recording and learning (collect numbers)

Results enter the program in one of four ways:

- **Manual Entry** — press the number that came up. Use **Missed spin** when a spin happened but
  you do not know its result, and **Gap** when you do not know how many spins were missed. Never
  guess a number: a missed spin costs nothing, a wrong number spoils the history.
- **Import → Screenshots from a folder** — your own screenshots, read one by one.
- **Live Session → Play a recording…** — a video you recorded of the game.
- **Import → Historical results from a CSV file** — one column named `result`, oldest first.

Learning needs no button. The forecasting model updates itself with every recorded result.

### B. Testing (is there anything to find?)

- **Statistical Lab → Analyse** compares the history with a fair wheel.
- **Backtesting Lab → Run** replays the history, or a simulated wheel, through a model.

Both are for looking around. Neither can change the evidence verdict, because they look at
results that were already known. Only forecasts saved before the result count.

### C. Using forecasts during a session

1. Before the spin, open **Prediction Center** and press **Save the prediction for the next
   spin**. (Or tick the automatic option on Manual Entry, which saves one after each result.)
2. Read the tables: each outcome's probability beside its baseline. On a fair wheel they are
   almost the same.
3. After the spin, record the result. The forecast is scored automatically.

A saved forecast can never be changed or deleted. If its spin is missed, it is counted as
"ended unscored", never as a hit or a miss.

---

## 4. Reading numbers from pictures

### Set the badge position once

1. Take a full-screen screenshot of the game while a result badge is visible.
2. Open **ROI (badge position)** and press **Load a screenshot…**.
3. If the preview does not show the whole badge, adjust Left, Top, Width and Height. The default
   fits the game at 1920 × 1080 and 100 % display scale.
4. When the reading on the right is correct, type a name and press **Save this position**.

### Every reading needs your confirmation — for now

Numbers read from pictures go to the **Review Queue**. Nothing is recorded until you confirm it:

- The picture of the badge is shown with the number the program read.
- Press **Enter** to confirm, or type the right number first.
- **Result unreadable: missed spin** records a missed spin.
- **Not a new result** removes a repeated sighting of the same badge.
- For an interruption, say whether spins were missed.

Results are recorded in the order they were seen. No forecast can be saved while items wait.

### Switching confirmation off

Confirmation stays on until the badge position has been validated: at least **300 screenshots it
was never tuned on**, each named with its true number first (for example `17 black.png`), read
without a single wrongly accepted number. Use **Validate the selected position on a folder…** on
the ROI screen. How to collect the images is described in
[PHYSICAL_TESTS.md](PHYSICAL_TESTS.md). One wrongly accepted reading switches confirmation
back on.

### Live capture is switched off

This version cannot capture the game's screen while it runs, and for ROB RUN it will stay that
way: the game's terms (read on 2026-12-03) prohibit "any automated method of recording
information" and "data gathering or extraction tools", and the game uses a kernel-level
anti-cheat that can ban an account or device. Reading your own screenshots or recordings with
this program is a grey area under the same wording. **Typing the numbers by hand is the lowest
risk**, and only the game's publisher can tell you for certain what is allowed.

---

## 5. Seeing how accurate the forecasts are

Open **Dashboard**.

- **Verdict line.** `NO STATISTICALLY SUPPORTED EDGE` unless every requirement is met.
- **Evidence table.** One row per target (number, odd/even/zero, wheel sector): how many
  forecasts were scored, over how many sessions, the mean gain with its 95 % interval, and — in
  the last column — exactly what is still missing.
- **Accuracy table.** Hit rate beside the hit rate of pure chance, and the log loss beside the
  baseline's. *Gain per spin* above zero means better than the baseline; around zero means no
  better.
- **Chart.** The running total of that gain. On a fair wheel it wanders around zero or sinks
  slowly.

**Prediction History** shows the same per forecast.

What the verdict needs before it can change, per wheel and target — all of it at once:

- at least 2,000 scored forecasts, over at least 5 sessions;
- a mean gain of at least 0.002 nats per spin, with a 95 % interval entirely above zero;
- significance that still holds after adjusting for every wheel and target being tested;
- a gain that is still there in the most recent 500 forecasts;
- clean data: few missed spins (the limit is shown in the table), nothing waiting in the Review
  Queue, no drift alarm;
- a result that does not depend on corrections made afterwards.

The verdict also names the **timing** of the forecasts. *CAPTURE_VERIFIED* means the program saw
for itself that no result was on screen when the forecast was saved. *SELF_REPORTED* means the
results were typed, imported from pictures, or confirmed by hand, so the timing rests on your
word alone. A self-reported verdict is weaker evidence and is always labelled as such. Because
live capture is switched off, every forecast in this version is self-reported.

---

## 6. Models

- The **champion** is the model whose forecasts are official. A new wheel starts with a cautious
  default model.
- On **Model Training** you can fit another model once the wheel has enough history. Training
  changes nothing by itself.
- On **Champion / Challenger** you can register a model as a **challenger**. It forecasts
  silently beside the champion for 2,000 spins. Then the comparison can be looked at once. Only a
  challenger that passed can be promoted, and only when you confirm it.
- **Roll back** returns to an earlier champion at any time.
- A **drift alarm** means the wheel's recent results no longer fit what the model expects. No
  edge can be claimed while it is active. Check the wheel and the badge position, then
  acknowledge the alarm with a reason.

Winning a comparison shows that one model forecasts better than another. It does not show an
advantage over the theoretical wheel.

---

## 7. Corrections, pausing and closing

- **Correct a result**: select it on Manual Entry and press **Correct selected result…**. The
  original stays stored, the correction is added with your name and reason, and affected
  forecasts are scored again.
- **Pause** when you stop watching. On **Resume** the program asks whether spins were missed.
- If the program or the computer stops unexpectedly, sessions are paused at the next start and
  nothing recorded is lost.
- **Close session** ends a session for good. A forecast still waiting for its result is then
  marked as ended, unscored.

---

## 8. Your data

Everything is stored in `%LOCALAPPDATA%\RobRunIntelligence` (button **Open the data folder** on
Data Management). A backup is made automatically each day. See
[RECOVERY.md](RECOVERY.md) for backups, restoring and moving to another computer.

---

## 9. Known limits

- Live capture is switched off (section 4).
- The badge reader was set up on four example pictures. Until your 300-image validation passes,
  every reading needs confirmation, and how well it reads your screen is not yet known.
- Whether "no badge" is always recognised on your real game screen has not been tested on real
  pictures. A false sighting shows up in the Review Queue, where you dismiss it.
- Only one copy of the program can run at a time.
- The verdict needs thousands of forecasts. Small samples prove nothing in either direction.
