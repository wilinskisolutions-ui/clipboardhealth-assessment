"""Settings. The CRM token is read from the environment and never committed."""
import os

BASE_URL = os.environ.get("CRM_BASE_URL", "https://analyst-assessment-production.up.railway.app")
API_URL = BASE_URL + "/api/v1"
BELLHAVEN_PARENT_NAME = "Bellhaven Senior Living (Parent Account)"
NOTE_PREFIX = "[Bellhaven sync]"


def crm_token():
    token = os.environ.get("CRM_TOKEN")
    if not token:
        raise SystemExit("Set the CRM_TOKEN environment variable (export CRM_TOKEN=bh_...)")
    return token
