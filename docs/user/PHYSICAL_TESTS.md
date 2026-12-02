# What only you can do

**For**: Product Owner. These are the inputs and hands-on checks the software cannot produce by itself. Each one says what it unlocks and what happens if it is skipped. Steps marked *later* need the interface, which is not built yet.

Privacy rule for all of them: full screenshots and recordings can show other players' names, so they stay **outside the repository** (the folder `Roullet images/` is ignored by Git). Only small crops of the result badge are ever stored by the app.

## 1. Screenshots of results (can start now)

**Unlocks**: a real measurement of how well the badge is read. **If skipped**: screenshot reading stays in assisted mode, where you confirm every number.

1. Play as usual at 1920 x 1080, Windows display scale 100%. Use only your own manual screenshots (`Win + Shift + S` or `PrtScn`); no capture tool runs against the game.
2. When a result badge is clearly visible, take a full-screen screenshot.
3. Name the file `<number> <colour>.png`, for example `17 black.png`. For a second image of the same number use `17 black 2.png`.
4. Put the files in a new folder, for example `Roullet images/set2/`. Do not mix them with the four images already used (0, 13, 22, 36): those are training images.

What is needed, in order of value:

| Set | Content | Purpose |
| :--- | :--- | :--- |
| A | One image of each of the 33 numbers still missing (all except 0, 13, 22, 36) | Shows that every number can be read at all |
| B | At least 300 further images, any numbers, never looked at while tuning | The condition for reading without confirmation: 300 unseen images with zero wrong accepted readings |
| C | A few images with something over the badge (chat, pop-up, mouse pointer) | Shows that doubtful images go to review instead of being accepted |
| D | 10 images at another display scale (125% or 150%) | Shows whether a second badge position is needed |

Set B only counts if it stays unseen. Send it as it is; do not sort out the "bad" ones.

## 2. Two recordings of complete rounds (can start now)

**Unlocks**: tuning of round detection on the real game (does the badge disappear between rounds, and for how long?). **If skipped**: detection keeps its default timings, and repeats of the same number are held for your confirmation more often.

1. Record the screen with the Xbox Game Bar (`Win + Alt + R`) for about 10 minutes, twice, at 1920 x 1080 and 100% scale.
2. Try to include at least one case where the same number comes twice in a row.
3. Write down, by hand, the results in order for each recording. This list is the reference the software is compared with.

## 3. Capture test at 125% and 150% scale (5 minutes, can do now)

**Unlocks**: confidence that screen reading works at other display scales. It captures only a small test window that the script draws itself, never the game.

1. Windows Settings > System > Display > Scale: set 125%, sign out and in again.
2. In PowerShell: `M:\venvs\rob-run-intelligence\Scripts\python.exe prototypes\phase2\capture_window_test.py`
3. Copy the printed result into a message to me. Repeat at 150%, then return to 100%.

## 4. Permission to capture the game (your decision, any time)

**Unlocks**: live observation (milestone M5b). **If skipped**: everything else works: manual entry, CSV import, screenshots and recordings.

Check the game's terms or ask its operator whether reading your own screen with an external tool is allowed. Tell me the answer and what it is based on. Until you say yes, live capture is switched off in the code and refused by the database.

## 5. Walk-through of the interface (*later*, after M4 and M8)

You will get a checklist per screen. Roughly 30 minutes each time.

## 6. Real spins for the evidence verdict (*later*, ongoing)

The app shows `NO STATISTICALLY SUPPORTED EDGE` until at least 2,000 real spins of one wheel, recorded with predictions saved beforehand, pass every part of the evidence check. Small effects need far more. Manually entered spins are marked as self-reported. Nothing can shorten this, and no result is promised.

## 7. Clean Windows 10 test (*later*, M9)

Unpack the packaged app on a Windows 10 64-bit account or machine that has never had Python or this project on it, start it, and run the short checklist that will come with it. The project counts as finished only after this.
