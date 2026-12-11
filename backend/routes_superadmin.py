"""
NGO Hub — Super Admin API routes
NGO registration approval/rejection, account activation/suspension, monitoring.
"""
import datetime, json
from flask import Blueprint, request, jsonify, g
from db import get_conn, log
from auth import require_role, client_ip

bp = Blueprint('superadmin', __name__, url_prefix='/api/superadmin')
ROLES = ['super_admin']

@bp.route('/dashboard', methods=['GET'])
@require_role(*ROLES)
def dashboard():
    conn = get_conn()
    ngos = conn.execute("SELECT * FROM ngos ORDER BY created_at DESC").fetchall()
    pending = conn.execute("SELECT * FROM ngo_registration_requests WHERE status='pending' ORDER BY created_at DESC").fetchall()
    all_reqs = conn.execute("SELECT * FROM ngo_registration_requests ORDER BY created_at DESC").fetchall()
    controllers = conn.execute("SELECT u.id,u.name,u.email,u.status,u.ngo_id,n.name as ngo_name FROM users u LEFT JOIN ngos n ON u.ngo_id=n.id WHERE u.role='ngo_controller' ORDER BY u.created_at DESC").fetchall()
    volunteers = conn.execute("SELECT COUNT(*) c FROM users WHERE role='volunteer'").fetchone()['c']
    donors = conn.execute("SELECT COUNT(*) c FROM users WHERE role='donor'").fetchone()['c']
    donations = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(CASE WHEN donation_type='monetary' AND payment_status='completed' THEN amount ELSE 0 END),0) total FROM donations").fetchone()
    logs = conn.execute("SELECT a.*, u.email FROM activity_logs a LEFT JOIN users u ON a.user_id=u.id ORDER BY a.created_at DESC LIMIT 100").fetchall()
    conn.close()
    return jsonify({
        'stats': {
            'ngos_total': len(ngos),
            'ngos_approved': sum(1 for n in ngos if n['status']=='approved'),
            'ngos_pending': sum(1 for n in ngos if n['status']=='pending'),
            'pending_requests': len(pending),
            'controllers': len(controllers),
            'volunteers': volunteers,
            'donors': donors,
            'donations_count': donations['c'],
            'donations_total_amount': donations['total'],
        },
        'pending_requests': [dict(r) for r in pending],
        'all_requests': [dict(r) for r in all_reqs],
        'ngos': [dict(n) for n in ngos],
        'controllers': [dict(c) for c in controllers],
        'recent_logs': [dict(l) for l in logs],
    })

@bp.route('/registration-requests', methods=['GET'])
@require_role(*ROLES)
def list_requests():
    conn = get_conn()
    rs = conn.execute("SELECT * FROM ngo_registration_requests ORDER BY created_at DESC").fetchall()
    conn.close()
    return jsonify({'requests': [dict(r) for r in rs]})

@bp.route('/registration-requests/<int:rid>/review', methods=['POST'])
@require_role(*ROLES)
def review_request(rid):
    d = request.get_json() or {}
    action = d.get('action')  # 'approve' or 'reject'
    if action not in ('approve','reject'):
        return jsonify({'error':'action must be approve or reject'}), 400
    conn = get_conn()
    r = conn.execute("SELECT * FROM ngo_registration_requests WHERE id=?", (rid,)).fetchone()
    if not r:
        conn.close(); return jsonify({'error':'Request not found'}), 404
    if r['status'] != 'pending':
        conn.close(); return jsonify({'error':'Request already reviewed'}), 400
    now = datetime.datetime.now().isoformat()
    if action == 'approve':
        # create NGO
        ngo_cur = conn.execute(
            "INSERT INTO ngos(name,reg_number,email,phone,address,description,mission,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (r['ngo_name'], r['reg_number'], r['official_email'], r['phone'], r['address'],
             r['description'], r['mission'], 'approved', now)
        )
        ngo_id = ngo_cur.lastrowid
        # create controller account
        u_cur = conn.execute(
            "INSERT INTO users(name,email,password_hash,role,phone,address,ngo_id,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (r['controller_name'], r['controller_email'], r['controller_password_hash'],
             'ngo_controller', r['phone'], r['address'], ngo_id, 'active', now)
        )
        uid = u_cur.lastrowid
        conn.execute("UPDATE ngos SET controller_user_id=? WHERE id=?", (uid, ngo_id))
        conn.execute("UPDATE ngo_registration_requests SET status='approved',reviewed_by=?,reviewed_at=? WHERE id=?",
                     (g.user['user_id'], now, rid))
        conn.commit()
        log(g.user['user_id'], 'super_admin', None, 'ngo_approved', f'Approved NGO {r["ngo_name"]} (id={ngo_id}), controller {r["controller_email"]}', client_ip())
        conn.close()
        return jsonify({'message':'NGO approved. Controller account activated.', 'ngo_id': ngo_id, 'controller_email': r['controller_email']})
    else:
        conn.execute("UPDATE ngo_registration_requests SET status='rejected',reviewed_by=?,reviewed_at=? WHERE id=?",
                     (g.user['user_id'], now, rid))
        conn.commit()
        log(g.user['user_id'], 'super_admin', None, 'ngo_rejected', f'Rejected NGO request #{rid} ({r["ngo_name"]})', client_ip())
        conn.close()
        return jsonify({'message':'NGO registration request rejected.'})

@bp.route('/ngo/<int:ngo_id>/suspend', methods=['POST'])
@require_role(*ROLES)
def suspend_ngo(ngo_id):
    conn = get_conn()
    ngo = conn.execute("SELECT * FROM ngos WHERE id=?", (ngo_id,)).fetchone()
    if not ngo:
        conn.close(); return jsonify({'error':'NGO not found'}), 404
    new_status = 'suspended' if ngo['status'] == 'approved' else 'approved'
    conn.execute("UPDATE ngos SET status=? WHERE id=?", (new_status, ngo_id))
    # also suspend/activate the controller
    if ngo['controller_user_id']:
        u_status = 'active' if new_status == 'approved' else 'suspended'
        conn.execute("UPDATE users SET status=? WHERE id=?", (u_status, ngo['controller_user_id']))
    conn.commit()
    log(g.user['user_id'], 'super_admin', ngo_id, 'ngo_status_change', f'NGO {ngo["name"]} -> {new_status}', client_ip())
    conn.close()
    return jsonify({'message': f'NGO {new_status}.', 'status': new_status})

@bp.route('/ngos', methods=['GET'])
@require_role(*ROLES)
def list_ngos():
    conn = get_conn()
    ngos = conn.execute("SELECT n.*, u.email as controller_email FROM ngos n LEFT JOIN users u ON n.controller_user_id=u.id ORDER BY n.created_at DESC").fetchall()
    conn.close()
    return jsonify({'ngos': [dict(n) for n in ngos]})

@bp.route('/logs', methods=['GET'])
@require_role(*ROLES)
def list_logs():
    conn = get_conn()
    logs = conn.execute("SELECT a.*, u.email FROM activity_logs a LEFT JOIN users u ON a.user_id=u.id ORDER BY a.created_at DESC LIMIT 200").fetchall()
    conn.close()
    return jsonify({'logs': [dict(l) for l in logs]})

@bp.route('/public-ngos', methods=['GET'])
def public_ngos():
    """Public list of approved NGOs (for donor/volunteer selection). No auth needed."""
    conn = get_conn()
    ngos = conn.execute("SELECT id,name,description,mission,address,email,phone FROM ngos WHERE status='approved' ORDER BY name").fetchall()
    conn.close()
    return jsonify({'ngos': [dict(n) for n in ngos]})
