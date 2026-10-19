"""Public signup/login and admin approval endpoints."""

import asyncio
import json
import re
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

import auth
from database.db import con
from utils.helpers import now_iso

router = APIRouter(prefix="/api/auth", tags=["authentication"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
_listeners: set[asyncio.Queue] = set()
_SAFE = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")


def require_active_admin(request: Request):
    return auth.current_user(request, admin=True)


class SignupIn(BaseModel):
    username: str = Field(..., min_length=3, max_length=40)
    password: str = Field(..., min_length=12, max_length=256)
    role: str = "user"


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=40)
    password: str = Field(..., min_length=1, max_length=256)


def _public(user):
    return {k: user[k] for k in ("id", "username", "role", "status")}


@router.post("/register", status_code=201)
async def register(req: SignupIn):
    username = req.username.strip()
    if not _SAFE.fullmatch(username):
        raise HTTPException(422, "Username must be 3-40 characters using letters, numbers, dot, underscore or hyphen.")
    role = req.role.lower()
    if role not in auth.ROLES:
        raise HTTPException(422, "Role must be user or admin.")
    status = "Pending Approval" if role == "admin" else "Active"
    with con() as db:
        try:
            cur = db.execute("INSERT INTO users(username,password_hash,role,status,created_at) VALUES(?,?,?,?,?)",
                             (username, auth.password_hash(req.password), role, status, now_iso()))
            db.commit()
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "That username is already registered.") from exc
        user = {"id": cur.lastrowid, "username": username, "role": role, "status": status}
    if role == "admin":
        notification = {"type": "admin_registration", "user": _public(user), "created_at": now_iso()}
        for queue in list(_listeners):
            try:
                queue.put_nowait(notification)
            except asyncio.QueueFull:
                pass
    return {"user": user, "message": "Admin request submitted for approval." if role == "admin" else "Account created."}


@router.post("/login")
def login(req: LoginIn):
    with con() as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM users WHERE username = ?", (req.username.strip(),)).fetchone()
    if not row or not auth.verify_password(req.password, row["password_hash"]):
        raise HTTPException(401, "Invalid username or password.")
    user = dict(row)
    if user["status"] != "Active":
        if user["status"] == "Pending Approval":
            raise HTTPException(403, "Admin account is Pending Approval.")
        raise HTTPException(403, "This account is inactive or rejected.")
    return {"access_token": auth.create_token(user), "token_type": "bearer", "user": _public(user)}


@router.get("/me")
def me(request: Request):
    user = auth.current_user(request)
    return {"user": _public(user)}


@router.websocket("/notifications")
async def admin_notifications(websocket: WebSocket):
    # Browser WebSocket API cannot set Authorization; use a negotiated subprotocol
    # rather than a URL query parameter (which commonly gets logged).
    try:
        protocol = next((p for p in websocket.scope.get("subprotocols", []) if p.startswith("Bearer.")), "")
        if not protocol:
            raise HTTPException(401, "Authentication required.")
        user = auth.current_user(_WebSocketAuthRequest(protocol.removeprefix("Bearer.")))
        if user["role"] != "admin":
            await websocket.close(code=4403)
            return
    except HTTPException:
        await websocket.close(code=4401)
        return
    await websocket.accept(subprotocol=protocol)
    queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    _listeners.add(queue)
    try:
        for pending in _pending():
            await websocket.send_json({"type": "admin_registration", "user": pending, "created_at": pending["created_at"]})
        while True:
            event = await queue.get()
            await websocket.send_json(event)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        _listeners.discard(queue)


class _WebSocketAuthRequest:
    """Small Request-shaped adapter for the shared auth verifier."""
    def __init__(self, token):
        self.headers = {"authorization": f"Bearer {token}"}
        self.url = type("URL", (), {"path": "/api/auth/notifications"})()


def _pending():
    with con() as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute("SELECT id,username,role,status,created_at FROM users WHERE role='admin' AND status='Pending Approval' ORDER BY id")]


@admin_router.get("/admin-requests", dependencies=[Depends(require_active_admin)])
def pending_admins(request: Request):
    auth.current_user(request, admin=True)
    return {"requests": _pending()}


@admin_router.post("/admin-requests/{user_id}/approve", dependencies=[Depends(require_active_admin)])
def approve_admin(user_id: int, request: Request):
    approver = auth.current_user(request, admin=True)
    with con() as db:
        db.row_factory = sqlite3.Row
        target = db.execute("SELECT id,username,role,status FROM users WHERE id=?", (user_id,)).fetchone()
        if not target or target["role"] != "admin":
            raise HTTPException(404, "Pending admin request not found.")
        if target["status"] != "Pending Approval":
            raise HTTPException(409, "This request is no longer pending.")
        db.execute("UPDATE users SET status='Active', approved_at=?, approved_by=? WHERE id=? AND status='Pending Approval'",
                   (now_iso(), approver["id"], user_id))
        db.commit()
    return {"user": {**dict(target), "status": "Active"}, "message": "Admin account approved. They will receive admin access on next login."}


@admin_router.post("/admin-requests/{user_id}/reject", dependencies=[Depends(require_active_admin)])
def reject_admin(user_id: int, request: Request):
    auth.current_user(request, admin=True)
    with con() as db:
        cur = db.execute("UPDATE users SET status='Rejected' WHERE id=? AND role='admin' AND status='Pending Approval'", (user_id,))
        db.commit()
    if not cur.rowcount:
        raise HTTPException(404, "Pending admin request not found.")
    return {"ok": True, "status": "Rejected"}
