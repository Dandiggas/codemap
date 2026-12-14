"""Extract bounded evidence from local test reports. Never persist runner output."""

import json
from pathlib import Path
import re

VALUE = r"(true|false|null|None|-?\d{1,9}(?:\.\d{1,6})?)"


def failure(file, text):
    detail = {"reason": "Test failed"}
    # Restrict source links to the approved test. No paths from runner output.
    locations = re.findall(
        r"(?:^|[/\s(])" + re.escape(file) + r":(\d{1,7})\b", text, re.M
    )
    if file.endswith(".go"):
        locations = re.findall(
            r"^\s*" + re.escape(Path(file).name) + r":(\d{1,7}):", text, re.M
        )
    if locations:
        detail["line"] = int(locations[-1])
    for kind in (
        "TypeError",
        "ValueError",
        "KeyError",
        "NameError",
        "ReferenceError",
        "RangeError",
        "IndexError",
        "RuntimeError",
        "ZeroDivisionError",
        "AssertionError",
        "TimeoutError",
        "panic",
    ):
        if re.search(r"\b" + kind + r"\b", text):
            detail["reason"] = kind
            break
    comparisons = [
        r"\bassert " + VALUE + r" (?:is|==) " + VALUE + r"(?=\s|$)",
        r"^\s*" + VALUE + r" !== " + VALUE + r"\s*$",
        r"^\s*left: " + VALUE + r"\s+right: " + VALUE + r"\s*$",
        r"\b(?:want|expected)[: ]+" + VALUE + r"[, ]+got[: ]+" + VALUE + r"(?=\s|$)",
        r"\bgot[: ]+" + VALUE + r"[, ]+(?:want|expected)[: ]+" + VALUE + r"(?=\s|$)",
    ]
    for i, pattern in enumerate(comparisons):
        match = re.search(pattern, text, re.I | re.M)
        if match:
            a, b = (x.lower() for x in match.groups())
            if i == 3:
                a, b = b, a
            detail.update(
                reason="Values differ",
                left=a,
                right=b,
                operands=i == 2 or (i == 0 and "==" in match.group()),
            )
            break
    return detail


def native(file, raw, code, names, details):
    selected = dict.fromkeys(names, "unverified")
    seen = set()
    logs = {}

    def result(name, status):
        if name in selected:
            selected[name] = "unverified" if name in seen else status
            seen.add(name)

    if file.endswith(".go"):
        if code not in (0, 1):
            return selected
        end = None
        for line in raw.splitlines():
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError("Invalid report")
            name = event.get("Test")
            action = event.get("Action")
            if not name:
                end = action
            elif name in selected:
                if action == "output":
                    logs.setdefault(name, []).append(event.get("Output", ""))
                if action in ("pass", "fail", "skip"):
                    result(
                        name,
                        {"pass": "passed", "fail": "failed", "skip": "unverified"}[
                            action
                        ],
                    )
        if end != ("fail" if code else "pass"):
            return dict.fromkeys(names, "unverified")
    else:
        summary = re.findall(
            r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored;",
            raw,
            re.M,
        )
        if (
            code not in (0, 101)
            or len(summary) != 1
            or summary[0][0] != ("FAILED" if code else "ok")
        ):
            return selected
        header = raw.partition("\nfailures:")[0]
        results = re.findall(r"^test (\S+) \.\.\. (ok|FAILED|ignored)\b", header, re.M)
        counts = [
            sum(s == value for _, s in results) for value in ("ok", "FAILED", "ignored")
        ]
        if counts != [int(x) for x in summary[0][1:]]:
            return selected
        for name, status in results:
            result(
                name,
                {"ok": "passed", "FAILED": "failed", "ignored": "unverified"}[status],
            )
        for block in raw.split("---- ")[1:]:
            name, _, body = block.partition(" stdout ----")
            logs[name] = [body]
    if bool(code) != ("failed" in selected.values()):
        return dict.fromkeys(names, "unverified")
    for name, status in selected.items():
        if status == "failed":
            details[name] = failure(file, "".join(logs.get(name, [])))
    return selected
