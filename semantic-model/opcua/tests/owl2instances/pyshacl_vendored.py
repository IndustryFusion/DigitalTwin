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
"""pyshacl's command line with the vendored NGSI-LD contexts (#1420): the pyshacl command is a process of its own, in
which nothing else installs the loader, so the JSON-LD data graph's core context would be fetched from uri.etsi.org."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, os.pardir,
                                'contexts'))
import vendored_contexts  # noqa: E402
from pyshacl.cli import main  # noqa: E402

vendored_contexts.install()
sys.exit(main())
