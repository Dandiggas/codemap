# Run a ticket in CodeMap

Factory works on a private copy. It prepares a patch and a pull request draft for your review.
Your original folder stays unchanged. Publishing, merging and deployment remain manual.

## Software Factory architecture

![A request passes through planning, approval, offline tests, independent review and a local draft. One correction can return to the builder.](factory.excalidraw.png)

[Open the editable Excalidraw drawing](factory.excalidraw) or [view the full image](factory.excalidraw.png).

The [Factory panel](../static/map-factory.js) sends your request to the [local service](../server.py) at `/api/map/factory`.
[Run control](../sources/factory.py) saves each run and permits one active run per project folder.
The [worker](../sources/factory_work.py) checks for changes to the original files and the private copy.

The [agents](../sources/factory_agents.py) return proposed changes and findings as text.
The [runner](../sources/factory_runner.py) calls Claude without file or shell tools and runs tests in Docker without network access.
The [patch check](../sources/factory_patch.py) confirms that a fresh copy matches the tested result.

## Describe a change

Choose a project in Studio. Open **Factory**. Select **New run** if a previous run appears.
Type what should change. For example, try “Only ship paid orders. Hold orders with no payment status.”
Select **Generate plan**. CodeMap assigns a local ID and proposes files to create or edit.
It does not create a Linear issue.

Check the file names, the reason for each selection and the proposed tests.
Use **Edit request** to clarify the rule. Select **Approve and build** when the plan is right.
Review the result before you prepare a local draft.

Only projects you enable for Factory support this flow.
Planning sends the request, eligible file names and code names to Claude.
Claude receives the selected source files to write the plan before you approve the build.
Use a project that you can share. Keep private data out of the request and source.

The planner searches the private copy. It skips unsupported files and files too large for one request.
It ranks files by words in your request. On large projects it sends a limited list of names.
The proposal shows when the planner saw only part of that list.
If the match is unclear, add the screen name, action or expected result.

## Start from an empty folder

Enable an empty project folder in Studio. Leave both fields under **Advanced** blank.
Try “Build a discount calculator that opens in my browser and shows the saving and final price in pounds.”
Review each **Create** or **Edit** path. Factory creates new folders for approved paths during the build.
Check any required packages. Factory lists proposed packages and runs tests offline without installing them.

Select **Approve and build**. After review, select **Prepare local draft** and **Download files (.zip)**.
The ZIP contains the approved source files, including any selected existing files.
Extract the files into a new folder. Open **index.html** for a standalone browser app.
Use the patch for changes that also need the original project, plan or tests.

Browser apps can pair JavaScript with HTML and CSS. Factory tests the JavaScript logic in Node.
Check the screen and controls in a browser. Go and Rust still need project setup files.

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

Open **Advanced** to supply a ticket ID or list new and existing files.
Separate file names with commas. Use one language per request.
Supplying files skips the automatic search. A ticket ID alone still runs the search.
For a [prepared plan](codemap-checks.md), link each changed step to cases and individual implementation files.
The builder can create or edit only the approved source files. Factory blocks renames and removals.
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
