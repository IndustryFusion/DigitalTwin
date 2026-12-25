<#--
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

  The page around every sign-in form of the theme xana: XANA's sign-in card
  (XANA-AI-PDT frontend/src/app/SignInScreen.jsx) with its mark and wordmark, one
  image per colour scheme. The macro's parameters, sections and the element ids
  are those of Keycloak 25's base template, so base's pages render unchanged
  inside it. Every resource is the theme's or Keycloak's own.
-->
<#macro registrationLayout bodyClass="" displayInfo=false displayMessage=true displayRequiredFields=false>
<!DOCTYPE html>
<html class="${properties.kcHtmlClass!}"<#if realm.internationalizationEnabled> lang="${locale.currentLanguageTag}"<#else> lang="en"</#if>>

<head>
    <meta charset="utf-8">
    <meta http-equiv="Content-Type" content="text/html; charset=UTF-8" />
    <meta name="robots" content="noindex, nofollow">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="color-scheme" content="dark light">

    <#if properties.meta?has_content>
        <#list properties.meta?split(' ') as meta>
            <meta name="${meta?split('==')[0]}" content="${meta?split('==')[1]}"/>
        </#list>
    </#if>
    <title>${msg("loginTitle",(realm.displayName!''))}</title>
    <link rel="icon" type="image/png" sizes="32x32" href="${url.resourcesPath}/img/favicon-dark-32.png" />
    <link rel="icon" type="image/png" sizes="32x32" href="${url.resourcesPath}/img/favicon-light-32.png" media="(prefers-color-scheme: light)" />
    <link rel="icon" type="image/png" sizes="32x32" href="${url.resourcesPath}/img/favicon-dark-32.png" media="(prefers-color-scheme: dark)" />
    <#if properties.stylesCommon?has_content>
        <#list properties.stylesCommon?split(' ') as style>
            <link href="${url.resourcesCommonPath}/${style}" rel="stylesheet" />
        </#list>
    </#if>
    <#if properties.styles?has_content>
        <#list properties.styles?split(' ') as style>
            <link href="${url.resourcesPath}/${style}" rel="stylesheet" />
        </#list>
    </#if>
    <#if properties.scripts?has_content>
        <#list properties.scripts?split(' ') as script>
            <script src="${url.resourcesPath}/${script}" type="text/javascript"></script>
        </#list>
    </#if>
    <script type="importmap">
        {
            "imports": {
                "rfc4648": "${url.resourcesCommonPath}/node_modules/rfc4648/lib/rfc4648.js"
            }
        }
    </script>
    <script src="${url.resourcesPath}/js/menu-button-links.js" type="module"></script>
    <#if scripts??>
        <#list scripts as script>
            <script src="${script}" type="text/javascript"></script>
        </#list>
    </#if>
    <script type="module">
        import { checkCookiesAndSetTimer } from "${url.resourcesPath}/js/authChecker.js";

        checkCookiesAndSetTimer(
          "${url.ssoLoginInOtherTabsUrl?no_esc}"
        );
    </script>
</head>

<body class="${properties.kcBodyClass!} ${bodyClass}" data-login-theme="xana">
<main class="${properties.kcLoginClass!}">
  <section class="${properties.kcFormCardClass!}" aria-labelledby="kc-page-title">
    <div id="kc-header" class="${properties.kcHeaderClass!}">
        <div id="kc-header-wrapper" class="${properties.kcHeaderWrapperClass!}">
            <span class="xana-mark" aria-hidden="true">
                <img class="xana-themed xana-themed--dark" src="${url.resourcesPath}/img/xana-mark-dark.png" width="48" height="48" alt="" />
                <img class="xana-themed xana-themed--light" src="${url.resourcesPath}/img/xana-mark-light.png" width="48" height="48" alt="" />
            </span>
            <span class="xana-brand__text">
                <span class="xana-wordmark" role="img" aria-label="XANA AI PDT">
                    <img class="xana-themed xana-themed--dark" src="${url.resourcesPath}/img/xana-wordmark-dark.png" width="130" height="22" alt="" />
                    <img class="xana-themed xana-themed--light" src="${url.resourcesPath}/img/xana-wordmark-light.png" width="130" height="22" alt="" />
                </span>
                <span class="xana-muted">${msg("xanaProductSubtitle")}</span>
            </span>
        </div>
    </div>
    <header class="${properties.kcFormHeaderClass!}">
        <#if realm.internationalizationEnabled  && locale.supported?size gt 1>
            <div class="${properties.kcLocaleMainClass!}" id="kc-locale">
                <div id="kc-locale-wrapper" class="${properties.kcLocaleWrapperClass!}">
                    <div id="kc-locale-dropdown" class="menu-button-links ${properties.kcLocaleDropDownClass!}">
                        <button tabindex="1" id="kc-current-locale-link" aria-label="${msg("languages")}" aria-haspopup="true" aria-expanded="false" aria-controls="language-switch1">${locale.current}</button>
                        <ul role="menu" tabindex="-1" aria-labelledby="kc-current-locale-link" aria-activedescendant="" id="language-switch1" class="${properties.kcLocaleListClass!}">
                            <#assign i = 1>
                            <#list locale.supported as l>
                                <li class="${properties.kcLocaleListItemClass!}" role="none">
                                    <a role="menuitem" id="language-${i}" class="${properties.kcLocaleItemClass!}" href="${l.url}">${l.label}</a>
                                </li>
                                <#assign i++>
                            </#list>
                        </ul>
                    </div>
                </div>
            </div>
        </#if>
        <#if !(auth?has_content && auth.showUsername() && !auth.showResetCredentials())>
            <h1 id="kc-page-title"><#nested "header"></h1>
            <#if displayRequiredFields>
                <p class="xana-muted xana-required"><span class="required">*</span> ${msg("requiredFields")}</p>
            </#if>
        <#else>
            <#nested "show-username">
            <div id="kc-username" class="${properties.kcFormGroupClass!}">
                <label id="kc-attempted-username">${auth.attemptedUsername}</label>
                <a id="reset-login" href="${url.loginRestartFlowUrl}" aria-label="${msg("restartLoginTooltip")}">
                    <span class="kc-login-tooltip">
                        <i class="${properties.kcResetFlowIcon!}" aria-hidden="true"></i>
                        <span class="kc-tooltip-text">${msg("restartLoginTooltip")}</span>
                    </span>
                </a>
            </div>
            <#if displayRequiredFields>
                <p class="xana-muted xana-required"><span class="required">*</span> ${msg("requiredFields")}</p>
            </#if>
        </#if>
    </header>
    <div id="kc-content">
      <div id="kc-content-wrapper">

        <#-- App-initiated actions should not see warning messages about the need to complete the action -->
        <#-- during login.                                                                               -->
        <#if displayMessage && message?has_content && (message.type != 'warning' || !isAppInitiatedAction??)>
            <div class="alert-${message.type} ${properties.kcAlertClass!} xana-alert--${message.type}" role="<#if message.type = 'error'>alert<#else>status</#if>">
                <span class="${properties.kcFeedbackInfoIcon!}" aria-hidden="true"></span>
                <span class="${properties.kcAlertTitleClass!} kc-feedback-text">${kcSanitize(message.summary)?no_esc}</span>
            </div>
        </#if>

        <#nested "form">

        <#if auth?has_content && auth.showTryAnotherWayLink()>
            <form id="kc-select-try-another-way-form" action="${url.loginAction}" method="post">
                <div class="${properties.kcFormGroupClass!}">
                    <input type="hidden" name="tryAnotherWay" value="on"/>
                    <a href="#" id="try-another-way"
                       onclick="document.forms['kc-select-try-another-way-form'].submit();return false;">${msg("doTryAnotherWay")}</a>
                </div>
            </form>
        </#if>

        <#nested "socialProviders">

        <#if displayInfo>
            <div id="kc-info" class="${properties.kcSignUpClass!}">
                <div id="kc-info-wrapper" class="${properties.kcInfoAreaWrapperClass!}">
                    <#nested "info">
                </div>
            </div>
        </#if>
      </div>
    </div>
  </section>
</main>
</body>
</html>
</#macro>
