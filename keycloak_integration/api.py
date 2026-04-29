import frappe

@frappe.whitelist(allow_guest=True)
def login_via_keycloak_safe():
    try:
        return frappe.integrations.oauth2_logins.login_via_keycloak()
    except Exception:
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = "http://localhost:5173/applications?no_access=1"
