"""
NGO Hub — Volunteer API routes
Profile, activity stats, suggested opportunities (skill-matched), apply, application status.
"""
import datetime
from flask import Blueprint, request, jsonify, g
from db import get_conn, log
from auth import require_role, client_ip

bp = Blueprint('volunteer', __name__, url_prefix='/api/volunteer')
ROLES = ['volunteer']

def get_volunteer(conn, uid):
    return conn.execute("SELECT * FROM volunteers WHERE user_id=?", (uid,)).fetchone()

# ---------- DASHBOARD ----------
@bp.route('/dashboard', methods=['GET'])
@require_role(*ROLES)
def dashboard():
    uid = g.user['user_id']
    conn = get_conn()
    v = get_volunteer(conn, uid)
    if not v:
        conn.close(); return jsonify({'error':'Volunteer profile not found'}), 404
    v = dict(v)
    u = conn.execute("SELECT name,email,phone,address FROM users WHERE id=?", (uid,)).fetchone()
    ngo = conn.execute("SELECT id,name FROM ngos WHERE id=?", (v['ngo_id'],)).fetchone() if v['ngo_id'] else None
    apps = conn.execute("SELECT a.*, o.title, o.activity_date, o.start_time, o.end_time, o.location, n.name as ngo_name FROM applications a JOIN opportunities o ON a.opportunity_id=o.id JOIN ngos n ON a.ngo_id=n.id WHERE a.volunteer_id=? ORDER BY a.applied_at DESC", (v['id'],)).fetchall()
    activities = conn.execute("SELECT * FROM volunteer_activities WHERE volunteer_id=? ORDER BY date DESC", (v['id'],)).fetchall()
    conn.close()
    return jsonify({
        'user': dict(u), 'volunteer': v,
        'ngo': dict(ngo) if ngo else None,
        'applications': [dict(a) for a in apps],
        'activities': [dict(a) for a in activities],
        'stats': {
            'activities_completed': v['activities_completed'],
            'total_hours': v['total_hours'],
            'points': v['points'],
            'status': v['status'],
            'applications': len(apps),
        }
    })

# ---------- PROFILE ----------
@bp.route('/profile', methods=['GET'])
@require_role(*ROLES)
def get_profile():
    uid = g.user['user_id']
    conn = get_conn()
    v = get_volunteer(conn, uid)
    u = conn.execute("SELECT name,email,phone,address,created_at FROM users WHERE id=?", (uid,)).fetchone()
    ngo = conn.execute("SELECT id,name FROM ngos WHERE id=?", (v['ngo_id'],)).fetchone() if v and v['ngo_id'] else None
    conn.close()
    return jsonify({'user': dict(u), 'volunteer': dict(v) if v else None, 'ngo': dict(ngo) if ngo else None})

@bp.route('/profile', methods=['PUT'])
@require_role(*ROLES)
def update_profile():
    uid = g.user['user_id']
    d = request.get_json() or {}
    conn = get_conn()
    if 'name' in d or 'phone' in d or 'address' in d:
        u = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        conn.execute("UPDATE users SET name=?,phone=?,address=? WHERE id=?",
                     (d.get('name',u['name']), d.get('phone',u['phone']), d.get('address',u['address']), uid))
    v = get_volunteer(conn, uid)
    if v:
        skills = d.get('skills')
        skills_str = ','.join(skills) if isinstance(skills, list) else (skills if skills is not None else v['skills'])
        conn.execute("UPDATE volunteers SET skills=?,availability=?,photo=? WHERE id=?",
                     (skills_str, d.get('availability', v['availability']), d.get('photo', v['photo']), v['id']))
    conn.commit()
    conn.close()
    return jsonify({'message':'Profile updated'})

# ---------- OPPORTUNITIES (skill-matched suggestions) ----------
@bp.route('/opportunities', methods=['GET'])
@require_role(*ROLES)
def list_opportunities():
    """All open opportunities, with match flag based on volunteer skills/availability."""
    uid = g.user['user_id']
    conn = get_conn()
    v = get_volunteer(conn, uid)
    my_skills = set(s.strip().lower() for s in (v['skills'].split(',') if v and v['skills'] else []))
    rows = conn.execute(
        "SELECT o.*, n.name as ngo_name, n.address as ngo_address FROM opportunities o JOIN ngos n ON o.ngo_id=n.id WHERE o.status='open' ORDER BY o.activity_date ASC"
    ).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        req_skills = set(s.strip().lower() for s in (r['required_skills'].split(',') if r['required_skills'] else []))
        # match if volunteer has all required skills (or no required skills)
        match = (not req_skills) or req_skills.issubset(my_skills)
        r['remaining_slots'] = r['slots'] - r['filled_slots']
        r['matched'] = match
        out.append(r)
    conn.close()
    # matched first
    out.sort(key=lambda x: (not x['matched'], x['activity_date']))
    return jsonify({'opportunities': out, 'my_skills': list(my_skills)})

@bp.route('/opportunities/<int:oid>/apply', methods=['POST'])
@require_role(*ROLES)
def apply(oid):
    uid = g.user['user_id']
    conn = get_conn()
    v = get_volunteer(conn, uid)
    if not v:
        conn.close(); return jsonify({'error':'Volunteer profile not found'}), 404
    opp = conn.execute("SELECT * FROM opportunities WHERE id=? AND status='open'", (oid,)).fetchone()
    if not opp:
        conn.close(); return jsonify({'error':'Opportunity not available'}), 404
    if opp['filled_slots'] >= opp['slots']:
        conn.close(); return jsonify({'error':'No slots available'}), 400
    existing = conn.execute("SELECT id FROM applications WHERE opportunity_id=? AND volunteer_id=? AND status IN ('pending','approved')", (oid, v['id'])).fetchone()
    if existing:
        conn.close(); return jsonify({'error':'You already applied to this opportunity'}), 409
    now = datetime.datetime.now().isoformat()
    conn.execute(
        "INSERT INTO applications(opportunity_id,volunteer_id,ngo_id,status,applied_at) VALUES(?,?,?,?,?)",
        (oid, v['id'], opp['ngo_id'], 'pending', now)
    )
    conn.commit()
    log(uid, 'volunteer', opp['ngo_id'], 'application_submitted', f'Applied to opportunity #{oid}', client_ip())
    conn.close()
    return jsonify({'message':'Application submitted. The NGO will review it.'}), 201

# ---------- APPLICATION STATUS ----------
@bp.route('/applications', methods=['GET'])
@require_role(*ROLES)
def my_applications():
    uid = g.user['user_id']
    conn = get_conn()
    v = get_volunteer(conn, uid)
    if not v:
        conn.close(); return jsonify({'applications': []})
    rows = conn.execute(
        "SELECT a.*, o.title, o.activity_date, o.start_time, o.end_time, o.location, o.hours_required, n.name as ngo_name "
        "FROM applications a JOIN opportunities o ON a.opportunity_id=o.id JOIN ngos n ON a.ngo_id=n.id "
        "WHERE a.volunteer_id=? ORDER BY a.applied_at DESC", (v['id'],)
    ).fetchall()
    conn.close()
    return jsonify({'applications': [dict(r) for r in rows]})
