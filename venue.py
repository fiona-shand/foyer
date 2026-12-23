"""Everything that differs between customers lives in venues/<slug>.json. This file checks and loads it."""
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

FOLDER = Path(__file__).with_name("venues")
AGENTS = Path(__file__).with_name("agents.local.json")
DEFAULT = "linden-house"
SYMBOLS = {"GBP": "£", "USD": "$", "EUR": "€"}
CURRENCY_NAMES = {"GBP": "pounds", "USD": "dollars", "EUR": "euros"}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Weekday = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # A misspelled setting is an error, not a silent default.


class Concierge(Strict):
    name: str = Field(min_length=1, max_length=30)
    greeting: str = Field(min_length=1, max_length=600)
    tone: str = Field(min_length=1, max_length=600)
    voice_id: Optional[str] = None


class Room(Strict):
    name: str = Field(min_length=1, max_length=60)
    capacity: int = Field(ge=1)
    minimum: int = Field(ge=0)
    closed_days: List[Weekday] = []


class Sample(Strict):
    occasion: str
    guests: int = Field(ge=1)
    budget: int = Field(ge=0)


class Theme(Strict):
    background: str
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    ink: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("background")
    @classmethod
    def in_folder(cls, value):
        if Path(value).name != value or not (FOLDER / value).is_file():
            raise ValueError(f"put {value} in the venues folder")
        return value


class Venue(Strict):
    slug: str
    name: str = Field(min_length=1, max_length=60)
    tagline: str = Field(max_length=120)
    city: str
    timezone: str
    locale: Literal["en-GB", "en-US", "en-IE", "en-AU"]
    currency: Literal["GBP", "USD", "EUR"]
    concierge: Concierge
    price_per_guest: int = Field(ge=0)
    service_percent: int = Field(default=0, ge=0, le=100)
    notice_days: int = Field(default=0, ge=0, le=365)
    closed_days: List[Weekday] = []
    closed_dates: List[str] = []
    rooms: List[Room] = Field(min_length=1)
    sample: Sample
    theme: Theme

    @field_validator("timezone")
    @classmethod
    def real_timezone(cls, value):
        try:
            ZoneInfo(value)
        except Exception:
            raise ValueError(f"{value} is not a timezone. Use a name such as Europe/London") from None
        return value

    @field_validator("closed_dates")
    @classmethod
    def month_and_day(cls, values):
        for value in values:
            if not re.fullmatch(r"\d\d-\d\d", value):
                raise ValueError(f"write {value} as MM-DD")
            date.fromisoformat(f"2024-{value}")
        return values

    def today(self):
        """Today's date at the venue, wherever the server is."""
        return datetime.now(ZoneInfo(self.timezone)).date()

    @property
    def largest(self):
        return max(room.capacity for room in self.rooms)

    def money(self, amount):
        return f"{SYMBOLS[self.currency]}{amount:,}"

    def write_date(self, day, weekday=False):
        text = f"{day:%B} {day.day}, {day.year}" if self.locale == "en-US" else f"{day.day} {day:%B} {day.year}"
        return f"{day:%A}{',' if self.locale == 'en-US' else ''} {text}" if weekday else text

    def estimate(self, room, guests):
        base = max(room.minimum, self.price_per_guest * guests)
        return -(-base * (100 + self.service_percent) // 100)  # Rounded up to a whole unit.

    def closed_reason(self, day):
        """Why the whole venue is unavailable on a date, or None if it is open."""
        if day < self.today() + timedelta(days=self.notice_days):
            return f"We need at least {self.notice_days} days' notice."
        if WEEKDAYS[day.weekday()] in self.closed_days:
            return f"We are closed on {day:%A}s."
        if f"{day:%m-%d}" in self.closed_dates:
            return "We are closed on that date."
        return None

    def available(self, day, guests):
        """Rooms that are free and big enough, cheapest first. The calendar is simulated."""
        if self.closed_reason(day):
            return []
        rooms = [dict(room=room.name, estimate=self.estimate(room, guests)) for room in self.rooms
                 if guests <= room.capacity and WEEKDAYS[day.weekday()] not in room.closed_days]
        return sorted(rooms, key=lambda option: option["estimate"])

    def pricing(self):
        text = f"Estimates start at {self.money(self.price_per_guest)} a guest or the room minimum, whichever is higher"
        return text + (f", plus {self.service_percent}% service." if self.service_percent else ".")

    def public(self):
        """What the browser needs to know."""
        return dict(slug=self.slug, name=self.name, tagline=self.tagline, locale=self.locale, currency=self.currency,
                    symbol=SYMBOLS[self.currency], money=CURRENCY_NAMES[self.currency], concierge=self.concierge.name,
                    rooms=len(self.rooms), pricing=self.pricing(), sample=self.sample.model_dump(),
                    accent=self.theme.accent, ink=self.theme.ink)


def names():
    return sorted(path.stem for path in FOLDER.glob("*.json"))


def load(slug=None):
    slug = slug or os.getenv("FOYER_VENUE") or DEFAULT
    if slug not in names():
        raise SystemExit(f"No venue called {slug}. Choose from: {', '.join(names())}")
    try:
        return Venue(slug=slug, **json.loads((FOLDER / f"{slug}.json").read_text(encoding="utf-8")))
    except (ValidationError, ValueError) as error:
        raise SystemExit(f"venues/{slug}.json has a problem:\n{error}") from None


def agent_id(slug):
    """Each venue has its own ElevenLabs agent. The default venue uses the one from your environment."""
    if slug == DEFAULT:
        return os.getenv("ELEVENLABS_AGENT_ID")
    return json.loads(AGENTS.read_text()).get(slug) if AGENTS.exists() else None
