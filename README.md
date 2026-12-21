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

## Open the project brief

Select **Brief** to see recent commits, changed files and direct connections in the map.
Open **Agent brief** to check the shorter text an agent can receive.
Select **Refresh** after updating notes or starting another session.

Keep private settings outside the project. Select trusted folders and Markdown files by absolute path.
For example, save this as `~/.codemap-studio/context.json` and replace the sample paths.

```json
{
  "projects": {
    "/Users/me/work/shop": {
      "estate_port": 8767,
      "notes": {"KaiVault": ["/Users/me/notes/Orders.md"]}
    }
  }
}
```

```sh
.venv/bin/python scripts/studio.py --repo /Users/me/work/shop --context ~/.codemap-studio/context.json
```

Omit `estate_port` to skip Agent Estate. Studio reads its local conversation list.
A matching folder indicates where a session ran. It cannot confirm what a session changed.
Studio shows up to 12 matching titles. Agent briefs omit titles and transcripts.
The latest merge compares against its first parent. Studio lists up to 60 changed files.

To connect an agent, install a reviewed copy of `sources/project_brief.py` outside the checkout.
Supply the working folder in the startup event and pass the settings path to that copy.

```sh
printf '%s' '{"cwd":"/Users/me/work/shop"}' | CODEMAP_CONTEXT_FILE="$HOME/.codemap-studio/context.json" python3 -I "$HOME/.codemap-studio/project_brief.py"
```

Register only trusted projects. Agent prompts can include commit titles, file names and excerpts from up to five notes.
The closest registered folder wins. Register each separate checkout explicitly.

## From a ticket to a reviewed patch

Choose a project and open **Factory**. Describe a change and select **Generate plan**.
CodeMap finds the files and proposes tests. You approve the plan before agents build and review the change.
Enable each project explicitly. [Run the orders example and inspect the draft](docs/factory.md).
