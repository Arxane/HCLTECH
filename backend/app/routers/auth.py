"""Company registration (GSTIN + PAN), login/logout, and admin user management."""
from fastapi import APIRouter, Depends, Header, HTTPException

from .. import audit
from ..db import fetch_all, fetch_one, get_db, transaction
from ..models import CompanyRegistration, LoginRequest, UserCreate, UserUpdate
from ..security import (CurrentUser, create_session, delete_session, get_current_user, hash_password,
                        require_roles, verify_password)
from ..services import approval

router = APIRouter(prefix="/api", tags=["auth & users"])


@router.post("/auth/register-company")
def register_company(body: CompanyRegistration, conn=Depends(get_db)):
    with transaction(conn):
        if fetch_one(conn, "SELECT id FROM companies WHERE gstin=?", (body.gstin,)):
            raise HTTPException(409, "A company with this GSTIN is already registered")
        if fetch_one(conn, "SELECT id FROM users WHERE email=?", (body.admin_email,)):
            raise HTTPException(409, "Email already in use")
        cid = conn.execute("INSERT INTO companies (name, gstin, pan) VALUES (?,?,?)",
                           (body.company_name, body.gstin, body.pan)).lastrowid
        uid = conn.execute("INSERT INTO users (company_id, name, email, password_hash, role) VALUES (?,?,?,?,?)",
                           (cid, body.admin_name, body.admin_email, hash_password(body.admin_password),
                            "admin")).lastrowid
        approval.set_matrix(conn, cid, approval.DEFAULT_MATRIX)
        audit.log(conn, cid, "USER", body.admin_email, "COMPANY_REGISTERED", "company", cid, {"gstin": body.gstin})
    return {"company_id": cid, "admin_user_id": uid}


@router.post("/auth/login")
def login(body: LoginRequest, conn=Depends(get_db)):
    u = fetch_one(conn, "SELECT * FROM users WHERE email=?", (body.email,))
    if not u or not u["is_active"] or not verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    token = create_session(conn, u["id"])
    company = fetch_one(conn, "SELECT name FROM companies WHERE id=?", (u["company_id"],))
    return {"token": token, "user": {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"],
                                     "company_id": u["company_id"], "company_name": company["name"]}}


@router.post("/auth/logout")
def logout(authorization: str = Header(...), conn=Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    delete_session(conn, authorization[7:].strip())
    return {"ok": True}


@router.get("/auth/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return user


@router.get("/users")
def list_users(conn=Depends(get_db), user: CurrentUser = Depends(require_roles("admin"))):
    return fetch_all(conn, "SELECT id, name, email, role, is_active, created_at FROM users WHERE company_id=? "
                           "ORDER BY id", (user.company_id,))


@router.post("/users")
def create_user(body: UserCreate, conn=Depends(get_db), user: CurrentUser = Depends(require_roles("admin"))):
    with transaction(conn):
        if fetch_one(conn, "SELECT id FROM users WHERE email=?", (body.email,)):
            raise HTTPException(409, "Email already in use")
        uid = conn.execute("INSERT INTO users (company_id, name, email, password_hash, role) VALUES (?,?,?,?,?)",
                           (user.company_id, body.name, body.email, hash_password(body.password), body.role)).lastrowid
        audit.log_user(conn, user, "USER_CREATED", "user", uid, {"email": body.email, "role": body.role})
    return {"id": uid}


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, conn=Depends(get_db),
                user: CurrentUser = Depends(require_roles("admin"))):
    with transaction(conn):
        if not fetch_one(conn, "SELECT id FROM users WHERE id=? AND company_id=?", (user_id, user.company_id)):
            raise HTTPException(404, "User not found")
        if body.role is not None:
            conn.execute("UPDATE users SET role=? WHERE id=?", (body.role, user_id))
        if body.is_active is not None:
            conn.execute("UPDATE users SET is_active=? WHERE id=?", (int(body.is_active), user_id))
        audit.log_user(conn, user, "USER_UPDATED", "user", user_id, body.model_dump(exclude_none=True))
    return {"ok": True}
