"""Compatibility entry point for registered offline reconstruction."""

from features.auditor.tests.readiness_cli import main
from features.auditor.tests.readiness_cli import registered_profile as registered_profile
from features.auditor.tests.readiness_cli import verify_profile as verify_profile

if __name__ == "__main__":
    main()
