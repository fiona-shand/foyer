"""Local, single-user sandbox. No external bookings or email delivery."""
from datetime import date
import json
from pathlib import Path
import os
import sqlite3
from contextlib import contextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from typing import Literal, Optional

import venue

app = FastAPI(title="Foyer")
VENUE = venue.load()


class Enquiry(BaseModel):
    occasion: str = Field(min_length=1, max_length=80, pattern=r"^[^\r\n]*\S[^\r\n]*$")
    day: date
    guests: int = Field(ge=1, le=10000)
    # No budget means "show me the lowest price".
    budget: Optional[int] = Field(default=None, ge=0, le=10000000)


class Brief(Enquiry):
    budget: int = Field(ge=0, le=10000000)


class Decision(BaseModel):
    status: Literal["approved", "declined"]
    draft: str = Field(min_length=1, max_length=2500, pattern=r"\S")


def database():
    """Each venue keeps its enquiries in its own file."""
    return "foyer.db" if VENUE.slug == venue.DEFAULT else f"foyer-{VENUE.slug}.db"


@contextmanager
def storage():
    db = sqlite3.connect(os.getenv("FOYER_DB") or database())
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
    page = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    config = json.dumps(VENUE.public()).replace("<", "\\u003c")
    return HTMLResponse(page.replace("__VENUE__", config), headers={"Cache-Control": "no-store"})


@app.get("/evals")
def evals():
    page = Path(__file__).with_name("evals.html").read_text(encoding="utf-8")
    results = Path(__file__).parent / "evals" / "results.json"
    data = results.read_text(encoding="utf-8") if results.exists() else "null"
    return HTMLResponse(page.replace("__RESULTS__", data.replace("<", "\\u003c")), headers={"Cache-Control": "no-store"})


@app.get("/background")
def background():
    return FileResponse(venue.FOLDER / VENUE.theme.background, headers={"Cache-Control": "no-cache"})


def closest(brief: Enquiry):
    """Up to three near misses: the same day at a higher price, then nearby dates within budget."""
    def fits(option):
        return brief.budget is None or option["estimate"] <= brief.budget
    found = [option | {"day": brief.day.isoformat()} for option in VENUE.available(brief.day, brief.guests)][:1]
    for gap in range(1, 15):
        for ordinal in (brief.day.toordinal() - gap, brief.day.toordinal() + gap):
            if not VENUE.today().toordinal() <= ordinal <= date.max.toordinal():
                continue
            day = date.fromordinal(ordinal)
            match = next(filter(fits, VENUE.available(day, brief.guests)), None)
            if match:
                found.append(match | {"day": day.isoformat()})
    return found[:3]


@app.post("/quote")
def quote(brief: Enquiry):
    if brief.day < VENUE.today():
        raise HTTPException(422, "Please choose today or a later date.")
    options = [option for option in VENUE.available(brief.day, brief.guests)
               if brief.budget is None or option["estimate"] <= brief.budget]
    alternatives = [] if options else closest(brief)
    intro = (f"Thank you for your enquiry about {brief.occasion.strip()} for {brief.guests} guests "
             f"on {VENUE.write_date(brief.day)}.")
    if options:
        best = options[0]
        service = f", including {VENUE.service_percent}% service" if VENUE.service_percent else ""
        message = f"{best['room']} looks like a fit. The estimated spend is {VENUE.money(best['estimate'])}{service}."
    else:
        message = "I couldn't find a room that fits the date, party size and budget together."
        reason = VENUE.closed_reason(brief.day)
        if reason:
            message += " " + reason
        if alternatives:
            message += " The closest alternatives are " + "; ".join(
                f"{o['room']} on {VENUE.write_date(date.fromisoformat(o['day']), weekday=True)} at {VENUE.money(o['estimate'])}"
                for o in alternatives) + "."
        elif brief.guests > VENUE.largest:
            message += f" Our largest room holds {VENUE.largest} guests."
        message += " Would you be open to a different date or budget?"
    return dict(options=options, alternatives=alternatives, message=message,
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
    configured = bool(os.getenv("ELEVENLABS_API_KEY") and venue.agent_id(VENUE.slug))
    return {"ready": configured and Path(__file__).with_name("voice-client.js").exists()}


@app.post("/voice/session")
async def session(request: Request):
    if request.headers.get("origin") not in {"http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:8011", "http://localhost:8011"}:
        raise HTTPException(403, "Local browser only.")
    key, agent = os.getenv("ELEVENLABS_API_KEY"), venue.agent_id(VENUE.slug)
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
