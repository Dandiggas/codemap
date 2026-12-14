# Read a project in CodeMap Studio

Select a configured project in the top bar. Studio reads the first configured folder for that project.
It watches local files while the page is open. A pull can change the map without a page reload.

## System

Select a service to inspect the resources that belong to it.
Select **Lambda** in the orders-web example. The group expands into three functions.
Select a function to open its local configuration in **Infra**.
Select **Collapse Lambda** to return to one group.

An arrow represents one or more links in the files. A permission or reference alone cannot prove that a request occurred.
The list below the drawing shows each link and its source. A source filter applies across System, Journeys and Infra.
If Studio finds no infrastructure, System shows the code structure where available.

## Journeys

Choose **Retrieve an order** in the example. Select **First difference**.
Step 3 expects the text `"paid"` in the `status` field. The example result contains `null`.
Click the source line to inspect the connection. The example does not read live traffic.

A project can describe the order of the steps in `.codemap/journeys.json`.
Use unique resource names or full resource IDs from the map. Use only synthetic, non-sensitive data.
The example file can contain up to 50 journeys with 50 steps each.

```json
[
  {
    "name": "Retrieve an order",
    "steps": [
      {
        "from": "read_order",
        "to": "orders",
        "title": "Look up the order",
        "input": {"order_id": "42"},
        "expected": {"status": "paid"},
        "actual": {"status": null}
      }
    ]
  }
]
```

Use `code` to select an exact source reference such as `main.tf:39` when several rules join the same resources.
Studio warns about missing or ambiguous links. A denial cannot establish a journey step.
Studio compares the supplied examples, including field types. It skips comparisons with hidden values.
Without this file, the selector shows individual connections where available. Studio cannot infer the sequence from permissions alone.

## CI/CD

Open **CI/CD** to see how jobs depend on each other.
Select a job to see the steps, environment, preceding jobs and source location.
Studio reads local GitHub Actions files under `.github/workflows/` and the root GitLab file `.gitlab-ci.yml`.
It understands basic job names, dependencies, stages and lists of steps.
The scanner does not expand external templates, matrix combinations or conditional expressions.
It never runs a job or reads deployment credentials.

Without a saved result, each job shows **No result** or **Manual**.
A local report can supply job results in `.codemap/workflow-runs.json`.
Use the full commit identifier for the current checkout. Use job IDs as keys.

```json
{
  ".github/workflows/release.yml": {
    "sha": "replace-with-the-full-commit-identifier",
    "jobs": {"test": "success", "staging": "failure", "production": "skipped"}
  }
}
```

Studio ignores saved results for another commit.
The orders-web example uses `"example": true` to label simulated results.
The live indicator describes the local file connection. It does not indicate a live connection to a build service.

## Open your repository

Run this command from the Studio checkout. Replace the folder with your project.

```sh
.venv/bin/python scripts/studio.py --repo "../my-app"
```

Open the printed address. Add another `--repo` argument for each extra project.
The standalone preview only serves the map on this computer. Studio saves box positions in your local storage folder.
Studio reads project files without starting the application. It does not fetch branches or change your checkout.

## Follow a request

Open **Journeys**. Select **Code & requests** if the service routes are visible.
A path from code shows possible calls. It can include both sides of a decision.
Studio reads Python, Rust, Go, TypeScript and JavaScript. Install the extra readers once inside the Studio checkout.

```sh
.venv/bin/python -m pip install -r requirements-studio.txt
```

Studio finds common entry points such as `main`, `handler`, `Handler`, named web routes and Python route decorators.
It follows named calls in the same file, simple Python imports and some named JavaScript and TypeScript imports.
It can miss indirect calls, anonymous handlers and calls in other packages. A path from source describes possibilities only.

For a trusted Python web app that uses the standard web interface (WSGI), use the app's Python environment.
Start a separate local copy with the command below. Replace the folder and `module:callable` with your own values.

```sh
python scripts/trace_wsgi.py --repo "../my-app" --app module:callable --field order_id --field status
```

Send a request to the printed app address. Watch **Journeys** in Studio.
The recorder runs your app locally. Use test data and a local development configuration.
To record a single operation in an existing process, put the Studio checkout on the Python import path.
Wrap the operation in the same thread.

```python
from sources.map_capture import capture

with capture(project_root, "Retrieve order", fields=("order_id", "status")):
    order = handler(order_id)
```

Keep the same storage folder (`CODEMAP_HOME`) for both processes. Both default to `~/.codemap-studio`.
Record only non-sensitive fields. Studio retains function names, argument names, types and locations.
The recorder limits scalar values to selected field names and masks common credential names.
Use `return` only if all simple return values are safe to show.
Each project keeps about 20 recent requests under `map/requests`. Each request can show up to 60 calls.

Select a call to compare the input and return value. Select **View code** to read the current function.
Studio checks basic return types and selected required fields in simple typed dictionaries (`TypedDict`).
It compares the first returned value that breaks a declaration. A later caller can pass the same error back.
A missing declaration leaves the return unchecked. Restart the app after a pull to load the new code.
The recorder covers synchronous Python calls on the request thread. It cannot follow a request across separate cloud services.

### Follow a local request across languages

Use a trusted test app and synthetic data. Copy the matching helper from `adapters/codemap` into the app.
Use `trace.cjs` for JavaScript and TypeScript. Use `trace.go`, `trace.rs` and `trace.py` for Go, Rust and Python.
Start the example app from Studio with the following command. Replace the project path and command.

```sh
.venv/bin/python scripts/trace-app.py --repo ../shop --field status --field return -- node web.mjs
```

Call the helper at each step. This JavaScript example records the result of one decision.

```js
const finish = trace.start(requestId, 'shipping', '', 'orders.mjs', 'release', {status});
return finish(status === 'paid');
```

Give each request a unique name. Use the same name throughout the request.
Give each call a unique ID. Supply the previous call ID as the third argument. Leave it empty for the first call.
Supply the project file path and the exact function name. Use one definition per name in that file.
Pass selected inputs last. Call the returned function with the result. In Rust, supply text for scalar values.
The Rust helper interprets whole numbers, true, false and null as values.

Child processes must inherit the recorder settings. Studio shows up to 20 recent requests with up to 60 calls each.
The temporary recording exists until the command exits. Use small examples and avoid private data in names and values.
The helpers do not collect deployed cloud traffic. The app needs to record each call explicitly.
See `chain` in `tests/test_map_languages.py` for a working five-language example.

## Compare branches and pull requests

Open **History**. Select the starting and ending branches.
Studio compares committed resources, connections, workflow dependencies, changed files and linked records.
It reads plan files in `changes/plans` and change records in `changes`. A matching ticket connects a record to its plan.
Select a linked plan to open the copy in the current workspace.

Select **Pull requests** to read up to 50 requests from the project's GitHub origin.
Studio compares the pull request with its common starting commit when both commits exist locally.
Missing local commits limit this view to the first 100 changed files from GitHub.
A missing resource change means the supported scanners found no matching difference. It cannot prove that all settings stayed the same.

## Check a build

Select **CI/CD**, then **GitHub runs**. Choose a run to see each job and its reported steps.
Select **Deployments** to see the last five environments reported by GitHub.
The preview uses your signed-in GitHub command line tool for these reads.
It checks the active GitHub view every 30 seconds. It reads up to 30 runs and 100 jobs per run.
Select **Project files** to return to the local workflow diagram.

## Run tests from Plan

Link test cases to steps with a checks file.
Open [the checks guide](codemap-checks.md) for the file format, trusted folder option and approval flow.

## Run code analysis in GitHub Actions and GitLab CI

Both jobs inspect the checked-out files and save `codemap-report.json` for seven days.
The jobs install the Studio readers. They do not import the target app or run its tests.
The [GitHub job](../.github/workflows/codemap.yml) runs on pushes, pull requests and manual starts.
The [GitLab job](../.gitlab-ci.yml) uses the test stage.

### Check a folder locally

Run these commands from the Studio checkout. Replace the project path.

```sh
.venv/bin/python -m pip install -r requirements-studio.txt
.venv/bin/python -I scripts/codemap-ci.py --repo ../shop > codemap-report.json
```

Open the [sample report](sample-report.json). Find the starting function in `paths`.
Read each step's file, line and parent. Use `functions` to find calls outside the starting paths.
The report lists workflow jobs and dependencies. It excludes parameter values, route text, recorded requests and job commands.
It contains file paths, function names and job IDs. Keep report access limited to project readers.

A failed setup or an empty source search stops the job.
Check `warnings` for broken syntax, unreadable workflows or scan limits. A partial report can still save successfully.
The language counts describe selected files. The scanner considers up to 2,000 files with at most 1 MiB each.
It reads up to 16 million characters of Python and another 16 million across the other languages.
Studio shows up to 60 starting paths per group and 60 steps per path.

### Add CodeMap to another repository

Create a new archive from the Studio checkout.

```sh
.venv/bin/python scripts/package-codemap-ci.py /tmp/codemap-ci.zip
```

Extract the archive into an empty folder. Include the hidden `.codemap-ci` folder at the project root.
This folder holds the readers. The scanner skips it when counting project files.

- For GitHub, add `.github/workflows/codemap.yml` to the project's workflows.
- For GitLab, merge the `codemap` job into `.gitlab-ci.yml`. Use an existing stage if the project omits `test`.

Keep existing jobs. Use both files for a project that runs on both platforms.
Run `python -I .codemap-ci/scripts/codemap-ci.py --repo .` with the readers installed to check the copy.

### Which calls appear

The sample shows Python aliases, TypeScript imports, Rust modules and Go packages.
The file map follows local imports and resolved calls. Journeys shows possible calls between functions.
Rust supports ordinary module files and simple named imports. Go supports same-package calls and exported functions under the local module.
TypeScript supports named relative imports, including compiled JavaScript names that point to TypeScript files.
Dynamic calls, macros, build conditions, dependency replacements and indirect imports can change the actual path.
CI reports do not supply live job status to Studio. Use the CI service for the status of these jobs.
