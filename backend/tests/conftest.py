"""Pytest environment setup ensuring isolated DEV_MODE test database."""

from __future__ import annotations

import os
import tempfile

# Set test environment defaults before app.main / app.core.config imports
os.environ.setdefault("DEV_MODE", "true")
os.environ.setdefault("ENABLE_DEMO_MODE", "true")
os.environ.setdefault("MEDPULSE_SECRET_KEY", "test-only-ephemeral-secret-key-32bytes!")
_TEST_DB_DIR = tempfile.mkdtemp(prefix="medpulse_pytest_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_DIR}/default_test.db"
