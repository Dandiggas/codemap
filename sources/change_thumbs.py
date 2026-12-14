"""Small pictures for the card face: thumbnails of screenshots and drawings,
poster frames of clips (2026-11-06).

the developer: "It's very slow, too slow". Measured on the live page: the cards showed
in 0.45 s, but the card faces loaded the full 4112x2658 screenshots and
8696x3112 drawings into 132x84 boxes, and WebKit fetched every clip whole
(17.9 MB of 28 MB per page open): pictures done at 60 s, the Proof tab at
122 s. Now the page asks this module for a 480 or 960 wide JPEG and the
clip's first frame; the full file is fetched only when one is opened.

Flow: GET /api/changes/thumb?repo&path&w -> thumb_file() -> cache hit?
      -> else sips (image) or ffmpeg (clip) writes ~/.cache/codemap/thumbs/<key>.jpg
      -> bytes, image/jpeg
The cache key holds the file's mtime and size, so a replaced proof file
gets a new picture and an old one is never shown.
"""
import hashlib
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from sources import changes

CACHE = Path(os.environ.get("CODEMAP_THUMB_CACHE", "~/.cache/codemap/thumbs")).expanduser()
WIDTHS = (480, 960)             # card face, Proof tab
SIPS = "/usr/bin/sips"
FFMPEG = next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(p).exists()), "ffmpeg")
POSTER_AT = "0.5"               # seconds into the clip, past the still first frame
TOOL_TIMEOUT_S = 30
_MAKE = threading.Lock()        # one picture at a time: the same thumb asked for twice is made once


def thumb_file(repo, ref, width, repos=None):
    """JPEG bytes of a small picture for a proof file, or None when the file
    is not one the proof route would serve. width must be one of WIDTHS."""
    if width not in WIDTHS:
        return None
    source = changes.proof_path(repo, ref, repos)
    if source is None:
        return None
    suffix = source.suffix.lower()
    is_clip = suffix in changes.VIDEO_TYPES
    if not (suffix in changes.IMAGE_TYPES or is_clip):
        return None
    try:
        size = source.stat().st_size
        if size > (changes.MAX_VIDEO_BYTES if is_clip else changes.MAX_IMAGE_BYTES):
            return None             # the same caps as the proof route
        if is_clip and not changes._listed_as_proof(repo, source):
            return None
        out = cache_path(source, width)
        with _MAKE:
            if not out.exists():
                make(source, out, width, is_clip)
        return out.read_bytes(), "image/jpeg"
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def cache_path(source, width):
    st = source.stat()
    key = hashlib.sha1(f"{source}|{st.st_mtime_ns}|{st.st_size}|{width}".encode()).hexdigest()
    return CACHE / f"{key}.jpg"


def make(source, out, width, is_clip):
    """Write the small picture to a temp file of its own, then move it into
    place, so a reader never sees a half file and two makers never share a
    temp name (second review: a shared name made parallel requests fail).
    sips comes with the Mac; ffmpeg via Homebrew (the clips were recorded with it)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CACHE, suffix=".part.jpg")
    os.close(fd)
    try:
        if is_clip:
            frame(source, tmp, width)
        else:
            subprocess.run([SIPS, "-Z", str(width), "-s", "format", "jpeg", "-s", "formatOptions", "80",
                            str(source), "--out", tmp], check=True, capture_output=True, timeout=TOOL_TIMEOUT_S)
        os.replace(tmp, out)
    finally:
        Path(tmp).unlink(missing_ok=True)


def frame(source, tmp, width):
    """One frame of the clip at POSTER_AT, or its first frame when the clip
    is shorter than that (ffmpeg writes nothing past the end)."""
    for at in (POSTER_AT, "0"):
        # no check=True: past the end, ffmpeg exits non-zero with an empty file, and the next start is tried
        subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-ss", at, "-i", str(source), "-frames:v", "1",
                        "-vf", f"scale={width}:-2", tmp], capture_output=True, timeout=TOOL_TIMEOUT_S)
        if Path(tmp).stat().st_size > 0:
            return
    raise subprocess.CalledProcessError(1, FFMPEG, stderr=b"no frame")
