"""Test backend only: move the server clock (aprende.clock) and read the last sign-in link. app.py registers this router only when the clock is enabled."""
import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from aprende import clock, magic_link

router = APIRouter()


class Moment(BaseModel):
    now: datetime.datetime


@router.get("/e2e/clock")
def get_clock():
    return {"now": clock.now().isoformat()}


@router.get("/e2e/magic-link")
def last_magic_link(email: str):
    """The last sign-in link and code made for this email, as the email would carry them."""
    email = email.strip().lower()
    link = magic_link.last_links.get(email)
    if not link:
        raise HTTPException(404, "no link")
    return {"link": link, "code": magic_link.last_codes[email]}


@router.post("/e2e/clock")
def set_clock(body: Moment):
    if body.now.tzinfo is None:
        raise HTTPException(422, "a time zone offset is required")
    try:
        clock.set_now(body.now)
    except ValueError:
        raise HTTPException(409, "the clock only moves forward")
    return {"now": clock.now().isoformat()}
