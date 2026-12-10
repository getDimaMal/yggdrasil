"""Preserved pipeline verification entry point for the auditor domain."""
import json
from auditor import verify_research


if __name__ == "__main__":
    print(json.dumps(verify_research(), sort_keys=True))
