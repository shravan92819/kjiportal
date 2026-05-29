import frappe
from keycloak_integration.keycloak_integration.doctype.kji_portal_settings.kji_portal_settings import get_settings

@frappe.whitelist(allow_guest=True)
def login_via_keycloak_safe():
    try:
        return frappe.integrations.oauth2_logins.login_via_keycloak()
    except Exception:
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = f"{get_settings().portal_url}/applications?no_access=1"
