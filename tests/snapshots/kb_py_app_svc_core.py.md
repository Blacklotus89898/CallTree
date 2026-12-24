---
generated_by: calltree
---
# Demo · svc/core.py

## Base.boot
Demo · `svc/core.py:5` · python
- Called by: `Engine.start` (svc/core.py:10)

## Engine.start
Demo · `svc/core.py:10` · python
- Called by: `Engine.step` (svc/core.py:14), `run`? (main.py:5)
- Calls: `Base.boot`, `Engine.step`

## Engine.step
Demo · `svc/core.py:14` · python
- Called by: `Engine.start` (svc/core.py:10)
- Calls: `Engine.start`

## helper
Demo · `svc/core.py:18` · python
- Called by: `run` (main.py:5)
- Libraries: os
