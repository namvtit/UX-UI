# Black Assistant

A production-quality Windows desktop AI assistant powered by Google Gemini with screen capture analysis, text analysis, global hotkeys, and a lightweight HUD overlay.

## Features

- **Screen Capture & Analysis**: Capture screens/windows and analyze them with Gemini AI
- **Text Analysis**: Analyze user-provided text with AI
- **Global Hotkeys**: Configurable system-wide hotkeys (Ctrl+Shift+1 for capture, Ctrl+Shift+2 for text)
- **Hold-to-Reveal HUD**: Frameless overlay with smooth show/hide animations
- **Multi-Monitor Support**: DPI-aware capture and HUD placement
- **Multiple Capture Backends**: Windows Graphics Capture (primary) with MSS fallback
- **Asynchronous Processing**: Non-blocking task queue with cancellation and deduplication
- **Structured Logging**: JSON-formatted logs with correlation IDs and API key sanitization
- **Diagnostics**: Comprehensive capture and system diagnostics

## Requirements

- Windows 10 1903+ (Windows 11 recommended)
- Python 3.11+
- Google Gemini API key

## Quick Start

### 1. Install Dependencies

```bash
pip install -e .
```

Or from requirements:

```bash
pip install -r requirements.txt
```

### 2. Configure Environment

Copy the example environment file:

```bash
copy .env.example .env
```

Edit `.env` and set your Gemini API key:

```
GEMINI_API_KEY=your-api-key-here
```

### 3. Run the Application

```bash
python -m black_assistant
```

Or using the installed command:

```bash
black-assistant
```

### 4. Run Diagnostics

Test that capture works on your system:

```bash
python -m black_assistant.capture.diagnostic --full-diagnostics
```

With performance benchmark:

```bash
python -m black_assistant.capture.diagnostic --benchmark --save-test-capture
```

## Configuration

All settings can be configured via environment variables (prefix `BLACK_`) or `.env` file:

| Variable | Default | Description |
|---|---|---|
| `GEMINI_API_KEY` | (required) | Google Gemini API key |
| `BLACK_LOG_LEVEL` | `INFO` | Logging level |
| `BLACK_CAPTURE_BACKEND` | `auto` | Capture backend: `auto`, `wgc`, `mss`, `gdi` |
| `BLACK_MODEL` | `gemini-2.0-flash` | Gemini model name |
| `BLACK_HUD_MONITOR` | `0` | Monitor index for HUD display |
| `BLACK_HOLD_KEY` | `alt` | Hold-to-reveal key |

## Architecture

```
src/black_assistant/
├── __init__.py          # Package init
├── __main__.py          # Entry point
├── app.py               # Application controller
├── config.py            # Pydantic configuration
├── models.py            # Data models
├── logging_config.py    # Structured logging
├── gemini.py            # Gemini AI gateway
├── orchestrator.py      # Async task queue
├── input_manager.py     # Global hotkeys
├── hud.py               # PyQt6 HUD overlay
└── capture/
    ├── __init__.py      # Capture package
    ├── interface.py     # Engine interface & protocol
    ├── manager.py       # High-level manager
    ├── mss_backend.py   # MSS backend
    ├── wgc_backend.py   # WGC backend
    └── diagnostic.py    # Standalone diagnostic
```

## Hotkeys

| Hotkey | Action |
|---|---|
| `Ctrl+Shift+1` | Capture and analyze screen |
| `Ctrl+Shift+2` | Analyze text |
| `Left Alt` (hold) | Show/hide HUD overlay |

## Testing

```bash
pytest tests/ -v
```

Run specific test suite:

```bash
pytest tests/test_capture.py -v
pytest tests/test_config.py -v
pytest tests/test_models.py -v
```

## Packaging for Windows

### Using PyInstaller

```bash
pip install pyinstaller
pyinstaller --name BlackAssistant \
    --windowed \
    --onefile \
    --icon=assets/icon.ico \
    --add-data "src/black_assistant;black_assistant" \
    src/black_assistant/__main__.py
```

### Using cx_Freeze

```bash
pip install cx_Freeze
python setup_cx.py build
```

The built executable will be in the `dist/` directory.

## Development

### Install in development mode

```bash
pip install -e ".[dev]"
```

### Run tests with coverage

```bash
pip install pytest-cov
pytest tests/ --cov=black_assistant --cov-report=html -v
```

## License

MIT
