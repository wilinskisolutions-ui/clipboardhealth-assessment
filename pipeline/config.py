"""Settings. The CRM token is read from the environment and never committed."""
import os

BASE_URL = os.environ.get("CRM_BASE_URL", "https://analyst-assessment-production.up.railway.app")
API_URL = BASE_URL + "/api/v1"
BELLHAVEN_PARENT_NAME = "Bellhaven Senior Living (Parent Account)"
NOTE_PREFIX = "[Bellhaven sync]"


def crm_token():
    """CRM bearer token. Also accepts the README line pasted whole into the secret.

    `export CRM_TOKEN=bh_...` is what the docs show. A secret field stores that
    text literally, and the API then rejects it as an unknown token.
    """
    token = (os.environ.get("CRM_TOKEN") or "").strip()
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
        token = token[1:-1].strip()
    if token[:7].lower() == "export ":
        token = token.split(None, 1)[1].strip()
    if token[:7].lower() == "bearer ":
        token = token.split(None, 1)[1].strip()
    if token.startswith("CRM_TOKEN=") or token.startswith("crm_token="):
        token = token.split("=", 1)[1].strip()
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
            token = token[1:-1].strip()
    if not token:
        raise SystemExit("Set the CRM_TOKEN environment variable (export CRM_TOKEN=bh_...)")
    return token
