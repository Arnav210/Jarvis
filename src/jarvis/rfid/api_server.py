"""Minimal authenticated HTTP API for a remote RFID reader."""

from __future__ import annotations

import hmac
import os

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from jarvis.rfid import tag_store


app = FastAPI(
    title="Jarvis RFID API",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


class RfidScanRequest(BaseModel):
    tag_uid: str
    occurred_at: str | None = None
    event_id: str | None = None
    room_id: int | None = None
    device_id: str | None = None


def require_api_key(x_api_key: str | None) -> None:
    expected = os.environ.get("JARVIS_RFID_API_KEY", "").strip()
    if not expected:
        raise HTTPException(503, "RFID API key is not configured on Jarvis")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(401, "Invalid or missing X-API-Key")


@app.post("/api/rfid/scan")
def post_rfid_scan(scan: RfidScanRequest, x_api_key: str | None = Header(default=None)):
    require_api_key(x_api_key)
    try:
        return tag_store.record_tap(
            scan.tag_uid,
            occurred_at=scan.occurred_at,
            event_id=scan.event_id,
            room_id=scan.room_id,
            device_id=scan.device_id,
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.get("/api/rfid/status")
def get_rfid_status(x_api_key: str | None = Header(default=None)):
    require_api_key(x_api_key)
    return tag_store.get_status()
