"""Pytest configuration for Vela test suite."""

import os
import sys

# Ensure VELA_JWT_SECRET is set for auth tests
os.environ.setdefault("VELA_JWT_SECRET", "test-secret-for-ci")
# Disable auth by default in tests
os.environ.setdefault("VELA_AUTH_ENABLED", "0")
