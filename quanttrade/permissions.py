"""Provider authorization evidence. A reachable endpoint is not a data license."""
import json
from pathlib import Path

SCOPE = "automated_download_and_local_research_storage"


def check(document, provider, local_only=False):
    if (not isinstance(document, dict) or set(document) != {"provider", "scope", "basis", "evidence"}
            or document["provider"] != provider or document["scope"] not in ({SCOPE, "local_research_storage"} if local_only else {SCOPE})
            or not isinstance(document["basis"], str) or len(document["basis"].strip()) < 20
            or not isinstance(document["evidence"], str) or not document["evidence"].strip()):
        raise ValueError(f"{provider}: authorization must document provider, the applicable local-storage/download scope, a substantive basis, and a permission document URL/path; do not assert permission you do not have")
    return document


def authorize(root, provider, local_only=False):
    filename = {"Cboe": "cboe.json", "Yahoo Finance": "yahoo.json"}.get(provider)
    if filename is None:
        raise ValueError(f"unsupported automatic provider: {provider}")
    path = Path(root) / "authorizations" / filename
    if not path.exists():
        scope = "local research storage/use" if local_only else "automated download and normalized local research storage"
        raise ValueError(f"{provider}: permission for {scope} is not documented. See docs/SOURCES.md; retain actual permission evidence in {path}, or import data you are authorized to use")
    return check(json.loads(path.read_text(encoding="utf-8")), provider, local_only=local_only)


def research_authorization(root, metadata):
    if "authorization" in metadata:
        return check(metadata["authorization"], metadata["provider"], local_only=True)
    provider = metadata.get("provider", "")
    if provider.startswith("Yahoo"):
        provider = "Yahoo Finance"
    return authorize(root, provider, local_only=True)
