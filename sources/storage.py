"""Local state paths and atomic writes shared by the CLI and the server."""
import json
import os
import tempfile
from pathlib import Path

def root(env=os.environ):
    return Path(env.get("CODEMAP_HOME", os.path.expanduser("~/.codemap-studio")))

def _atomic_write(path, data):
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

def _slug(s):
    """Filesystem-safe id: no separators, no dots, so no path tricks."""
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(s))[:120]
