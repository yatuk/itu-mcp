"""Shared pytest setup.

Some tests build a client without passing credentials. They used to pass only
because a developer ``.env`` in a parent directory was picked up; parent
directories are no longer searched, so placeholder values are supplied here.
CI and the unittest runner already pass the same placeholders.
"""

from __future__ import annotations

import os

os.environ.setdefault("NINOVA_USERNAME", "dummy")
os.environ.setdefault("NINOVA_PASSWORD", "dummy")
# Tests that drop the placeholders must never read the developer's real OS
# keychain. The keychain tests inject a fake ``keyring`` module instead.
os.environ["NINOVA_KEYRING"] = "0"
# Most tests reach tools from every group through the real server; the local
# default (only the everyday groups) is tested in test_toolsets.py with an
# explicit environment.
os.environ.setdefault("NINOVA_TOOLSETS", "all")
