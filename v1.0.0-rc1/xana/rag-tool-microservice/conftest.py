# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Root conftest — isolates the whole test run from the real, gitignored
.env in this directory (used for local docker-compose runs against IONOS).

pytest always imports the rootdir's conftest.py before collecting any test
package, so this chdir happens before `common_lib` (whose __init__.py
eagerly builds a module-level Settings() singleton) gets imported by any
test module. Doing this inside common_lib/tests/conftest.py instead would be
too late: importing that conftest first imports the `common_lib` package
itself (parent-package import), which already reads the ambient .env.
"""

from __future__ import annotations

import atexit
import os
import tempfile

# The API tests exercise routes, not auth; the hardening tests re-enable it.
os.environ["AUTH_DISABLED"] = "true"
os.environ["PG_CONNECTION_STRING"] = "postgresql://test:test@localhost:5432/test?sslmode=disable"

_original_cwd = os.getcwd()
_tmp_dir = tempfile.TemporaryDirectory()
os.chdir(_tmp_dir.name)


def _restore() -> None:
    os.chdir(_original_cwd)
    _tmp_dir.cleanup()


atexit.register(_restore)
