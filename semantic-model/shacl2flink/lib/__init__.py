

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
