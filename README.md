# Keyboard Heatmap

Keyboard Heatmap is a local-first application that analyzes how you use your
keyboard. It displays key usage as a heatmap, learns which keys tend to follow
each other, and recommends layouts designed around your own typing habits.

The application runs locally from WSL. The keyboard collector runs on Windows,
while the web server, SQLite database, statistics, and machine learning models
run inside the project.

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
- Responsive desktop and mobile interface.

## Privacy

Keyboard Heatmap does not store complete words, sentences, or documents.

The collector sends only local keyboard events such as physical key codes,
produced characters, modifiers, and timestamps. The server aggregates them into
counts, transition timings, and correction statistics in SQLite.

Everything remains on your machine. No external API or cloud model is used.

## Requirements

- Windows 10 or Windows 11.
- WSL with Python 3 and `make` installed.
- Python installed on Windows as `python.exe` or `py.exe` for automatic keyboard
  collection.

The web interface can still run without Windows Python, but live keyboard
events will not be collected.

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
3. Launches the Windows keyboard collector when available.
4. Collects key frequencies, transitions, timings, and corrections.
5. Trains the local speed and error models.
6. Recalculates layout recommendations when the interface opens and every
   60 seconds.

Stop the application with `Ctrl+C`.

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
- `Collector stopped`: inspect `data/windows_collector.log`.
- `Collector disabled`: the server was started with `--no-collector`.

Make sure Python is installed on Windows and available as `python.exe` or
`py.exe`. After updating the project, stop the previous process with `Ctrl+C`
and run `make dev` again.
