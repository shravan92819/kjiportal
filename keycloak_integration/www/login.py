import frappe
from frappe import _
from frappe.utils.oauth import get_oauth2_authorize_url, get_oauth_keys
from frappe.utils.password import get_decrypted_password
from frappe.utils import cint, escape_html
from frappe.core.doctype.navbar_settings.navbar_settings import get_app_logo

no_cache = 1

def get_context(context):
    try:
        redirect_to = frappe.local.request.args.get("redirect-to") or "/app"
    except Exception:
        redirect_to = "/app"

    context["provider_logins"] = []

    # Show error message if passed in URL
    import urllib.parse
    error = frappe.local.request.args.get("error")
    context["error_message"] = urllib.parse.unquote(error) if error else None
    context["disable_signup"] = 1
    context["social_login"] = False
    context["login_with_email_link"] = False
    context["login_name_placeholder"] = "Email / Username"
    context["disable_user_pass_login"] = cint(
        frappe.get_system_settings("disable_user_pass_login")
    )

    try:
        context["logo"] = get_app_logo()
    except Exception:
        context["logo"] = "/assets/frappe/images/frappe-framework-logo.svg"

    context["app_name"] = (
        frappe.get_website_settings("app_name")
        or frappe.get_system_settings("app_name")
        or "Frappe"
    )

    providers = frappe.get_all(
        "Social Login Key",
        filters={"enable_social_login": 1},
        fields=["name", "client_id", "base_url", "provider_name", "icon"],
        order_by="name",
    )

    for provider in providers:
        client_secret = get_decrypted_password(
            "Social Login Key", provider.name, "client_secret", raise_exception=False
        )
        if not client_secret:
            continue

        icon = None
        if provider.icon:
            icon = f"<img src={escape_html(provider.icon)!r} alt={escape_html(provider.provider_name)!r}>"

        if provider.client_id and provider.base_url and get_oauth_keys(provider.name):
            context["provider_logins"].append(
                {
                    "name": provider.name,
                    "provider_name": provider.provider_name,
                    "auth_url": get_oauth2_authorize_url(provider.name, redirect_to),
                    "icon": icon,
                }
            )
            context["social_login"] = True

    return context
