"""Administration API for campaigns; no external publication."""
import time
from datetime import datetime, timezone
from .omnichannel_promotions_lifecycle_store import ensure_lifecycle_schema, transition_campaign
from .omnichannel_promotions_lifecycle import campaign_status
from flask import jsonify, request, session
from .security_pin_phase44 import COOKIE_NAME
from .omnichannel_promotions import validate_promotion
from .omnichannel_promotions_store import ensure_schema, create_draft, get_promotion, update_draft


def is_promotion_admin(conn):
    if session.get("caisse_auth") is not True:
        return False
    token = request.cookies.get(COOKIE_NAME, "")
    if not token or len(token) > 256:
        return False
    row = conn.execute(
        """SELECT s.user_key FROM caisse_security_sessions s
           JOIN caisse_security_users u ON u.user_key=s.user_key
           WHERE s.token=%s AND s.expires_at>%s AND s.user_key='ADMIN'
           AND u.pin_hash IS NOT NULL AND u.pin_hash<>''""",
        (token, int(time.time() * 1000)),
    ).fetchone()
    return bool(row and row["user_key"] == "ADMIN")


def register_omnichannel_promotions_admin(app, db, *, allowed_origin):
    if not isinstance(allowed_origin, str) or not allowed_origin.startswith("https://"):
        raise ValueError("Explicit HTTPS administration origin required")

    def denied():
        return jsonify(ok=False, error="Authentification administrateur requise"), 403

    def unavailable():
        return jsonify(ok=False, error="Gestion des promotions indisponible"), 503

    def valid_write():
        return request.headers.get("Origin") == allowed_origin and request.is_json

    @app.get("/api/admin/omnichannel-promotions")
    def promotion_list():
        try:
            with db() as conn:
                with conn.transaction():
                    if not is_promotion_admin(conn):
                        return denied()
                    ensure_schema(conn)
                    rows = conn.execute(
                        """SELECT id FROM caisse_omnichannel_promotions
                           ORDER BY created_at DESC,id LIMIT 200"""
                    ).fetchall()
                    campaigns = [get_promotion(conn, row["id"]) for row in rows]
            now = datetime.now(timezone.utc)
            for campaign in campaigns:
                campaign["effective_status"] = campaign_status(campaign, now)
            return jsonify(ok=True, promotions=campaigns,
                           transitions_enabled=app.config.get("BECHEFAA_PROMOTION_TRANSITIONS_ENABLED") is True)
        except Exception:
            app.logger.exception("Promotion list unavailable")
            return unavailable()

    @app.post("/api/admin/omnichannel-promotions")
    def promotion_create():
        if not valid_write():
            return jsonify(ok=False, error="Origine ou format de requête invalide"), 403
        try:
            with db() as conn:
                with conn.transaction():
                    if not is_promotion_admin(conn):
                        return denied()
                    payload = request.get_json(silent=True)
                    validate_promotion(payload)
                    ensure_schema(conn)
                    campaign = create_draft(conn, payload)
            return jsonify(ok=True, promotion=campaign), 201
        except ValueError:
            return jsonify(ok=False, error="Paramètres de promotion invalides"), 400
        except Exception:
            app.logger.exception("Promotion draft creation unavailable")
            return unavailable()

    @app.put("/api/admin/omnichannel-promotions/<uuid:promotion_id>")
    def promotion_update(promotion_id):
        if not valid_write():
            return jsonify(ok=False, error="Origine ou format de requête invalide"), 403
        try:
            with db() as conn:
                with conn.transaction():
                    if not is_promotion_admin(conn):
                        return denied()
                    payload = request.get_json(silent=True)
                    validate_promotion(payload)
                    ensure_schema(conn)
                    try:
                        campaign = update_draft(conn, promotion_id, payload.get("version"), payload)
                    except ValueError:
                        return jsonify(ok=False, error="Brouillon modifié ou non éditable. Rechargez la liste."), 409
            return jsonify(ok=True, promotion=campaign)
        except ValueError:
            return jsonify(ok=False, error="Paramètres de promotion invalides"), 400
        except Exception:
            app.logger.exception("Promotion draft update unavailable")
            return unavailable()

    @app.post("/api/admin/omnichannel-promotions/<uuid:promotion_id>/transition")
    def promotion_transition(promotion_id):
        if not valid_write():
            return jsonify(ok=False, error="Origine ou format de requête invalide"), 403
        if app.config.get("BECHEFAA_PROMOTION_TRANSITIONS_ENABLED") is not True:
            return jsonify(ok=False, error="Validation des campagnes désactivée"), 409
        try:
            with db() as conn:
                with conn.transaction():
                    if not is_promotion_admin(conn):
                        return denied()
                    payload = request.get_json(silent=True)
                    if (not isinstance(payload, dict)
                            or payload.get("action") not in ("approve", "pause", "resume", "end")
                            or payload.get("confirmation") is not True
                            or type(payload.get("version")) is not int
                            or payload["version"] < 1):
                        return jsonify(ok=False, error="Action, version ou confirmation invalide"), 400
                    ensure_schema(conn)
                    ensure_lifecycle_schema(conn)
                    campaign = transition_campaign(conn, promotion_id, payload["version"],
                                                   payload["action"], datetime.now(timezone.utc), actor="ADMIN")
            return jsonify(ok=True, promotion=campaign, publication_performed=False)
        except ValueError:
            return jsonify(ok=False, error="Transition impossible ou version modifiée. Rechargez la liste."), 409
        except Exception:
            app.logger.exception("Promotion transition unavailable")
            return unavailable()

    @app.post("/api/admin/omnichannel-promotions/diagnostics/deliveroo")
    def promotion_deliveroo_diagnostic():
        if not valid_write():
            return jsonify(ok=False, error="Origine ou format de requête invalide"), 403
        try:
            with db() as conn:
                if not is_promotion_admin(conn):
                    return denied()
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or payload.get("confirmation") is not True:
                return jsonify(ok=False, error="Confirmation requise"), 400
            from .omnichannel_promotions_oauth_probe import compare_deliveroo_sandbox
            result = compare_deliveroo_sandbox()
            response = jsonify(ok=True, diagnostic=result, publication_performed=False)
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception:
            # Do not log exceptions from OAuth transport: they may contain credentials.
            app.logger.warning("Promotion OAuth diagnostic unavailable")
            return unavailable()
