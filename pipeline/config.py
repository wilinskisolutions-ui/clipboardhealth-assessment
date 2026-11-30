"""Settings. The CRM token is read from the environment and never committed."""
import os

BASE_URL = os.environ.get("CRM_BASE_URL", "https://analyst-assessment-production.up.railway.app")
API_URL = BASE_URL + "/api/v1"
BELLHAVEN_PARENT_NAME = "Bellhaven Senior Living (Parent Account)"
NOTE_PREFIX = "[Bellhaven sync]"

# Demo mode: reads/writes a local copy of the original CRM data instead of the real API.
DEMO = os.environ.get("BELLHAVEN_DEMO") == "1"


def crm_client():
    """The real CRM API, or the local demo copy when BELLHAVEN_DEMO=1."""
    if DEMO:
        from . import demo_crm
        return demo_crm
    from . import crm
    return crm


def crm_token():
    token = os.environ.get("CRM_TOKEN")
    if DEMO and not token:
        return "demo"
    if not token:
        raise SystemExit("Set the CRM_TOKEN environment variable (export CRM_TOKEN=bh_...)")
    return token
