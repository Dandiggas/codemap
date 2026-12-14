"""Optional local call recorder for joining Python to another language."""

import json
import os
import time


def start(request, span, parent, file, name, inputs):
    target = os.getenv("CODEMAP_TRACE_FILE")
    if not target:
        return lambda result: result
    fields = os.getenv("CODEMAP_FIELDS", "").split(",")

    def select(value, depth=0):
        if depth >= 5:
            return "[depth limit]"
        if type(value) is dict:
            return {k: select(v, depth + 1) for k, v in value.items() if k in fields}
        if type(value) in (list, tuple):
            return [select(v, depth + 1) for v in value[:8]]
        if type(value) is str:
            return value[:256]
        if value is None or type(value) in (int, float, bool):
            return value
        return "[hidden]"

    def send(**event):
        try:
            line = json.dumps(dict(event, request=request, span=span), allow_nan=False)
            if len(line) < 16384:
                with open(target, "a") as stream:
                    stream.write(line + "\n")
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            pass

    send(
        parent=parent,
        file=file,
        name=name,
        input=select(inputs),
    )
    began = time.monotonic()

    def finish(result):
        send(
            result=select(result) if "return" in fields else None,
            ms=(time.monotonic() - began) * 1000,
        )
        return result

    return finish
