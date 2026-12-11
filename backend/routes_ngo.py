"""
NGO Hub — NGO Controller API routes
Manage the controller's own NGO only (data isolation enforced via require_active_ngo).
"""
import datetime, json
from flask import Blueprint, request, jsonify, g
from db import get_conn, log, gen_receipt
from auth import require_active_ngo, client_ip

bp = Blueprint('ngo', __name__, url_prefix='/api/ngo')

# ---------- DASHBOARD ----------
@bp.route('/dashboard', methods=['GET'])
@require_active_ngo()
def dashboard():
    ngo_id = g.ngo['id']
    conn = get_conn()
    mon = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(amount),0) total FROM donations WHERE ngo_id=? AND donation_type='monetary' AND payment_status='completed'", (ngo_id,)).fetchone()
    goods = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(quantity),0) total FROM donations WHERE ngo_id=? AND donation_type='goods' AND verification_status='verified'", (ngo_id,)).fetchone()
    pending_verif = conn.execute("SELECT COUNT(*) c FROM donations WHERE ngo_id=? AND verification_status='pending'", (ngo_id,)).fetchone()['c']
    volunteers = conn.execute("SELECT COUNT(*) c FROM volunteers WHERE ngo_id=?", (ngo_id,)).fetchone()['c']
    apps = conn.execute("SELECT COUNT(*) c FROM applications WHERE ngo_id=?", (ngo_id,)).fetchone()['c']
    pending_apps = conn.execute("SELECT COUNT(*) c FROM applications WHERE ngo_id=? AND status='pending'", (ngo_id,)).fetchone()['c']
    completed = conn.execute("SELECT COUNT(*) c FROM applications WHERE ngo_id=? AND status='completed'", (ngo_id,)).fetchone()['c']
    opps = conn.execute("SELECT COUNT(*) c FROM opportunities WHERE ngo_id=?", (ngo_id,)).fetchone()['c']
    inv_items = conn.execute("SELECT COUNT(*) c, COALESCE(SUM(quantity),0) total FROM inventory WHERE ngo_id=?", (ngo_id,)).fetchone()
    low_stock = conn.execute("SELECT COUNT(*) c FROM inventory WHERE ngo_id=? AND quantity<=reorder_level", (ngo_id,)).fetchone()['c']
    recent = conn.execute("SELECT a.*, u.name as volunteer_name, o.title as opp_title FROM applications a JOIN volunteers v ON a.volunteer_id=v.id JOIN users u ON v.user_id=u.id LEFT JOIN opportunities o ON a.opportunity_id=o.id WHERE a.ngo_id=? ORDER BY a.applied_at DESC LIMIT 8", (ngo_id,)).fetchall()
    recent_don = conn.execute("SELECT d.*, u.name as donor_name FROM donations d JOIN users u ON d.donor_id=u.id WHERE d.ngo_id=? ORDER BY d.created_at DESC LIMIT 8", (ngo_id,)).fetchall()
    conn.close()
    return jsonify({
        'ngo': g.ngo,
        'stats': {
            'monetary_donations': mon['total'], 'monetary_count': mon['c'],
            'goods_donations': goods['total'], 'goods_count': goods['c'],
            'pending_verifications': pending_verif,
            'volunteers': volunteers, 'applications': apps, 'pending_apps': pending_apps,
            'completed_activities': completed, 'opportunities': opps,
            'inventory_items': inv_items['c'], 'inventory_units': inv_items['total'],
            'low_stock': low_stock,
        },
        'recent_applications': [dict(r) for r in recent],
        'recent_donations': [dict(r) for r in recent_don],
    })

# ---------- NGO PROFILE ----------
@bp.route('/profile', methods=['GET'])
@require_active_ngo()
def get_profile():
    return jsonify({'ngo': g.ngo})

@bp.route('/profile', methods=['PUT'])
@require_active_ngo()
def update_profile():
    d = request.get_json() or {}
    fields = ['description','mission','address','phone','email']
    conn = get_conn()
    sets = []; vals = []
    for f in fields:
        if f in d:
            sets.append(f"{f}=?"); vals.append(d[f])
    if sets:
        sets.append("description=?") if 'description' not in d else None
        vals.append(g.ngo['id'])
        conn.execute(f"UPDATE ngos SET {','.join([s for s in sets if s])} WHERE id=?", vals + [g.ngo['id']] if len(vals)==len([s for s in sets if s]) else vals)
        # simpler: rebuild
        pass
    # robust update:
    conn.execute("UPDATE ngos SET description=?,mission=?,address=?,phone=?,email=? WHERE id=?",
                 (d.get('description', g.ngo['description']), d.get('mission', g.ngo['mission']),
                  d.get('address', g.ngo['address']), d.get('phone', g.ngo['phone']),
                  d.get('email', g.ngo['email']), g.ngo['id']))
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'ngo_profile_update', 'Updated NGO profile', client_ip())
    ngo = conn.execute("SELECT * FROM ngos WHERE id=?", (g.ngo['id'],)).fetchone()
    conn.close()
    return jsonify({'ngo': dict(ngo), 'message':'Profile updated'})

# ---------- DONATIONS ----------
@bp.route('/donations', methods=['GET'])
@require_active_ngo()
def list_donations():
    ngo_id = g.ngo['id']
    conn = get_conn()
    rows = conn.execute("SELECT d.*, u.name as donor_name, u.email as donor_email, u.phone as donor_phone FROM donations d JOIN users u ON d.donor_id=u.id WHERE d.ngo_id=? ORDER BY d.created_at DESC", (ngo_id,)).fetchall()
    conn.close()
    return jsonify({'donations': [dict(r) for r in rows]})

@bp.route('/donations/<int:did>/verify', methods=['POST'])
@require_active_ngo()
def verify_donation(did):
    """Verify receipt of a donation (goods -> inventory update; monetary -> finance income)."""
    d2 = request.get_json() or {}
    action = d2.get('action','verify')  # 'verify' or 'reject'
    conn = get_conn()
    don = conn.execute("SELECT * FROM donations WHERE id=? AND ngo_id=?", (did, g.ngo['id'])).fetchone()
    if not don:
        conn.close(); return jsonify({'error':'Donation not found'}), 404
    if don['verification_status'] != 'pending':
        conn.close(); return jsonify({'error':'Already verified/rejected'}), 400
    now = datetime.datetime.now().isoformat()
    if action == 'reject':
        conn.execute("UPDATE donations SET verification_status='rejected' WHERE id=?", (did,))
        log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'donation_rejected', f'Donation #{did} rejected', client_ip())
    else:
        conn.execute("UPDATE donations SET verification_status='verified' WHERE id=?", (did,))
        # monetary verified -> record finance income
        if don['donation_type']=='monetary' and don['payment_status']=='completed':
            conn.execute("INSERT INTO financial_transactions(ngo_id,type,category,description,amount,date,source,donation_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                         (g.ngo['id'],'Income','Donation',f"Donation from {don['donor_name'] if 'donor_name' in don.keys() else ''} (#{did})", don['amount'], now[:10], 'donation', did, now))
        # goods verified -> add to inventory
        if don['donation_type']=='goods':
            inv_cur = conn.execute("INSERT INTO inventory(ngo_id,name,category,quantity,reorder_level,unit_cost,location,expiry,date_received,source,donation_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (g.ngo['id'], don['item_name'], don['item_category'], don['quantity'], 0, 0, 'Donation Received', '', now[:10], 'donation', did, now))
            inv_id = inv_cur.lastrowid
            conn.execute("INSERT INTO inventory_history(inventory_id,ngo_id,type,qty,counterparty,notes,date) VALUES(?,?,?,?,?,?,?)",
                         (inv_id, g.ngo['id'], 'Received', don['quantity'], 'Donation', f'Goods donation #{did}', now[:10]))
        log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'donation_verified', f'Donation #{did} verified ({don["donation_type"]})', client_ip())
    conn.commit()
    conn.close()
    return jsonify({'message':'Donation ' + ('rejected' if action=='reject' else 'verified')})

# ---------- VOLUNTEERS & APPLICATIONS ----------
@bp.route('/volunteers', methods=['GET'])
@require_active_ngo()
def list_volunteers():
    ngo_id = g.ngo['id']
    conn = get_conn()
    rows = conn.execute("SELECT v.*, u.name, u.email, u.phone FROM volunteers v JOIN users u ON v.user_id=u.id WHERE v.ngo_id=? ORDER BY v.created_at DESC", (ngo_id,)).fetchall()
    conn.close()
    return jsonify({'volunteers': [dict(r) for r in rows]})

@bp.route('/applications', methods=['GET'])
@require_active_ngo()
def list_applications():
    ngo_id = g.ngo['id']
    status = request.args.get('status')
    conn = get_conn()
    q = ("SELECT a.*, u.name as volunteer_name, u.email as volunteer_email, u.phone as volunteer_phone, "
         "v.skills, o.title as opp_title, o.activity_date, o.start_time, o.end_time, o.hours_required "
         "FROM applications a JOIN volunteers v ON a.volunteer_id=v.id JOIN users u ON v.user_id=u.id "
         "JOIN opportunities o ON a.opportunity_id=o.id WHERE a.ngo_id=?")
    params = [ngo_id]
    if status:
        q += " AND a.status=?"; params.append(status)
    q += " ORDER BY a.applied_at DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return jsonify({'applications': [dict(r) for r in rows]})

@bp.route('/applications/<int:aid>/review', methods=['POST'])
@require_active_ngo()
def review_application(aid):
    d = request.get_json() or {}
    action = d.get('action')  # approve / reject
    if action not in ('approve','reject'):
        return jsonify({'error':'action must be approve or reject'}), 400
    conn = get_conn()
    a = conn.execute("SELECT * FROM applications WHERE id=? AND ngo_id=?", (aid, g.ngo['id'])).fetchone()
    if not a:
        conn.close(); return jsonify({'error':'Application not found'}), 404
    if a['status'] != 'pending':
        conn.close(); return jsonify({'error':'Application already reviewed'}), 400
    now = datetime.datetime.now().isoformat()
    opp = conn.execute("SELECT * FROM opportunities WHERE id=?", (a['opportunity_id'],)).fetchone()
    if action == 'approve':
        if opp and opp['filled_slots'] >= opp['slots']:
            conn.close(); return jsonify({'error':'No slots available for this opportunity'}), 400
        conn.execute("UPDATE applications SET status='approved',reviewed_at=? WHERE id=?", (now, aid))
        if opp:
            conn.execute("UPDATE opportunities SET filled_slots=filled_slots+1 WHERE id=?", (opp['id'],))
            # also link volunteer to this NGO
            conn.execute("UPDATE volunteers SET ngo_id=? WHERE id=?", (g.ngo['id'], a['volunteer_id']))
        log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'application_approved', f'Application #{aid} approved', client_ip())
    else:
        conn.execute("UPDATE applications SET status='rejected',reviewed_at=? WHERE id=?", (now, aid))
        log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'application_rejected', f'Application #{aid} rejected', client_ip())
    conn.commit()
    conn.close()
    return jsonify({'message': 'Application ' + action + 'd'})

@bp.route('/applications/<int:aid>/verify-completion', methods=['POST'])
@require_active_ngo()
def verify_completion(aid):
    """NGO verifies volunteer completed the activity -> award hours+points."""
    conn = get_conn()
    a = conn.execute("SELECT * FROM applications WHERE id=? AND ngo_id=?", (aid, g.ngo['id'])).fetchone()
    if not a:
        conn.close(); return jsonify({'error':'Application not found'}), 404
    if a['status'] != 'approved':
        conn.close(); return jsonify({'error':'Application must be approved first'}), 400
    if a['verified']:
        conn.close(); return jsonify({'error':'Already verified'}), 400
    opp = conn.execute("SELECT * FROM opportunities WHERE id=?", (a['opportunity_id'],)).fetchone()
    hours = opp['hours_required'] if opp else 0
    points = int(hours * 10)  # 10 points per hour
    now = datetime.datetime.now().isoformat()
    conn.execute("UPDATE applications SET status='completed',verified=1,completed_at=?,hours_awarded=?,points_awarded=? WHERE id=?",
                 (now, hours, points, aid))
    # update volunteer stats
    conn.execute("UPDATE volunteers SET total_hours=total_hours+?, points=points+?, activities_completed=activities_completed+1 WHERE id=?",
                 (hours, points, a['volunteer_id']))
    # record activity
    conn.execute("INSERT INTO volunteer_activities(volunteer_id,ngo_id,opportunity_id,title,date,hours,points,status) VALUES(?,?,?,?,?,?,?,?)",
                 (a['volunteer_id'], g.ngo['id'], a['opportunity_id'], opp['title'] if opp else 'Activity', now[:10], hours, points, 'completed'))
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'activity_verified', f'Application #{aid} completed: +{hours}h +{points}pts', client_ip())
    conn.close()
    return jsonify({'message':'Activity verified. Hours and points awarded.', 'hours': hours, 'points': points})

# ---------- OPPORTUNITIES ----------
@bp.route('/opportunities', methods=['GET'])
@require_active_ngo()
def list_opps():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM opportunities WHERE ngo_id=? ORDER BY created_at DESC", (g.ngo['id'],)).fetchall()
    conn.close()
    return jsonify({'opportunities': [dict(r) for r in rows]})

@bp.route('/opportunities', methods=['POST'])
@require_active_ngo()
def create_opp():
    d = request.get_json() or {}
    required = ['title','description','location','activity_date','start_time','end_time','hours_required','slots']
    for f in required:
        if d.get(f) in (None,''):
            return jsonify({'error':f'Missing field: {f}'}), 400
    now = datetime.datetime.now().isoformat()
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO opportunities(ngo_id,title,description,location,activity_date,start_time,end_time,hours_required,required_skills,slots,filled_slots,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (g.ngo['id'], d['title'], d['description'], d['location'], d['activity_date'], d['start_time'],
         d['end_time'], float(d['hours_required']), ','.join(d.get('required_skills') or []), int(d['slots']), 0, 'open', now)
    )
    oid = cur.lastrowid
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'opportunity_created', f'Opportunity #{oid}: {d["title"]}', client_ip())
    conn.close()
    return jsonify({'message':'Opportunity created','opportunity_id': oid}), 201

@bp.route('/opportunities/<int:oid>', methods=['PUT'])
@require_active_ngo()
def update_opp(oid):
    d = request.get_json() or {}
    conn = get_conn()
    o = conn.execute("SELECT * FROM opportunities WHERE id=? AND ngo_id=?", (oid, g.ngo['id'])).fetchone()
    if not o:
        conn.close(); return jsonify({'error':'Not found'}), 404
    conn.execute("UPDATE opportunities SET title=?,description=?,location=?,activity_date=?,start_time=?,end_time=?,hours_required=?,required_skills=?,slots=?,status=? WHERE id=?",
                 (d.get('title',o['title']), d.get('description',o['description']), d.get('location',o['location']),
                  d.get('activity_date',o['activity_date']), d.get('start_time',o['start_time']), d.get('end_time',o['end_time']),
                  float(d.get('hours_required',o['hours_required'])), ','.join(d.get('required_skills') or o['required_skills'].split(',') if o['required_skills'] else []),
                  int(d.get('slots',o['slots'])), d.get('status',o['status']), oid))
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'opportunity_updated', f'Opportunity #{oid} updated', client_ip())
    conn.close()
    return jsonify({'message':'Opportunity updated'})

@bp.route('/opportunities/<int:oid>', methods=['DELETE'])
@require_active_ngo()
def delete_opp(oid):
    conn = get_conn()
    o = conn.execute("SELECT * FROM opportunities WHERE id=? AND ngo_id=?", (oid, g.ngo['id'])).fetchone()
    if not o:
        conn.close(); return jsonify({'error':'Not found'}), 404
    # don't delete if has applications
    cnt = conn.execute("SELECT COUNT(*) c FROM applications WHERE opportunity_id=?", (oid,)).fetchone()['c']
    if cnt:
        conn.close(); return jsonify({'error':'Cannot delete: applications exist. Close it instead.'}), 400
    conn.execute("DELETE FROM opportunities WHERE id=?", (oid,))
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'opportunity_deleted', f'Opportunity #{oid} deleted', client_ip())
    conn.close()
    return jsonify({'message':'Opportunity deleted'})

# ---------- INVENTORY ----------
@bp.route('/inventory', methods=['GET'])
@require_active_ngo()
def list_inventory():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM inventory WHERE ngo_id=? ORDER BY created_at DESC", (g.ngo['id'],)).fetchall()
    conn.close()
    return jsonify({'inventory': [dict(r) for r in rows]})

@bp.route('/inventory', methods=['POST'])
@require_active_ngo()
def add_inventory():
    d = request.get_json() or {}
    now = datetime.datetime.now().isoformat()
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO inventory(ngo_id,name,category,quantity,reorder_level,unit_cost,location,expiry,date_received,source,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (g.ngo['id'], d.get('name',''), d.get('category',''), int(d.get('quantity',0)), int(d.get('reorder_level',0)),
         float(d.get('unit_cost',0)), d.get('location',''), d.get('expiry',''), d.get('date_received',now[:10]), 'manual', now)
    )
    iid = cur.lastrowid
    conn.execute("INSERT INTO inventory_history(inventory_id,ngo_id,type,qty,counterparty,notes,date) VALUES(?,?,?,?,?,?,?)",
                 (iid, g.ngo['id'], 'Received', int(d.get('quantity',0)), 'Manual', 'Added by controller', now[:10]))
    conn.commit()
    conn.close()
    return jsonify({'message':'Inventory item added','id': iid}), 201

@bp.route('/inventory/<int:iid>/distribute', methods=['POST'])
@require_active_ngo()
def distribute(iid):
    d = request.get_json() or {}
    qty = int(d.get('qty',0))
    conn = get_conn()
    it = conn.execute("SELECT * FROM inventory WHERE id=? AND ngo_id=?", (iid, g.ngo['id'])).fetchone()
    if not it:
        conn.close(); return jsonify({'error':'Item not found'}), 404
    if qty < 1 or qty > it['quantity']:
        conn.close(); return jsonify({'error':f'Invalid quantity. Available: {it["quantity"]}'}), 400
    conn.execute("UPDATE inventory SET quantity=quantity-? WHERE id=?", (qty, iid))
    conn.execute("INSERT INTO inventory_history(inventory_id,ngo_id,type,qty,counterparty,notes,date) VALUES(?,?,?,?,?,?,?)",
                 (iid, g.ngo['id'], 'Distributed', qty, d.get('to',''), d.get('notes',''), datetime.datetime.now().isoformat()[:10]))
    conn.commit()
    conn.close()
    return jsonify({'message':'Distributed'})

@bp.route('/inventory/<int:iid>', methods=['DELETE'])
@require_active_ngo()
def del_inventory(iid):
    conn = get_conn()
    it = conn.execute("SELECT * FROM inventory WHERE id=? AND ngo_id=?", (iid, g.ngo['id'])).fetchone()
    if not it:
        conn.close(); return jsonify({'error':'Not found'}), 404
    conn.execute("DELETE FROM inventory WHERE id=?", (iid,))
    conn.execute("DELETE FROM inventory_history WHERE inventory_id=?", (iid,))
    conn.commit()
    conn.close()
    return jsonify({'message':'Deleted'})

# ---------- FINANCE ----------
@bp.route('/finance', methods=['GET'])
@require_active_ngo()
def list_finance():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM financial_transactions WHERE ngo_id=? ORDER BY date DESC, created_at DESC", (g.ngo['id'],)).fetchall()
    conn.close()
    return jsonify({'transactions': [dict(r) for r in rows]})

@bp.route('/finance', methods=['POST'])
@require_active_ngo()
def add_finance():
    d = request.get_json() or {}
    now = datetime.datetime.now().isoformat()
    conn = get_conn()
    conn.execute(
        "INSERT INTO financial_transactions(ngo_id,type,category,description,amount,date,source,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (g.ngo['id'], d['type'], d.get('category',''), d['description'], float(d['amount']), d.get('date',now[:10]), 'manual', now)
    )
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'finance_record_added', f'{d["type"]} {d["amount"]}: {d["description"]}', client_ip())
    conn.close()
    return jsonify({'message':'Finance entry added'}), 201

@bp.route('/finance/<int:fid>', methods=['DELETE'])
@require_active_ngo()
def del_finance(fid):
    conn = get_conn()
    t = conn.execute("SELECT * FROM financial_transactions WHERE id=? AND ngo_id=?", (fid, g.ngo['id'])).fetchone()
    if not t:
        conn.close(); return jsonify({'error':'Not found'}), 404
    if t['source'] == 'donation':
        conn.close(); return jsonify({'error':'Cannot delete a donation-linked transaction'}), 400
    conn.execute("DELETE FROM financial_transactions WHERE id=?", (fid,))
    conn.commit()
    log(g.user['user_id'], 'ngo_controller', g.ngo['id'], 'finance_record_deleted', f'Transaction #{fid} deleted', client_ip())
    conn.close()
    return jsonify({'message':'Deleted'})

@bp.route('/logs', methods=['GET'])
@require_active_ngo()
def ngo_logs():
    conn = get_conn()
    rows = conn.execute("SELECT a.*, u.email FROM activity_logs a LEFT JOIN users u ON a.user_id=u.id WHERE a.ngo_id=? ORDER BY a.created_at DESC LIMIT 100", (g.ngo['id'],)).fetchall()
    conn.close()
    return jsonify({'logs': [dict(r) for r in rows]})
