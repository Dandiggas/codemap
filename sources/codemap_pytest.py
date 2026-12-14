"""Loaded only in the approved project's pytest process."""

import os
from pathlib import Path
import pytest
from map_capture import capture


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    with capture(Path.cwd(), item.name, fields=os.environ["CODEMAP_FIELDS"].split(",")):
        yield
