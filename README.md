# LMU LoadTelemetry

**English** · [Polski](README.pl.md)

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support%20the%20project-FFDD00?logo=buymeacoffee&logoColor=000)](https://buymeacoffee.com/soa1marekd)

A local, offline telemetry tool for **Le Mans Ultimate**. It records **every car on track**
(throttle, brake, steering, gear, speed, position) from the game's official shared memory
and compares your laps with your rivals': where they brake, where they get back on the
throttle, which line they take and where you lose time. It also covers setups, fuel,
handling, a training plan and a voice race engineer for VR.

- No server and no account. The installed Windows app only goes online to look for its own updates
  (you can turn that off); run from source, it never does.
- Everything happens in one window. The HTML report is optional.
- **English or Polish**, **dark or light theme**: switch in the header.
- **Long races**: stops, refuelling, tyres and driver swaps planned from your own laps, and updated live after every lap.
- Your own driving too: tyre wear per stint, corner-by-corner consistency and driving technique.
- Works with what you already use: TinyPedal brake zones, MoTeC `.ld` export (experimental), LMU's own telemetry files.

[![LMU LoadTelemetry: charts and track map](docs/screenshots/charts-map.png)](docs/screenshots/charts-map.png)

*Charts & map: time delta, speed, pedals, gear and line by distance. The map turns green where you gain and red where you lose.*

| | |
|---|---|
| [![Corner zoom](docs/screenshots/line-comparison.png)](docs/screenshots/line-comparison.png)<br>**Corner zoom**: your line coloured brake / coast / full throttle against the rival's dashed one, with "you brake 8 m earlier" written on the map | [![Two-lap replay](docs/screenshots/replay.png)](docs/screenshots/replay.png)<br>**Two-lap replay**: both laps start together and drive around the map; pause, scrub or slow down to see where the gap opens |
| [![Training plan](docs/screenshots/training-plan.png)](docs/screenshots/training-plan.png)<br>**Training plan**: the corners that cost you the most, why, and what to try next | [![Driving technique](docs/screenshots/driving-technique.png)](docs/screenshots/driving-technique.png)<br>**Driving technique**: throttle lifts on exit, brake release and how repeatable your braking point is, corner by corner |
| [![Stint & tyres](docs/screenshots/stint-tyres.png)](docs/screenshots/stint-tyres.png)<br>**Stint & tyres**: pace drop per lap, tread wear, tyre temperatures and laps left until a tyre change | [![Corner consistency](docs/screenshots/corner-consistency.png)](docs/screenshots/corner-consistency.png)<br>**Corner consistency**: every lap × every corner, coloured by the loss to your own best there |
| [![Classes & cars](docs/screenshots/classes-cars.png)](docs/screenshots/classes-cars.png)<br>**Classes & cars**: best laps, gaps, sectors and ideal laps, separately for each class | [![Handling](docs/screenshots/handling.png)](docs/screenshots/handling.png)<br>**Handling**: understeer / oversteer, load transfer, tyres and ride height for entry, mid and exit, with setup hints |
| [![Fuel](docs/screenshots/fuel-calculator.png)](docs/screenshots/fuel-calculator.png)<br>**Fuel**: real consumption per lap and how much to put in for qualifying or a race | [![HTML report](docs/screenshots/html-report.png)](docs/screenshots/html-report.png)<br>**HTML report**: a self-contained interactive page with zoom, tooltips and light/dark mode |
| [![Race plan](docs/screenshots/race-plan.png)](docs/screenshots/race-plan.png)<br>**Race plan**: stops, pit windows, litres to add, tyres and drivers, with strategies compared by total time | [![Pit stops](docs/screenshots/pit-stops.png)](docs/screenshots/pit-stops.png)<br>**Pit stops**: what your stops really cost, and when everyone else stopped |

> The screenshots show the app on **synthetic demo sessions** made by `docs/make_showcase.py` (the race: `make_demo.py --race`). The drivers,
> cars and tracks are made up; this is not real player data.

If the tool helps you go faster, you can [buy me a coffee ☕](https://buymeacoffee.com/soa1marekd).

## Windows app (updates itself)

Download **`LMU-LoadTelemetry-Setup-….exe`** from the
[latest release](https://github.com/marekwolny/LMU-LoadTelemetry/releases/latest) and run it. It needs
neither Python nor administrator rights. The installer is not signed, so Windows SmartScreen may warn
about it: **More info → Run anyway**.

- **Updates**: the app checks for a new release at start and every 6 hours, downloads it in the
  background (never while recording), verifies its SHA-256 and installs it after you close the
  window. **Restart and update** does it right away. Click the version number in the bottom right corner to
  check by hand or to turn automatic updates off.
- **Your data** (recordings, analyses, settings) is kept outside the program folder, by default in
  `%LOCALAPPDATA%\LMU LoadTelemetry`. Updating or uninstalling never touches it. If you already use the app
  from source, point the installed one to that folder at first start (or later: version number →
  **Change data folder**) and all your recordings are there.
- **Publishing a version**: raise `VERSION` in `lmu_version.py` and merge to `main`.
  `.github/workflows/windows-app.yml` builds the installer, tries it on Windows (install, update, uninstall)
  and publishes the release.

## 0. Running from source

Double-click **`START_LMU_TELEMETRY.cmd`** (or run `pythonw lmu_app.py`).
From source the app is fully local and needs no internet connection.

Everything lives in **one window**, and you browse results inside the app (no browser needed):

- **Recording bar (top)**: **● Record** / **■ Stop** (or **F9**), a timer and live status
  (track, session, number of cars, best time, file size). With **analyze and show after stop**
  enabled, the recording is analyzed right away and opens on the right.
  **Test connection** runs a 10-second LMU diagnostic (result in the log).
- **Library (left)**: tracks and their sessions (best time, your time and position).
  Blue rows are not analyzed yet (double-click / Enter analyzes them). A **track row** is
  the analysis across all sessions on that track. You can search by track or driver and
  filter by session type. **Analyze new** processes everything at once. Right-click opens
  a menu.
- **Theme and language (header)**: **Dark theme** / **Light theme** and **Polski** / **English**. The window
  reopens in the same place; the choice is remembered. The HTML report and the AI brief stay in English.
- **Viewer (right)**:
  Screens are grouped in five: **Results** (Ranking, Classes & cars), **Driving** (Charts & map, Braking
  zones, Training plan, AI brief), **Car** (Setup, Handling, Fuel), **Laps** (Stint & tyres, Corner
  consistency, Driving technique) and **Race** (Race plan, Pit stops, Fuel saving). Each group reopens the screen you used last:
  - **Ranking**: positions, gap, average Δ braking / throttle; the coloured square selects which drivers
    appear in the charts,
  - **Charts & map**: **time delta** (**Compare** X **vs** Y: where you gain or lose). A fixed
    bar at the top shows both drivers' times at the cursor (click on a chart pins the cursor,
    click the pin to release it) plus segment details: time, entry / minimum / exit speed,
    and how many metres earlier or later you brake and reach full throttle,
  - **Segments**: a strip above the charts plus tiles such as `B1 +0.08` (colour = size of
    the loss/gain, click = zoom, hover = show the spot). Segment modes: braking (from braking
    point), corners (from mid-straight to mid-straight), every 200 / 100 / 50 m; sort by
    loss/gain; ◀ ▶ or the arrow keys jump to the next segment. Dragging any range shows its
    delta (custom segment). Speed / throttle / brake / gear by distance + a track map
    (green = gain, red = loss). **⛶ Full screen** (F11, Esc to leave) shows just the charts
    and map. Drag or mouse wheel = zoom, right button = pan, double-click = whole track.
    The cursor shows values and car positions on the map; clicking the map zooms to that spot,
  - **Classes & cars**: your and your rivals' best times separately for each class
    (Hypercar / LMP2 / GT3…), optionally grouped by car model/team. On a track row the numbers
    are aggregated over all sessions. Gap to the class leader (s and %), sectors of the best
    lap, ideal lap (sum of best sectors), number of laps. Double-click = compare in the charts.
    Δ S1/S2/S3 = how much you lose in each sector (to the class leader, to the class's best
    sectors or to **me (you)**: + = how much you lose to that driver; ▲ = biggest loss).
    Sector view: time + gap in one cell / gap only / times only. Sectors and car model are
    also taken from LMU result files (`UserData/Log/Results/*.xml`, matched by session start
    time), so this works for older recordings too.
    **Analysis compares: my class** (the default) makes the session and track analysis use
    rivals from your class only, so GT3 is not compared with Hypercars,
  - **Setup**: the recorder copies the setup you are driving (`UserData/player/TempModFile.svm`)
    into the recording (`*.setupN.svm`) at the start and on every change during the session;
    ★ = setup used on your best lap. The name is recognised by comparing with `Settings/<track>`
    ("name + N changes" when modified). Compare with a setup from another session or a saved
    file (differences highlighted, **differences only**). For old recordings:
    **Assign setup from file…**. On a track row: your sessions + the setup from your best lap,
  - **Setup engineer**: your sessions with chassis data on the track, grouped by the setup of the best
    lap. For the chosen setup: balance (front − rear tyre slip) per slow / medium / fast corners × entry /
    mid / exit, driving style (trail braking, mid-corner throttle, TC), one-click change proposals
    (anti-roll bars, brake bias, diff, rake, wing, TC) with the reason and whether CDA Safe→Aggressive
    goes the same way, plus tyre / ride notes. Double-click toggles a change, “Save new setup” writes a
    copy of the original Settings file as `ENGn <name>.svm`. The history table = before / after.
    Online LMU zeroes tyre loads and grip, so balance comes from slip angles; online sessions get their
    setup from LMU's built-in telemetry (Import from game).
    Game recordings (`*_game`) are included too: LMU's file has no slip angles, so balance comes from
    steering (wheel angle − L·lateral g/v²), calibrated on your app recordings of the same car
    (`analysis/_steer_calib.json`; LMP2 at Sebring: r = 0.86). Note: in LMU's telemetry “G Force Long”
    is lateral and “G Force Lat” is longitudinal; lap distance is integrated from speed from each lap
    event.
  - **Rain versions** (“Rain versions…” in the Setup engineer tab): from a dry setup it writes
    `DAMP <name>.svm` (damp / drying: wing +1, TC +1, less brake pressure, brake ducts closed a bit) and
    `WET <name>.svm` (full rain: also softer anti-roll bars, springs and rebound, higher ride height, more
    preload, less diff power lock). Pick wet tyres in the garage; hot pressure on wets ~29.5–30.5 psi
    (Coach Dave Academy, LMP2).
  - **Handling**: from `*.chassis.csv.gz` (your car's chassis at 100 Hz: wheel loads,
    suspension deflection, ride height, tyre slip angles, temperatures, g-forces).
    For every corner (detected from track curvature), separately for entry / mid / exit:
    balance = front − rear tyre slip (+ understeer, − oversteer), front load, front LLTD
    (lateral load transfer distribution between axles), load on the outside wheels, minimum
    ride height, phase time + a setup hint. Cards: average balance, tyres (inner/middle/outer,
    pressure, camber), ride height (minimum, at top speed, rake, bottoming).
    **Compare with session** = same track with a different setup: Δ balance and Δ time in
    every corner. Averaged over the 3 fastest laps. New recordings only (old ones have no
    chassis data), your car only (rivals don't send it),
  - **Fuel**: your car's consumption on every lap from recordings (out / timed / in laps,
    stints, a "ran out of fuel" warning) + a calculator: qualifying (out lap + N timed laps +
    in lap), timed race (laps from your pace + the lap on which time runs out) or a lap-count
    race, formation lap (measured from race lap 1), margin. By default it uses the maximum
    consumption from all sessions with this car on this track. When the session has a setup,
    it also shows how many L/lap the game assumes and how far off that is.
    **Save setup with this fuel** writes a copy of the chosen setup with the fuel set
    (LMP2/LMP3: `FuelSetting`, litres = index + 5; Hypercar/GT3: `VirtualEnergySetting` in %)
    into `Settings/<track>`. In the game: Garage → Setup → Load,
  - **Race** group, for races with refuelling:
    *Race plan*: number of stops, the lap and window for each, litres to add, tyre changes and who drives.
    Compares strategies by total race time (with and without tyre changes, and one stop fewer if you save
    fuel). Pace, consumption, pit lane loss, refuelling rate and tyre change time come from your
    recordings (grey); values nobody has measured yet are assumptions (orange) until your first recorded
    stop, or until you type your own. Drivers can have their own pace and consumption: `Anna, Jan 1:46.5 5.1`.
    *Pit stops*: every stop you made on this track with this car, split into standing time, refuelling,
    tyres and pit lane loss, and the stops of all cars in the session.
    *Fuel saving*: which corners save the most fuel for the least time, from your own thrifty and thirsty laps.
    **read pit time and weather from the game** (off by default) asks the running game on this PC
    (`127.0.0.1:6397`) for its pit stop estimate, rain forecast and tyre stock. It only reads. This interface
    is unofficial and may change with a game update,
  - **VR: voice engineer + VR panel**: while recording, the recorder emits a `[LAP]` event
    after each of your laps. The **voice engineer** switch reads out: lap time, gap to your
    best, how many laps your fuel/energy lasts and, in a race, stops left, when the pit window opens,
    when to box, how much to add, how much to save per lap to skip a stop, and your position in class
    after a stop. Three laps before the stop it says to get ready and how much to add (with virtual energy also
    the litres that must be in the tank, because a low fuel ratio can empty the tank first). When the fuel lasts to
    the finish, stops and fuel are not mentioned again. Voice: Windows (System.Speech), an English voice
    if one is installed, otherwise the system default. **VR panels → Strategy panel** = a black window with
    large values from the same events, window "LMU VR Panel",
  - **Race briefing** (Tools → Race briefing, needs a running recording): position, gaps in class, who is catching
    whom and in how many laps, in which sectors the car ahead and behind is faster, and warnings about the top 5 of
    other classes ("closing on P4 GT3"). Automatic from lap 3, every 1, 2, 3 or 5 laps, or with **one button on the
    wheel**: press again within 10 seconds for the next option (everything, gaps, sectors, other classes, fuel and
    stops). Only buttons 1 to 32 of a controller can be used,
  - **VR panels: live telemetry in the headset** (`vr_panel.py`, no recording needed, no second app).
    Four windows for OpenKneeboard: *LMU VR Dash* (shift lights, gear, speed, rpm, pedals, brake bias, TC/ABS and
    a 10 s trace with the lap you chase as dashed lines; yellow on the brake line = a wheel locks or ABS works,
    a yellow bar at the top edge = a locked wheel), *LMU VR Delta* (to the chosen lap, session, stint and
    last lap), *LMU VR Tyres*, *LMU VR Car* (bottom row: damage in % of the front, the rear and
    the suspension, worse wheel of each axle; the game gives the bodywork only in steps of about 17%, and a lost
    rear wing counts as 100%). "Show the panels in
    OpenKneeboard" adds them to the headset and turns off the TinyPedal windows there ("Undo" brings the previous
    settings back); do not minimize the windows. "Show with sample data" helps to place them.
    **Shift lights** come on one by one; right after the last red one they all turn blue: shift now (no lights
    in top gear). Second look: "shift lights from the edges to the centre", where the three middle ones turn
    blue. They use the best upshift rpm of your car: set for each car and gear from what the
    fastest drivers do in game replays (30 cars); `~` marks a guess (no data for the car: just before the limiter).
    "Measure from the game replays" does the same with your replays; a car with more fast drivers there takes over.
    **Fastest laps**: history per track and class, and the lap for the delta. Load your own lap, any driver's lap
    from a recording, a `.tplap` file or your TinyPedal laps; your faster lap takes over by itself,
  - **Corner line comparison**: when zoomed in, the map switches to a dark style: your line
    coloured brake / coast / full throttle, the rival as a white dashed line, markers
    ▲ braking, ● apex (minimum speed), ● full throttle with a description of the differences,
    and the cars at the cursor,
  - **Training plan**: the 3 (5 / all) segments where you lose the most, with loss on entry
    and exit, the reasons and a tip: braking point and pressure, brake release (trail
    braking), coasting without throttle or brake, apex speed, full throttle, exit speed, line
    at the apex. Compare with a chosen driver or with the fastest driver in each segment;
    **show on chart** zooms to the corner; also a list of places where you are faster,
  - **Import from game**: LMU's built-in telemetry (Settings → Controls → Gameplay →
    Telemetry Recording) saves every session to `UserData/Telemetry/*.duckdb` (your car +
    setup). The **Import from game (n)** button converts new files into app recordings
    (session marked "from game", setup included, GPS position fitted to the map from an
    earlier recording of the track) and analyzes them right away. This also works for sessions
    the app did not record. Files still being written (session in progress) are skipped, as
    are files without a full lap and sessions that an app recording covers for ≥90% of the
    time (no duplicates). When the app recorded for less time than the game, the game file is
    imported, because it has laps the app missed. Rivals: the game file only has your car, but
    **Classes & cars** adds all drivers from the LMU results file (best time, sectors, car
    model); there are no charts/lines for them. Requires `python -m pip install duckdb`. File
    format and the setup key table: LMU Telemetry Lab (MIT),
  - **Driving line**: the **LINE** panel shows where each driver was between the track edges
    (top = left, bottom = right; edges from `mTrackEdge` of all cars in the recording).
    When a segment is zoomed, the map shows that part with tarmac and the cars' real lines.
    The black dashed line is the **optimum from the data** (on each segment, the line of the
    driver who was fastest there). The game's driving-assist line cannot be read: LMU track
    files (`.mas`) are encrypted. Older analyses need **Analyze again** to get the line and
    edges,
  - **Braking zones**: B1…Bn for the selected drivers (double-click = zoom to the corner),
  - **AI brief**: a ready-made text to copy into Claude/ChatGPT,
  - **Laps** group: every lap of the session. *Stint & tyres*: cards per stint (average pace, pace
    change per lap, tyre wear per lap, laps until the tread you choose), lap time and tread charts, and a
    lap list with fuel, tyre temperatures and track conditions. *Corner consistency*: every lap × every
    corner, coloured by the loss to your own best there. Any driver can be picked; tyre data exists for
    your own car only. On a track row: your sessions side by side with their conditions,
  - **Driving technique** (in *Laps*, your own car only): three measurements for pedal training,
    per corner over all clean laps. *Throttle lifts on exit*: the pedal drops by 10 points or more and
    comes back before full throttle is held for 1.5 s (gear changes and TC don't count). *Brake release*:
    how long it takes, how often 60% of the pressure is gone within 0.2 s, how often you press again, and
    the pressure left at big steering (aim for under 10%). *Repeatability*: spread of the brake point,
    slowest speed and full-throttle point. The track row shows the same per session, so you can see
    whether training works. Works on older recordings too,
  - **Replay of two laps**: **▶ Replay** under the track map starts both compared cars together, with
    speed control, a time slider and the gap in metres and seconds. Zoomed charts replay just that corner.
- **Weather**: new recordings store track and air temperature, rain and track wetness every 5 s
  (`*.weather.csv`), shown under the session title and in **Laps**.
- **HTML report** opens the full report in the browser; **TinyPedal** exports the lap of the
  selected driver (or yours); **Export to MoTeC** exports their whole session.

The window adapts to its width and to Windows display scaling: toolbars wrap to a second row, wide
tables get a horizontal scrollbar, and very low chart windows hide the gear and line charts first
(use **⛶ Full screen** to see them all). Drag the divider to resize the session list; its width is saved.

Settings (driver, rival filter, options) are saved in `lmu_app_settings.json`.
Session reports go to `analysis/<file name>/`, the track report to `analysis/track_<track>/`.

### Track filter

- **faster or faster sector** (default): a driver is included if their lap is better than
  your chosen lap **or** any sector is faster by more than the tolerance (default 0.15 s).
- **faster only**: only a better lap.
- **everyone**: no filter.

The track report also adds **your best lap from every other session** (up to 3, lines such as
"You · Q 31.10 21:32"; P = practice, Q = qualifying, R = race, W = warm-up), including sessions
imported from the game, so the charts and map show what you changed between sessions. Laps
shorter than the driver's record according to the game (aborted run, distance carried over
from the previous lap right after the line) are discarded.

Sectors for older recordings are computed from telemetry (0/1/2) with ~0.2 s accuracy (5 Hz).
New recordings also store sectors from LMU scoring.

In the HTML report:

- driver selection (**Driver** list) and checkboxes to compare several drivers,
- **zoom**: drag over a chart, `+`/`−`, double-click or **Reset zoom**,
- track map with `B1…Bn` markers, checkbox **Show lines of selected drivers**,
- tooltips, light/dark mode, tables and CSV export.

---

Reads telemetry of **all cars** from Le Mans Ultimate: throttle, brake, steering, gear, RPM,
speed, X/Z position, lap and distance. The goal is to compare the fastest drivers in
qualifying: when they brake, when they get back on the throttle and where on track they do it.

> **Status:** verified on live LMU (online): shared memory works, all cars are visible
> (9–40), and **rivals with `ctrl=2` have real, changing throttle/brake values**.
> Practice, qualifying and a race at Paul Ricard were recorded and analysed.
> The offline app, HTML reports and AI brief work. Replay playback (`ctrl=3`) is still to be
> checked; it has not been tested.

---

## 1. What works and what still needs confirming

**Works / verified**

- Reading LMU's official shared memory `LMU_Data` (no third-party plugins).
- The `SharedMemoryTelemetryData.telemInfo[104]` array contains telemetry for **all active
  vehicles**, not just the player.
- On a real dump from Barcelona (session with 44 cars) every vehicle had its own `throttle`,
  `brake`, `steering`, `gear`, `rpm`, position and distance.
- The logger writes all cars to `csv.gz`; analysis and the HTML report work.
- **Live online**: 9–40 cars; rivals with `ctrl=2` have real, changing throttle/brake
  (confirmed with the probe and with qualifying/race recordings at Paul Ricard).
- Demo without the game: `make_demo.py` + `analyze.py` (synthetic data, marked in the report).
  `make_demo.py --race --laps 28` adds a race with pit stops.
- The offline app (`lmu_app.py`) and per-track analysis (`track_analysis.py`) work.

**To be confirmed**

- Whether the array contains all cars during **replay playback** (`mControl == 3`).
  LMU's replay HUD shows every car's inputs, so it is very likely, but I have not tested it
  live.
- Rival accuracy: position and speed of other cars arrive ~35x/s, but online their
  **throttle, brake and gear come over the network only ~0.5x/s and 0.1–1.5 s late** (step-like
  traces, braking shown 30–50 m too late at Le Mans). When a driver's inputs change less than
  2x/s, the analysis rebuilds throttle/brake from speed: deceleration above drag = braking,
  acceleration = throttle, calibrated on your own car in the same recording (on your lap the
  rebuilt braking point lands within ±2 m of the real one). These traces are drawn **dashed**.
  Rivals close to you are sent more often and keep their real inputs.
- `lap_dist` comes from scoring (~5x/s); between updates the distance is advanced from speed,
  so high-rate telemetry is not collapsed to 5 samples/s.
- If online/replay only exposes the spectated car, you have to record one car at a time by
  switching the camera (see section 5).

**Rejected approach**

- A direct offline `.Vcr` parser: the format is binary, undocumented and different from the
  classic rF2 VCR (gMotor/network log). I found no ready-made parser for LMU.
  The reliable route is **replay in the game + `record.py`**.

---

## 2. Requirements

- Windows + Python 3.11+ (the standard library is enough).
- Optional: `pip install pillow` — smooth (anti-aliased) charts and maps; without it the app draws exactly as before.
- LMU installed and started **without** the `lmu-spoof` dummy running.
- In LMU: `Settings → Gameplay → Enable external plugins` = on
  (your `Settings.JSON` already has `true`).

> **Note about the dummy:** `C:\soa1\local\lmu-spoof\fake\Le Mans Ultimate.exe` holds the
> process name, port 6397 and `LMU_Data`. Close the spoof/GUI before starting the real LMU,
> otherwise the game will not start or there will be a memory/port conflict.

---

## 3. Quick start: live qualifying

```powershell
cd C:\soa1\local\LMU-LoadTelemetry

# 1. diagnostics: are all cars visible and do their inputs change?
python record.py --probe-seconds 10

# 2. record the whole session (Ctrl+C stops)
python record.py --out records --hz 30

# 3. after the session: analysis
python analyze.py records/*.csv.gz --out analysis --top 6

# 4. open the report
start analysis\report.html
```

In `--probe-seconds` mode you will see a table:

```
id   ctrl  driver            thr min/max   brk min/max   laps  best
 5      2  Jan Kowalski      0.00/1.00     0.00/0.97      12   1:34.512
```

- `ctrl`: 0 = player, 1 = AI, 2 = remote (online), 3 = replay.
- The `thr min/max` / `brk min/max` columns show whether the values change.
  If everyone except one car has `0.00/0.00`, the array only contains the spectated car in
  this session; see section 5.

---

## 4. Replay (without driving): the most accurate way

`.Vcr` files cannot be read directly (binary, undocumented format), so the replay is
**played back in the game while the app records it** like a live session:

1. In the app set **Hz: 100** (recording bar).
2. In LMU: **Replay** → choose the session (e.g. qualifying).
3. Rewind to the **start** of the session, click **● Record** (F9) and play the
   replay at **1×**.
4. **Do not seek during playback** (rewinding mixes up laps) and do not use fast-forward.
   It is enough to play through the fastest lap of the drivers you are interested in.
5. **Stop**: with **analyze and show after stop** enabled, the result appears on the right
   immediately.

The **Data** column in **Results → Ranking** shows how many samples/s each driver's lap actually
has, so you can check whether the replay gives rivals more accurately than online (~5 Hz).
Whether LMU refreshes all cars faster than 5 Hz during a replay has not been checked yet.

> Until 31.10.2026 the recorder only stored a frame when the scoring time changed (~5 Hz),
> so even your own car had 5 samples/s. It now stores every new telemetry frame (your own car
> up to 100 Hz). Older recordings have 5 Hz for everyone.

## 5. When rivals' inputs are zero

What to do, in order:

1. Run `--probe-seconds` in an online session: does `ctrl=2` have changing throttle/brake?
2. If not, use the **replay** of qualifying (the game plays back all cars locally there).
3. If the replay also only shows the spectated car:
   - record one driver at a time by switching the camera (the middle mouse button in the
     replay shows the input HUD),
   - or use the built-in replay HUD to read values manually (no export).
4. LMU's built-in telemetry (`.duckdb` in `UserData/Telemetry`): according to tools that read
   these files, the metadata holds a single `DriverName`, so it most likely only contains
   your own car; it is not suitable for rivals.

---

## 6. What the analysis produces

After `python analyze.py records/file.csv.gz --out analysis`:

| File | Contents |
|---|---|
| `analysis/report.html` | interactive report: brake/throttle/speed, track map, braking zones, tables |
| `analysis/best_laps.csv` | each driver's best lap, gap, coverage |
| `analysis/braking.csv` | braking zones: start, end, throttle pickup, Vmin, max brake, deltas |
| `analysis/traces.csv` | traces resampled every `--grid` metres (Excel / MoTeC / your own scripts) |
| `analysis/summary.json` | machine-readable summary (drivers, zones, deltas) |

The report:

- **Brake / Throttle / Speed**: traces by distance; colour = driver.
- **Track map**: the reference line coloured by braking force, `B1…Bn` markers.
- **Braking zones**: a table of where each driver brakes and how many metres earlier/later
  than the reference. Negative braking `Δ` = brakes **earlier** (shorter distance), positive =
  later; negative throttle `Δ` = gets on the throttle earlier. With rival data at ~5 Hz
  (0.2 s), treat deltas smaller than ~10–15 m as approximate.
- **Best laps**: times and average deltas.
- **Data table**: values every 100 m (a tabular view of the charts).
- Light/dark mode, tooltips, a legend with driver filtering.

Lap time: if `mBestLapTime` is present in the data, the analysis uses the exact time from the
game; otherwise the `lap_start_et` difference (accurate to one sample).
If `lap_start_et` is zero (common for remote cars), the analysis detects laps from
`mLapNumber` and the `lap_dist` wrap-around.

---

## 7. Files in the project

| File | Role |
|---|---|
| `lmu_shm.py` | LMU structure mapping + `LMU_Data` reader (offline dump and live) |
| `record.py` | logs all cars to `records/*.csv.gz`; `--probe-seconds` mode |
| `analyze.py` | lap detection, braking zones, deltas, CSV + HTML |
| `report_template.html` | report template (no external libraries/CDN) |
| `make_demo.py` | synthetic session for testing without the game |
| `docs/make_showcase.py` | richer synthetic sessions (two tracks, three classes) used for the screenshots |
| `lmu_app.py` | desktop app (recording, session library, results viewer, AI brief) |
| `lmu_theme.py` | iOS-style look (rounded cards, capsule buttons, switches) |
| `lmu_gamerec.py` | import of LMU built-in telemetry recordings (DuckDB) with setup |
| `lmu_coach.py` | training plan: diagnosis of corner losses and tips |
| `lmu_engineer.py` | live race engineer: per-lap messages, Windows voice (VR) |
| `lmu_briefing.py`, `lmu_briefing_ui.py` | race briefing: gaps, sectors, other classes; its window and the wheel button |
| `lmu_fuel.py` | fuel / energy use per lap, stints, fuel calculator |
| `lmu_handling.py` | handling analysis: corners from curvature, balance from tyre slip, load transfer, tyres, ride height |
| `lmu_setup.py` | LMU setups: finding the game folder, `.svm` parser, name recognition, comparison |
| `lmu_results.py` | LMU result files (XML): laps and sectors of all drivers, car model |
| `lmu_classes.py` | best times per class / car from recordings (cached in `analysis/_best`) |
| `lmu_view.py` | charts and track map in the app (tkinter Canvas) |
| `ai_coach.py` | AI brief generator (`ai_brief.md`) |
| `track_analysis.py` | per-track analysis: 3 best laps + faster/sector filter |
| `lmu_laps.py`, `lmu_laps_ui.py` | all laps: corner times, stints, tyre wear, weather + the Laps screens |
| `lmu_i18n.py`, `lmu_i18n_pl.py` | Polish interface: translation at display time and its dictionary |
| `lmu_strategy.py`, `lmu_strategy_ui.py` | race plan, pit stops, fuel saving, live strategy + the Race screens |
| `lmu_gameapi.py` | read-only questions to the running game: stop estimate, weather, tyre stock |
| `vr_panel.py`, `lmu_live.py` | live VR panels (own process) and the values they show |
| `lmu_vr_ui.py`, `lmu_refs.py` | "VR panels" window; fastest laps, history and the lap for the delta (`best_laps/`) |
| `lmu_shift.py` | best upshift rpm per car and gear: from the fastest drivers, published, measured from recordings, or a guess |
| `lmu_shift_replays.py` | reads the game replays (`.Vcr`) and finds at what rpm the fastest drivers change up |
| `lmu_work.py` | reads recordings in separate low-priority processes, so the window stays smooth |
| `lmu_nav.py` | the five groups and their screens |
| `lmu_technique.py` | throttle lifts, brake release and repeatability per corner (your car) |
| `lmu_replay.py` | replay of two laps on the track map |
| `to_motec.py` | export of a session to MoTeC i2 (`.ld` + `.ldx`) |
| `tests/` | tests on synthetic data: `python -m unittest discover -s tests` |
| `to_tinypedal.py` | export of best laps to TinyPedal (`.tplap`) |
| `lmu_start.py`, `lmu_paths.py`, `packaging/` | installed Windows app: start, data folder, installer |
| `lmu_update.py`, `lmu_update_ui.py`, `lmu_version.py` | automatic updates and the version number |
| `START_LMU_TELEMETRY.cmd` | double-click to start the app |
| `records_demo/`, `analysis_demo/` | example/demo (**synthetic** data) |
| `docs/` | screenshots and the GitHub Pages landing page |

---

## 8. Technical details (for future LMU updates)

LMU has its own shared memory interface, described in:

```
<LMU>/Support/SharedMemoryInterface/SharedMemoryInterface.hpp
<LMU>/Support/SharedMemoryInterface/InternalsPlugin.hpp
```

The key structure:

```cpp
struct SharedMemoryTelemetryData {
    uint8_t activeVehicles;
    uint8_t playerVehicleIdx;
    bool playerHasVehicle;
    TelemInfoV01 telemInfo[104];   // all active cars
};
```

Verified empirically for **LMU 1.4200** (dump with 44 cars):

- `SharedMemoryObjectOut` = 324,820 B (the game's mapping is 327,680 B).
- `ScoringInfoV01` = 552 B; `vehScoringInfo` starts at `scoring + 560`, stride 584 B.
- `telemInfo` starts at `telemetry + 4`, stride 1888 B.
- `mID` in `TelemInfoV01` and `VehicleScoringInfoV01` is 4 B (despite `long` in the header).
- Input fields: `mUnfilteredThrottle`, `mUnfilteredBrake`, `mUnfilteredSteering`,
  `mGear`, `mEngineRPM`, `mLocalVel`, `mPos`, `mLapNumber`, `mLapStartET`,
  `mElapsedTime`; scoring: `mLapDist`, `mPathLateral`, `mTrackEdge`, `mBestLapTime`,
  `mLastLapTime`, `mDriverName`, `mControl`.
- Events `LMU_Data_HoldEvent` / `LMU_Data_DataEvent`; the reader waits for a new frame and
  reads twice (consistency check), because `Interlocked*` are intrinsics and are not exported
  from `kernel32` on Win64.
- `Plugin Mask` = 4 in `Settings.JSON` (100 Hz by default). The logger samples at 30 Hz by
  default and skips repeated frames while paused.

If an LMU update changes the structure layout, verify the offsets on a fresh `LMU_Data` dump
(e.g. `python lmu_shm.py file.bin`).

---

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Cannot open 'LMU_Data'` | LMU is not running or `Enable external plugins` is off |
| the game loses FPS while recording | set **Hz** to 10-15; recording already runs below the game's CPU priority, reads at a fixed pace and slows down when the game is paused |
| `active=0` | menu/monitor/garage: get on track or play a replay |
| All throttle/brake = 0 | session is in the menu; or this version only exposes the spectated car (section 5) |
| The game does not start | `lmu-spoof` is running (fake process, port 6397, `LMU_Data`): close it |
| `EAC Failed to get anti cheat handle` in `trace.txt` | an EAC warning; the last session still ended cleanly |
| Files too large | `--hz 20`, `--driver "name"`, shorter sessions |
| No braking zones | data too smooth/sparse; try `--grid 1` and a longer recording |
| Garbled names (`S�bastien`) | the CSV is UTF-8; open it in an editor/Excel as UTF-8, not CP1252 |

---

## 10. AI analysis

`python ai_coach.py analysis/<session> --driver "Marek"` (or `analysis/track_<track>`) creates
`ai_brief.md`: lap time tables, braking zones, deltas and a ready-made prompt for an AI.

- The AI gets **computed numbers**, not 2 million raw samples, so its conclusions are based on
  data instead of guesses.
- The prompt asks for specific corners/distances and for separating certain conclusions from
  uncertain ones (rival data is ~5 Hz).
- The app has an **AI brief** screen (Driving) with copy to clipboard.
- Optionally sending it to the Claude API could be added if you have `ANTHROPIC_API_KEY`;
  by default everything stays local.

## 10b. Brake co-pilot (voice braking points)

Button **Brake co-pilot** in the recording bar. Pick a track (or *auto — follow the game*),
press **Start co-pilot** and drive: before every braking zone you hear where to brake,
taken from the fastest valid recorded lap on that track (or your own best lap).

- Callout = braking force + 50 m board + correction: `hard one fifty` (brake at the 150
  board), `light one fifty late` (~140 m), `medium two hundred early` (~210–220 m).
  A short beep marks the exact braking point.
- Distances are measured from the braking point to the corner apex of the reference lap.
  If they don't match the boards on a track, set **Board offset**.
- Everything is prepared before driving: braking points, phrases and the voice (rendered
  once to WAV with Windows speech, cached in `copilot_audio/`). While driving the co-pilot
  only reads your lap distance and speed from `LMU_Data` and plays the ready sound
  *(callout length + margin)* seconds before the braking point.
- Force comes from the brake pedal peak when the lap has dense inputs (your laps, game
  imports); for online rivals (~5 Hz) from the peak deceleration.
- Invalid laps (track limits) are never used as the reference.
- English voice by default; if a Polish voice (pl-PL) is installed in Windows, callouts
  switch to Polish (`mocno 150`, `lekko 150 późno`).
- **Preview lap (sound)** plays the reference lap's callouts without the game.

CLI: `python copilot.py --track "Sebring International Raceway" --zones` (list),
`--simulate` (preview), `--track auto` (live).

## 10c. Brake assist (offline practice only)

Button **Brake assist** in the recording bar. The car brakes like a reference lap at the
braking zones you choose, so you can feel what the car and the wheel do in a corner
without trying it 40 times. You keep steering.

- Needs **vJoy** (virtual controller driver, install yourself):
  [BrunnerInnovation vJoy 2.2.2.0](https://github.com/BrunnerInnovation/vJoy/releases).
- Reference = a lap with a real brake-pedal trace: your own laps and game imports. Online
  rivals' pedals are too sparse (~5 Hz) to drive with. Pick the same car class you drive.
- **Add to my pedal (recommended):** LMU → Controls → Brake: your pedal stays the main
  binding; add the vJoy axis as the *alternative* brake (use **Test pulse** while assigning).
  Your pedal always works; the assist only adds.
- **Merge:** if LMU ignores the alternative binding, bind Brake to vJoy only and click
  **Detect my brake pedal**; the app sends max(your pedal, assist). Without the app running
  your brake does nothing in that mode.
- Choose zones (H1…Hn), strength (%), lookahead (ms). **Check what it would send** shows
  the brake per zone without the game.
- Safety: off in online sessions (game mode server/client), in the pits, in replays, below
  36 km/h and when game data stops; the axis is reset to 0 on stop. Using it online would
  be a driving aid against fair play.

## 10a. Export to TinyPedal (reference for the delta and widget)

`to_tinypedal.py` turns the best lap from a recording into a TinyPedal Best Lap file
(`.tplap`): track, class, time, driver, car, delta (time vs distance) and telemetry every 5 m
(throttle, brake, speed, steering, gear).

```
python to_tinypedal.py records/file.csv.gz                       # your best lap
python to_tinypedal.py records/file.csv.gz --driver "Bacon"      # a rival's lap
python to_tinypedal.py records/file.csv.gz --class LMP2_ELMS --top 3
```

Files go to `tinypedal_laps/`. In TinyPedal: **Tools → Best Lap Manager → Import**. The loaded
lap becomes the reference for the delta and for the **Best lap telemetry** widget
(throttle/brake/speed) for that track and class. Your own record is always kept
(`deltabest\personal_best`) and still updated when you improve it; **Restore Own** brings it
back. If you beat the loaded lap, yours automatically becomes the reference.

Notes:
- Rivals are sampled at ~5 Hz (every ~10–15 m), so braking points are approximate (linear
  interpolation); your own car depends on the recording `--hz`.
- The class must match the in-game one (`mVehicleClass`), otherwise TinyPedal will not match
  the lap to the track and class.
- Requires TinyPedal with the `feature/best-lap-telemetry` branch (Best Lap Manager).

## 10d. Stats and disk space (Stats tab)

The **Stats** tab (next to **Sessions**) reads the game's result files (`UserData\Log\Results`): races, class positions, start → finish, gap of your best lap to the class best, sectors, contacts, penalties and lap records per track layout and class, with mode/class/track filters. **Disk space** shows how much telemetry takes in the app folder and the game folder; **Review & remove…** moves already imported game `.duckdb` files, game files without a complete lap and analysed raw app recordings to the Recycle Bin after a confirmation (the analysis stays; the session is listed as "analysis only").

## Export to MoTeC i2

```
python to_motec.py records/file.csv.gz                       # your car, the whole session
python to_motec.py records/file.csv.gz --driver "Bacon"      # a rival
```

Files go to `motec/`: `.ld` (channels, 50 Hz by default, `--hz`) and `.ldx` (lap markers); keep both
together. Your car also gets chassis channels (g-forces, tyres, brakes, suspension, ride height).
Rivals' pedals online are sparse and late, see section 1. The file layout follows public descriptions
of the format and has **not been opened in MoTeC i2 yet**.

## 11. Fair play / safety

- The tool **only reads** LMU's official shared memory. It does not inject code, modify the
  game or bypass EAC.
- Rival data is visible in the game's own replay/HUD; use it for analysis **after the
  session**, not as a live coach during a race, because online rules may forbid that.
- Don't publish other people's names/SteamIDs without a reason.

---

## 12. Demo without the game

```powershell
python make_demo.py --out records_demo
python analyze.py records_demo/*.csv.gz --out analysis_demo
start analysis_demo\report.html
```

The demo is **synthetic**: the report has a yellow "SYNTHETIC DATA" banner.
It is there to check the charts, tables and delta without running LMU. To browse it in the
app, copy `records_demo/*` into `records/` and click **Analyze**.

---

## Tests

```powershell
python -m unittest discover -s tests -p "test_core.py" -v   # ~10 s, synthetic data, no game
python -m unittest tests.test_real_data -v                  # a few minutes, your recordings + GUI
```

`test_core` also runs on GitHub (Actions) for every push and pull request.
`test_real_data` needs `records/` and skips itself when there are none; it only reads your
recordings and restores `lmu_app_settings.json` after the GUI test.

## Support

LMU LoadTelemetry is a free hobby project. If it saves you time or tenths of a second, you
can support it on **[Buy Me a Coffee](https://buymeacoffee.com/soa1marekd)**. Thank you!

## License

[MIT](LICENSE). Code and components from other projects are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
