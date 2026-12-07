"""Pytest environment setup ensuring isolated DEV_MODE test database."""

from __future__ import annotations

import os

# Set test environment defaults before app.main / app.core.config imports
os.environ.setdefault("DEV_MODE", "true")
os.environ.setdefault("ENABLE_DEMO_MODE", "true")
os.environ.setdefault("MEDPULSE_SECRET_KEY", "test-only-ephemeral-secret-key-32bytes!")
