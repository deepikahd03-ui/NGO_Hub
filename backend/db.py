"""
NGO Hub — Database layer (SQLite, persistent)
Implements the full schema with proper relationships and NGO data isolation.

Tables: users, ngos, ngo_registration_requests, donations, volunteers,
        opportunities, applications, volunteer_activities, inventory,
        financial_transactions, activity_logs, sessions
"""
import sqlite3, os, secrets, datetime, json

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ngohub.db')

def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('volunteer','donor','ngo_controller','super_admin')),
    phone TEXT DEFAULT '',
    ngo_id INTEGER,                       -- for ngo_controller: which NGO they control
    address TEXT DEFAULT '',
    status TEXT DEFAULT 'active',         -- active / suspended
    created_at TEXT NOT NULL,
    FOREIGN KEY (ngo_id) REFERENCES ngos(id)
);

CREATE TABLE IF NOT EXISTS ngos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    reg_number TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    address TEXT NOT NULL,
    description TEXT DEFAULT '',
    mission TEXT DEFAULT '',
    status TEXT DEFAULT 'pending',        -- pending / approved / rejected / suspended
    created_at TEXT NOT NULL,
    controller_user_id INTEGER,           -- the linked controller account
    FOREIGN KEY (controller_user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS ngo_registration_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ngo_name TEXT NOT NULL,
    reg_number TEXT NOT NULL,
    official_email TEXT NOT NULL,
    phone TEXT NOT NULL,
    address TEXT NOT NULL,
    description TEXT DEFAULT '',
    mission TEXT DEFAULT '',
    controller_name TEXT NOT NULL,
    controller_email TEXT NOT NULL,
    controller_password_hash TEXT NOT NULL,  -- set on approval
    documents TEXT DEFAULT '',                -- JSON list of doc references
    status TEXT DEFAULT 'pending',            -- pending / approved / rejected
    reviewed_by INTEGER,
    reviewed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS donations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    donor_id INTEGER NOT NULL,
    ngo_id INTEGER NOT NULL,
    donation_type TEXT NOT NULL CHECK(donation_type IN ('monetary','goods')),
    amount REAL DEFAULT 0,                -- monetary
    -- goods fields:
    item_name TEXT DEFAULT '',
    item_category TEXT DEFAULT '',
    quantity INTEGER DEFAULT 0,
    item_condition TEXT DEFAULT '',
    pickup_delivery TEXT DEFAULT '',      -- pickup / delivery + address
    -- shared:
    payment_status TEXT DEFAULT 'pending',   -- pending / completed / failed (monetary)
    verification_status TEXT DEFAULT 'pending', -- pending / verified / rejected (NGO verifies receipt)
    notes TEXT DEFAULT '',
    receipt_no TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (donor_id) REFERENCES users(id),
    FOREIGN KEY (ngo_id) REFERENCES ngos(id)
);

CREATE TABLE IF NOT EXISTS volunteers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    ngo_id INTEGER,                       -- primary registered NGO (optional)
    skills TEXT DEFAULT '',               -- comma separated
    availability TEXT DEFAULT '',
    photo TEXT DEFAULT '',                -- base64 or url
    status TEXT DEFAULT 'Active',
    total_hours REAL DEFAULT 0,
    points INTEGER DEFAULT 0,
    activities_completed INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (ngo_id) REFERENCES ngos(id)
);

CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ngo_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    location TEXT NOT NULL,
    activity_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    hours_required REAL NOT NULL,
    required_skills TEXT DEFAULT '',
    slots INTEGER NOT NULL DEFAULT 1,
    filled_slots INTEGER DEFAULT 0,
    status TEXT DEFAULT 'open',           -- open / closed
    created_at TEXT NOT NULL,
    FOREIGN KEY (ngo_id) REFERENCES ngos(id)
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL,
    volunteer_id INTEGER NOT NULL,
    ngo_id INTEGER NOT NULL,
    status TEXT DEFAULT 'pending',        -- pending / approved / rejected / completed
    applied_at TEXT NOT NULL,
    reviewed_at TEXT,
    completed_at TEXT,
    verified INTEGER DEFAULT 0,           -- 0/1 NGO verified completion
    hours_awarded REAL DEFAULT 0,
    points_awarded INTEGER DEFAULT 0,
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id),
    FOREIGN KEY (volunteer_id) REFERENCES volunteers(id),
    FOREIGN KEY (ngo_id) REFERENCES ngos(id)
);

CREATE TABLE IF NOT EXISTS volunteer_activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    volunteer_id INTEGER NOT NULL,
    ngo_id INTEGER NOT NULL,
    opportunity_id INTEGER,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    hours REAL DEFAULT 0,
    points INTEGER DEFAULT 0,
    status TEXT DEFAULT 'completed',
    FOREIGN KEY (volunteer_id) REFERENCES volunteers(id),
    FOREIGN KEY (ngo_id) REFERENCES ngos(id),
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id)
);

CREATE TABLE IF NOT EXISTS inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ngo_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    category TEXT DEFAULT '',
    quantity INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER DEFAULT 0,
    unit_cost REAL DEFAULT 0,
    location TEXT DEFAULT '',
    expiry TEXT DEFAULT '',
    date_received TEXT DEFAULT '',
    source TEXT DEFAULT '',               -- 'donation' / 'purchase' / 'manual'
    donation_id INTEGER,
    created_at TEXT NOT NULL,
    FOREIGN KEY (ngo_id) REFERENCES ngos(id),
    FOREIGN KEY (donation_id) REFERENCES donations(id)
);

CREATE TABLE IF NOT EXISTS inventory_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_id INTEGER NOT NULL,
    ngo_id INTEGER NOT NULL,
    type TEXT NOT NULL,                   -- Received / Distributed
    qty INTEGER NOT NULL,
    counterparty TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    date TEXT NOT NULL,
    FOREIGN KEY (inventory_id) REFERENCES inventory(id),
    FOREIGN KEY (ngo_id) REFERENCES ngos(id)
);

CREATE TABLE IF NOT EXISTS financial_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ngo_id INTEGER NOT NULL,
    type TEXT NOT NULL CHECK(type IN ('Income','Expense')),
    category TEXT DEFAULT '',
    description TEXT NOT NULL,
    amount REAL NOT NULL,
    date TEXT NOT NULL,
    source TEXT DEFAULT '',               -- 'donation' / 'manual'
    donation_id INTEGER,
    created_at TEXT NOT NULL,
    FOREIGN KEY (ngo_id) REFERENCES ngos(id),
    FOREIGN KEY (donation_id) REFERENCES donations(id)
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    ngo_id INTEGER,
    role TEXT,
    action TEXT NOT NULL,
    details TEXT DEFAULT '',
    ip TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    ngo_id INTEGER,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id)
);
"""

def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()
    # seed super admin if not present
    cur = conn.execute("SELECT id FROM users WHERE role='super_admin'")
    if not cur.fetchone():
        from werkzeug.security import generate_password_hash
        now = datetime.datetime.now().isoformat()
        # Super admin credentials configured via environment (never hardcoded in frontend).
        sa_email = os.environ.get('NGOHUB_SUPERADMIN_EMAIL', 'superadmin@ngohub.org')
        sa_pass = os.environ.get('NGOHUB_SUPERADMIN_PASSWORD', 'SuperAdmin@2026')
        conn.execute(
            "INSERT INTO users(name,email,password_hash,role,phone,status,created_at) VALUES(?,?,?,?,?,?,?)",
            ('Super Admin', sa_email, generate_password_hash(sa_pass), 'super_admin', '', 'active', now)
        )
        conn.commit()
        print(f"[init] Super admin created: {sa_email}")
    conn.close()

def log(user_id, role, ngo_id, action, details='', ip=''):
    conn = get_conn()
    now = datetime.datetime.now().isoformat()
    conn.execute(
        "INSERT INTO activity_logs(user_id,ngo_id,role,action,details,ip,created_at) VALUES(?,?,?,?,?,?,?)",
        (user_id, ngo_id, role, action, details, ip, now)
    )
    conn.commit()
    conn.close()

# ---- generic helpers ----
def row_to_dict(r):
    return dict(r) if r else None

def rows_to_dict(rs):
    return [dict(r) for r in rs]

def gen_receipt():
    return 'RCP-' + datetime.datetime.now().strftime('%Y%m%d') + '-' + secrets.token_hex(3).upper()
