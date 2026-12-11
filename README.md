# NGO Hub — Role-Based NGO Management Platform

A complete, secure, role-based NGO Management System with a real backend (Flask + SQLite) and four separate portals: **Volunteer**, **Donor**, **NGO Controller**, and **Super Admin**. All portals share one database with strict role-based access control and NGO data isolation.

## ✨ What's new (role-based platform)

This upgraded NGO Hub adds:
- **Three role-based portals** (Volunteer, Donor, NGO Controller) + a **Super Admin** admin portal.
- **Real backend & database**: Flask + SQLite with persistent storage, password hashing, session management, and activity logging.
- **Secure NGO verification**: NGOs cannot access the controller dashboard until a Super Admin approves their registration request.
- **Cross-portal data flow**: donations → NGO records, volunteer applications → NGO dashboard, opportunities → volunteer portal, completed activities → volunteer hours/points.
- **Strict data isolation**: each NGO sees only its own donations, volunteers, inventory, and finance.

## 🏗️ Architecture

```
NGO_Hub/
├── index.html              # Single-page frontend (all 4 portals)
├── README.md
├── ngo-hub.html            # Original single-user app (preserved)
└── backend/
    ├── app.py              # Flask app entry point
    ├── db.py               # SQLite schema + helpers
    ├── auth.py             # Password hashing, sessions, RBAC decorators
    ├── routes_auth.py      # Register / login / NGO registration request
    ├── routes_superadmin.py# NGO approval, monitoring, logs
    ├── routes_ngo.py       # NGO controller: donations, volunteers, opportunities, inventory, finance
    ├── routes_volunteer.py # Volunteer: profile, opportunities, applications
    ├── routes_donor.py     # Donor: monetary + goods donation, receipts
    ├── requirements.txt
    └── ngohub.db           # SQLite database (auto-created)
```

## 🚀 Running the application

### Prerequisites
- Python 3.10+

### Install & run
```bash
cd backend
pip install -r requirements.txt

# Set the Super Admin credentials (configured via environment, never hardcoded in frontend)
export NGOHUB_SUPERADMIN_EMAIL=superadmin@ngohub.org
export NGOHUB_SUPERADMIN_PASSWORD=SuperAdmin@2026

python app.py
```

The app runs on `http://127.0.0.1:5566`. Open it in your browser.

## 🔐 Default credentials

| Role | Email | Password | How to get |
| --- | --- | --- | --- |
| Super Admin | `superadmin@ngohub.org` | `SuperAdmin@2026` | Set via environment variable at startup |
| NGO Controller | (set during NGO registration) | (set during registration) | Super Admin must approve the NGO request first |
| Volunteer / Donor | (self-registered) | (self-chosen) | Sign up from the landing page |

> The Super Admin account is created on first run from the `NGOHUB_SUPERADMIN_EMAIL` / `NGOHUB_SUPERADMIN_PASSWORD` environment variables. Change these in production.

## 🎯 Portals & features

### 1. Volunteer Portal
- **Profile**: name, photo (initials), email, contact, skills, availability, registered NGO.
- **Activity dashboard**: activities completed, total hours, points earned (10 pts/hour), current status.
- **Suggested opportunities**: skill-matched listings with full details (NGO, location, date, timings, hours, required skills, slots).
- **Application status**: pending / approved / rejected / completed — updated live when the NGO acts.
- **Apply Now** button on each opportunity.

### 2. Donor Portal
- **Monetary donation**: select NGO, enter amount, demo payment flow (no real charge), confirmation page.
- **Goods donation**: select NGO, item name, category, quantity, condition, pickup/delivery details.
- **Donation history**: receipt no., type, NGO, amount/goods, payment status, verification status.
- **Downloadable receipt** (print-to-PDF) for each donation.
- **Dashboard summary**: total donations, total amount, goods donated, NGOs supported.
- **Profile management**: donors can update name, phone, address.
- Donors see **only their own** donations — never another donor's records.

### 3. NGO Controller Portal
- **NGO profile**: name, registration number, address, contact, description, mission (editable).
- **Donation management**: view monetary + goods donations, verify receipt (goods → inventory, monetary → finance income).
- **Volunteer management**: view registered volunteers, approve/reject applications, verify completed activities (awards hours + points).
- **Opportunity management**: create/edit/delete volunteering opportunities with full details.
- **Inventory**: add items, distribute (with stock guard), low-stock indicators.
- **Finance**: income/expense ledger, donation-linked entries protected from deletion.
- **Activity logs**: every controller action logged.
- Each controller sees **only their own NGO's** data.

### 4. Super Admin Portal
- **Dashboard**: platform-wide stats (NGOs, controllers, volunteers, donors, donations).
- **NGO registration requests**: review submitted details, approve/reject.
- **Registered NGOs**: activate/suspend NGO accounts.
- **Activity logs**: monitor all platform activity.

## 🔗 Cross-portal connections

All actions propagate across portals through the shared database:
1. Donor makes a monetary donation → appears in the NGO's donation records after payment confirmation.
2. Donor donates goods → appears in NGO records; inventory updates only after the NGO verifies receipt.
3. Volunteer applies for an opportunity → application appears in that NGO's dashboard.
4. NGO approves an application → volunteer sees the updated status.
5. NGO creates an opportunity → it becomes visible in the volunteer portal (skill-matched).
6. NGO verifies a completed activity → volunteer's hours and points update.
7. Every donation and activity is associated with the correct NGO.
8. One NGO's changes never affect another's records.

## 🛡️ Security

- **Password hashing**: PBKDF2-SHA256 via Werkzeug (never plain text).
- **Session management**: signed tokens with 12-hour expiry, stored client-side; expired sessions auto-cleaned.
- **Role-based access control**: every API endpoint checks the user's role server-side (not just hidden in the UI).
- **NGO data isolation**: every NGO query is scoped to `ngo_id` from the authenticated session.
- **NGO verification**: controllers cannot log in until the Super Admin approves their NGO.
- **Account suspension**: Super Admin can suspend an NGO + its controller.
- **Activity logging**: logins, donation updates, approvals, verifications, finance changes, profile changes.
- **Input validation**: email/password format checks, required-field enforcement.

## 🗄️ Database (SQLite)

| Table | Purpose |
| --- | --- |
| `users` | All accounts (volunteer / donor / ngo_controller / super_admin) |
| `ngos` | Registered NGOs (pending / approved / suspended) |
| `ngo_registration_requests` | NGO signup requests awaiting Super Admin review |
| `donations` | Monetary + goods donations |
| `volunteers` | Volunteer profiles (skills, hours, points) |
| `opportunities` | Volunteering opportunities created by NGOs |
| `applications` | Volunteer applications (pending / approved / rejected / completed) |
| `volunteer_activities` | Completed activity records |
| `inventory` | NGO stock items |
| `inventory_history` | Received/distributed stock log |
| `financial_transactions` | Income/expense ledger |
| `activity_logs` | Audit trail of all actions |
| `sessions` | Login sessions with expiry |

## 🧱 Technology

- **Backend**: Flask 3.x, Werkzeug (password hashing), SQLite (persistent storage).
- **Frontend**: Single self-contained HTML file with vanilla JS (fetch API client), reusing the NGO Hub design system (Navy/Teal, Inter/Poppins).
- **Auth**: Token-based sessions with RBAC decorators.
- **Responsive**: works on phone (375px), tablet, desktop.

## 📝 Notes

- The database is a SQLite file (`backend/ngohub.db`) — fully persistent, survives restarts.
- The monetary payment flow is a clearly-labelled **demonstration** (no real payment gateway). The donation is only recorded after the donor confirms the payment, and the NGO must still verify receipt.
- For production, deploy behind a proper WSGI server (gunicorn) and set a strong `NGOHUB_SECRET_KEY` and Super Admin credentials via environment.
