# Link an agent's tests to a CodeMap plan

Use the existing project ticket. Write the files in the checkout that Studio will read.
The agent writes tests. Review the cases before each approval. Studio reads each result from the local test tool.

## Prepare a proposal

1. Read the user's rule and the existing plan in `changes/plans/<TICKET>.json`.
2. Create a missing plan using the Studio schema in `schema/map-plan.schema.json`. Use a real ticket such as `ORD-1`.
3. Give each step a stable ID, a component from the legend and a plain description of its job.
4. Show the data shape in each step's `payload`. Label each arrow in `hops` with the data it carries.
5. List individual implementation files on each checked step. Include helper files that can change the result. Avoid folders.
6. Write local tests under `tests/` or `.codemap/tests/`. Call the project implementation with safe inputs.
7. Put the cases in `.codemap/checks/<TICKET>.json`. Preserve unrelated cases. Include every test in each listed file.

Each case has five fields. The test name must exactly match the case name in the runner's report.
Use unique names within each file. Use one check per reported test, including each named parameter case.

```json
{
  "version": 1,
  "ticket": "ORD-1",
  "checks": [
    {
      "step": "release",
      "input": "Pending",
      "expected": "Block shipment",
      "file": "tests/test_release.py",
      "test": "test_pending"
    }
  ]
}
```

The example plan and tests live under `sources/orders_lab` in Studio.
The example deliberately allows pending orders. Its pending test must fail until the implementation changes.
A project can have up to 60 cases across 12 files per plan. Each test file must fit within 96 KiB.
Use Python tests with pytest or JavaScript and TypeScript tests with Node's built-in test runner.
Use Go tests in `tests/*_test.go` and Rust integration tests in `tests/*.rs`.
Keep `go.mod` or `Cargo.toml` and `Cargo.lock` at the project root. Prepare dependencies before the run.
Install the [extra readers](codemap-studio.md#follow-a-request) to check Go test ownership.
Use a Node version that supports your TypeScript syntax. Studio does not compile TypeScript or install dependencies.
Avoid external services and destructive actions. A test can use a local substitute for a warehouse, payment provider or email service.

## Check the proposal

Run the following command from the Studio checkout. Replace the folder and ticket for another project.

```sh
.venv/bin/python scripts/check-plan-tests.py --repo sources/orders_lab ORD-1
```

The command validates the plan and case links. It does not import the app or execute tests.
Studio can display a proposal before its source files exist. The files must exist when the developer runs the checks.
Check whether Git ignores `.codemap` before sharing a change. Keep each test and its case list with the plan.

## Review and run

Start Studio with `--repo` for read-only review. Add `--allow-tests` for each trusted folder where the developer wants local test execution.

```sh
.venv/bin/python scripts/studio.py --repo sources/orders_lab --allow-tests sources/orders_lab --port 18377
```

Open Plan. Select **Review checks**. Inspect each input, expected result and test file.
Select **Approve checks** to accept this version. Select **Run checks** to start the tests.
Select a failed step to inspect its code. Use **Withdraw approval** to disable further runs for this version.

Studio runs listed Python and Node files and named Go and Rust cases with the current user's permissions. Only enable trusted projects.
Studio uses the project's Python environment at `.venv/bin/python` when available. Otherwise it uses Studio's Python.
It disables automatic pytest plugin loading. The combined time limit is 45 seconds.
An unmatched, skipped, timed out or ambiguous case stays unverified. A failed assertion marks that case as failed.

Studio saves approval and the latest result outside the checkout under `$CODEMAP_HOME/map/check-results`.
The storage folder defaults to `~/.codemap-studio`. A plan, case, test file or supported setup change requires a new review.
A changed commit or listed source file invalidates the result. Unlisted dependencies and outside data can still change behaviour.
Studio can check the assertions the agent wrote. Check that the assertions express your rule.

## Read a failed check

Open Plan and select the check count. Studio opens the first failure.
Select **Failed** on another row to inspect it. Select the test name to see the test file.
The panel shows the source line when the runner supplies it. Studio recognises common boolean and small number comparisons.
For comparisons with no clear direction, the panel shows the left and right values.
Studio discards raw runner output. A missing trace means the run did not supply a usable recording.
Run checks again for results saved before this feature.

Python tests record synchronous calls automatically. By default the recorder hides values.
Add `"fields": ["status", "return"]` next to `"checks"` to include these sample values. A change requires approval.
Use [recording helpers](codemap-studio.md#follow-a-local-request-across-languages) for other languages.
Use the exact test name as the request name. Studio provides recorder settings during the test.
Studio saves up to ten small calls per failed case. A partial trace can omit later calls.
Select the plan step to inspect its implementation. A matching type alone cannot prove the business rule.

## Record evidence

Use the project's change record for test output, screenshots, changed files and review findings.
Name each untested rule. Keep a failed case visible until a new run demonstrates the correction.
Local results do not change the plan's independent proof and review status.
