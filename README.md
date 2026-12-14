# CodeMap Studio

Open a project in your browser to see how the code, infrastructure and build jobs connect.
Follow a request from one function to the next in Rust, Python, TypeScript, JavaScript and Go.
Compare a planned step with a recorded result to find the first difference.

![The orders example in System view](docs/system.png)

## Start with the examples

Use Python 3.14 and Git on macOS or Linux. Run these commands in the CodeMap folder.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-studio.txt
.venv/bin/python scripts/studio.py
```

Open [Studio](http://127.0.0.1:18376/map?view=system). Select **Lambda** to see the three functions.
Open **Journeys** and select **First difference** to see where an order lost its payment status.
Press Control-C in the terminal to stop Studio.

## Read your own project

Replace the path with a trusted local folder. Repeat `--repo` for each project.

```sh
.venv/bin/python scripts/studio.py --repo ../my-app
```

Studio listens on this computer only. It can discover linked Git worktrees.
Use `--port` to choose another port. Studio keeps local data in `~/.codemap-studio` by default.
A path from source shows possible calls. A recorded request shows what ran.

Studio requires `--allow-tests ../my-app` and a separate approval before it runs project checks as your user.
Use `--edit-plans` to enable plan updates. Read the [checks guide](docs/codemap-checks.md) before enabling tests.

## Run analysis in GitHub Actions or GitLab CI

Both jobs save `codemap-report.json` for seven days. The report lists functions, possible calls and job dependencies.
It includes file paths and names. Check who can read the report before sharing it.

```sh
.venv/bin/python -I scripts/codemap-ci.py --repo ../my-app > codemap-report.json
.venv/bin/python scripts/package-codemap-ci.py /tmp/codemap-ci.zip
```

Use the [installation guide](docs/codemap-studio.md#run-code-analysis-in-github-actions-and-gitlab-ci) to add the jobs to another project.
See the [sample report](docs/sample-report.json) and the [Studio guide](docs/codemap-studio.md) for coverage and limits.

## Test Studio

```sh
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest -q
npm install --no-save --package-lock=false playwright
npx playwright install chromium webkit
.venv/bin/python scripts/verify.py
```

The browser tests use example projects and write screenshots to `verification/`.

Studio replaces the original HTML exporter. The [last exporter version](https://github.com/Dandiggas/codemap/tree/2a6dd81017424818e681c55c9a8dbe71626babe8) remains in the project history.
