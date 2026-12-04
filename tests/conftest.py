"""Shared test environment.

Nexus refuses to create the demonstration operator accounts unless
``NEXUS_DEMO_SEED=true`` is set explicitly, which is the correct production
default. The suite exercises those accounts, so it opts in here once for every
test module (in-process and in the subprocess-based live stack, which inherits
``os.environ``).
"""
from __future__ import annotations

import os

os.environ.setdefault("NEXUS_DEMO_SEED", "true")
os.environ.setdefault("NEXUS_ENV", "test")
os.environ.setdefault("NEXUS_COUNCIL_ENABLED", "false")
# The live default is strict Synapse reads. The suite exercises the direct
# adapter path deliberately, so it opts into the diagnostic mode here.
os.environ.setdefault("NEXUS_INVESTIGATION_MODE", "diagnostic_direct")
os.environ.setdefault("NEXUS_RATE_LIMIT_PER_MINUTE", "0")

# A deterministic signing secret keeps tests independent of .env.local while
# still exercising the real HMAC code paths.
os.environ.setdefault("SYNAPSE_JWT_SECRET", "test-jwt-secret-not-for-deployment")
os.environ.setdefault("SYNAPSE_APPROVAL_SECRET", "test-approval-secret-not-for-deployment")
