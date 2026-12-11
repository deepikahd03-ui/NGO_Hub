"""
NGO Hub — Donor API routes
Monetary + goods donation, demo payment flow, history, dashboard summary,
receipt download, profile update. Donors see only their own records.
"""
import datetime, io
from flask import Blueprint, request, jsonify, g, send_file
from db import get_conn, log, gen_receipt
from auth import require_role, client_ip

bp = Blueprint('donor', __name__, url_prefix='/api/donor')
ROLES = ['donor']
ITEM_CATS = ['Food','Clothing','Medical','Stationery','Equipment','Other']

# ---------- DASHBOARD ----------
@bp.route('/dashboard', methods=['GET'])
@require_role(*ROLES)
def dashboard():
    uid = g.user['user_id']
    conn = get_conn()
    u = conn.execute("SELECT id,name,email,phone,address,created_at FROM users WHERE id=?", (uid,)).fetchone()
    donations = conn.execute("SELECT d.*, n.name as ngo_name FROM donations d JOIN ngos n ON d.ngo_id=n.id WHERE d.donor_id=? ORDER BY d.created_at DESC", (uid,)).fetchall()
    total_amount = conn.execute("SELECT COALESCE(SUM(amount),0) t FROM donations WHERE donor_id=? AND donation_type='monetary' AND payment_status='completed'", (uid,)).fetchone()['t']
    goods_qty = conn.execute("SELECT COALESCE(SUM(quantity),0) t FROM donations WHERE donor_id=? AND donation_type='goods'", (uid,)).fetchone()['t']
    ngos_supported = conn.execute("SELECT COUNT(DISTINCT ngo_id) c FROM donations WHERE donor_id=? AND (payment_status='completed' OR donation_type='goods')", (uid,)).fetchone()['c']
    conn.close()
    return jsonify({
        'user': dict(u),
        'donations': [dict(d) for d in donations],
        'stats': {
            'total_donations': len(donations),
            'total_amount': total_amount,
            'goods_donated': goods_qty,
            'ngos_supported': ngos_supported,
        }
    })

# ---------- PROFILE ----------
@bp.route('/profile', methods=['GET'])
@require_role(*ROLES)
def get_profile():
    uid = g.user['user_id']
    conn = get_conn()
    u = conn.execute("SELECT id,name,email,phone,address,created_at FROM users WHERE id=?", (uid,)).fetchone()
    conn.close()
    return jsonify({'user': dict(u)})

@bp.route('/profile', methods=['PUT'])
@require_role(*ROLES)
def update_profile():
    uid = g.user['user_id']
    d = request.get_json() or {}
    conn = get_conn()
    u = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    conn.execute("UPDATE users SET name=?,phone=?,address=? WHERE id=?",
                 (d.get('name',u['name']), d.get('phone',u['phone']), d.get('address',u['address']), uid))
    conn.commit()
    conn.close()
    return jsonify({'message':'Profile updated'})

# ---------- DONATE: MONETARY ----------
@bp.route('/donate/monetary/initiate', methods=['POST'])
@require_role(*ROLES)
def initiate_monetary():
    """Create a pending donation, return a demo payment token + confirmation step."""
    d = request.get_json() or {}
    ngo_id = d.get('ngo_id')
    amount = d.get('amount')
    if not ngo_id or not amount or float(amount) <= 0:
        return jsonify({'error':'NGO and positive amount required'}), 400
    conn = get_conn()
    ngo = conn.execute("SELECT id,name FROM ngos WHERE id=? AND status='approved'", (ngo_id,)).fetchone()
    if not ngo:
        conn.close(); return jsonify({'error':'Selected NGO not available'}), 400
    now = datetime.datetime.now().isoformat()
    receipt = gen_receipt()
    cur = conn.execute(
        "INSERT INTO donations(donor_id,ngo_id,donation_type,amount,payment_status,verification_status,notes,receipt_no,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (g.user['user_id'], ngo_id, 'monetary', float(amount), 'pending', 'pending', d.get('notes',''), receipt, now)
    )
    did = cur.lastrowid
    conn.commit()
    conn.close()
    # demo payment token
    import secrets
    pay_token = secrets.token_hex(8)
    return jsonify({'donation_id': did, 'payment_token': pay_token, 'receipt_no': receipt,
                    'amount': float(amount), 'ngo_name': ngo['name'],
                    'message':'Donation initiated. Complete the demo payment to confirm.'}), 201

@bp.route('/donate/monetary/confirm', methods=['POST'])
@require_role(*ROLES)
def confirm_monetary():
    """Demo payment confirmation. Marks payment completed. (In production this is the payment gateway callback.)"""
    d = request.get_json() or {}
    did = d.get('donation_id')
    conn = get_conn()
    don = conn.execute("SELECT * FROM donations WHERE id=? AND donor_id=?", (did, g.user['user_id'])).fetchone()
    if not don:
        conn.close(); return jsonify({'error':'Donation not found'}), 404
    if don['payment_status'] != 'pending':
        conn.close(); return jsonify({'error':'Donation already processed'}), 400
    conn.execute("UPDATE donations SET payment_status='completed' WHERE id=?", (did,))
    conn.commit()
    log(g.user['user_id'], 'donor', don['ngo_id'], 'monetary_donation_completed', f'Donation #{did} amount {don["amount"]}', client_ip())
    conn.close()
    return jsonify({'message':'Payment confirmed. Donation recorded. The NGO will verify it shortly.', 'donation_id': did, 'payment_status':'completed'})

# ---------- DONATE: GOODS ----------
@bp.route('/donate/goods', methods=['POST'])
@require_role(*ROLES)
def donate_goods():
    d = request.get_json() or {}
    ngo_id = d.get('ngo_id')
    item_name = (d.get('item_name') or '').strip()
    item_category = d.get('item_category')
    quantity = d.get('quantity')
    item_condition = (d.get('item_condition') or '').strip()
    pickup_delivery = (d.get('pickup_delivery') or '').strip()
    if not (ngo_id and item_name and item_category and quantity and item_condition):
        return jsonify({'error':'Missing required goods fields'}), 400
    conn = get_conn()
    ngo = conn.execute("SELECT id,name FROM ngos WHERE id=? AND status='approved'", (ngo_id,)).fetchone()
    if not ngo:
        conn.close(); return jsonify({'error':'Selected NGO not available'}), 400
    now = datetime.datetime.now().isoformat()
    receipt = gen_receipt()
    cur = conn.execute(
        "INSERT INTO donations(donor_id,ngo_id,donation_type,item_name,item_category,quantity,item_condition,pickup_delivery,payment_status,verification_status,notes,receipt_no,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (g.user['user_id'], ngo_id, 'goods', item_name, item_category, int(quantity), item_condition, pickup_delivery,
         'n/a', 'pending', d.get('notes',''), receipt, now)
    )
    did = cur.lastrowid
    conn.commit()
    log(g.user['user_id'], 'donor', ngo_id, 'goods_donation_submitted', f'Goods donation #{did}: {item_name} x{quantity}', client_ip())
    conn.close()
    return jsonify({'message':'Goods donation submitted. The NGO will verify receipt and update inventory.', 'donation_id': did, 'receipt_no': receipt}), 201

# ---------- DONATION HISTORY ----------
@bp.route('/donations', methods=['GET'])
@require_role(*ROLES)
def my_donations():
    uid = g.user['user_id']
    conn = get_conn()
    rows = conn.execute("SELECT d.*, n.name as ngo_name FROM donations d JOIN ngos n ON d.ngo_id=n.id WHERE d.donor_id=? ORDER BY d.created_at DESC", (uid,)).fetchall()
    conn.close()
    return jsonify({'donations': [dict(r) for r in rows]})

# ---------- RECEIPT (downloadable) ----------
@bp.route('/donations/<int:did>/receipt', methods=['GET'])
@require_role(*ROLES)
def receipt(did):
    uid = g.user['user_id']
    conn = get_conn()
    don = conn.execute("SELECT d.*, n.name as ngo_name, n.address as ngo_address, n.email as ngo_email, u.name as donor_name FROM donations d JOIN ngos n ON d.ngo_id=n.id JOIN users u ON d.donor_id=u.id WHERE d.id=? AND d.donor_id=?", (did, uid)).fetchone()
    conn.close()
    if not don:
        return jsonify({'error':'Not found'}), 404
    # build a simple printable HTML receipt
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>Donation Receipt {don['receipt_no']}</title>
<style>body{{font-family:Inter,Arial,sans-serif;color:#0a2540;margin:40px;max-width:680px}}
h1{{color:#14b8a6;margin:0}}.muted{{color:#64748b;font-size:13px}}
table{{width:100%;border-collapse:collapse;margin:16px 0}}
td,th{{border:1px solid #e2e8f0;padding:9px 12px;text-align:left}}th{{background:#f1f5f9}}
.sig{{margin-top:40px;color:#64748b;font-size:12px}}
@media print{{body{{margin:12mm}}}}</style></head><body>
<h1>NGO Hub</h1><div class="muted">Official Donation Receipt</div>
<table><tr><th>Receipt No.</th><td>{don['receipt_no']}</td></tr>
<tr><th>Donor</th><td>{don['donor_name']}</td></tr>
<tr><th>NGO</th><td>{don['ngo_name']}</td></tr>
<tr><th>Donation type</th><td>{don['donation_type'].title()}</td></tr>"""
    if don['donation_type']=='monetary':
        html += f"<tr><th>Amount</th><td>₹{don['amount']:,.2f}</td></tr><tr><th>Payment status</th><td>{don['payment_status'].title()}</td></tr>"
    else:
        html += f"<tr><th>Item</th><td>{don['item_name']} ({don['item_category']})</td></tr><tr><th>Quantity</th><td>{don['quantity']}</td></tr><tr><th>Condition</th><td>{don['item_condition']}</td></tr>"
    html += f"<tr><th>Verification</th><td>{don['verification_status'].title()}</td></tr><tr><th>Date</th><td>{don['created_at'][:10]}</td></tr></table>"
    html += f"<div class='sig'>This is a computer-generated receipt from NGO Hub. Verification status reflects the NGO's confirmation of receipt.<br>NGO contact: {don['ngo_email']} · {don['ngo_address'] or ''}</div>"
    html += "</body></html>"
    buf = io.BytesIO(html.encode('utf-8'))
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"receipt_{don['receipt_no']}.html", mimetype='text/html')

# ---------- DONATION DETAIL ----------
@bp.route('/donations/<int:did>', methods=['GET'])
@require_role(*ROLES)
def donation_detail(did):
    uid = g.user['user_id']
    conn = get_conn()
    don = conn.execute("SELECT d.*, n.name as ngo_name FROM donations d JOIN ngos n ON d.ngo_id=n.id WHERE d.id=? AND d.donor_id=?", (did, uid)).fetchone()
    conn.close()
    if not don:
        return jsonify({'error':'Not found'}), 404
    return jsonify({'donation': dict(don)})
