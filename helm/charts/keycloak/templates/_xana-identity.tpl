{{/*
Copyright (c) 2026 IndustryFusion Foundation

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

Shared by the realm import, the users' Secrets and the post-upgrade Job
keycloak-xana-identity (openspec gh-1414-keycloak-xana-user-management,
contracts/platform-identity), so that a new and an existing realm get the same.
*/}}

{{/*
The default users and the tenant admin, as a JSON list: username, first and last
name, the password from the values (the Secret's, once it exists, is looked up by
the caller), whether it is temporary, and the realm and client roles.
*/}}
{{- define "keycloak.defaultUsers" -}}
{{- $k := .Values.keycloak -}}
{{- $users := list -}}
{{- if $k.defaultUsers.enabled -}}
{{- $users = append $users (dict "username" "factory-admin" "firstName" "Factory" "lastName" "Admin"
      "password" $k.defaultUsers.factoryAdmin.password "temporary" false
      "realmRoles" (list "offline_access")
      "clientRoles" (dict $k.scorpio.client (list "Factory-Admin") $k.fuseki.client (list "Factory-Admin"))) -}}
{{- $users = append $users (dict "username" "factory-reader" "firstName" "Factory" "lastName" "Reader"
      "password" $k.defaultUsers.factoryReader.password "temporary" false
      "realmRoles" (list "offline_access")
      "clientRoles" (dict $k.scorpio.client (list "Factory-Reader") $k.fuseki.client (list "Factory-Reader"))) -}}
{{- $users = append $users (dict "username" "kms-deployer-user" "firstName" "KMS" "lastName" "Deployer"
      "password" $k.defaultUsers.kmsDeployerUser.password "temporary" false
      "realmRoles" (list "kms-admin" "offline_access")
      "clientRoles" (dict)) -}}
{{- end -}}
{{- if $k.tenantAdmin.enabled -}}
{{- $users = append $users (dict "username" "tenant-admin" "firstName" "Tenant" "lastName" "Admin"
      "password" $k.tenantAdmin.password "temporary" true
      "realmRoles" (list "Tenant-Admin")
      "clientRoles" (dict)) -}}
{{- end -}}
{{- toJson $users -}}
{{- end -}}

{{/*
The roles an operator's token of xana-operator may carry (its scope mappings;
fullScopeAllowed is false, so no other role of the user, in particular not
offline_access): {"realm": [...], "<client>": [...]}.
*/}}
{{- define "keycloak.xanaOperatorScope" -}}
{{- $k := .Values.keycloak -}}
{{- toJson (dict "realm" (list "Tenant-Admin" "kms-admin")
      $k.scorpio.client (list "Factory-Admin" "Factory-Reader" "Subscriber")
      $k.fuseki.client (list "Factory-Admin" "Factory-Reader")) -}}
{{- end -}}

{{/*
xana-operator's default client scopes: those of scorpio, whose tokens operators
have today, without offline_access, so that its refresh tokens are never offline.
*/}}
{{- define "keycloak.xanaOperatorDefaultScopes" -}}
{{- $scopes := list -}}
{{- range .Values.keycloak.alerta.defaultClientScopes -}}
{{- if ne . "offline_access" -}}
{{- $scopes = append $scopes . -}}
{{- end -}}
{{- end -}}
{{- toJson $scopes -}}
{{- end -}}

{{/*
Refuses the rendering for a redirect or post-logout redirect URI of xana-operator
that is not absolute, has a wildcard or a fragment, is a post-logout "+" (Keycloak's
"the redirect URIs"), uses plain http while keycloak.xanaOperator.allowHttpRedirectUris
is not true, or is not of the strict form scheme://host[:port][/path], with a host of
letters, digits, "." and "-" and a path of RFC 3986's unreserved characters, "/" and
percent-encodings only (no query); and for a login theme that is not a theme's name.
A mistake in the values fails the deployment instead of weakening the client, and no
value with a quote, blank or shell character reaches the Job's script.
*/}}
{{- define "keycloak.xanaOperatorCheckUris" -}}
{{- $op := .Values.keycloak.xanaOperator -}}
{{- $schemes := ternary "^(https|http)://[^/?#*]+" "^https://[^/?#*]+" (eq (toString $op.allowHttpRedirectUris) "true") -}}
{{- $strict := "^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/([A-Za-z0-9._~/-]|%[0-9A-Fa-f]{2})*)?$" -}}
{{- range $value, $uris := dict "keycloak.xanaOperator.redirectUris" $op.redirectUris "keycloak.xanaOperator.postLogoutRedirectUris" $op.postLogoutRedirectUris -}}
{{- range $uri := $uris -}}
{{- $u := toString $uri -}}
{{- if and (eq $value "keycloak.xanaOperator.postLogoutRedirectUris") (eq $u "+") -}}
{{- fail (printf "%s: %q is not allowed; name each post-logout redirect URI" $value $u) -}}
{{- else if contains "*" $u -}}
{{- fail (printf "%s: %q has a wildcard; xana-operator takes only exact URIs" $value $u) -}}
{{- else if contains "#" $u -}}
{{- fail (printf "%s: %q has a fragment; a redirect URI must not have one" $value $u) -}}
{{- else if and (regexMatch "^http://" $u) (not (regexMatch $schemes $u)) -}}
{{- fail (printf "%s: %q uses plain http; use https, or set keycloak.xanaOperator.allowHttpRedirectUris (local platforms only)" $value $u) -}}
{{- else if not (regexMatch $schemes $u) -}}
{{- fail (printf "%s: %q is not an absolute https URI" $value $u) -}}
{{- else if not (regexMatch $strict $u) -}}
{{- fail (printf "%s: %q is not of the form https://host[:port]/path: the host takes letters, digits, . and -, the path letters, digits, -._~/ and %%XX, and there is no query" $value $u) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if not (regexMatch "^[a-z0-9-]*$" (toString $op.loginTheme)) -}}
{{- fail (printf "keycloak.xanaOperator.loginTheme: %q is not a theme's name (lower-case letters, digits and -, or empty for the realm's theme)" (toString $op.loginTheme)) -}}
{{- end -}}
{{- end -}}

{{/*
Refuses the rendering for a value that the Job keycloak-xana-identity writes into its
script and that is not of the form its use needs: names (the realm, clients, users,
the internal service) of letters, digits, ".", "_" and "-", a port of digits, a path of
"/"-separated names, booleans true or false, event types of upper-case letters and "_".
So no value with a quote, blank or shell character reaches the script, which holds the
master realm's admin credentials.
*/}}
{{- define "keycloak.xanaIdentityCheckValues" -}}
{{- $k := .Values.keycloak -}}
{{- $s := $k.realmSecurity -}}
{{- range $value, $v := dict "keycloak.xana.realm" $k.xana.realm "keycloak.scorpio.client" $k.scorpio.client
      "keycloak.fuseki.client" $k.fuseki.client "keycloak.oisp.mqttBroker.client" $k.oisp.mqttBroker.client
      "keycloak.realmTestUser.username" $k.realmTestUser.username
      "keycloak.internalAuthService.name" $k.internalAuthService.name -}}
{{- if not (regexMatch "^[A-Za-z0-9._-]+$" (toString $v)) -}}
{{- fail (printf "%s: %q is not a name (letters, digits, ., _ and -)" $value (toString $v)) -}}
{{- end -}}
{{- end -}}
{{- if not (regexMatch "^[0-9]{1,5}$" (toString $k.internalAuthService.port)) -}}
{{- fail (printf "keycloak.internalAuthService.port: %q is not a port" (toString $k.internalAuthService.port)) -}}
{{- end -}}
{{- if not (regexMatch "^(/[A-Za-z0-9._~-]+)*/?$" (toString $k.internalAuthService.path)) -}}
{{- fail (printf "keycloak.internalAuthService.path: %q is not a path of names" (toString $k.internalAuthService.path)) -}}
{{- end -}}
{{- range $value, $v := dict "keycloak.realmSecurity.events.enabled" $s.events.enabled
      "keycloak.realmSecurity.events.adminEnabled" $s.events.adminEnabled
      "keycloak.realmSecurity.events.adminEventsDetailsEnabled" $s.events.adminEventsDetailsEnabled
      "keycloak.realmSecurity.bruteForce.enabled" $s.bruteForce.enabled
      "keycloak.realmSecurity.bruteForce.permanentLockout" $s.bruteForce.permanentLockout -}}
{{- if not (has (toString $v) (list "true" "false")) -}}
{{- fail (printf "%s: %q is neither true nor false" $value (toString $v)) -}}
{{- end -}}
{{- end -}}
{{- range $t := $s.events.types -}}
{{- if not (regexMatch "^[A-Z_]+$" (toString $t)) -}}
{{- fail (printf "keycloak.realmSecurity.events.types: %q is not an event type" (toString $t)) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
xana-operator's security settings, set by the import and on every run of the
Job: flows, PKCE, redirect URIs, no web origins (XANA's backend exchanges the
code, the browser never calls Keycloak across origins), role scope, and its
login theme (the XANA look of the sign-in pages, only for this client; empty:
the realm's theme). Never its secret.
*/}}
{{- define "keycloak.xanaOperatorSettings" -}}
{{- include "keycloak.xanaOperatorCheckUris" . -}}
{{- $op := .Values.keycloak.xanaOperator -}}
{{- toJson (dict "publicClient" false "standardFlowEnabled" true "implicitFlowEnabled" false
      "directAccessGrantsEnabled" false "serviceAccountsEnabled" false "fullScopeAllowed" false
      "frontchannelLogout" false "redirectUris" $op.redirectUris "webOrigins" (list)
      "attributes" (dict "pkce.code.challenge.method" "S256"
        "post.logout.redirect.uris" (join "##" $op.postLogoutRedirectUris)
        "oauth2.device.authorization.grant.enabled" "false"
        "oidc.ciba.grant.enabled" "false"
        "login_theme" $op.loginTheme)) -}}
{{- end -}}
