"""Synapse Nexus agent package.

Importing the package loads ``.env.local``/``.env`` before any submodule reads
the environment. This matters because ``auth.py`` and ``llm_client.py`` capture
their secrets at import time; without this, they would miss the local file.
"""

from . import config as _config  # noqa: F401  (side effect: loads env files)
