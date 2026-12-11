"""
NGO Hub — Flask application entry point
Serves the API and the single-page frontend.
Run: python app.py
"""
import os, datetime
from flask import Flask, send_from_directory, jsonify, request
from flask_cors import CORS
from db import init_db, get_conn
from auth import current_user
from routes_auth import bp as auth_bp
from routes_superadmin import bp as sa_bp
from routes_ngo import bp as ngo_bp
from routes_volunteer import bp as vol_bp
from routes_donor import bp as donor_bp

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.dirname(BASE_DIR)  # download/ folder, where index.html lives

def create_app():
    app = Flask(__name__, static_folder=None)
    app.config['SECRET_KEY'] = os.environ.get('NGOHUB_SECRET_KEY', 'ngohub-dev-secret-change-in-prod')
    CORS(app, supports_credentials=True)
    init_db()

    app.register_blueprint(auth_bp)
    app.register_blueprint(sa_bp)
    app.register_blueprint(ngo_bp)
    app.register_blueprint(vol_bp)
    app.register_blueprint(donor_bp)

    @app.after_request
    def add_headers(resp):
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['X-Frame-Options'] = 'SAMEORIGIN'
        resp.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        return resp

    # ---- serve frontend ----
    @app.route('/')
    def index():
        return send_from_directory(FRONTEND_DIR, 'index.html')

    @app.route('/<path:path>')
    def static_files(path):
        full = os.path.join(FRONTEND_DIR, path)
        if os.path.isfile(full):
            return send_from_directory(FRONTEND_DIR, path)
        # SPA fallback
        return send_from_directory(FRONTEND_DIR, 'index.html')

    @app.errorhandler(404)
    def nf(e):
        if request.path.startswith('/api/'):
            return jsonify({'error':'Not found'}), 404
        return send_from_directory(FRONTEND_DIR, 'index.html')

    @app.errorhandler(500)
    def err(e):
        return jsonify({'error':'Internal server error','detail':str(e)}), 500

    return app

app = create_app()

if __name__ == '__main__':
    # Bind to localhost; the sandbox exposes it via the preview proxy.
    port = int(os.environ.get('PORT', 5566))
    app.run(host='127.0.0.1', port=port, debug=False)
