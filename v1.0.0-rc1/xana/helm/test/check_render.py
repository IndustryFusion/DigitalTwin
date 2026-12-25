#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Checks what the chart renders: where secrets come from, that none reach a ConfigMap, and the frontend's
nginx configuration.

    python helm/test/check_render.py helm/charts/xana-pdt

Needs Helm and PyYAML.
"""

import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

import yaml

SECRET_VALUE = "render-check-value"
CA_PATH = "/etc/xana/database-ca/ca.crt"


# Database credentials, as envs/iff-cluster.sh exports them, unless a check says otherwise. The password needs
# percent-encoding in a URL.
CREDENTIALS = ("backend.databaseCredentials.username=xana", "backend.databaseCredentials.password=p@ss:w/rd %+x")
ENCODED_PASSWORD = "p%40ss%3Aw%2Frd%20%25%2Bx"

# Sign-in on: Keycloak's address and the operator client's secret, which the backend then needs (one --set). With
# allowHttp, as the chart's default Ingress has no TLS Secret, so PUBLIC_URL is http; check_plain_http checks
# the render without it.
OPERATOR_SECRET = "operator-render-check-value"
SIGN_IN_HTTPS = f"backend.config.KEYCLOAK_URL=https://kc.example.org,backend.secret.KEYCLOAK_OPERATOR_CLIENT_SECRET={OPERATOR_SECRET}"
SIGN_IN = f"{SIGN_IN_HTTPS},allowHttp=true"


def flags_for(settings, credentials: bool) -> list[str]:
    flags = []
    for setting in (*CREDENTIALS, *settings) if credentials else settings:
        if setting.startswith("json:"):
            flags += ("--set-json", setting[5:])
        elif setting.startswith("backend.databaseCredentials."):
            # As JSON, so a comma, backslash or = in the value is taken as it is.
            key, value = setting.split("=", 1)
            flags += ("--set-json", f"{key}={json.dumps(value)}")
        else:
            flags += ("--set", setting)
    return flags


def render(chart: str, *settings: str, credentials: bool = True, raw: bool = False):
    flags = flags_for(settings, credentials)
    output = subprocess.run(["helm", "template", "x", chart, *flags], check=True, capture_output=True, text=True).stdout
    if raw:
        return output
    documents = [decoded(d) for d in yaml.safe_load_all(output) if d]
    return {f"{d['kind']}/{d['metadata']['name']}": d for d in documents}


def decoded(document: dict) -> dict:
    """A Secret's values, decoded from data; the chart writes data, so a key it drops is removed on apply."""
    if document.get("kind") == "Secret":
        assert "stringData" not in document, f"{document['metadata']['name']} uses stringData"
        document["stringData"] = {k: base64.b64decode(v).decode() for k, v in (document.get("data") or {}).items()}
    return document


def backend_container(rendered: dict[str, dict]) -> dict:
    return rendered["Deployment/x-backend"]["spec"]["template"]["spec"]["containers"][0]


def env_names(container: dict) -> set[str]:
    return {e["name"] for e in container.get("env", [])}


def secret_refs(container: dict) -> list[str]:
    return [e["secretRef"]["name"] for e in container.get("envFrom", []) if "secretRef" in e]


def credential_secrets(container: dict) -> list[str]:
    return [
        e["valueFrom"]["secretKeyRef"]["name"] for e in container["env"] if e["name"] in ("DB_USER", "DB_PASSWORD")
    ]


def check_operator_secret(chart: str) -> None:
    """From the shell: the credentials in the chart's own Secret, percent-encoded."""
    rendered = render(chart)
    container = backend_container(rendered)
    assert {"DB_USER", "DB_PASSWORD", "TIMESCALE_DB_URL", "POSTGRES_MEMORY_URL"} <= env_names(container)
    assert credential_secrets(container) == ["x-database"] * 2
    assert rendered["Secret/x-database"]["stringData"] == {"username": "xana", "password": ENCODED_PASSWORD}
    assert urllib.parse.unquote(ENCODED_PASSWORD) == "p@ss:w/rd %+x"
    urls = {e["name"]: e["value"] for e in container["env"] if e["name"].endswith("_URL")}
    assert urls["TIMESCALE_DB_URL"] == "postgresql://$(DB_USER):$(DB_PASSWORD)@acid-cluster.iff.svc.cluster.local:5432/tsdb"
    assert urls["POSTGRES_MEMORY_URL"] == "postgresql://$(DB_USER):$(DB_PASSWORD)@acid-cluster.iff.svc.cluster.local:5432/memory"
    assert not secret_refs(container)
    assert "Secret/x-backend" not in rendered


def check_copied_secret(chart: str) -> None:
    """The operator's Secret, read when deploying (here from test data), into the chart's Secret, percent-encoded."""
    rendered = render(chart, operator_secret("op", "p@ss:w/rd %+x"), credentials=False)
    assert credential_secrets(backend_container(rendered)) == ["x-database"] * 2
    assert rendered["Secret/x-database"]["stringData"] == {"username": "op", "password": ENCODED_PASSWORD}
    # Credentials given win over the operator's Secret.
    rendered = render(chart, operator_secret("op", "other"))
    assert rendered["Secret/x-database"]["stringData"]["username"] == "xana"


def check_no_credentials(chart: str) -> None:
    # With a cluster to read from, and nothing found there.
    error = render_error(chart, "json:testLookups={}", credentials=False)
    for named in ("no database credentials: Secret ngb.acid-cluster.credentials in namespace iff not found",
                  "DATABASE_USERNAME and DATABASE_PASSWORD", "databaseCredentialsSecret",
                  "TIMESCALE_DB_URL and POSTGRES_MEMORY_URL"):
        assert named in error, error
    error = render_error(chart, 'json:testLookups={"iff/ngb.acid-cluster.credentials":{"username":"op"}}',
                         credentials=False)
    assert "key password not in Secret ngb.acid-cluster.credentials in namespace iff" in error, error
    error = render_error(chart, "backend.databaseCredentials.username=xana", credentials=False)
    assert "DATABASE_USERNAME is set but DATABASE_PASSWORD isn't" in error, error
    error = render_error(chart, "backend.databaseCredentials.password=x", credentials=False)
    assert "DATABASE_PASSWORD is set but DATABASE_USERNAME isn't" in error, error
    # Both URLs given: no credentials needed.
    render(chart, "json:testLookups={}", f"backend.secret.TIMESCALE_DB_URL={SECRET_VALUE}",
           f"backend.secret.POSTGRES_MEMORY_URL={SECRET_VALUE}", credentials=False)


def check_offline(chart: str) -> None:
    """Without a cluster, nothing is read, the Secrets say so, and nothing stops that apply would pass."""
    rendered = render(chart, "backend.config.CALLBACK_BASE_URL=http://x", "backend.config.GATEWAY_URL=http://g",
                      "backend.config.GATEWAY_KEYCLOAK_URL=http://k",
                      f"json:backend.secretLookups=[{lookup('EVENT_WEBHOOK_SECRET')},{lookup('SETTINGS_ENCRYPTION_KEY')}]",
                      credentials=False, raw=True)
    database = rendered.split("name: x-database")[0].rsplit("---", 1)[-1]
    assert "The platform's Secrets weren't read: this render had no cluster" in database, database
    assert "Not read: the database credentials, from Secret ngb.acid-cluster.credentials." in database, database
    assert "# Not read: EVENT_WEBHOOK_SECRET, SETTINGS_ENCRYPTION_KEY." in rendered, rendered


def check_special_characters(chart: str) -> None:
    for password in ("a b", "a+b", "%41", "x@y:z/w?#[]!$&'()*,;=", "ümlaut", "$(DB_USER)"):
        stored = render(chart, "backend.databaseCredentials.username=xana",
                        f"backend.databaseCredentials.password={password}", credentials=False
                        )["Secret/x-database"]["stringData"]["password"]
        assert urllib.parse.unquote(stored) == password, (password, stored)
        assert re.fullmatch(r"[A-Za-z0-9._~%-]*", stored), stored


def check_only_own_secrets(chart: str) -> None:
    """Every Secret the Pods and the Ingress name is one the chart renders, unless configured: these resolve in
    the release's namespace, so a configured one has to be there."""
    def named(rendered: dict) -> set[str]:
        names = set()
        for kind_name, d in rendered.items():
            if kind_name.startswith("Ingress/"):
                names |= {t["secretName"] for t in d["spec"].get("tls", []) if t.get("secretName")}
            if not kind_name.startswith("Deployment/"):
                continue
            spec = d["spec"]["template"]["spec"]
            names |= {s["name"] for s in spec.get("imagePullSecrets", [])}
            names |= {v["secret"]["secretName"] for v in spec.get("volumes", []) if "secret" in v}
            for c in spec["containers"]:
                names |= set(secret_refs(c))
                names |= {e["valueFrom"]["secretKeyRef"]["name"] for e in c.get("env", [])
                          if "secretKeyRef" in e.get("valueFrom", {})}
        return names

    for settings, configured in (
        ((), set()),
        ((f"backend.secret.ANTHROPIC_API_KEY={SECRET_VALUE}",), set()),
        # A lookup is copied into the backend's Secret, so the Pod names no other Secret for it.
        (("backend.postgresCredential.caSecret=db-ca", f"json:backend.secretLookups=[{lookup('ALERTA_API_KEY')}]",
          'json:testLookups={"iff/s":{"k":"v"}}'), {"db-ca"}),
        # As the production environment sets it, and a pull Secret.
        (("ingress.tlsSecret=xana-tls", 'json:imagePullSecrets=[{"name":"registry-pull"}]'), {"xana-tls", "registry-pull"}),
    ):
        rendered = render(chart, *settings)
        own = {n.split("/", 1)[1] for n in rendered if n.startswith("Secret/")}
        assert named(rendered) - own == configured, (settings, named(rendered), own)


def check_credentials_restart(chart: str) -> None:
    def checksum(password: str) -> str:
        rendered = render(chart, "backend.databaseCredentials.username=xana",
                          f"backend.databaseCredentials.password={password}", credentials=False)
        return rendered["Deployment/x-backend"]["spec"]["template"]["metadata"]["annotations"]["checksum/database"]
    assert checksum("one") != checksum("two")


def check_secrets_with_operator_secret(chart: str) -> None:
    rendered = render(chart, f"backend.secret.ANTHROPIC_API_KEY={SECRET_VALUE}")
    container = backend_container(rendered)
    assert secret_refs(container) == ["x-backend"]
    assert "TIMESCALE_DB_URL" in env_names(container)
    assert rendered["Secret/x-backend"]["stringData"]["ANTHROPIC_API_KEY"] == SECRET_VALUE


def check_one_url_given(chart: str) -> None:
    rendered = render(chart, f"backend.secret.TIMESCALE_DB_URL={SECRET_VALUE}")
    names = env_names(backend_container(rendered))
    assert "TIMESCALE_DB_URL" not in names and "POSTGRES_MEMORY_URL" in names


def check_urls_given(chart: str) -> None:
    rendered = render(
        chart, f"backend.secret.TIMESCALE_DB_URL={SECRET_VALUE}", f"backend.secret.POSTGRES_MEMORY_URL={SECRET_VALUE}"
    )
    container = backend_container(rendered)
    assert secret_refs(container) == ["x-backend"]
    assert not env_names(container)


def operator_secret(username: str, password: str) -> str:
    return "json:testLookups=" + json.dumps({"iff/ngb.acid-cluster.credentials": {"username": username, "password": password}})


def check_secret_lookups(chart: str) -> None:
    """Shell or file (backend.secret) first, then a lookup, which is copied into the backend's Secret."""
    data = {"iff/ngb.acid-cluster.credentials": {"username": "op", "password": "pw"},
            "iff/alerta": {"alerta-admin-key": "looked-up-alerta"}, "xana-pdt/mine": {"openai": "looked-up-openai"},
            "iff/other": {"k": "looked-up-other"}}
    lookups = (
        'json:backend.secretLookups=[{"variable":"ALERTA_API_KEY","secret":"alerta","key":"alerta-admin-key"},'
        '{"variable":"OPENAI_API_KEY","secret":"mine","key":"openai","namespace":"xana-pdt"},'
        '{"variable":"LANGFUSE_HOST_UNUSED","secret":"missing","key":"k"}]'
    )
    rendered = render(chart, lookups, "json:testLookups=" + json.dumps(data))
    secret = rendered["Secret/x-backend"]["stringData"]
    assert secret["ALERTA_API_KEY"] == "looked-up-alerta"
    assert secret["OPENAI_API_KEY"] == "looked-up-openai"  # from the entry's own namespace
    assert "LANGFUSE_HOST_UNUSED" not in secret  # not found, and nothing needs it
    refs = {e["valueFrom"]["secretKeyRef"]["name"] for e in backend_container(rendered)["env"] if "valueFrom" in e}
    assert refs == {"x-database"}, refs  # the Pod reads no looked-up Secret itself
    # The shell or the file wins over a lookup.
    rendered = render(chart, lookups, "json:testLookups=" + json.dumps(data),
                      f"backend.secret.OPENAI_API_KEY={SECRET_VALUE}")
    assert rendered["Secret/x-backend"]["stringData"]["OPENAI_API_KEY"] == SECRET_VALUE


def render_error(chart: str, *settings: str, credentials: bool = True) -> str:
    flags = flags_for(settings, credentials)
    result = subprocess.run(["helm", "template", "x", chart, *flags], capture_output=True, text=True)
    assert result.returncode != 0, f"rendered with {settings}"
    return result.stderr


def lookup(variable: str) -> str:
    return '{"variable":"%s","secret":"s","key":"k"}' % variable


def check_secret_lookups_refused(chart: str) -> None:
    error = render_error(chart, f"json:backend.secretLookups=[{lookup('ALERTA_API_KEY')},{lookup('ALERTA_API_KEY')}]")
    assert "secretLookups lists ALERTA_API_KEY more than once" in error, error
    for variable in ("DB_USER", "DB_PASSWORD"):
        error = render_error(chart, f"json:backend.secretLookups=[{lookup(variable)}]")
        assert f"secretLookups can't set {variable}: the chart sets it" in error, error
    # A URL from a lookup isn't built, with a cluster or without one.
    for test in ('json:testLookups={"iff/s":{"k":"postgresql://looked-up"}}', None):
        rendered = render(chart, f"json:backend.secretLookups=[{lookup('TIMESCALE_DB_URL')}]", *([test] if test else []))
        names = [e["name"] for e in backend_container(rendered)["env"]]
        assert "TIMESCALE_DB_URL" not in names and {"DB_USER", "POSTGRES_MEMORY_URL"} <= set(names), names
    # Both URLs from lookups: nothing is built, and no credentials are needed.
    rendered = render(chart, f"json:backend.secretLookups=[{lookup('TIMESCALE_DB_URL')},{lookup('POSTGRES_MEMORY_URL')}]",
                      'json:testLookups={"iff/s":{"k":"postgresql://looked-up"}}', credentials=False)
    assert not env_names(backend_container(rendered))


def render_notes(chart: str, *flags: str) -> str:
    """Renders NOTES.txt offline: helm template leaves it out, so a copy of the chart includes it in a ConfigMap."""
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "chart"
        shutil.copytree(chart, copy)
        notes = (copy / "templates/NOTES.txt").read_text()
        (copy / "templates/_notes_check.tpl").write_text('{{- define "notes-check" -}}' + notes + "{{- end }}")
        (copy / "templates/notes-check.yaml").write_text(
            'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: notes-check\n'
            'data:\n  notes: {{ include "notes-check" . | quote }}\n'
        )
        output = subprocess.run(
            ["helm", "template", "x", str(copy), "--show-only", "templates/notes-check.yaml", *flags_for((), True), *flags],
            check=True, capture_output=True, text=True,
        ).stdout
    return yaml.safe_load(output)["data"]["notes"]


def check_notes_list_used_lookups(chart: str) -> None:
    data = {"iff/s": {"k": "looked-up"}}
    notes = render_notes(
        chart,
        "--set-json", f"backend.secretLookups=[{lookup('ALERTA_API_KEY')},{lookup('OPENAI_API_KEY')},"
                      '{"variable":"GATEWAY_CLIENT_SECRET","secret":"gone","key":"k"}]',
        "--set", f"backend.secret.OPENAI_API_KEY={SECRET_VALUE}", "--set-json", "testLookups=" + json.dumps(data),
    )
    assert "ALERTA_API_KEY was read from key k of Secret s in namespace iff" in notes, notes
    assert "OPENAI_API_KEY" not in notes, notes
    assert "GATEWAY_CLIENT_SECRET wasn't read: Secret gone in namespace iff not found" in notes, notes
    assert "kept in\nSecret x-database" in notes, notes
    notes = render_notes(chart, "--set", "backend.databaseCredentials.username=", "--set",
                         "backend.databaseCredentials.password=", "--set-json",
                         "testLookups=" + json.dumps({"iff/ngb.acid-cluster.credentials": {"username": "u", "password": "p"}}))
    assert "read from Secret ngb.acid-cluster.credentials in namespace iff" in notes, notes


FERNET_KEY = "r8kO0dYd9Oq6K3WkLz8m2N1pQ4sT7vX0yB5cE8fH2jA="
# Each check the backend makes when it starts, made when deploying: the settings, and the backend's message.
PAIRS = (
    (("backend.config.LLM_PROVIDER=anthropic",), "ANTHROPIC_API_KEY is required when LLM_PROVIDER is anthropic"),
    (("backend.config.LLM_PROVIDER=openai",),
     "OPENAI_API_KEY is required when LLM_PROVIDER is openai without OPENAI_BASE_URL"),
    (("backend.config.GATEWAY_URL=http://g", "backend.config.GATEWAY_KEYCLOAK_URL=http://k"),
     "SETTINGS_ENCRYPTION_KEY is required when GATEWAY_URL is set. Make one with: "
     "python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"),
    (("backend.secret.SETTINGS_ENCRYPTION_KEY=not-a-key",), "SETTINGS_ENCRYPTION_KEY is not a valid key."),
    (("backend.config.GATEWAY_URL=http://g", f"backend.secret.SETTINGS_ENCRYPTION_KEY={FERNET_KEY}"),
     "GATEWAY_KEYCLOAK_URL is required when GATEWAY_URL is set"),
    (("backend.config.CALLBACK_BASE_URL=http://c",), "EVENT_WEBHOOK_SECRET is required when CALLBACK_BASE_URL is set"),
    (("backend.config.KEYCLOAK_SERVICE_CLIENT_ID=x", "backend.config.KEYCLOAK_URL=http://k"),
     "KEYCLOAK_SERVICE_CLIENT_ID and KEYCLOAK_SERVICE_CLIENT_SECRET must be set together"),
    (("backend.secret.KEYCLOAK_SERVICE_CLIENT_SECRET=x",),
     "KEYCLOAK_SERVICE_CLIENT_ID and KEYCLOAK_SERVICE_CLIENT_SECRET must be set together"),
    (("backend.config.KEYCLOAK_SERVICE_CLIENT_ID=x", "backend.secret.KEYCLOAK_SERVICE_CLIENT_SECRET=x"),
     "KEYCLOAK_URL is required when KEYCLOAK_SERVICE_CLIENT_ID is set"),
    (("backend.config.KEYCLOAK_USER_ADMIN_CLIENT_ID=x", "backend.config.KEYCLOAK_URL=http://k"),
     "KEYCLOAK_USER_ADMIN_CLIENT_ID and KEYCLOAK_USER_ADMIN_CLIENT_SECRET must be set together"),
    (("backend.config.KEYCLOAK_URL=http://k",), "KEYCLOAK_OPERATOR_CLIENT_SECRET is required when KEYCLOAK_URL is set"),
    (("backend.config.KEYCLOAK_URL=http://k", "backend.secret.KEYCLOAK_OPERATOR_CLIENT_SECRET=x", "ingress.host="),
     "PUBLIC_URL is required when KEYCLOAK_URL is set"),
    (("backend.config.KEYCLOAK_URL=http://k", "backend.secret.KEYCLOAK_OPERATOR_CLIENT_SECRET=x",
      "backend.config.PUBLIC_URL=https://x/?a=b"),
     "must be an http or https address without a query, for example https://xana.example.org"),
    (("backend.secret.LANGFUSE_PUBLIC_KEY=x",), "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must be set together"),
    (("backend.config.ALERTA_URL=http://alerta:8080",),
     "must end in /api, for example http://alerta:8080/api; without it, Alerta answers with its web page"),
    (("backend.config.FUSEKI_DATASET=a b",), "must be a dataset name (letters, digits, dashes, underscores)"),
    (("backend.config.TIMESCALE_TABLE=a-b",), "must be a table name (letters, digits, underscores, optional schema)"),
    (("backend.secret.ALERTA_API_KEY=a b",), "must not contain spaces or line breaks"),
)


def check_paired_settings(chart: str) -> None:
    config = (Path(__file__).resolve().parents[2] / "backend/app/config.py").read_text()
    for settings, message in PAIRS:
        error = render_error(chart, *settings)
        assert message in error, (settings, error)
        # The backend's own words, so the two stay in step. Python adds the key-making hint from a constant.
        assert message.split(". Make one with")[0].rstrip(".") in config, message
    assert "Make one with: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'" in config
    # Satisfied: each passes with what it needs.
    render(chart, "backend.config.GATEWAY_URL=http://g", "backend.config.GATEWAY_KEYCLOAK_URL=http://k",
           f"backend.secret.SETTINGS_ENCRYPTION_KEY={FERNET_KEY}", "backend.config.CALLBACK_BASE_URL=http://c",
           "backend.secret.EVENT_WEBHOOK_SECRET=w", "backend.config.LLM_PROVIDER=openai",
           "backend.config.OPENAI_BASE_URL=http://o")
    # A secret a lookup would give counts as present without a cluster, and as missing when the lookup found
    # nothing.
    entry = f"json:backend.secretLookups=[{lookup('EVENT_WEBHOOK_SECRET')}]"
    render(chart, "backend.config.CALLBACK_BASE_URL=http://c", entry)
    error = render_error(chart, "backend.config.CALLBACK_BASE_URL=http://c", entry, "json:testLookups={}")
    assert "EVENT_WEBHOOK_SECRET is required when CALLBACK_BASE_URL is set" in error, error
    render(chart, "backend.config.CALLBACK_BASE_URL=http://c", entry, 'json:testLookups={"iff/s":{"k":"w"}}')


def check_no_secret_in_a_config_map(chart: str) -> None:
    for settings in (
        [f"backend.secret.ANTHROPIC_API_KEY={SECRET_VALUE}"],
        [f"backend.secret.TIMESCALE_DB_URL={SECRET_VALUE}", f"backend.secret.POSTGRES_MEMORY_URL={SECRET_VALUE}"],
    ):
        for name, document in render(chart, *settings).items():
            if name.startswith("ConfigMap/"):
                assert SECRET_VALUE not in str(document), name
            if name.startswith("Deployment/"):
                assert SECRET_VALUE not in str(document["spec"]["template"]["spec"]["containers"]), name


def check_machine_events_settings(chart: str) -> None:
    rendered = render(
        chart,
        "backend.config.CALLBACK_BASE_URL=http://x-backend:8000",
        f"backend.secret.EVENT_WEBHOOK_SECRET={SECRET_VALUE}",
        f"backend.secret.KEYCLOAK_SERVICE_CLIENT_SECRET={SECRET_VALUE}",
        "backend.config.KEYCLOAK_SERVICE_CLIENT_ID=xana-events", SIGN_IN,
    )
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["CALLBACK_BASE_URL"] == "http://x-backend:8000"
    assert SECRET_VALUE not in str(config)
    assert SECRET_VALUE not in str(rendered["Deployment/x-backend"])
    assert set(rendered["Secret/x-backend"]["stringData"]) >= {"EVENT_WEBHOOK_SECRET", "KEYCLOAK_SERVICE_CLIENT_SECRET"}


SERVICE_CLIENT_LOOKUP = ('backend.secretLookups=[{"variable":"KEYCLOAK_SERVICE_CLIENT_SECRET",'
                         '"secret":"keycloak-client-secret-xana","key":"CLIENT_SECRET","namespace":"$platformNamespace"}]')
OPERATOR_LOOKUP = ('backend.secretLookups=[{"variable":"KEYCLOAK_OPERATOR_CLIENT_SECRET",'
                   '"secret":"keycloak-client-secret-xana-operator","key":"CLIENT_SECRET","namespace":"$platformNamespace"}]')


def platform_client(found: bool) -> str:
    data = {"iff/keycloak-client-secret-xana": {"CLIENT_ID": "xana", "CLIENT_SECRET": SECRET_VALUE}} if found else {}
    return "testLookups=" + json.dumps(data)


def client_notes(chart: str, found: bool) -> str:
    return render_notes(chart, "--set-json", SERVICE_CLIENT_LOOKUP, "--set-json", platform_client(found), "--set", SIGN_IN)


def check_platform_service_client(chart: str) -> None:
    """The platform's client xana by default, when its Secret is found and no other client is given."""
    # Found: the secret goes to the backend's Secret, the ID xana to its ConfigMap, and the secret to no ConfigMap.
    rendered = render(chart, f"json:{SERVICE_CLIENT_LOOKUP}", f"json:{platform_client(True)}", SIGN_IN)
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["KEYCLOAK_SERVICE_CLIENT_ID"] == "xana", config
    assert rendered["Secret/x-backend"]["stringData"]["KEYCLOAK_SERVICE_CLIENT_SECRET"] == SECRET_VALUE
    for name, document in rendered.items():
        if name.startswith("ConfigMap/"):
            assert SECRET_VALUE not in str(document), name
    notes = client_notes(chart, True)
    assert "live updates are off" not in notes, notes

    # Not found: the render succeeds, neither variable is set, and NOTES says what is off and why.
    rendered = render(chart, f"json:{SERVICE_CLIENT_LOOKUP}", f"json:{platform_client(False)}", SIGN_IN)
    assert "KEYCLOAK_SERVICE_CLIENT_ID" not in rendered["ConfigMap/x-backend"]["data"]
    assert "KEYCLOAK_SERVICE_CLIENT_SECRET" not in rendered.get("Secret/x-backend", {}).get("stringData", {})
    notes = client_notes(chart, False)
    assert "Machine events and live updates are off until the platform has the client xana" in notes, notes
    assert "keycloak-client-secret-xana" in notes, notes

    # Another client, given in the shell or the environment file, wins over the default and the lookup.
    rendered = render(chart, f"json:{SERVICE_CLIENT_LOOKUP}", f"json:{platform_client(True)}", SIGN_IN,
                      "backend.config.KEYCLOAK_SERVICE_CLIENT_ID=xana-events", "backend.secret.KEYCLOAK_SERVICE_CLIENT_SECRET=other")
    assert rendered["ConfigMap/x-backend"]["data"]["KEYCLOAK_SERVICE_CLIENT_ID"] == "xana-events"
    assert rendered["Secret/x-backend"]["stringData"]["KEYCLOAK_SERVICE_CLIENT_SECRET"] == "other"

    # The secret alone from the shell, as helm/envs/iff-cluster.sh exports it from the same Secret: the ID is xana.
    rendered = render(chart, SIGN_IN, "backend.secret.KEYCLOAK_SERVICE_CLIENT_SECRET=from-shell")
    assert rendered["ConfigMap/x-backend"]["data"]["KEYCLOAK_SERVICE_CLIENT_ID"] == "xana"

    # Without a cluster: it renders, with no service client set.
    rendered = render(chart, f"json:{SERVICE_CLIENT_LOOKUP}", SIGN_IN)
    assert "KEYCLOAK_SERVICE_CLIENT_ID" not in rendered["ConfigMap/x-backend"]["data"]

    # Sign-in off: a service client is of no use, so a Secret found is neither copied nor stops the render.
    rendered = render(chart, f"json:{SERVICE_CLIENT_LOOKUP}", f"json:{platform_client(True)}")
    assert "KEYCLOAK_SERVICE_CLIENT_ID" not in rendered["ConfigMap/x-backend"]["data"]
    assert "KEYCLOAK_SERVICE_CLIENT_SECRET" not in rendered.get("Secret/x-backend", {}).get("stringData", {})


USER_ADMIN_LOOKUP = ('backend.secretLookups=[{"variable":"KEYCLOAK_USER_ADMIN_CLIENT_SECRET",'
                     '"secret":"keycloak-client-secret-xana-user-admin","key":"CLIENT_SECRET",'
                     '"namespace":"$platformNamespace"}]')
USER_ADMIN = "backend.config.KEYCLOAK_USER_ADMIN_CLIENT_ID=xana-user-admin"
USER_ADMIN_NAMES = ("backend.config.TENANT_ADMIN_ROLE=Tenant-Admin", "backend.config.KEYCLOAK_FUSEKI_CLIENT_ID=fuseki")


def user_admin_secret(found: bool) -> str:
    data = {"iff/keycloak-client-secret-xana-user-admin": {"CLIENT_ID": "xana-user-admin", "CLIENT_SECRET": SECRET_VALUE}}
    return "testLookups=" + json.dumps(data if found else {})


def check_user_management(chart: str) -> None:
    """The user management client: its ID and names in the ConfigMap, its secret from the platform's Secret, only
    with the ID and sign-in on; the render stops when only the ID is there."""
    # On a platform with the client: the secret from keycloak-client-secret-xana-user-admin, the rest configured.
    rendered = render(chart, f"json:{USER_ADMIN_LOOKUP}", f"json:{user_admin_secret(True)}", SIGN_IN, USER_ADMIN,
                      *USER_ADMIN_NAMES)
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["KEYCLOAK_USER_ADMIN_CLIENT_ID"] == "xana-user-admin", config
    assert (config["TENANT_ADMIN_ROLE"], config["KEYCLOAK_FUSEKI_CLIENT_ID"]) == ("Tenant-Admin", "fuseki")
    assert rendered["Secret/x-backend"]["stringData"]["KEYCLOAK_USER_ADMIN_CLIENT_SECRET"] == SECRET_VALUE
    for name, document in rendered.items():
        if name.startswith("ConfigMap/"):
            assert SECRET_VALUE not in str(document), name
        if name.startswith("Deployment/"):
            assert SECRET_VALUE not in str(document["spec"]["template"]["spec"]["containers"]), name
    notes = render_notes(chart, "--set-json", USER_ADMIN_LOOKUP, "--set-json", user_admin_secret(True), "--set",
                         SIGN_IN, "--set", USER_ADMIN)
    assert "KEYCLOAK_USER_ADMIN_CLIENT_SECRET was read from key CLIENT_SECRET of Secret " \
           "keycloak-client-secret-xana-user-admin in namespace iff" in notes, notes

    # Only the ID: no secret given or found stops the render with the backend's message.
    error = render_error(chart, f"json:{USER_ADMIN_LOOKUP}", f"json:{user_admin_secret(False)}", SIGN_IN, USER_ADMIN)
    assert "KEYCLOAK_USER_ADMIN_CLIENT_ID and KEYCLOAK_USER_ADMIN_CLIENT_SECRET must be set together" in error, error

    # Off by default: without the ID nothing is passed for the client, and nothing is looked up for it.
    for found in (True, False):
        rendered = render(chart, f"json:{USER_ADMIN_LOOKUP}", f"json:{user_admin_secret(found)}", SIGN_IN)
        assert "KEYCLOAK_USER_ADMIN_CLIENT_ID" not in rendered["ConfigMap/x-backend"]["data"]
        assert "KEYCLOAK_USER_ADMIN_CLIENT_SECRET" not in rendered.get("Secret/x-backend", {}).get("stringData", {})
        notes = render_notes(chart, "--set-json", USER_ADMIN_LOOKUP, "--set-json", user_admin_secret(found), "--set",
                             SIGN_IN)
        assert "KEYCLOAK_USER_ADMIN_CLIENT_SECRET" not in notes, notes
    # The secret alone, as helm/envs/iff-cluster.sh exports it on any platform with the client: left out.
    rendered = render(chart, SIGN_IN, f"backend.secret.KEYCLOAK_USER_ADMIN_CLIENT_SECRET={SECRET_VALUE}")
    assert "KEYCLOAK_USER_ADMIN_CLIENT_SECRET" not in rendered.get("Secret/x-backend", {}).get("stringData", {})

    # Only with sign-in on: with sign-in off the client is of no use, so neither its ID nor a secret is passed.
    rendered = render(chart, f"json:{USER_ADMIN_LOOKUP}", f"json:{user_admin_secret(True)}", USER_ADMIN)
    assert "KEYCLOAK_USER_ADMIN_CLIENT_ID" not in rendered["ConfigMap/x-backend"]["data"]
    assert "KEYCLOAK_USER_ADMIN_CLIENT_SECRET" not in rendered.get("Secret/x-backend", {}).get("stringData", {})

    # Without a cluster: it renders with the ID; the secret is read when deploying.
    rendered = render(chart, f"json:{USER_ADMIN_LOOKUP}", SIGN_IN, USER_ADMIN)
    assert rendered["ConfigMap/x-backend"]["data"]["KEYCLOAK_USER_ADMIN_CLIENT_ID"] == "xana-user-admin"


def operator_client(found: bool) -> str:
    data = {"iff/keycloak-client-secret-xana-operator": {"CLIENT_ID": "xana-operator", "CLIENT_SECRET": SECRET_VALUE}}
    return f"testLookups={json.dumps(data if found else {})}"


def check_operator_client(chart: str) -> None:
    """The client operators sign in through: its ID and the secret read from the platform, only with sign-in on."""
    keycloak = "backend.config.KEYCLOAK_URL=https://kc.example.org"
    ingress = ("ingress.host=xana.local", "ingress.tlsSecret=", "allowHttp=true")
    rendered = render(chart, f"json:{OPERATOR_LOOKUP}", f"json:{operator_client(True)}", keycloak, *ingress)
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["KEYCLOAK_OPERATOR_CLIENT_ID"] == "xana-operator", config
    assert config["PUBLIC_URL"] == "http://xana.local", config
    assert rendered["Secret/x-backend"]["stringData"]["KEYCLOAK_OPERATOR_CLIENT_SECRET"] == SECRET_VALUE
    assert all(SECRET_VALUE not in str(d.get("data")) for k, d in rendered.items() if k.startswith("ConfigMap/"))

    # The platform without the client: the backend's message.
    error = render_error(chart, f"json:{OPERATOR_LOOKUP}", f"json:{operator_client(False)}", keycloak, *ingress)
    assert "KEYCLOAK_OPERATOR_CLIENT_SECRET is required when KEYCLOAK_URL is set" in error, error

    # Sign-in off: nothing of the client and no address, even where the platform has the client.
    rendered = render(chart, f"json:{OPERATOR_LOOKUP}", f"json:{operator_client(True)}",
                      "backend.config.KEYCLOAK_PUBLIC_URL=https://login.example.org")
    config = rendered["ConfigMap/x-backend"]["data"]
    assert not {"KEYCLOAK_OPERATOR_CLIENT_ID", "PUBLIC_URL", "KEYCLOAK_PUBLIC_URL"} & set(config), config
    assert "KEYCLOAK_OPERATOR_CLIENT_SECRET" not in rendered.get("Secret/x-backend", {}).get("stringData", {})

    # Without a cluster: it renders; the secret is read when deploying.
    raw = render(chart, f"json:{OPERATOR_LOOKUP}", keycloak, "backend.config.PUBLIC_URL=https://xana.example.org",
                 raw=True)
    assert "Not read: KEYCLOAK_OPERATOR_CLIENT_SECRET" in raw, raw

    # Another client, given.
    config = render(chart, SIGN_IN, "backend.config.KEYCLOAK_OPERATOR_CLIENT_ID=my-operators")["ConfigMap/x-backend"]["data"]
    assert config["KEYCLOAK_OPERATOR_CLIENT_ID"] == "my-operators"


def check_public_url(chart: str) -> None:
    """XANA's address: given, else from the Ingress, https with a TLS Secret; Keycloak's for browsers when given."""
    def config(*settings: str) -> dict:
        return render(chart, SIGN_IN, *settings)["ConfigMap/x-backend"]["data"]

    assert config("ingress.host=xana.example.org", "ingress.tlsSecret=xana-tls")["PUBLIC_URL"] == "https://xana.example.org"
    assert config("ingress.host=xana.local")["PUBLIC_URL"] == "http://xana.local"
    given = config("backend.config.PUBLIC_URL=https://xana.example.org/", "ingress.host=other.example.org")
    assert given["PUBLIC_URL"] == "https://xana.example.org/"
    assert list(given).count("PUBLIC_URL") == 1
    assert "KEYCLOAK_PUBLIC_URL" not in config()
    assert config("backend.config.KEYCLOAK_PUBLIC_URL=https://login.example.org/auth")["KEYCLOAK_PUBLIC_URL"] == "https://login.example.org/auth"
    error = render_error(chart, SIGN_IN, "ingress.host=")
    assert "PUBLIC_URL is required when KEYCLOAK_URL is set" in error, error


def check_plain_http(chart: str) -> None:
    """Plain http with sign-in on only with allowHttp (gh-36-operator-sessions, decision 17)."""
    lookups = f"json:{operator_client(True)}"

    # No TLS Secret: PUBLIC_URL would be http.
    error = render_error(chart, f"json:{OPERATOR_LOOKUP}", lookups, "backend.config.KEYCLOAK_URL=https://keycloak.example.org/auth",
                         "ingress.host=xana.example.org", "ingress.tlsSecret=")
    assert "PUBLIC_URL would be http://xana.example.org" in error, error
    assert all(name in error for name in ("ingressTlsSecret", "publicUrl", "allowHttp")), error

    # An http publicUrl, given.
    error = render_error(chart, SIGN_IN_HTTPS, "backend.config.PUBLIC_URL=http://xana.example.org")
    assert "publicUrl (PUBLIC_URL) is an http address" in error and "allowHttp" in error, error

    # Keycloak over plain http, and its address for browsers.
    https_xana = "backend.config.PUBLIC_URL=https://xana.example.org"
    error = render_error(chart, f"json:{OPERATOR_LOOKUP}", lookups, https_xana,
                         "backend.config.KEYCLOAK_URL=http://keycloak-service.iff.svc.cluster.local:8080/auth")
    assert "keycloakUrl (KEYCLOAK_URL) is an http address" in error and "allowHttp" in error, error
    error = render_error(chart, SIGN_IN_HTTPS, https_xana, "backend.config.KEYCLOAK_PUBLIC_URL=http://login.example.org")
    assert "keycloakPublicUrl (KEYCLOAK_PUBLIC_URL) is an http address" in error, error

    # A local cluster: allowed, and the backend is told.
    config = render(chart, f"json:{OPERATOR_LOOKUP}", lookups, "allowHttp=true", "backend.config.KEYCLOAK_URL=http://keycloak.local/auth",
                    "ingress.host=xana.local", "ingress.tlsSecret=")["ConfigMap/x-backend"]["data"]
    assert (config["PUBLIC_URL"], config["KEYCLOAK_ALLOW_HTTP"]) == ("http://xana.local", "true"), config

    # Only XANA's address over http, with allowHttp: Keycloak is https, so the backend needs no flag.
    config = render(chart, SIGN_IN, "ingress.host=xana.local", "ingress.tlsSecret=")["ConfigMap/x-backend"]["data"]
    assert config["PUBLIC_URL"] == "http://xana.local" and "KEYCLOAK_ALLOW_HTTP" not in config, config

    # HTTPS everywhere: no flag, whatever allowHttp says.
    for allow in ("allowHttp=false", "allowHttp=true"):
        config = render(chart, SIGN_IN_HTTPS, allow, "ingress.host=xana.example.org",
                        "ingress.tlsSecret=xana-tls")["ConfigMap/x-backend"]["data"]
        assert config["PUBLIC_URL"] == "https://xana.example.org" and "KEYCLOAK_ALLOW_HTTP" not in config, config

    # Sign-in off: renders as before, without a TLS Secret and without the flag.
    config = render(chart, "ingress.host=xana.local", "ingress.tlsSecret=", "allowHttp=true")["ConfigMap/x-backend"]["data"]
    assert "KEYCLOAK_ALLOW_HTTP" not in config and "PUBLIC_URL" not in config, config


def check_auto_archive_setting(chart: str) -> None:
    config = render(chart, "backend.config.AUTO_ARCHIVE_AFTER_S=0")["ConfigMap/x-backend"]["data"]
    assert config["AUTO_ARCHIVE_AFTER_S"] == "0"
    assert "AUTO_ARCHIVE_AFTER_S" not in render(chart)["ConfigMap/x-backend"]["data"]  # the backend's default


def check_session_limits(chart: str) -> None:
    config = render(chart)["ConfigMap/x-backend"]["data"]
    assert (config["SESSION_IDLE_TIMEOUT_S"], config["SESSION_MAX_LIFESPAN_S"]) == ("28800", "86400")  # the realm's
    config = render(chart, "backend.config.SESSION_IDLE_TIMEOUT_S=3600")["ConfigMap/x-backend"]["data"]
    assert config["SESSION_IDLE_TIMEOUT_S"] == "3600"


def check_tracing_address(chart: str) -> None:
    rendered = render(
        chart,
        "backend.config.LANGFUSE_HOST=https://traces.example.org",
        f"backend.secret.LANGFUSE_PUBLIC_KEY={SECRET_VALUE}-public",
        f"backend.secret.LANGFUSE_SECRET_KEY={SECRET_VALUE}",
    )
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["LANGFUSE_HOST"] == "https://traces.example.org"
    assert SECRET_VALUE not in str(config) and SECRET_VALUE not in str(rendered["Deployment/x-backend"])
    assert {"LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"} <= set(rendered["Secret/x-backend"]["stringData"])
    assert "LANGFUSE_HOST" not in render(chart)["ConfigMap/x-backend"]["data"]


def check_database_ca(chart: str) -> None:
    without = render(chart)
    assert "POSTGRES_SSLROOTCERT" not in without["ConfigMap/x-backend"]["data"]
    assert "volumeMounts" not in backend_container(without)

    rendered = render(chart, "backend.postgresCredential.caSecret=db-ca")
    assert rendered["ConfigMap/x-backend"]["data"]["POSTGRES_SSLROOTCERT"] == CA_PATH
    [mount] = backend_container(rendered)["volumeMounts"]
    assert mount["readOnly"] is True
    assert f"{mount['mountPath']}/ca.crt" == CA_PATH
    [volume] = rendered["Deployment/x-backend"]["spec"]["template"]["spec"]["volumes"]
    assert volume["name"] == mount["name"]
    assert volume["secret"] == {"secretName": "db-ca", "items": [{"key": "ca.crt", "path": "ca.crt"}]}


def check_frontend_nginx_config(chart: str) -> None:
    rendered = render(chart)
    template = Path(chart).resolve().parents[2] / "frontend/nginx/default.conf.template"
    data = rendered["ConfigMap/x-frontend"]["data"]
    assert data["default.conf.template"] == template.read_text(), "the ConfigMap differs from the image's template"
    pod = rendered["Deployment/x-frontend"]["spec"]["template"]
    [mount] = pod["spec"]["containers"][0]["volumeMounts"]
    assert mount["mountPath"] == "/etc/nginx/templates/default.conf.template"
    assert mount["subPath"] == "default.conf.template" and mount["readOnly"] is True
    [volume] = pod["spec"]["volumes"]
    assert volume["name"] == mount["name"] and volume["configMap"]["name"] == "x-frontend"
    assert pod["metadata"]["annotations"]["checksum/config"]
    conf = data["default.conf.template"]
    # The session cookie follows PUBLIC_URL, not a forwarded scheme: the proxy has no logic for it.
    assert "$forwarded_proto" not in conf, conf
    # The sign-in's return is logged with the path only, without its query (code, state), and without a referrer.
    auth_format = re.search(r"log_format xana_auth ((?:'[^']*'\s*)+);", conf)
    assert auth_format and "$uri" in auth_format.group(1), conf
    assert not re.search(r"\$request\b|\$request_uri|\$args|\$query_string|\$http_referer", auth_format.group(1)), conf
    auth = re.search(r"location /api/auth/ \{([^}]*)\}", conf)
    assert auth and "access_log /var/log/nginx/access.log xana_auth;" in auth.group(1), conf
    # No CORS header from the proxy.
    assert "Access-Control-" not in conf and "add_header" not in conf, conf


def check_images(chart: str) -> None:
    rendered = render(chart, "imageRegistry=reg.test:5000/team/", "imageTag=1.2.3")
    images = {
        rendered[name]["spec"]["template"]["spec"]["containers"][0]["image"]
        for name in ("Deployment/x-backend", "Deployment/x-frontend")
    }
    assert images == {"reg.test:5000/team/xana-ai-pdt-backend:1.2.3", "reg.test:5000/team/xana-ai-pdt-frontend:1.2.3"}


def check_restricted_pods(chart: str) -> None:
    rendered = render(chart)
    for name in ("Deployment/x-backend", "Deployment/x-frontend"):
        pod = rendered[name]["spec"]["template"]["spec"]
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert pod["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
        security = pod["containers"][0]["securityContext"]
        assert security["allowPrivilegeEscalation"] is False
        assert security["capabilities"] == {"drop": ["ALL"]}


READ_ONLY_RESOURCES = {
    ("kafka.strimzi.io", "kafkatopics"),
    ("industry-fusion.com", "beamsqlstatementsets"),
    ("flink.apache.org", "flinkdeployments"),
    ("", "pods"),
}


def check_platform_reader(chart: str) -> None:
    """The backend's own ServiceAccount, and a Role in the platform's namespace that only reads."""
    rendered = render(chart)
    pod = rendered["Deployment/x-backend"]["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == "x-backend"
    assert rendered["ServiceAccount/x-backend"]["metadata"].get("namespace") is None
    role = rendered["Role/x-backend-platform-reader"]
    assert role["metadata"]["namespace"] == "iff"
    granted = set()
    for rule in role["rules"]:
        assert sorted(rule["verbs"]) == ["get", "list"], rule
        granted |= {(group, resource) for group in rule["apiGroups"] for resource in rule["resources"]}
    assert granted == READ_ONLY_RESOURCES, granted
    binding = rendered["RoleBinding/x-backend-platform-reader"]
    assert binding["metadata"]["namespace"] == "iff"
    assert binding["roleRef"] == {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
                                  "name": "x-backend-platform-reader"}
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "x-backend", "namespace": "default"}]
    assert not [d for d in rendered if d.startswith(("ClusterRole/", "ClusterRoleBinding/"))]
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["PLATFORM_NAMESPACE"] == "iff"
    assert config["FLINK_REST_URL"] == "http://flink-deployment-rest.iff.svc.cluster.local:8081"
    assert config["KAFKA_BOOTSTRAP_SERVERS"] == "my-cluster-kafka-bootstrap.iff.svc.cluster.local:9092"
    other = render(chart, "platformNamespace=platform")
    assert other["Role/x-backend-platform-reader"]["metadata"]["namespace"] == "platform"
    assert other["ConfigMap/x-backend"]["data"]["PLATFORM_NAMESPACE"] == "platform"


def check_platform_reader_off(chart: str) -> None:
    rendered = render(chart, "platformReader.enabled=false")
    assert not [d for d in rendered if d.startswith(("Role/", "RoleBinding/"))]
    assert rendered["Deployment/x-backend"]["spec"]["template"]["spec"]["serviceAccountName"] == "x-backend"


def check_existing_service_account(chart: str) -> None:
    rendered = render(chart, "serviceAccount.create=false", "serviceAccount.name=given")
    assert not [d for d in rendered if d.startswith("ServiceAccount/")]
    assert rendered["Deployment/x-backend"]["spec"]["template"]["spec"]["serviceAccountName"] == "given"
    assert rendered["RoleBinding/x-backend-platform-reader"]["subjects"][0]["name"] == "given"


def check_kms_deploy_off(chart: str) -> None:
    rendered = render(chart)
    assert not [d for d in rendered if d.startswith(("ClusterRole/", "ClusterRoleBinding/"))]
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["KMS_DEPLOY_ENABLED"] == "false"
    assert "KMS_PACKAGE_BASE_URL" not in config


def check_kms_deploy_on(chart: str) -> None:
    rendered = render(chart, "kmsDeploy.enabled=true")
    config = rendered["ConfigMap/x-backend"]["data"]
    assert config["KMS_DEPLOY_ENABLED"] == "true"
    assert config["KMS_PACKAGE_BASE_URL"] == "http://x-backend.default.svc.cluster.local:8000"
    assert config["KMS_ADMIN_ROLE"] == "kms-admin"
    [role] = [d for d in rendered if d.startswith("ClusterRole/")]
    assert rendered[role]["rules"] == [
        {"apiGroups": ["authentication.k8s.io"], "resources": ["tokenreviews"], "verbs": ["create"]}
    ]
    [binding] = [d for d in rendered if d.startswith("ClusterRoleBinding/")]
    assert rendered[binding]["roleRef"]["name"] == rendered[role]["metadata"]["name"]
    assert rendered[binding]["subjects"] == [{"kind": "ServiceAccount", "name": "x-backend", "namespace": "default"}]


def check_rag_gateway(chart: str) -> None:
    """The RAG tool's gateway: no address, no manuals; with its Secret, the keys come from there and from nowhere
    else; without one, from the chart's own Secret."""
    rendered = render(chart)
    if "RAG_GATEWAY_URL" in rendered["ConfigMap/x-backend"]["data"]:
        raise AssertionError("a gateway without ragTool.gatewayUrl")
    if {"RAG_GATEWAY_API_KEY", "RAG_GATEWAY_READ_KEY"} & env_names(backend_container(rendered)):
        raise AssertionError("gateway keys without a gateway")
    url = "http://rag-tool-mcp.ns.svc.cluster.local:8000/mcp"
    rendered = render(chart, f"ragTool.gatewayUrl={url}", "ragTool.authSecret=rag-tool-auth")
    assert rendered["ConfigMap/x-backend"]["data"]["RAG_GATEWAY_URL"] == url
    env = {e["name"]: e for e in backend_container(rendered)["env"]}
    assert env["RAG_GATEWAY_API_KEY"]["valueFrom"]["secretKeyRef"] == {"name": "rag-tool-auth", "key": "API_KEY"}
    read = env["RAG_GATEWAY_READ_KEY"]["valueFrom"]["secretKeyRef"]
    assert read == {"name": "rag-tool-auth", "key": "API_READ_KEY", "optional": True}, read
    assert {"DB_USER", "DB_PASSWORD"} <= set(env), "the database credentials are gone"
    own_secret = rendered.get("Secret/x-backend", {}).get("stringData", {})
    assert "RAG_GATEWAY_API_KEY" not in own_secret, "the gateway's key is copied into the chart's Secret"
    # Database URLs given: no other env, but the gateway's keys still come from its Secret.
    rendered = render(
        chart, f"ragTool.gatewayUrl={url}", "ragTool.authSecret=rag-tool-auth",
        "backend.secret.TIMESCALE_DB_URL=postgresql://a:b@h/tsdb",
        "backend.secret.POSTGRES_MEMORY_URL=postgresql://a:b@h/memory",
        credentials=False,
    )
    assert env_names(backend_container(rendered)) == {"RAG_GATEWAY_API_KEY", "RAG_GATEWAY_READ_KEY"}
    # A gateway without that Secret: its key from the chart's own Secret.
    rendered = render(chart, f"ragTool.gatewayUrl={url}", "backend.secret.RAG_GATEWAY_API_KEY=own-key")
    assert rendered["Secret/x-backend"]["stringData"]["RAG_GATEWAY_API_KEY"] == "own-key"
    assert "RAG_GATEWAY_API_KEY" not in env_names(backend_container(rendered))


CHECKS = (
    check_kms_deploy_off,
    check_kms_deploy_on,
    check_operator_secret,
    check_copied_secret,
    check_no_credentials,
    check_offline,
    check_paired_settings,
    check_special_characters,
    check_only_own_secrets,
    check_credentials_restart,
    check_secrets_with_operator_secret,
    check_one_url_given,
    check_urls_given,
    check_secret_lookups,
    check_secret_lookups_refused,
    check_notes_list_used_lookups,
    check_no_secret_in_a_config_map,
    check_machine_events_settings,
    check_platform_service_client,
    check_user_management,
    check_operator_client,
    check_public_url,
    check_plain_http,
    check_auto_archive_setting,
    check_session_limits,
    check_tracing_address,
    check_database_ca,
    check_frontend_nginx_config,
    check_images,
    check_restricted_pods,
    check_platform_reader,
    check_platform_reader_off,
    check_existing_service_account,
    check_rag_gateway,
)


def main() -> None:
    for check in CHECKS:
        check(sys.argv[1])
        print(f"{check.__name__}: ok")


if __name__ == "__main__":
    main()
