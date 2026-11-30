"""Opt-in sandbox OAuth diagnostic. Never calls promotion mutation endpoints."""
import json
from base64 import b64encode
import os
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from .omnichannel_promotions_permissions import permission_diagnostic

AUTH = "https://auth-sandbox.developers.deliveroo.com"
PRODUCTION_APP = "app_5361da4b-062c-4185-99a5-0fbccc1c4cd4"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def probe_deliveroo_sandbox(*, env=None, opener=None, mode='promotions'):
    if mode not in ('promotions', 'standard', 'promotions_basic'):
        raise ValueError('Unsupported diagnostic mode')
    env = os.environ if env is None else env
    if (env.get("BECHEFAA_PROMOTIONS_OAUTH_PROBE_ENABLED") != "1"
            or not env.get("CC_APP_ID")
            or env.get("CC_APP_ID") == PRODUCTION_APP
            or env.get("CC_APP_ID") != env.get("BECHEFAA_PROMOTIONS_PREPROD_APP_ID")
            or env.get("BECHEFAA_DELIVEROO_AUTH_URL", "").rstrip("/") != AUTH):
        return {"provider":"DELIVEROO","environment":"sandbox",
                "diagnostic":"blocked_environment","publication_allowed":False}
    client = env.get("BECHEFAA_DELIVEROO_CLIENT_ID", "").strip()
    secret = env.get("BECHEFAA_DELIVEROO_CLIENT_SECRET", "").strip()
    if not client or not secret:
        return permission_diagnostic("DELIVEROO")
    fields = {"grant_type":"client_credentials"}
    headers = {"Content-Type":"application/x-www-form-urlencoded"}
    if mode == "promotions_basic":
        headers["Authorization"] = "Basic " + b64encode((client + ":" + secret).encode()).decode("ascii")
        fields["scope"] = "promotions"
    else:
        fields.update(client_id=client, client_secret=secret)
        if mode == "promotions":
            fields["scope"] = "promotions"
    request = Request(AUTH + "/oauth2/token", data=urlencode(fields).encode(),
                      headers=headers, method="POST")
    try:
        with (opener or build_opener(NoRedirect())).open(request, timeout=15) as response:
            status = response.status
            data = json.loads(response.read(65537))
        if not isinstance(data,dict) or not isinstance(data.get("access_token"),str) or not data["access_token"]:
            return permission_diagnostic("DELIVEROO",configured=True,oauth_status=502)
        scope = data.get("scope")
        scopes = scope.split() if isinstance(scope,str) else None
        return permission_diagnostic("DELIVEROO",configured=True,oauth_status=status,granted_scopes=scopes)
    except HTTPError as exc:
        status = exc.code
        code = "unknown"
        try:
            data = json.loads(exc.read(8192)) if exc.fp is not None else {}
            allowed = {"invalid_client", "invalid_scope", "unauthorized_client", "invalid_request", "unsupported_grant_type", "access_denied", "server_error", "temporarily_unavailable"}
            if isinstance(data, dict) and isinstance(data.get("error"), str) and data["error"] in allowed:
                code = data["error"]
        except (ValueError, OSError):
            pass
        finally:
            exc.close()
        return {**permission_diagnostic("DELIVEROO",configured=True,oauth_status=status), "oauth_http_status":status, "oauth_error":code}
    except (URLError,TimeoutError,ValueError,OSError):
        return permission_diagnostic("DELIVEROO",configured=True,oauth_status=503)


def compare_deliveroo_sandbox(*, env=None, opener=None):
    """Two independent sandbox token requests; no campaign calls."""
    standard = probe_deliveroo_sandbox(env=env, opener=opener, mode="standard")
    if standard.get("diagnostic") == "blocked_environment":
        return standard
    promotions = probe_deliveroo_sandbox(env=env, opener=opener, mode="promotions_basic")
    return {**promotions, "standard_authentication":standard.get("authentication","not_checked"),
            "standard_http_status":standard.get("oauth_http_status"),
            "standard_oauth_error":standard.get("oauth_error"),
            "promotion_auth_method":"http_basic"}
