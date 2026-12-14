#!/usr/bin/env python3
"""Ephemeral four-service integration test; synthetic data and loopback APIs only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

CRAWL_TARGET = "https://example.com/"
FIXTURE_DOMAIN = "fixture.invalid"
FIXTURE_SOURCE = "leadscanner-oss-integration-lab"
NO_RETRY = {"retryOnFailure": {"value": False}, "continueOnFailure": {"value": False}}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(NoRedirect())


def validate_runtime_permission(env=None):
    env = os.environ if env is None else env
    if env.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("github_hosted_runner_required")
    if env.get("OSS_INTEGRATION_ALLOW_WRITES") != "1":
        raise RuntimeError("temporary_write_approval_missing")


def local_base(name, value):
    parsed = urlsplit((value or "").strip())
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.port is None
    ):
        raise RuntimeError(f"{name}_must_be_loopback_http")
    return value.rstrip("/")


def validate_synthetic_lead(lead):
    if not isinstance(lead, dict):
        raise RuntimeError("synthetic_lead_invalid")
    if lead.get("domain") != FIXTURE_DOMAIN:
        raise RuntimeError("synthetic_domain_required")
    if lead.get("source") != FIXTURE_SOURCE:
        raise RuntimeError("synthetic_source_required")
    if lead.get("source_url") != CRAWL_TARGET:
        raise RuntimeError("synthetic_crawl_fixture_required")
    company = lead.get("company")
    if not isinstance(company, str) or not company.startswith("Leadscanner OSS Fixture "):
        raise RuntimeError("synthetic_company_required")
    return lead


def request_json(method, url, *, payload=None, headers=None, timeout=30, allow_error=False):
    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    body = None
    if payload is not None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with HTTP.open(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw.decode("utf-8")) if raw else {}
    except HTTPError as exc:
        raw = exc.read(2048)
        try:
            result = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            result = {}
        if allow_error:
            return exc.code, result
        raise RuntimeError(f"http_{exc.code}:{method}:{urlsplit(url).path}") from None
    except Exception as exc:
        reason = getattr(exc, "reason", None)
        detail = type(reason).__name__ if reason is not None else type(exc).__name__
        if getattr(reason, "errno", None) is not None:
            detail += f":errno={reason.errno}"
        raise RuntimeError(f"request_failed:{method}:{urlsplit(url).path}:{detail}") from None


def require_2xx(status, action):
    if not 200 <= status < 300:
        raise RuntimeError(f"{action}_http_{status}")


def graphql(base, query, *, variables=None, token=None, origin="http://localhost:3000", timeout=30):
    headers = {"Origin": origin}
    if token:
        headers["Authorization"] = "Bearer " + token
    status, body = request_json(
        "POST", base + "/metadata",
        payload={"query": query, "variables": variables or {}},
        headers=headers, timeout=timeout,
    )
    require_2xx(status, "twenty_graphql")
    if body.get("errors") or not isinstance(body.get("data"), dict):
        raise RuntimeError("twenty_graphql_error")
    return body["data"]


def wait_for_json(url, *, headers=None, timeout_seconds=120):
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        status, body = request_json("GET", url, headers=headers, timeout=5, allow_error=True)
        if 200 <= status < 300:
            return body
        time.sleep(2)
    raise RuntimeError(f"service_not_ready:{urlsplit(url).path}")


def create_openprospector_lead(base, run_id):
    status, providers = request_json("GET", base + "/api/providers")
    require_2xx(status, "openprospector_providers")
    if any(isinstance(p, dict) and p.get("configured") for p in providers.get("providers", [])):
        raise RuntimeError("live_provider_configuration_forbidden")

    company = f"Leadscanner OSS Fixture {run_id}"
    lead = validate_synthetic_lead({
        "full_name": company,
        "title": "Synthetic integration fixture",
        "company": company,
        "domain": FIXTURE_DOMAIN,
        "source": FIXTURE_SOURCE,
        "source_url": CRAWL_TARGET,
        "evidence": "Synthetic fixture; evidence is added by the isolated Crawl4AI stage.",
    })
    status, imported = request_json(
        "POST", base + "/api/leads", payload={"leads": [lead]}, timeout=30
    )
    require_2xx(status, "openprospector_import")
    if imported.get("imported") != 1:
        raise RuntimeError("openprospector_import_count_mismatch")

    query = urlencode({"search": company, "limit": "10"})
    status, result = request_json("GET", base + "/api/leads?" + query)
    require_2xx(status, "openprospector_readback")
    match = next((
        row for row in result.get("leads", [])
        if row.get("company") == company
        and row.get("domain") == FIXTURE_DOMAIN
        and row.get("source") == FIXTURE_SOURCE
    ), None)
    if match is None:
        raise RuntimeError("openprospector_readback_mismatch")
    return {"company": company, "domain": FIXTURE_DOMAIN, "source_url": CRAWL_TARGET}


def crawl_fixture(base, token):
    wait_for_json(base + "/health", timeout_seconds=120)
    status, result = request_json(
        "POST", base + "/crawl",
        payload={"urls": [CRAWL_TARGET], "crawler_config": {"cache_mode": "bypass"}},
        headers={"Authorization": "Bearer " + token}, timeout=120,
    )
    require_2xx(status, "crawl4ai")
    if result.get("success") is False:
        raise RuntimeError("crawl4ai_unsuccessful")
    pages = result.get("results") or []
    if isinstance(pages, dict):
        pages = [pages]
    page = next((p for p in pages if isinstance(p, dict) and p.get("success", True)), None)
    if page is None:
        raise RuntimeError("crawl4ai_fixture_page_failed")
    text = "\n".join(str(page.get(k) or "") for k in ("markdown", "cleaned_html", "html", "text"))
    if "Example Domain" not in text:
        raise RuntimeError("crawl4ai_fixture_content_missing")
    return {
        "evidence": text[:500],
        "evidence_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "evidence_characters": len(text),
    }


def activepieces_sign_up(base, run_id):
    email = f"oss-lab-{run_id}@fixture.invalid"
    password = secrets.token_urlsafe(24)
    status, session = request_json(
        "POST", base + "/authentication/sign-up",
        payload={
            "email": email, "password": password,
            "firstName": "OSS", "lastName": "Integration Lab",
            "trackEvents": False, "newsLetter": False,
        },
        timeout=30,
    )
    require_2xx(status, "activepieces_signup")
    token = session.get("token")
    project_id = session.get("projectId")
    if not token:
        raise RuntimeError("activepieces_session_incomplete")
    if not project_id:
        status, platform = request_json(
            "POST", base + "/platforms",
            payload={"name": "Leadscanner OSS temporary platform"},
            headers={"Authorization": "Bearer " + token},
            timeout=30,
        )
        require_2xx(status, "activepieces_platform_create")
        token = platform.get("token") or token
        project_id = platform.get("projectId")
    if not project_id:
        raise RuntimeError("activepieces_project_missing")
    return {"token": token, "project_id": project_id}


def create_activepieces_flow(base, auth):
    headers = {"Authorization": "Bearer " + auth["token"]}
    status, pieces = request_json("GET", base + "/pieces", headers=headers)
    require_2xx(status, "activepieces_piece_registry")
    webhook = next((
        p for p in pieces
        if isinstance(p, dict) and p.get("name") == "@activepieces/piece-webhook"
    ), None)
    if not webhook or not webhook.get("version"):
        raise RuntimeError("activepieces_webhook_piece_unavailable")
    piece_version = "~" + str(webhook["version"])

    status, flow = request_json(
        "POST", base + "/flows",
        payload={"displayName": "Leadscanner OSS temporary handoff", "projectId": auth["project_id"]},
        headers=headers,
    )
    require_2xx(status, "activepieces_flow_create")
    flow_id = flow.get("id")
    if not flow_id:
        raise RuntimeError("activepieces_flow_id_missing")
    return flow_id, piece_version


def configure_activepieces_flow(base, auth, flow_id, piece_version):
    headers = {"Authorization": "Bearer " + auth["token"]}
    code = (
        "export const code = async (inputs) => {\n"
        "  const lead = inputs.lead || {};\n"
        "  const evidence = String(inputs.evidence || '');\n"
        "  return { company: String(lead.company || ''), domain: String(lead.domain || ''),"
        " evidence_sha256: String(inputs.evidenceSha256 || ''),"
        " evidence_characters: evidence.length, stage: 'activepieces_processed' };\n"
        "};\n"
    )
    imported = {
        "type": "IMPORT_FLOW",
        "request": {
            "displayName": "Leadscanner OSS temporary handoff",
            "schemaVersion": "17",
            "notes": [],
            "trigger": {
                "name": "trigger", "valid": True, "displayName": "Catch Webhook",
                "type": "PIECE_TRIGGER",
                "settings": {
                    "pieceName": "@activepieces/piece-webhook",
                    "pieceVersion": piece_version,
                    "triggerName": "catch_webhook",
                    "input": {"authType": "none", "authFields": {}},
                    "propertySettings": {
                        "authType": {"type": "MANUAL"},
                        "authFields": {"type": "MANUAL", "schema": {}},
                        "liveMarkdown": {"type": "MANUAL"},
                        "syncMarkdown": {"type": "MANUAL"},
                        "testMarkdown": {"type": "MANUAL"},
                    },
                    "sampleData": {},
                },
                "nextAction": {
                    "name": "step_1", "skip": False, "type": "CODE", "valid": True,
                    "displayName": "Prepare synthetic CRM payload",
                    "settings": {
                        "input": {
                            "lead": "{{trigger.body.lead}}",
                            "evidence": "{{trigger.body.evidence}}",
                            "evidenceSha256": "{{trigger.body.evidence_sha256}}",
                        },
                        "sampleData": {},
                        "sourceCode": {"packageJson": "{}", "code": code},
                        "errorHandlingOptions": NO_RETRY,
                    },
                    "nextAction": {
                        "name": "step_2", "skip": False, "type": "PIECE", "valid": True,
                        "displayName": "Return processed payload",
                        "settings": {
                            "input": {
                                "fields": {"body": "{{step_1}}", "status": 200, "headers": {}},
                                "respond": "stop", "responseType": "json",
                            },
                            "pieceName": "@activepieces/piece-webhook",
                            "actionName": "return_response",
                            "sampleData": {},
                            "pieceVersion": piece_version,
                            "propertySettings": {
                                "fields": {
                                    "type": "MANUAL",
                                    "schema": {
                                        "body": {"type": "JSON", "required": True, "displayName": "JSON Body"},
                                        "status": {"type": "NUMBER", "required": False, "displayName": "Status", "defaultValue": 200},
                                        "headers": {"type": "OBJECT", "required": False, "displayName": "Headers"},
                                    },
                                },
                                "respond": {"type": "MANUAL"},
                                "responseType": {"type": "MANUAL"},
                            },
                            "errorHandlingOptions": NO_RETRY,
                        },
                    },
                },
            },
        },
    }
    for payload in (
        imported,
        {"type": "LOCK_AND_PUBLISH", "request": {}},
        {"type": "CHANGE_STATUS", "request": {"status": "ENABLED"}},
    ):
        request_json("POST", base + "/flows/" + flow_id, payload=payload, headers=headers)

    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        status, current = request_json(
            "GET", base + "/flows/" + flow_id, headers=headers, allow_error=True
        )
        if 200 <= status < 300 and current.get("status") == "ENABLED":
            return
        time.sleep(2)
    raise RuntimeError("activepieces_flow_not_enabled")


def trigger_activepieces(base, flow_id, lead, crawl):
    status, result = request_json(
        "POST", base + "/webhooks/" + flow_id,
        payload={
            "lead": lead, "evidence": crawl["evidence"],
            "evidence_sha256": crawl["evidence_sha256"],
        },
        timeout=120,
    )
    require_2xx(status, "activepieces_webhook")
    if not isinstance(result, dict) or (
        result.get("company") != lead["company"]
        or result.get("domain") != FIXTURE_DOMAIN
        or result.get("evidence_sha256") != crawl["evidence_sha256"]
        or result.get("stage") != "activepieces_processed"
        or int(result.get("evidence_characters", 0)) <= 0
    ):
        raise RuntimeError("activepieces_payload_mismatch")
    return result


def twenty_login(base):
    origin = "http://localhost:3000"
    sign_in = graphql(
        base,
        """
        mutation SignIn($email: String!, $password: String!) {
          signIn(email: $email, password: $password) {
            availableWorkspaces {
              availableWorkspacesForSignIn {
                id
                displayName
                loginToken
              }
            }
          }
        }
        """,
        variables={"email": "tim@apple.dev", "password": "tim@apple.dev"},
        origin=origin,
    )
    workspaces = (
        sign_in.get("signIn", {})
        .get("availableWorkspaces", {})
        .get("availableWorkspacesForSignIn", [])
    )
    workspace = next(
        (row for row in workspaces if row.get("displayName") == "Apple" and row.get("loginToken")),
        None,
    )
    if workspace is None:
        raise RuntimeError("twenty_seeded_workspace_login_missing")

    tokens = graphql(
        base,
        """
        mutation GetAuthTokensFromLoginToken($loginToken: String!, $origin: String!) {
          getAuthTokensFromLoginToken(loginToken: $loginToken, origin: $origin) {
            tokens { accessOrWorkspaceAgnosticToken { token } }
          }
        }
        """,
        variables={"loginToken": workspace["loginToken"], "origin": origin},
        origin=origin,
    ).get("getAuthTokensFromLoginToken", {})
    token = tokens.get("tokens", {}).get("accessOrWorkspaceAgnosticToken", {}).get("token")
    if not token:
        raise RuntimeError("twenty_user_access_token_missing")
    return {"token": token, "origin": origin}


def twenty_create_api_key(base, user):
    roles = graphql(
        base,
        "query { getApiKeyRoles { id label } }",
        token=user["token"], origin=user["origin"],
    ).get("getApiKeyRoles", [])
    role = next(
        (row for row in roles if str(row.get("label", "")).strip().lower() == "admin"),
        None,
    )
    if role is None:
        raise RuntimeError("twenty_admin_api_key_role_unavailable")

    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat()
    created = graphql(
        base,
        """
        mutation CreateApiKey($input: CreateApiKeyInput!) {
          createApiKey(input: $input) { id name }
        }
        """,
        variables={"input": {
            "name": "Leadscanner OSS temporary runtime key",
            "expiresAt": expires_at, "roleId": role["id"],
        }},
        token=user["token"], origin=user["origin"],
    ).get("createApiKey")
    if not created or not created.get("id"):
        raise RuntimeError("twenty_api_key_create_failed")

    generated = graphql(
        base,
        """
        mutation GenerateApiKeyToken($apiKeyId: UUID!, $expiresAt: String!) {
          generateApiKeyToken(apiKeyId: $apiKeyId, expiresAt: $expiresAt) { token }
        }
        """,
        variables={"apiKeyId": created["id"], "expiresAt": expires_at},
        token=user["token"], origin=user["origin"],
    ).get("generateApiKeyToken")
    if not generated or not generated.get("token"):
        raise RuntimeError("twenty_api_key_token_missing")
    return {"id": created["id"], "token": generated["token"]}


def company_rows(response):
    data = response.get("data")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("companies", [])
    return []


def twenty_clear_prefilled_companies(base, api_key):
    headers = {"Authorization": "Bearer " + api_key}
    status, response = request_json("GET", base + "/rest/companies?limit=200", headers=headers)
    require_2xx(status, "twenty_company_inventory")
    companies = company_rows(response)
    if len(companies) > 50:
        raise RuntimeError("twenty_prefill_company_count_unexpected")
    removed = 0
    for row in companies:
        company_id = row.get("id")
        if not company_id:
            raise RuntimeError("twenty_prefill_company_id_missing")
        status, _ = request_json(
            "DELETE", base + "/rest/companies/" + company_id,
            headers=headers, allow_error=True,
        )
        if status not in {200, 202, 204, 404}:
            raise RuntimeError(f"twenty_prefill_cleanup_http_{status}")
        removed += 1
    status, remaining = request_json("GET", base + "/rest/companies?limit=200", headers=headers)
    require_2xx(status, "twenty_company_inventory_readback")
    if company_rows(remaining):
        raise RuntimeError("twenty_prefill_companies_remain")
    return removed


def twenty_create_company(base, api_key, company_name):
    status, created = request_json(
        "POST", base + "/rest/companies",
        payload={
            "name": company_name,
            "domainName": {
                "primaryLinkUrl": FIXTURE_DOMAIN,
                "primaryLinkLabel": FIXTURE_DOMAIN,
            },
        },
        headers={"Authorization": "Bearer " + api_key}, timeout=30,
    )
    require_2xx(status, "twenty_company_create")
    company_id = created.get("data", {}).get("createCompany", {}).get("id")
    if not company_id:
        raise RuntimeError("twenty_company_id_missing")
    return company_id


def twenty_verify_company(base, api_key, company_id, company_name):
    status, response = request_json(
        "GET", base + "/rest/companies/" + company_id,
        headers={"Authorization": "Bearer " + api_key}, timeout=30,
    )
    require_2xx(status, "twenty_company_readback")
    row = response.get("data", {}).get("company", {})
    domain = row.get("domainName") or {}
    if row.get("id") != company_id or row.get("name") != company_name:
        raise RuntimeError("twenty_company_readback_mismatch")
    if isinstance(domain, dict) and domain.get("primaryLinkUrl") != FIXTURE_DOMAIN:
        raise RuntimeError("twenty_company_domain_readback_mismatch")


def cleanup_activepieces(base, auth, flow_id):
    if not flow_id or not auth:
        return
    headers = {"Authorization": "Bearer " + auth["token"]}
    status, _ = request_json(
        "DELETE", base + "/flows/" + flow_id,
        headers=headers, allow_error=True,
    )
    if status not in {200, 202, 204, 404}:
        raise RuntimeError(f"activepieces_flow_cleanup_http_{status}")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        status, _ = request_json(
            "GET", base + "/flows/" + flow_id,
            headers=headers, allow_error=True,
        )
        if status in {404, 410}:
            return
        if not 200 <= status < 300:
            raise RuntimeError(f"activepieces_flow_cleanup_readback_http_{status}")
        time.sleep(2)
    raise RuntimeError("activepieces_flow_cleanup_not_verified")


def cleanup_twenty(base, user, api_key, company_id):
    if company_id and api_key:
        headers = {"Authorization": "Bearer " + api_key["token"]}
        status, _ = request_json(
            "DELETE", base + "/rest/companies/" + company_id,
            headers=headers, allow_error=True,
        )
        if status not in {200, 202, 204, 404}:
            raise RuntimeError(f"twenty_company_cleanup_http_{status}")
        status, response = request_json(
            "GET", base + "/rest/companies/" + company_id,
            headers=headers, allow_error=True,
        )
        if status not in {404, 410}:
            row = response.get("data", {}).get("company", {})
            if status != 200 or not row.get("deletedAt"):
                raise RuntimeError("twenty_company_cleanup_not_verified")

    if api_key and user:
        graphql(
            base,
            """
            mutation RevokeApiKey($input: RevokeApiKeyInput!) {
              revokeApiKey(input: $input) { id revokedAt }
            }
            """,
            variables={"input": {"id": api_key["id"]}},
            token=user["token"], origin=user["origin"],
        )
        status, _ = request_json(
            "GET", base + "/rest/companies?limit=1",
            headers={"Authorization": "Bearer " + api_key["token"]},
            allow_error=True,
        )
        if status not in {401, 403}:
            raise RuntimeError("twenty_api_key_revocation_not_verified")


def main():
    validate_runtime_permission()
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not run_id.isdigit():
        raise RuntimeError("github_run_id_missing")

    openprospector = local_base("OPENPROSPECTOR_API_URL", os.environ.get("OPENPROSPECTOR_API_URL"))
    crawl4ai = local_base("CRAWL4AI_API_URL", os.environ.get("CRAWL4AI_API_URL"))
    activepieces = local_base("ACTIVEPIECES_API_URL", os.environ.get("ACTIVEPIECES_API_URL"))
    twenty = local_base("TWENTY_BASE_URL", os.environ.get("TWENTY_BASE_URL"))
    crawl_token = os.environ.get("CRAWL4AI_API_TOKEN", "")
    if len(crawl_token) < 32:
        raise RuntimeError("crawl4ai_temporary_token_missing")

    ap_auth = None
    flow_id = None
    twenty_user = None
    twenty_key = None
    company_id = None
    cleanup_errors = []

    try:
        print("STAGE=openprospector_import_readback", file=sys.stderr, flush=True)
        lead = create_openprospector_lead(openprospector, run_id)
        print("STAGE=crawl4ai_fixed_fixture", file=sys.stderr, flush=True)
        crawl = crawl_fixture(crawl4ai, crawl_token)
        print("STAGE=activepieces_signup", file=sys.stderr, flush=True)
        ap_auth = activepieces_sign_up(activepieces, run_id)
        print("STAGE=activepieces_flow_create", file=sys.stderr, flush=True)
        flow_id, piece_version = create_activepieces_flow(activepieces, ap_auth)
        print("STAGE=activepieces_flow_configure_enable", file=sys.stderr, flush=True)
        configure_activepieces_flow(activepieces, ap_auth, flow_id, piece_version)
        print("STAGE=activepieces_webhook_execute", file=sys.stderr, flush=True)
        processed = trigger_activepieces(activepieces, flow_id, lead, crawl)

        print("STAGE=twenty_seeded_workspace_login", file=sys.stderr, flush=True)
        twenty_user = twenty_login(twenty)
        print("STAGE=twenty_api_key_create", file=sys.stderr, flush=True)
        twenty_key = twenty_create_api_key(twenty, twenty_user)
        print("STAGE=twenty_prefill_cleanup", file=sys.stderr, flush=True)
        prefilled_removed = twenty_clear_prefilled_companies(twenty, twenty_key["token"])
        print("STAGE=twenty_company_create_readback", file=sys.stderr, flush=True)
        company_id = twenty_create_company(twenty, twenty_key["token"], processed["company"])
        twenty_verify_company(twenty, twenty_key["token"], company_id, processed["company"])

        print(json.dumps({
            "openprospector": "synthetic_lead_imported_and_read_back",
            "crawl4ai": "fixed_example_domain_crawled",
            "crawl_evidence_characters": crawl["evidence_characters"],
            "crawl_evidence_sha256": crawl["evidence_sha256"],
            "activepieces": "temporary_flow_created_enabled_triggered_and_verified",
            "activepieces_flow_id": flow_id,
            "twenty": "temporary_workspace_company_created_and_read_back",
            "twenty_prefilled_demo_companies_removed": prefilled_removed,
            "twenty_company_id": company_id,
            "synthetic_domain": FIXTURE_DOMAIN,
            "real_provider_calls": 0,
            "outbound_emails": 0,
            "production_access": False,
        }, sort_keys=True))
    finally:
        try:
            cleanup_activepieces(activepieces, ap_auth, flow_id)
        except Exception as exc:
            cleanup_errors.append("activepieces:" + type(exc).__name__)
        try:
            cleanup_twenty(twenty, twenty_user, twenty_key, company_id)
        except Exception as exc:
            cleanup_errors.append("twenty:" + type(exc).__name__)
        if cleanup_errors:
            raise RuntimeError("temporary_resource_cleanup_failed:" + ",".join(cleanup_errors))

    print(json.dumps({
        "cleanup": "flow_deleted_company_deleted_api_key_revoked",
        "temporary_accounts_and_database_volumes_removed_by_workflow": True,
    }, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"INTEGRATED_RUNTIME_FAILED: {type(exc).__name__}:{exc}", file=sys.stderr)
        raise SystemExit(1)
