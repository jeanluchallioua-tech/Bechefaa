import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from flask import Flask
from clean_caisse.omnichannel_promotions_admin import register_omnichannel_promotions_admin
from clean_caisse.security_pin_phase44 import COOKIE_NAME
from test_omnichannel_promotions import draft

ORIGIN = "https://caisse.example.test"
URL = "/api/admin/omnichannel-promotions"
MODULE = "clean_caisse.omnichannel_promotions_admin"


class Connection:
    def __init__(self):
        self.role = "ADMIN"
        self.calls = []

    @contextmanager
    def transaction(self):
        yield

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "caisse_security_sessions" in sql:
            return SimpleNamespace(fetchone=lambda: {"user_key": self.role} if self.role else None)
        raise AssertionError("Unexpected SQL")


class AdminPromotionTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = "isolated-test-key"
        self.conn = Connection()

        @contextmanager
        def db():
            yield self.conn

        register_omnichannel_promotions_admin(self.app, db, allowed_origin=ORIGIN)
        self.client = self.app.test_client()

    def authorize(self):
        with self.client.session_transaction() as session:
            session["caisse_auth"] = True
        self.client.set_cookie(COOKIE_NAME, "test-session")

    def test_no_session(self):
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.conn.calls, [])

    def test_general_pin_alone_insufficient(self):
        with self.client.session_transaction() as session:
            session["caisse_auth"] = True
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_technician_denied(self):
        self.authorize()
        self.conn.role = "CAISSE"
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_expired_or_missing_security_session(self):
        self.authorize()
        self.conn.role = None
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_cross_origin_denied_before_database(self):
        self.authorize()
        self.assertEqual(self.client.post(URL, json=draft(), headers={"Origin": "https://other.example.test"}).status_code, 403)
        self.assertEqual(self.conn.calls, [])

    def test_missing_origin_denied(self):
        self.authorize()
        self.assertEqual(self.client.post(URL, json=draft()).status_code, 403)

    def test_invalid_payload(self):
        self.authorize()
        self.assertEqual(self.client.post(URL, json={}, headers={"Origin": ORIGIN}).status_code, 400)

    def test_admin_creates_draft(self):
        self.authorize()
        with patch(MODULE + ".ensure_schema"), patch(MODULE + ".create_draft", return_value={"state": "draft"}) as create:
            response = self.client.post(URL, json=draft(), headers={"Origin": ORIGIN})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["promotion"]["state"], "draft")
        create.assert_called_once()

    def test_conflicting_update(self):
        self.authorize()
        with patch(MODULE + ".ensure_schema"), patch(MODULE + ".update_draft", side_effect=ValueError("conflict")):
            response = self.client.put(URL + "/00000000-0000-4000-8000-000000000001",
                json=draft(version=1), headers={"Origin": ORIGIN})
        self.assertEqual(response.status_code, 409)

    def test_no_activation_route(self):
        self.authorize()
        self.assertEqual(self.client.post(URL + "/activate", json={}, headers={"Origin": ORIGIN}).status_code, 404)

    def test_diagnostic_requires_admin(self):
        with patch("clean_caisse.omnichannel_promotions_oauth_probe.compare_deliveroo_sandbox") as probe:
            response = self.client.post(URL+"/diagnostics/deliveroo",json={"confirmation":True},headers={"Origin":ORIGIN})
            self.assertEqual(response.status_code,403)
            probe.assert_not_called()

    def test_diagnostic_requires_confirmation_and_origin(self):
        self.authorize()
        with patch("clean_caisse.omnichannel_promotions_oauth_probe.compare_deliveroo_sandbox") as probe:
            self.assertEqual(self.client.post(URL+"/diagnostics/deliveroo",json={},headers={"Origin":ORIGIN}).status_code,400)
            self.assertEqual(self.client.post(URL+"/diagnostics/deliveroo",json={"confirmation":True},headers={"Origin":"https://other.example.test"}).status_code,403)
            probe.assert_not_called()

    def test_diagnostic_returns_sanitized_result_without_publication(self):
        self.authorize()
        result={"provider":"DELIVEROO","authentication":"confirmed","scope":"confirmed","publication_allowed":False}
        with patch("clean_caisse.omnichannel_promotions_oauth_probe.compare_deliveroo_sandbox",return_value=result) as probe:
            response=self.client.post(URL+"/diagnostics/deliveroo",json={"confirmation":True},headers={"Origin":ORIGIN})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json["diagnostic"],result)
        self.assertFalse(response.json["publication_performed"])
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        probe.assert_called_once_with()
