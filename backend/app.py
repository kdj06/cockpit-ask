"""Cockpit backend: serves the cockpit page and is the only part that talks to TRiSM.

Settings (environment variables):
    TRISM_API_KEY or TRISM_API_KEY_FILE   the service account's key, or a file holding it (required)
    SESSION_SECRET                        random text, at least 32 characters, for signing sign-in cookies (required)
    TRISM_BASE_URL                        default https://stg.cyborgtrism.com
    TRISM_MODEL                           default cockpit-ask-your-data
    USERS_FILE                            default backend/users.json (create users with users.py)
    DATA_DIR                              default backend/data (reports and drafts, SQLite)
    ASK_TIMEOUT_SECONDS                   default 45
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from answers import check_reply
from store import Store
from trism import TrismClient, TrismError, TrismTimeout
from users import load_users, verify_password

HERE = Path(__file__).resolve().parent
PAGE = HERE / "static" / "cockpit.html"
MAX_CARDS = 50
MAX_CARDS_JSON = 2_000_000  # bytes; a card holds one answer, so this is far above normal use
REMEMBERED_CONVERSATIONS = 20

log = logging.getLogger("cockpit")
logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(message)s")


@dataclass
class Settings:
    trism_api_key: str
    session_secret: str
    trism_base_url: str = "https://stg.cyborgtrism.com"
    trism_model: str = "cockpit-ask-your-data"
    users_file: Path = HERE / "users.json"
    data_dir: Path = HERE / "data"
    ask_timeout_seconds: float = 45

    @classmethod
    def from_env(cls) -> "Settings":
        key = os.environ.get("TRISM_API_KEY", "")
        key_file = os.environ.get("TRISM_API_KEY_FILE")
        if not key and key_file:
            key = Path(key_file).read_text(encoding="utf-8").strip()
        if not key:
            raise RuntimeError("Set TRISM_API_KEY_FILE (or TRISM_API_KEY) to the cockpit service account's key.")
        secret = os.environ.get("SESSION_SECRET", "")
        if len(secret) < 32:
            raise RuntimeError("Set SESSION_SECRET to random text of at least 32 characters.")
        return cls(
            trism_api_key=key,
            session_secret=secret,
            trism_base_url=os.environ.get("TRISM_BASE_URL", cls.trism_base_url),
            trism_model=os.environ.get("TRISM_MODEL", cls.trism_model),
            users_file=Path(os.environ.get("USERS_FILE", cls.users_file)),
            data_dir=Path(os.environ.get("DATA_DIR", cls.data_dir)),
            ask_timeout_seconds=float(os.environ.get("ASK_TIMEOUT_SECONDS", cls.ask_timeout_seconds)),
        )


class LoginIn(BaseModel):
    username: str = Field(..., max_length=64)
    password: str = Field(..., max_length=256)


class AskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    conversation_id: str | None = Field(None, max_length=200)


class RefreshIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    view: Literal["kpi", "trend", "comparison", "ranking", "share", "table", "text"] | None = None


class CardsIn(BaseModel):
    cards: list[dict] = Field(..., max_length=MAX_CARDS)


class ReportIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    cards: list[dict] = Field(..., max_length=MAX_CARDS)


class ReportUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    cards: list[dict] | None = Field(None, max_length=MAX_CARDS)


def refresh_message(question: str, view: str | None) -> str:
    """The pinned question, asking for the same view so a refreshed card keeps its look."""
    if not view or view == "text":
        return question
    return f'{question}\n\n(Refreshing a pinned card: answer with view "{view}", as before.)'


def _check_size(cards: list[dict] | None) -> None:
    if cards is not None and len(json.dumps(cards)) > MAX_CARDS_JSON:
        raise HTTPException(status_code=413, detail="Too much data in this report.")


def create_app(settings: Settings, trism: TrismClient | None = None) -> FastAPI:
    trism = trism or TrismClient(settings.trism_base_url, settings.trism_api_key, settings.trism_model,
                                 settings.ask_timeout_seconds)
    store = Store(settings.data_dir / "cockpit.sqlite3")
    app = FastAPI(title="Cockpit backend", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret, session_cookie="cockpit_session",
                       max_age=8 * 3600, same_site="lax")

    def current_user(request: Request) -> str:
        user = request.session.get("user")
        if not user:
            raise HTTPException(status_code=401, detail="Please sign in.")
        return user

    def remember_conversation(request: Request, conversation_id: str) -> None:
        known = [c for c in request.session.get("conversations", []) if c != conversation_id]
        request.session["conversations"] = (known + [conversation_id])[-REMEMBERED_CONVERSATIONS:]

    @app.get("/", include_in_schema=False)
    def page():
        if PAGE.exists():
            return FileResponse(PAGE, headers={"Cache-Control": "no-store"})
        return HTMLResponse("<p>The cockpit page is not installed yet (backend/static/cockpit.html).</p>")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/login")
    def login(body: LoginIn, request: Request):
        stored = load_users(settings.users_file).get(body.username)
        if not stored or not verify_password(body.password, stored):
            log.info(json.dumps({"event": "login_failed", "user": body.username}))
            raise HTTPException(status_code=401, detail="Wrong username or password.")
        request.session.clear()
        request.session["user"] = body.username
        log.info(json.dumps({"event": "login", "user": body.username}))
        return {"user": body.username}

    @app.post("/api/logout")
    def logout(request: Request):
        request.session.clear()
        return {"ok": True}

    @app.get("/api/me")
    def me(user: str = Depends(current_user)):
        return {"user": user}

    @app.post("/api/ask")
    def ask(body: AskIn, request: Request, user: str = Depends(current_user)):
        """One question or follow-up. Returns the checked answer and the conversation id to send next time."""
        if body.conversation_id and body.conversation_id not in request.session.get("conversations", []):
            raise HTTPException(status_code=400, detail="Unknown conversation; start a new one.")
        start = time.perf_counter()
        try:
            reply = trism.chat(body.question, body.conversation_id, end_user_id=user)
        except TrismTimeout as e:
            return JSONResponse(status_code=504, content={"error": "timeout", "detail": str(e)})
        except TrismError as e:
            log.info(json.dumps({"event": "trism_error", "user": user, "error": str(e)}))
            return JSONResponse(status_code=502, content={"error": "trism_error", "detail": str(e)})
        answer, problems = check_reply(reply.content)
        remember_conversation(request, reply.conversation_id)
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        log.info(json.dumps({"event": "ask", "user": user, "conversation_id": reply.conversation_id,
                             "view": answer["view"], "fallback": bool(problems), "problems": problems[:5],
                             "elapsed_ms": elapsed_ms}))
        return {"conversation_id": reply.conversation_id, "answer": answer, "fallback": bool(problems),
                "elapsed_ms": elapsed_ms}

    @app.delete("/api/conversations/{conversation_id}")
    def end_conversation(conversation_id: str, request: Request, user: str = Depends(current_user)):
        """New conversation on the page: forget the old one here and in TRiSM."""
        known = request.session.get("conversations", [])
        if conversation_id in known:
            trism.delete_conversation(conversation_id)
            request.session["conversations"] = [c for c in known if c != conversation_id]
        return {"ok": True}

    @app.post("/api/refresh")
    def refresh(body: RefreshIn, user: str = Depends(current_user)):
        """Ask a pinned card's question again in a fresh conversation, then delete that conversation."""
        try:
            reply = trism.chat(refresh_message(body.question, body.view), end_user_id=user)
        except TrismTimeout as e:
            return JSONResponse(status_code=504, content={"error": "timeout", "detail": str(e)})
        except TrismError as e:
            return JSONResponse(status_code=502, content={"error": "trism_error", "detail": str(e)})
        trism.delete_conversation(reply.conversation_id)
        answer, problems = check_reply(reply.content)
        return {"answer": answer, "fallback": bool(problems)}

    @app.get("/api/draft")
    def get_draft(user: str = Depends(current_user)):
        return {"cards": store.get_draft(user)}

    @app.put("/api/draft")
    def save_draft(body: CardsIn, user: str = Depends(current_user)):
        _check_size(body.cards)
        store.save_draft(user, body.cards)
        return {"ok": True}

    @app.get("/api/reports")
    def list_reports(user: str = Depends(current_user)):
        return {"reports": store.list_reports(user)}

    @app.post("/api/reports")
    def create_report(body: ReportIn, user: str = Depends(current_user)):
        _check_size(body.cards)
        return {"id": store.create_report(user, body.name.strip(), body.cards)}

    @app.get("/api/reports/{report_id}")
    def get_report(report_id: str, user: str = Depends(current_user)):
        report = store.get_report(user, report_id)
        if not report:
            raise HTTPException(status_code=404, detail="Report not found.")
        return report

    @app.put("/api/reports/{report_id}")
    def update_report(report_id: str, body: ReportUpdate, user: str = Depends(current_user)):
        _check_size(body.cards)
        name = body.name.strip() if body.name else None
        if not store.update_report(user, report_id, name, body.cards):
            raise HTTPException(status_code=404, detail="Report not found.")
        return {"ok": True}

    @app.delete("/api/reports/{report_id}")
    def delete_report(report_id: str, user: str = Depends(current_user)):
        if not store.delete_report(user, report_id):
            raise HTTPException(status_code=404, detail="Report not found.")
        return {"ok": True}

    return app


def app_from_env() -> FastAPI:
    """Entry point for uvicorn: uvicorn app:app_from_env --factory --port 8000"""
    return create_app(Settings.from_env())
