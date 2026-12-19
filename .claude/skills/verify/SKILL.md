---
name: verify
description: Verify CodeMap Studio with sample projects in Chromium and WebKit. Use after changes to the map, local service or browser controls.
---

## Launch

Follow the setup and test instructions in README.md. Run `.venv/bin/python scripts/verify.py` from the repository root.
Use `--port 18408` if port 18407 is busy. Use a new `--out` folder for each comparison.

## Doctor

Check that the runner prints the local address and confirms the sample plan loaded.
If it fails, check the Python environment, Git, Node, Playwright and the two browser installations.

## Drive

Run the complete suite. Use the [feature index](features/README.md) to check the controls related to the change.
Check the Brief journey in features/brief.md. Use only sample folders for test approval. Check both browser logs for errors.

## Evidence

Inspect the screenshots at phone and desktop widths. Confirm the expected values in each feature guide.
Report any skipped controls and keep the failed screenshots.

## Cleanup

The runner stops its local service and removes temporary state. Keep the output folder for review.

## Helpers

Read scripts/verify.py for setup and tests/map-*.cjs for selectors and assertions.
Use `.venv/bin/python -m pytest -q` for the service, language readers and report checks.

Follow features/factory.md for Factory. Run external agents only with the explicit live flag.
