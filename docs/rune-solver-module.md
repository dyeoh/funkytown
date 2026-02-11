# Rune Solver Module

## Problem Statement

The rune solver code (`runesolver3()` API solver and `find_arrow_directions()` local CV solver) was embedded directly in `bot.py` alongside 200+ lines of unrelated bot logic. The local CV solver was dead code (never called in production), and the user wanted it preserved as a configurable alternative rather than deleted.

## Solution

### Approach

Extracted both solvers into a dedicated `src/modules/rune_solver.py` module with a unified dispatcher that reads the solver mode from GUI settings.

### Architecture

```
src/modules/rune_solver.py
├── solve_rune()              # Dispatcher — reads config, delegates
├── _get_solver_mode()        # Reads 'Rune Solver Mode' from Automation settings
├── _capture_rune_region()    # Shared screenshot capture (both solvers)
├── _solve_api()              # External API solver (base64 PNG → HTTP POST)
└── _solve_local()            # Local CV solver (HSV gradient analysis)
    └── _find_arrow_directions()  # Core gradient detection algorithm
```

### GUI Config

Added to `src/gui/settings/automation.py`:
- `'Rune Solver Mode': 'api'` in `AutoChangeSettings.DEFAULT_CONFIG`
- `tk.StringVar` with radio buttons: **API** (default) / **Local CV**
- Persisted via `Configurable` (pickle to `.settings/auto`)

### Usage

Access the setting programmatically:
```python
config.gui.settings.auto.auto_change_settings.get('Rune Solver Mode')
# Returns 'api' or 'local'
```

Or import the dispatcher directly:
```python
from src.modules.rune_solver import solve_rune
directions = solve_rune()  # Returns ['up', 'down', 'left', 'right'] or []
```

### Changes Summary

| File | Change |
|------|--------|
| `src/modules/rune_solver.py` | New — unified rune solver module |
| `src/modules/bot.py` | Removed `runesolver3()`, `find_arrow_directions()`, `__main__` block, commented-out `load_commands`; imports `solve_rune` |
| `src/gui/settings/automation.py` | Added rune solver mode radio buttons + handler + config key |

## Related

- `docs/refactoring-research.md` — C2 (repurposed), M1 (deleted)
- `docs/performance-optimizations.md` — C1 base64 encoding fix
