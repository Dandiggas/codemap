"""Check a portable patch against the actual working files, including local edits."""

import base64
import hashlib
import io
import zipfile
import os
from pathlib import Path
import subprocess
import tempfile

from sources import map_store
from sources.factory_snapshot import freeze


def bundle(copy, run):
    """Only the approved implementation files, never other project contents."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in run["files"]:
            archive.writestr(name, map_store.read_in_checkout(copy, name, 4 * 1024**2))
    if freeze(copy, private=True) != run["snapshot"]:
        raise ValueError("The reviewed files changed.")
    return base64.b64encode(data.getvalue()).decode("ascii")


def replay(repo, base, patch, expected):
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary).resolve()
        if freeze(repo, folder) != base:
            raise ValueError("Working files changed before patch verification.")
        # Keep Git away from the user's index, parent repositories and global settings.
        env = {
            "PATH": os.environ["PATH"],
            "GIT_CEILING_DIRECTORIES": str(folder.parent),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        try:
            result = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", "-"],
                cwd=folder,
                env=env,
                input=patch.encode(),
                capture_output=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError(
                "Cannot verify this patch. Check the Git installation."
            ) from error
        if result.returncode:
            raise ValueError("The patch does not apply to the original working files.")
        if freeze(folder, private=True) != expected:
            raise ValueError("The applied patch differs from the tested copy.")


def draft(run):
    if not run.get("replayed"):
        raise ValueError("Prepare a new run to verify the patch.")
    lines = [
        f"# {run['ticket']} · {run['plan']['title']}",
        f"\n{run['goal']}\n",
        "The patch uses working files, including any local edits.",
        f"Git reference only • {run['head'] or 'no commit'}",
        f"Working copy fingerprint • {run['base']}",
        "\nOriginal files (SHA-256)\n",
    ]
    if not run["source"]:
        lines[-1] = "This build starts from new files."
    lines.extend(f"- Create {name}" for name in run.get("create", []))
    lines.extend(f"- Requires {dep}" for dep in run.get("dependencies", []))
    for name, text in run["source"].items():
        fingerprint = hashlib.sha256(text.encode()).hexdigest()
        lines.append(f"- {name} • {fingerprint}")
    lines.extend(
        [
            "",
            f"{len(run['cases'])} approved checks passed. "
            + run["reviews"][-1]["summary"],
            "",
            "The applied patch matched the tested copy.",
            "Test image • " + run["baseline"]["image"],
            "Reviewed snapshot • " + run["snapshot"],
        ]
    )
    if len(run["reviews"]) > 1:
        prior = run["reviews"][0]
        lines.extend(["", "Earlier review", prior["summary"], *prior["findings"]])
    return "\n".join(lines)
