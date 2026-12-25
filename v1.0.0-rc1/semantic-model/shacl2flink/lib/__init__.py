#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#


# Remote JSON-LD contexts: the NGSI-LD core context from the repository, never from uri.etsi.org (#1420).
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_CONTEXTS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), _os.pardir, _os.pardir, 'contexts')
if _CONTEXTS not in _sys.path:
    _sys.path.insert(0, _CONTEXTS)
try:
    import vendored_contexts  # noqa: E402
except ImportError:  # a copy outside the repository (SemForge imports lib.query_check): it installs its own
    vendored_contexts = None
if vendored_contexts is not None:
    vendored_contexts.install()
