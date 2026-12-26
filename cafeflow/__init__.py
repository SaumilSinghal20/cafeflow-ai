"""CafeFlow AI Flask app factory.

create_app() builds an isolated app (tests pass a temp DB path), registers
blueprints, installs JSON error handlers, and ensures the DB exists
(auto-seed synthetic demo data if missing, as the stdlib server did).
"""
import logging
import os

from flask import Flask, jsonify, request

import banner_designer
import core
import data_assistant
import customer_auth
import login_security
import orders as order_svc
import payments as payment_svc
import seed as seed_mod
import staff as staff_svc
import themes as theme_svc
from .config import Config
from .db import close_db


def create_app(config_overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")

    _ensure_database(app)

    from .blueprints import customer, kitchen, orders, owner, public, staff
    app.register_blueprint(public.bp)
    app.register_blueprint(customer.bp)
    app.register_blueprint(staff.bp)
    app.register_blueprint(owner.bp)
    app.register_blueprint(orders.bp)
    app.register_blueprint(kitchen.bp)

    app.teardown_appcontext(close_db)

    @app.after_request
    def log_request(resp):
        app.logger.info("%s %s -> %s", request.method, request.path, resp.status_code)
        return resp

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        return jsonify({"error": "Method not allowed"}), 405

    @app.errorhandler(413)
    def too_large(e):
        return jsonify({"error": "Request too large"}), 413

    @app.errorhandler(500)
    def server_error(e):
        app.logger.exception("Unhandled error")
        return jsonify({"error": "Something went wrong. Please try again."}), 500

    return app


def _ensure_database(app):
    db_path = app.config["DB_PATH"]
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    if not os.path.exists(db_path):
        app.logger.info("No database found — seeding %s synthetic customers...",
                        app.config["SEED_CUSTOMERS"])
        conn = seed_mod.seed(db_path, customers=app.config["SEED_CUSTOMERS"])
        conn.close()
    conn = core.connect(db_path)
    try:
        core.init_db(conn)               # additive migrations (anti-prank cols)
        order_svc.ensure_order_schema(conn, app.config.get("QR_SECRET"))
        customer_auth.ensure_auth_schema(conn)
        staff_svc.ensure_staff_schema(conn, app.config.get("STAFF_DEMO_USERS"))
        login_security.ensure_schema(conn)
        theme_svc.ensure_theme_schema(conn)
        payment_svc.ensure_payment_schema(conn)
        banner_designer.ensure_banner_schema(conn)
        import coupons as coupon_svc
        coupon_svc.ensure_coupon_schema(conn)
        data_assistant.ensure_assistant_schema(conn)
    finally:
        conn.close()
