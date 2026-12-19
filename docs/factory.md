# Run a ticket in CodeMap

Factory works on a private copy. It prepares a patch and a pull request draft for your review.
Your original folder stays unchanged. Publishing, merging and deployment remain manual.

## Start with the example

Install the Studio requirements from the [README](../README.md).
Use a signed-in Claude CLI with Sonnet, Opus, safe mode and the option to disable tools.
Start Docker. Build the local test image from the Studio folder. Rebuild it after updating Studio.

```sh
docker build -f scripts/factory.Dockerfile -t codemap-checks:local .
.venv/bin/python scripts/studio.py --repo sources/orders_lab --factory sources/orders_lab
```

Open [the sample](http://127.0.0.1:18376/map?project=orders_lab&plan=ORD-1).
Select **Factory**, then **Inspect plan**. Review the file list and each test. Select **Approve and build**.
Inspect the patch and the independent review. Select **Prepare local draft**. Save the patch, draft and evidence.
Check the patch in a clean copy with `git apply --check ORD-1.patch`.

**Simulate build** plays an animation. It does not start agents or run tests.

## Use your project

Supply the same trusted folder to `--repo` and `--factory`. Repeat both for each working copy you want to enable.
Use a separate Studio storage folder outside the project. The default is `~/.codemap-studio`.
The existing **Run checks** button requires its own `--allow-tests` permission. It runs local code with your account.
Factory checks run in Docker with networking disabled. The default image includes Python, Rust, Go and Node for JavaScript and TypeScript.
For extra project dependencies, prepare a compatible local image with the required tools and offline dependencies.
The standard runner uses the existing named checks. It also looks for Python test files across the copied project, including the root.
It runs the language test command for Go, Rust or Node when a plan includes those cases.
A missing tool, skipped named check, unreadable result or failed suite prevents a draft.

Select **New run** to change tickets. Enter a ticket ID, the expected behaviour and a comma-separated list of existing files in one language.
**Generate plan** sends the rule and named source to Claude. Inspect the proposed tests before approval.
For a [prepared plan](codemap-checks.md), link each changed step to cases and individual implementation files.
The builder can replace only the approved source files. It cannot rename, add or remove implementation files.
Parallel mode assigns one file to each builder, with up to three builders at once. All builders see the same starting code.
CodeMap combines the edits and checks the combined result before review.

## What each run does

1. CodeMap copies supported project files into its private run folder. It skips hidden folders except approved CodeMap inputs, dependency folders and build output.
   Inspect the excluded paths. A folder entry covers its contents. CodeMap keeps modules such as password_reset.py for offline imports.
   CodeMap blocks sensitive names as model targets and named tests. Check the selected files yourself for private data.
2. You approve the plan and tests for that copy. Changes to project inputs require a new proposal.
   CodeMap identifies the local image and runs existing project tests without the named test files before it starts a builder.
   A setup failure or existing failure stops the run. Inspect the local evidence for details.
3. Claude Sonnet receives the approved plan, source, tests and any correction request. It returns proposed file contents without shell or file tools.
4. CodeMap mounts the copy read-only in a temporary container. It records the outcome for each named check.
5. A fresh Claude Opus run reviews the ticket, original source, patch and results. It has no editing tools.
6. Failed assertions or review findings allow one correction. Unchanged corrections stop the run. A second reviewer sees earlier findings. A second failure blocks the draft. Cancel stops a local run.
7. CodeMap applies the patch to a fresh copy of the working files, including local edits. The result must match the tested copy.
   The draft names the original file hashes and test image. A Git reference alone cannot reproduce uncommitted edits.
8. Review the final patch. Save evidence from **Run history and evidence**. A new run preserves earlier records on disk.

The default limits are 12 target files, 5,000 copied files, 4 MiB per copied file and 64 MiB total.
Agent requests also have text limits. Each agent call has a 150-second limit. Each container has a 120-second limit.
Review the selected source and tests for private data before sharing them with Claude.
Usage estimates come from Claude. They are per call and can differ from your bill.
Run folders and exported evidence can include source, test output and review text. Keep them private.
The last ten runs appear in the panel. Studio marks an interrupted run after a restart and requires a fresh proposal.
Factory never treats a proposal as evidence that the original project passed its tests.
