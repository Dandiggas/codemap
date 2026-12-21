"""Prepare portable evidence for a proposed patch. Never mark the user's tree as tested."""

from datetime import datetime, timezone

from sources import changes, map_checks


def write_record(repo, root, run, candidate):
    day = datetime.now(timezone.utc).date().isoformat()
    files = [
        dict(
            path=name,
            change="modified" if name in run["source"] else "added",
            reason="Implement the approved rule.",
        )
        for name in candidate
        if candidate[name] != run["source"].get(name)
    ]
    files.extend(
        dict(path=name, change="added", reason="Record the plan, cases or test code.")
        for name in run["additions"]
    )
    proof = dict(
        evidence_rule="All listed checks passed on the reviewed private copy.",
        items=[
            dict(
                kind="test_run",
                ref=run["ticket"] + "-evidence.json",
                note="Approved cases, test results, changes and independent review.",
            )
        ],
    )
    record = dict(
        schema_version=1,
        project=repo.name,
        ticket=run["ticket"],
        date=day,
        title=run["plan"]["title"],
        status="amber",
        review_state="waiting",
        author="CodeMap Factory",
        files=files,
        proof=proof,
        story={
            "as": "a developer",
            "i_can_now": run["goal"][:160],
            "so_that": "I can check the proposed change before applying it.",
        },
        review=dict(reviewer="Claude Opus", verdict="pass", findings=[]),
        questions=dict(
            does_it_work=dict(
                answer="partly", detail="Approved checks passed on the private copy."
            ),
            follow_as_arrows=dict(
                answer="yes",
                detail="Ticket → plan → builder → checks → reviewer → draft.",
            ),
            tested_end_to_end=dict(
                answer="partly", detail="No deployment or live service checks."
            ),
            change_in_a_month=dict(
                answer="partly", detail="Read the attached cases and reviewed patch."
            ),
        ),
        needs_your_eyes=dict(
            flag=True,
            reasons=[
                dict(
                    category="central_files",
                    detail="Review the patch before applying it to the project.",
                )
            ],
        ),
        risks=["Local proposal. Recheck after applying the patch."],
    )
    errors = changes.validate(record, changes.load_schema())
    if errors:
        raise ValueError(errors[0])
    name = day + "-" + run["ticket"] + ".json"
    map_checks.save(root / run["id"] / "changes" / name, record)
    run.update(record=record, record_name=name)
