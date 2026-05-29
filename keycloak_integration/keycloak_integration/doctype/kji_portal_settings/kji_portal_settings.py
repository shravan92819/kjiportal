import frappe
from frappe.model.document import Document
from frappe.utils.password import get_decrypted_password


class KJIPortalSettings(Document):
    pass


def get_settings() -> "KJIPortalSettings":
    """Return the KJI Portal Settings singleton with password fields decrypted."""
    doc = frappe.get_single("KJI Portal Settings")
    for pw_field in ("keycloak_admin_password", "default_user_password", "cubehr_password"):
        try:
            value = get_decrypted_password("KJI Portal Settings", "KJI Portal Settings", pw_field) or ""
        except Exception:
            value = ""
        setattr(doc, pw_field, value)
    return doc
