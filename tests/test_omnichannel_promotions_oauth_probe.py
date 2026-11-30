import json
import unittest
from unittest.mock import Mock, MagicMock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

from clean_caisse.omnichannel_promotions_oauth_probe import (
    AUTH, PRODUCTION_APP, probe_deliveroo_sandbox, compare_deliveroo_sandbox,
)


def environment(**changes):
    return {
        "CC_APP_ID":"app-test",
        "BECHEFAA_PROMOTIONS_PREPROD_APP_ID":"app-test",
        "BECHEFAA_PROMOTIONS_OAUTH_PROBE_ENABLED":"1",
        "BECHEFAA_DELIVEROO_AUTH_URL":AUTH,
        "BECHEFAA_DELIVEROO_CLIENT_ID":"fake-client",
        "BECHEFAA_DELIVEROO_CLIENT_SECRET":"fake-secret",
    } | changes


def transport(payload=None, status=200):
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.status = status
    response.read.return_value = json.dumps(payload if payload is not None else {
        "access_token":"fake-token","scope":"promotions menu"
    }).encode()
    return opener


class OAuthProbeTests(unittest.TestCase):
    def test_explicit_sandbox_scope_request(self):
        opener = transport()
        result = probe_deliveroo_sandbox(env=environment(),opener=opener)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url,AUTH+"/oauth2/token")
        self.assertEqual(request.get_method(),"POST")
        self.assertEqual(parse_qs(request.data.decode())["scope"],["promotions"])
        self.assertEqual(result["authentication"],"confirmed")
        self.assertEqual(result["scope"],"confirmed")
        self.assertFalse(result["publication_allowed"])
        self.assertFalse(result["inventory_verified"])
        for secret in ("fake-token","fake-secret","fake-client"):
            self.assertNotIn(secret,json.dumps(result))

    def test_production_always_blocked(self):
        opener = transport()
        result = probe_deliveroo_sandbox(env=environment(CC_APP_ID=PRODUCTION_APP,
            BECHEFAA_PROMOTIONS_PREPROD_APP_ID=PRODUCTION_APP),opener=opener)
        self.assertEqual(result["diagnostic"],"blocked_environment")
        opener.open.assert_not_called()

    def test_missing_opt_in_wrong_app_or_host_blocked(self):
        for changes in ({"BECHEFAA_PROMOTIONS_OAUTH_PROBE_ENABLED":"0"},
                        {"CC_APP_ID":"other"},
                        {"CC_APP_ID":""},
                        {"BECHEFAA_DELIVEROO_AUTH_URL":"https://auth.developers.deliveroo.com"},
                        {"BECHEFAA_DELIVEROO_AUTH_URL":"https://example.invalid"}):
            opener = transport()
            result = probe_deliveroo_sandbox(env=environment(**changes),opener=opener)
            self.assertEqual(result["diagnostic"],"blocked_environment")
            opener.open.assert_not_called()

    def test_missing_credentials_no_request(self):
        opener = transport()
        result = probe_deliveroo_sandbox(env=environment(BECHEFAA_DELIVEROO_CLIENT_SECRET=""),opener=opener)
        self.assertEqual(result["authentication"],"not_configured")
        opener.open.assert_not_called()

    def test_scope_not_granted(self):
        result = probe_deliveroo_sandbox(env=environment(),opener=transport({"access_token":"fake-token","scope":"menu"}))
        self.assertEqual(result["scope"],"missing")

    def test_missing_scope_not_assumed(self):
        result = probe_deliveroo_sandbox(env=environment(),opener=transport({"access_token":"fake-token"}))
        self.assertEqual(result["scope"],"not_checked")
        self.assertFalse(result["publication_allowed"])

    def test_missing_token_not_authenticated(self):
        result = probe_deliveroo_sandbox(env=environment(),opener=transport({"scope":"promotions"}))
        self.assertEqual(result["authentication"],"unavailable")

    def test_http_errors_sanitized(self):
        for code in (400,401,403,503):
            opener = Mock()
            opener.open.side_effect = HTTPError(AUTH,code,"fake-secret",{},None)
            result = probe_deliveroo_sandbox(env=environment(),opener=opener)
            self.assertEqual(result["authentication"],"unavailable" if code==503 else "denied")
            self.assertNotIn("fake-secret",json.dumps(result))

    def test_network_failure(self):
        opener = Mock()
        opener.open.side_effect = URLError("fake-secret")
        result = probe_deliveroo_sandbox(env=environment(),opener=opener)
        self.assertEqual(result["authentication"],"unavailable")
        self.assertNotIn("fake-secret",json.dumps(result))

    def test_invalid_json(self):
        opener = transport()
        opener.open.return_value.__enter__.return_value.read.return_value = b"invalid"
        result = probe_deliveroo_sandbox(env=environment(),opener=opener)
        self.assertEqual(result["authentication"],"unavailable")

    def test_comparison_uses_distinct_authentication_methods(self):
        from io import BytesIO
        from base64 import b64encode
        opener = transport({"access_token":"fake-token"})
        success = opener.open.return_value
        failure = HTTPError(AUTH,400,"bad request",{},BytesIO(b'{"error":"invalid_scope","error_description":"fake-secret"}'))
        opener.open.side_effect = [success,failure]
        result = compare_deliveroo_sandbox(env=environment(),opener=opener)
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual(len(requests),2)
        self.assertNotIn("scope",parse_qs(requests[0].data.decode()))
        self.assertEqual(parse_qs(requests[0].data.decode())["client_id"],["fake-client"])
        self.assertEqual(parse_qs(requests[1].data.decode()),{"grant_type":["client_credentials"],"scope":["promotions"]})
        self.assertEqual(requests[1].get_header("Authorization"),"Basic "+b64encode(b"fake-client:fake-secret").decode())
        self.assertEqual(result["standard_authentication"],"confirmed")
        self.assertEqual(result["oauth_error"],"invalid_scope")
        self.assertEqual(result["oauth_http_status"],400)
        self.assertFalse(result["publication_allowed"])
        self.assertNotIn("fake-secret",json.dumps(result))

    def test_comparison_blocked_in_production(self):
        opener = transport()
        result = compare_deliveroo_sandbox(env=environment(CC_APP_ID=PRODUCTION_APP),opener=opener)
        self.assertEqual(result["diagnostic"],"blocked_environment")
        opener.open.assert_not_called()
