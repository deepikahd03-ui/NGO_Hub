"""
NGO Hub — Authentication & authorization
- Password hashing (werkzeug)
- Token sessions with expiration
- Role-based access control decorators
- NGO data isolation enforcement
"""
import os, secrets, datetime, functools
from flask import request, jsonify, g
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_conn, log

SESSION_TTL_HOURS = 12

def hash_password(p):
    return generate_password_hash(p, method='pbkdf2:sha256', salt_length=16)

def verify_password(pwhash, p):
    return check_password_hash(pwhash, p)

def create_session(user_id, role, ngo_id):
    token = secrets.token_hex(32)
    now = datetime.datetime.now()
    exp = now + datetime.timedelta(hours=SESSION_TTL_HOURS)
    conn = get_conn()
    conn.execute(
        "INSERT INTO sessions(token,user_id,role,ngo_id,created_at,expires_at) VALUES(?,?,?,?,?,?)",
        (token, user_id, role, ngo_id, now.isoformat(), exp.isoformat())
    )
    conn.commit()
    conn.close()
    return token, exp.isoformat()

def destroy_session(token):
    conn = get_conn()
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    conn.commit()
    conn.close()

def get_user_from_token(token):
    if not token:
        return None
    conn = get_conn()
    # cleanup expired
    now = datetime.datetime.now().isoformat()
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    cur = conn.execute("SELECT s.*, u.name, u.email, u.role, u.status, u.ngo_id, u.phone, u.address "
                       "FROM sessions s JOIN users u ON s.user_id=u.id WHERE s.token=? AND s.expires_at>=?",
                      (token, now))
    s = cur.fetchone()
    conn.close()
    if not s:
        return None
    if s['status'] != 'active':
        return None  # suspended users cannot use sessions
    return dict(s)

def current_user():
    """Read current user from Authorization header. Returns dict or None."""
    auth = request.headers.get('Authorization', '')
    token = None
    if auth.startswith('Bearer '):
        token = auth[7:]
    if not token:
        # also allow cookie
        token = request.cookies.get('ngohub_token')
    if not token:
        return None
    return get_user_from_token(token)

def require_role(*roles):
    """Decorator: require one of the given roles. Sets g.user."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            u = current_user()
            if not u:
                return jsonify({'error':'Not authenticated','code':'AUTH_REQUIRED'}), 401
            if u['role'] not in roles:
                return jsonify({'error':'Access denied for your role','code':'FORBIDDEN'}), 403
            g.user = u
            return fn(*args, **kwargs)
        return wrapper
    return deco

def require_active_ngo():
    """Decorator for ngo_controller: ensure their NGO is approved+active."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            u = current_user()
            if not u:
                return jsonify({'error':'Not authenticated'}), 401
            if u['role'] != 'ngo_controller':
                return jsonify({'error':'NGO controller role required'}), 403
            if u['status'] != 'active':
                return jsonify({'error':'Account suspended'}), 403
            if not u['ngo_id']:
                return jsonify({'error':'No NGO linked to this controller'}), 403
            conn = get_conn()
            ngo = conn.execute("SELECT * FROM ngos WHERE id=?", (u['ngo_id'],)).fetchone()
            conn.close()
            if not ngo or ngo['status'] != 'approved':
                return jsonify({'error':'NGO not approved'}), 403
            g.user = u
            g.ngo = dict(ngo)
            return fn(*args, **kwargs)
        return wrapper
    return deco

def client_ip():
    return request.headers.get('X-Forwarded-For', request.remote_addr or '')

def validate_email(e):
    return bool(e) and '@' in e and '.' in e.split('@')[-1]

def validate_password(p):
    """min 8 chars, at least one letter and one digit."""
    if not p or len(p) < 8:
        return False
    return any(c.isalpha() for c in p) and any(c.isdigit() for c in p)
