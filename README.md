# Keyboard Heatmap

Keyboard Heatmap is a local-first application that analyzes how you use your
keyboard. It displays key usage as a heatmap, learns which keys tend to follow
each other, and recommends layouts designed around your own typing habits.

The application runs on native Windows, WSL, and desktop Linux. At startup it
detects the current platform and launches the appropriate keyboard collector.
The web server, SQLite database, statistics, and machine learning models remain
inside the project.

## Features

- Per-key heatmap from cold blue to hot red.
- Continuous zone heatmap for a broader view of typing activity.
- N+1 probabilities showing the most likely key after another key.
- Comparison with existing layouts: QWERTY US, Colemak, Dvorak, and French
  AZERTY.
- A personalized layout optimized across direct, Shift, and AltGr layers.
- Local models that estimate typing speed and error risk.
- High-confidence correction detection based on this sequence:

  ```text
  incorrect key -> Backspace -> corrected key
  ```

- Automatic Windows keyboard layout and laptop model detection when available.
- Automatic active-layout detection on Windows and Linux.
- Separate statistics and recommendations for each observed keyboard layout.
- Responsive desktop and mobile interface.

## Privacy

Keyboard Heatmap does not store complete words, sentences, or documents.

The collector sends only local keyboard events such as physical key codes,
produced characters, modifiers, and timestamps. The server aggregates them into
counts, transition timings, and correction statistics in SQLite.

Everything remains on your machine. No external API or cloud model is used.

## Supported Environments

| Environment | Server command | Collector |
| --- | --- | --- |
| Windows PowerShell | `python -m keyboard_heatmap` | Native Windows hook |
| WSL | `make dev` | Windows hook through `python.exe` or `py.exe` |
| Desktop Linux | `make dev` | Linux `pynput` collector |

Python 3 is required in the environment running the server. WSL also requires
Python installed on Windows for automatic keyboard collection.

## Run From WSL

Open a WSL terminal and move to the repository:

```bash
cd /mnt/c/Users/henri/Desktop/heatmap_clavier/keyboard_heatmap
```

Start the application:

```bash
make dev
```

Then open the following address in your browser:

```text
http://localhost:8765
```

`make dev` automatically:

1. Starts the local Python server.
2. Creates or migrates the SQLite database.
3. Detects Windows, WSL, or Linux and launches the matching collector.
4. Collects key frequencies, transitions, timings, and corrections.
5. Trains the local speed and error models.
6. Recalculates layout recommendations when the interface opens and every
   60 seconds.

Stop the application with `Ctrl+C`.

## Run From Windows PowerShell

Open PowerShell in the repository and run:

```powershell
python -m keyboard_heatmap
```

Then open `http://localhost:8765`. The server launches the Windows collector
with the same Python interpreter.

## Run On Linux

Install the Linux collector dependency once:

```bash
make install-linux
```

Then start the application:

```bash
make dev
```

The Linux collector supports X11 directly. Wayland compositors can restrict
global keyboard capture; when that happens, use an X11 session or configure the
input permissions supported by your compositor. Active XKB layouts are detected
through `xkb-switch`, Sway, `setxkbmap`, or XKB environment variables.

## Run Without The Collector

To open the interface without capturing Windows keyboard events:

```bash
make dev-no-collector
```

This mode is useful for interface development and testing with demo data.

## Machine Learning And Layout Optimization

The recommendation engine combines:

- character frequencies;
- key-to-key transition timings;
- same-finger and same-hand penalties;
- finger travel and key position effort;
- Shift and AltGr costs;
- observed correction rates.

Two local ridge regression models learn expected transition latency and error
risk. A deterministic genetic algorithm then searches for a personalized layout
across 47 character positions and three layers.

Until enough data is available, the application uses an ergonomic heuristic.
Recommendations become more reliable after approximately:

- 5,000 character events;
- 1,000 measured transitions;
- 300 detected corrections.

Estimated gains are predictions, not guaranteed speeds. Learning a new layout
still requires an adaptation period.

## Project Structure

```text
keyboard_heatmap/
  keyboard_heatmap/
    server.py               # Local HTTP server and API
    storage.py              # SQLite aggregation and correction detection
    learning.py             # Local ridge regression models
    optimizer.py            # Ergonomic scoring and genetic optimization
    static/                 # HTML, CSS, and JavaScript interface
  collectors/
    windows_collector.py    # Windows low-level keyboard hook
    linux_collector.py      # Linux pynput collector and XKB detection
  layouts/
    qwerty_us.json          # QWERTY US physical layout
    azerty.json             # French AZERTY physical layout
  scripts/
    smoke_test.py           # Storage and optimizer smoke test
    server_smoke_test.py    # HTTP API smoke test
  data/
    keyboard_heatmap.sqlite # Generated local database, ignored by Git
```

## Tests

Run the smoke tests from WSL:

```bash
make smoke
```

## Troubleshooting

### The heatmap stays at zero

Check the collector status displayed in the top bar.

- `Collector active`: keyboard capture is running.
- `Collector stopped`: inspect `data/collector.log`.
- `Collector disabled`: the server was started with `--no-collector`.

On WSL, make sure Python is installed on Windows and available as `python.exe`
or `py.exe`. On Linux, install `requirements-linux.txt` and verify that your
display server allows global keyboard capture. After updating the project, stop
the previous process with `Ctrl+C` and start it again.
