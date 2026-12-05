# Roop eval v3

Harder venue-booking tasks than v2. The shared fixture lives in `fixture/`. Hidden golden tests are under `golden/` and are copied into the worker worktree only at verify time.

Each task has:

- `difficulty`: easy, medium, or hard (all strictly harder than v2, which went 10/10 first-pass)
- `allow_paths`: `src/**`
- a stub overlay (oracle only: must fail)
- a reference overlay (oracle only: must pass; never given to the worker)

Regenerate goldens, stubs, references, and `manifest.json` with:

```
python3 evals/v3/build_suite.py
```

The overnight CLI still defaults to v2. To run v3:

```
.venv/bin/python -m roop.cli eval overnight --suite evals/v3/manifest.json ...
```
