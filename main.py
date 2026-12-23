"""Local, single-user sandbox. No external bookings or email delivery."""
from datetime import date
from pathlib import Path
import os
import sqlite3
from contextlib import contextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import Literal

app = FastAPI(title="Foyer")
ROOMS = [("The Library", 16, 750), ("Garden Room", 32, 1500), ("The Hall", 80, 3600)]


class Brief(BaseModel):
    occasion: str = Field(min_length=1, max_length=80, pattern=r"^[^\r\n]*\S[^\r\n]*$")
    day: date
    guests: int = Field(ge=1, le=10000)
    budget: int = Field(ge=0, le=10000000)


class Decision(BaseModel):
    status: Literal["approved", "declined"]
    draft: str = Field(min_length=1, max_length=2500, pattern=r"\S")


@contextmanager
def storage():
    db = sqlite3.connect(os.getenv("FOYER_DB", "foyer.db"))
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS leads(
                id INTEGER PRIMARY KEY, occasion TEXT, day TEXT, guests INTEGER,
                budget INTEGER, draft TEXT, status TEXT DEFAULT 'pending')""")
            yield db
    finally:
        db.close()


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("index.html"), headers={"Cache-Control":"no-store"})


@app.post("/quote")
def quote(brief: Brief):
    if brief.day < date.today():
        raise HTTPException(422, "Please choose today or a later date.")
    options = []
    for name, capacity, minimum in ROOMS:
        # Simulated calendar: closed Sundays, Garden Room reserved Saturdays.
        if brief.day.weekday() == 6 or (brief.day.weekday() == 5 and name == "Garden Room"):
            continue
        cost = max(minimum, 55 * brief.guests)
        if brief.guests <= capacity and cost <= brief.budget:
            options.append(dict(room=name, estimate=cost))
    intro = f"Thank you for your enquiry about {brief.occasion.strip()} for {brief.guests} guests on {brief.day:%d %B %Y}."
    if options:
        best = options[0]
        message = f"{best['room']} looks like a fit. The estimated spend is £{best['estimate']:,}."
    else:
        message = "I couldn't find a room that fits the date, party size and budget together. Would you be open to a different date or budget?"
    return dict(options=options, message=message,
                draft=f"Hello,\n\n{intro}\n\n{message}\n\nNo space has been reserved.\n\nThe events team")


@app.post("/leads", status_code=201)
def submit(brief: Brief):
    draft = quote(brief)["draft"]
    with storage() as db:
        row = db.execute("INSERT INTO leads(occasion,day,guests,budget,draft) VALUES(?,?,?,?,?)",
                         (brief.occasion, brief.day.isoformat(), brief.guests, brief.budget, draft))
        return {"id": row.lastrowid}


@app.get("/leads")
def queue():
    with storage() as db:
        return [dict(r) for r in db.execute("SELECT * FROM leads ORDER BY id DESC")]


@app.patch("/leads/{lead_id}")
def decide(lead_id: int, decision: Decision):
    with storage() as db:
        result = db.execute("UPDATE leads SET status=?, draft=? WHERE id=? AND status='pending'",
                            (decision.status, decision.draft, lead_id))
        if not result.rowcount:
            raise HTTPException(409, "Missing or already reviewed. Refresh the queue.")
    return {"status": decision.status}


import httpx
from fastapi import Request
from fastapi.responses import JSONResponse


@app.get("/voice-client.js")
def client():
    file = Path(__file__).with_name("voice-client.js")
    if not file.exists():
        raise HTTPException(503, "Run npm ci and npm run build first.")
    return FileResponse(file, media_type="text/javascript")


@app.get("/voice/status")
def status():
    configured = bool(os.getenv("ELEVENLABS_API_KEY") and os.getenv("ELEVENLABS_AGENT_ID"))
    return {"ready": configured and Path(__file__).with_name("voice-client.js").exists()}


@app.post("/voice/session")
async def session(request: Request):
    if request.headers.get("origin") not in {"http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:8011", "http://localhost:8011"}:
        raise HTTPException(403, "Local browser only.")
    key, agent = os.getenv("ELEVENLABS_API_KEY"), os.getenv("ELEVENLABS_AGENT_ID")
    if not key or not agent:
        raise HTTPException(503, "Live voice is not configured.")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                "https://api.elevenlabs.io/v1/convai/conversation/get-signed-url",
                params={"agent_id": agent}, headers={"xi-api-key": key})
            response.raise_for_status()
            url = response.json()["signed_url"]
            if not isinstance(url, str) or not url.startswith("wss://"):
                raise ValueError
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(502, "Voice service unavailable. Use guided mode.") from None
    return JSONResponse({"signedUrl": url}, headers={"Cache-Control": "no-store"})


@app.get("/garden.jpg")
def garden():
    return FileResponse(Path(__file__).with_name("garden.jpg"))
