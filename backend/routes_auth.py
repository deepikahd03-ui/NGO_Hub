"""
NGO Hub — Auth API routes
Role-based registration & login, NGO registration requests, password reset.
"""
import datetime, secrets
from flask import Blueprint, request, jsonify, g
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_conn, log, gen_receipt
from auth import (hash_password, verify_password, create_session, destroy_session,
                  current_user, require_role, require_active_ngo, client_ip,
                  validate_email, validate_password)

bp = Blueprint('auth', __name__, url_prefix='/api/auth')
NGO_CATS = ['Food','Clothing','Medical','Stationery','Equipment','Other']
SKILL_LIST = ['Teaching','First Aid','Medical','Logistics','Driving','Cooking','IT','Management','Mentoring','Photography']

@bp.route('/init-status', methods=['GET'])
def init_status():
    """Tell the frontend whether a super admin exists + skill list."""
    conn = get_conn()
    sa = conn.execute("SELECT id FROM users WHERE role='super_admin'").fetchone()
    ngos = conn.execute("SELECT id,name FROM ngos WHERE status='approved'").fetchall()
    conn.close()
    return jsonify({'super_admin_exists': bool(sa), 'ngos': [dict(n) for n in ngos], 'skills': SKILL_LIST})

# ---------- REGISTER ----------
@bp.route('/register', methods=['POST'])
def register():
    d = request.get_json() or {}
    role = (d.get('role') or '').strip()
    name = (d.get('name') or '').strip()
    email = (d.get('email') or '').strip().lower()
    password = d.get('password') or ''
    phone = (d.get('phone') or '').strip()
    address = (d.get('address') or '').strip()

    if role not in ('volunteer','donor'):
        return jsonify({'error':'Role must be volunteer or donor for self-registration. NGO controllers must request NGO registration.'}), 400
    if not name or not validate_email(email) or not validate_password(password):
        return jsonify({'error':'Invalid input. Name, valid email, and password (min 8 chars with letter+digit) required.'}), 400

    conn = get_conn()
    if conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
        conn.close()
        return jsonify({'error':'An account with this email already exists.'}), 409

    now = datetime.datetime.now().isoformat()
    cur = conn.execute(
        "INSERT INTO users(name,email,password_hash,role,phone,address,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (name, email, hash_password(password), role, phone, address, 'active', now)
    )
    uid = cur.lastrowid

    if role == 'volunteer':
        skills = ','.join(d.get('skills') or [])
        availability = (d.get('availability') or '').strip()
        conn.execute(
            "INSERT INTO volunteers(user_id,skills,availability,status,created_at) VALUES(?,?,?,?,?)",
            (uid, skills, availability, 'Active', now)
        )
    conn.commit()
    conn.close()
    log(uid, role, None, 'register', f'{role} {email} registered', client_ip())
    token, exp = create_session(uid, role, None)
    return jsonify({'token': token, 'expires_at': exp, 'role': role, 'user_id': uid, 'name': name, 'email': email}), 201

# ---------- NGO REGISTRATION REQUEST ----------
@bp.route('/ngo-register-request', methods=['POST'])
def ngo_register_request():
    d = request.get_json() or {}
    ngo_name = (d.get('ngo_name') or '').strip()
    reg_number = (d.get('reg_number') or '').strip()
    official_email = (d.get('official_email') or '').strip().lower()
    phone = (d.get('phone') or '').strip()
    address = (d.get('address') or '').strip()
    description = (d.get('description') or '').strip()
    mission = (d.get('mission') or '').strip()
    controller_name = (d.get('controller_name') or '').strip()
    controller_email = (d.get('controller_email') or '').strip().lower()
    controller_password = d.get('controller_password') or ''
    documents = d.get('documents') or []

    if not (ngo_name and reg_number and validate_email(official_email) and phone and address and controller_name
            and validate_email(controller_email) and validate_password(controller_password)):
        return jsonify({'error':'All fields required. Controller password min 8 chars with letter+digit.'}), 400

    conn = get_conn()
    if conn.execute("SELECT id FROM users WHERE email=?", (controller_email,)).fetchone():
        conn.close()
        return jsonify({'error':'Controller email already in use.'}), 409
    if conn.execute("SELECT id FROM ngo_registration_requests WHERE controller_email=? AND status='pending'", (controller_email,)).fetchone():
        conn.close()
        return jsonify({'error':'A pending registration request already exists for this email.'}), 409
    now = datetime.datetime.now().isoformat()
    import json as _json
    cur = conn.execute(
        """INSERT INTO ngo_registration_requests
        (ngo_name,reg_number,official_email,phone,address,description,mission,
         controller_name,controller_email,controller_password_hash,documents,status,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (ngo_name, reg_number, official_email, phone, address, description, mission,
         controller_name, controller_email, hash_password(controller_password),
         _json.dumps(documents), 'pending', now)
    )
    rid = cur.lastrowid
    conn.commit()
    conn.close()
    log(None, 'ngo_controller', None, 'ngo_registration_request_submitted', f'NGO {ngo_name} request #{rid}', client_ip())
    return jsonify({'message':'NGO registration request submitted. A Super Admin will review it. You will be able to log in once approved.', 'request_id': rid}), 201

# ---------- LOGIN ----------
@bp.route('/login', methods=['POST'])
def login():
    d = request.get_json() or {}
    email = (d.get('email') or '').strip().lower()
    password = d.get('password') or ''
    role = (d.get('role') or '').strip()      # optional: enforce role match
    if not validate_email(email) or not password:
        return jsonify({'error':'Email and password required.'}), 400

    conn = get_conn()
    u = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u or not verify_password(u['password_hash'], password):
        conn.close()
        return jsonify({'error':'Invalid email or password.'}), 401
    u = dict(u)
    if u['status'] != 'active':
        conn.close()
        return jsonify({'error':'Account is suspended. Contact support.'}), 403
    if role and u['role'] != role:
        conn.close()
        return jsonify({'error':f'This account is not a {role} account.'}), 403

    # NGO controller must have approved NGO
    if u['role'] == 'ngo_controller':
        if not u['ngo_id']:
            conn.close()
            return jsonify({'error':'No NGO linked. Your registration may still be pending approval.'}), 403
        ngo = conn.execute("SELECT status FROM ngos WHERE id=?", (u['ngo_id'],)).fetchone()
        ngo_ok = ngo and ngo['status'] == 'approved'
        conn.close()
        if not ngo_ok:
            return jsonify({'error':'Your NGO is not yet approved by the Super Admin.'}), 403
    else:
        conn.close()

    uid = u['id']
    token, exp = create_session(uid, u['role'], u.get('ngo_id'))
    log(uid, u['role'], u.get('ngo_id'), 'login', f'{u["role"]} {email} logged in', client_ip())
    return jsonify({
        'token': token, 'expires_at': exp, 'role': u['role'], 'user_id': uid,
        'name': u['name'], 'email': u['email'], 'ngo_id': u.get('ngo_id')
    })

# ---------- LOGOUT ----------
@bp.route('/logout', methods=['POST'])
def logout():
    auth = request.headers.get('Authorization','')
    token = auth[7:] if auth.startswith('Bearer ') else request.cookies.get('ngohub_token')
    u = current_user()
    if u:
        log(u['user_id'], u['role'], u.get('ngo_id'), 'logout', 'user logged out', client_ip())
    if token:
        destroy_session(token)
    return jsonify({'message':'Logged out'})

# ---------- ME ----------
@bp.route('/me', methods=['GET'])
def me():
    u = current_user()
    if not u:
        return jsonify({'error':'Not authenticated'}), 401
    conn = get_conn()
    extra = {}
    if u['role'] == 'volunteer':
        v = conn.execute("SELECT * FROM volunteers WHERE user_id=?", (u['user_id'],)).fetchone()
        if v: extra['volunteer'] = dict(v)
    if u['role'] == 'ngo_controller':
        ngo = conn.execute("SELECT * FROM ngos WHERE id=?", (u['ngo_id'],)).fetchone()
        if ngo: extra['ngo'] = dict(ngo)
    conn.close()
    return jsonify({
        'user_id': u['user_id'], 'name': u['name'], 'email': u['email'],
        'role': u['role'], 'phone': u.get('phone'), 'address': u.get('address'),
        'ngo_id': u.get('ngo_id'), **extra
    })

# ---------- PASSWORD RESET (demo flow) ----------
@bp.route('/password-reset/request', methods=['POST'])
def pw_reset_request():
    d = request.get_json() or {}
    email = (d.get('email') or '').strip().lower()
    conn = get_conn()
    u = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    # always return ok (do not leak which emails exist)
    conn.close()
    return jsonify({'message':'If the email exists, a reset token has been generated. (Demo: use the token shown to super admin logs.)'})

@bp.route('/password-reset/confirm', methods=['POST'])
def pw_reset_confirm():
    d = request.get_json() or {}
    email = (d.get('email') or '').strip().lower()
    new_password = d.get('new_password') or ''
    # demo: require current password as "token" for self-reset
    current = d.get('current_password') or ''
    if not validate_password(new_password):
        return jsonify({'error':'New password min 8 chars with letter+digit.'}), 400
    conn = get_conn()
    u = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u or not verify_password(u['password_hash'], current):
        conn.close()
        return jsonify({'error':'Current password incorrect.'}), 403
    conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new_password), u['id']))
    conn.commit()
    conn.close()
    log(u['id'], u['role'], u.get('ngo_id'), 'password_reset', 'password changed', client_ip())
    return jsonify({'message':'Password updated.'})
