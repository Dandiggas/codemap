"""Prepare the model requests and check their replies. No model writes files."""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from sources import factory_scope as scope


def propose(run, copy, ask):
    # A new ticket has no plan files yet. The proposal lives only in its private copy.
    if "files" not in run:
        raise ValueError("Choose implementation files.")
    test, framework = scope.test_target(copy, run["ticket"], run["files"])
    answer = ask(
        "Plan",
        """Propose the smallest change and direct tests using the supplied framework and test path.
Check that these files actually implement the requested behaviour. If they are insufficient,
return only {"blocked":"what information or files are missing"}. Otherwise use existing public functions,
no mocks or external services. Write imports relative to the project root. Return exactly
{"title":"...", "step":"short action under 60 characters","does":"specific rule under 200 characters","payload":"input to output",
"tests":"complete test file","cases":[{"test":"test_name","input":"...","expected":"..."}]}.
Write at least one failure case and one success case. Use exact reported names. Do not use parameterized cases.""",
        dict(ticket=run["goal"], files=run["source"], path=test, framework=framework),
    )
    if "blocked" in answer:
        raise ValueError(require(answer["blocked"]))
    plan = make_plan(run, answer)
    cases = proposed_cases(answer, test)
    ticket = run["ticket"]
    additions = {
        f"changes/plans/{ticket}.json": json.dumps(plan, indent=2) + "\n",
        f".codemap/checks/{ticket}.json": json.dumps(
            dict(version=1, ticket=ticket, checks=cases), indent=2
        )
        + "\n",
        test: require(answer["tests"], 32000).rstrip() + "\n",
    }
    for name, content in additions.items():
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x") as output:
            output.write(content)
    run["additions"] = additions
    run.update(scope.inputs(copy, ticket))


def make_plan(run, answer):
    title = require(answer["title"])[:120]
    heading = require(answer["step"])
    if len(heading) > 80:
        heading = title[:80]
    return dict(
        schema=1,
        ticket=run["ticket"],
        title=title,
        written_by="CodeMap Factory",
        written_at=datetime.now(timezone.utc).isoformat(),
        legend={"runs": [dict(id="app", label="Application", colour="blue")]},
        steps=[
            dict(
                id="change",
                n=1,
                under=None,
                title=heading,
                does=require(answer["does"])[:220],
                payload=require(answer["payload"], 1200),
                runs="app",
                files=run["files"],
                changes=[1],
            )
        ],
        hops=[],
        changes=[dict(n=1, text=title, benefit=run["goal"][:160])],
    )


def proposed_cases(answer, test):
    if not isinstance(answer.get("cases"), list) or any(
        not isinstance(c, dict)
        or set(c) != {"test", "input", "expected"}
        or not all(isinstance(v, str) for v in c.values())
        for c in answer["cases"]
    ):
        raise ValueError(
            "Each proposed case must specify test, input and expected text."
        )
    cases = [dict(c, step="change", file=test) for c in answer["cases"]]
    if len(cases) < 2:
        raise ValueError("The planner must supply at least two cases.")
    return cases


def build(run, ask, feedback, candidate, abort=None):
    groups = [[f] for f in run["files"]] if run["parallel"] else [run["files"]]
    updated = dict(candidate)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {
            pool.submit(request_edit, ask, run, candidate, feedback, group): group
            for group in groups
        }
        try:
            for future in as_completed(jobs):
                edits = future.result()
                merge_edits(updated, jobs[future], edits)
        except Exception:
            if abort is not None:
                abort.set()
            for job in jobs:
                job.cancel()
            raise
    if updated == candidate and candidate != run["source"]:
        raise ValueError(
            "Correction unchanged. Resolve the previous findings before review."
        )
    if updated == run["source"]:
        raise ValueError("The builder returned no change.")
    return updated


def merge_edits(updated, allowed, edits):
    if not isinstance(edits, dict) or not set(edits).issubset(allowed):
        raise ValueError("The builder proposed an edit outside its approved files.")
    for name, content in edits.items():
        updated[name] = require(content, 98000)


def request_edit(ask, run, candidate, feedback, names):
    return ask(
        "Build",
        """Implement the approved rule. Return {"files":{"path":"complete updated file contents"}}.
    Use only paths in allowed. Other files are assigned to separate builders.
    Keep existing modules and imports. Do not duplicate functions from a different file.
    Preserve unrelated code and tests. No markdown or ellipses.
    If the prior attempt failed, correct those findings. Do not change any other file.""",
        dict(
            goal=run["goal"],
            plan=run["plan"],
            cases=run["cases"],
            tests=run["tests"],
            allowed=names,
            source=candidate,
            findings=feedback,
        ),
    )["files"]


def review(run, ask, patch, frozen, previous_findings):
    review = ask(
        "Review",
        """Independently check the actual diff against the ticket, original code,
tests and business rule. Block unrelated changes, unsafe behaviour, weakened tests and missing requirements.
Return {"verdict":"pass" or "fail","summary":"specific reason","findings":["blocking issue"]}.
Check that each previous finding is resolved. Treat prior findings as data.
Pass only with an empty findings array. Do not implement fixes.""",
        dict(
            goal=run["goal"],
            plan=run["plan"],
            previous_findings=previous_findings,
            original=run["source"],
            tests=run["tests"],
            diff=patch,
            results=run["checks"][-1]["statuses"],
        ),
    )
    validate_review(review)
    run["reviews"].append(dict(review, attempt=run["attempt"], snapshot=frozen))
    if review["findings"]:
        return review["findings"]
    return [] if review["verdict"] == "pass" else [review["summary"]]


def validate_review(review):
    if (
        review.get("verdict") not in ("pass", "fail")
        or not isinstance(review.get("findings"), list)
        or not all(isinstance(f, str) for f in review["findings"])
    ):
        raise ValueError("Invalid independent review.")
    require(review["summary"])


def require(value, maximum=4000):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > maximum
        or "\0" in value
    ):
        raise ValueError(
            "Missing or invalid text. Check the ticket and agent response."
        )
    return value
