import os
import secrets

from fastapi import Header, HTTPException


def require_service_token(x_ai_service_token: str = Header(default="")):
    """Allow only callers that hold the shared token (the Express backend).

    Fails closed: if AI_SERVICE_TOKEN isn't set, every request is refused.
    """
    expected = os.getenv("AI_SERVICE_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Service token not configured")
    if not secrets.compare_digest(x_ai_service_token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid service token")
