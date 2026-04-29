import frappe
import requests
from frappe.utils import now_datetime

NO_PROXY        = {"http": "", "https": ""}
KEYCLOAK_URL    = "http://10.150.48.12:8080"
REALM           = "kalyan"
ADMIN_USER      = "admin"
ADMIN_PASSWORD  = "admin"
DEFAULT_PASSWORD = "Kalyan@1234"


# ── HELPERS ─────────────────────────────────────────────────

def get_admin_token():
    resp = requests.post(
        f"{KEYCLOAK_URL}/realms/master/protocol/openid-connect/token",
        data={"grant_type": "password", "client_id": "admin-cli",
              "username": ADMIN_USER, "password": ADMIN_PASSWORD},
        proxies=NO_PROXY, timeout=10
    )
    data = resp.json()
    if "access_token" not in data:
        frappe.logger().error(f"KC SYNC: Failed to get admin token: {data}")
        return None
    return data["access_token"]


def get_keycloak_user(token, email):
    resp = requests.get(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/users",
        params={"email": email, "exact": "true"},
        headers={"Authorization": f"Bearer {token}"},
        proxies=NO_PROXY, timeout=10
    )
    users = resp.json()
    return users[0] if users else None


def get_client_uuid(token, client_id):
    """Get Keycloak internal UUID for a client_id string."""
    resp = requests.get(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/clients",
        params={"clientId": client_id},
        headers={"Authorization": f"Bearer {token}"},
        proxies=NO_PROXY, timeout=10
    )
    clients = resp.json()
    return clients[0]["id"] if clients else None


def create_or_update_keycloak_user(token, doc):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    enabled = doc.status != "Revoked"
    parts      = (doc.full_name or "").strip().split(" ", 1)
    first_name = parts[0] if parts else ""
    last_name  = parts[1] if len(parts) > 1 else ""
    payload = {
        "username":      doc.user_code,
        "email":         doc.email,
        "firstName":     first_name,
        "lastName":      last_name,
        "enabled":       enabled,
        "emailVerified": True,
        "attributes": {
            "usercode":    [doc.user_code],
            "designation": [doc.designation or ""],
            "company":     [doc.company or ""],
            "user_type":   [doc.user_type or ""],
            "level":       [doc.level or ""],
        },
    }
    existing = get_keycloak_user(token, doc.email)
    if existing:
        user_id = existing["id"]
        resp = requests.put(
            f"{KEYCLOAK_URL}/admin/realms/{REALM}/users/{user_id}",
            headers=headers, json=payload, proxies=NO_PROXY, timeout=10
        )
        action = "UPDATED"
    else:
        payload["credentials"] = [{"type": "password", "value": DEFAULT_PASSWORD, "temporary": True}]
        resp = requests.post(
            f"{KEYCLOAK_URL}/admin/realms/{REALM}/users",
            headers=headers, json=payload, proxies=NO_PROXY, timeout=10
        )
        action = "CREATED"
    if resp.status_code not in [200, 201, 204]:
        frappe.logger().error(f"KC SYNC: Failed {action} {doc.email}: {resp.text[:300]}")
        return None, action
    if not existing:
        existing = get_keycloak_user(token, doc.email)
    return existing["id"] if existing else None, action


def terminate_user_sessions(token, user_id, email):
    """Terminate all active Keycloak sessions for a user."""
    headers = {"Authorization": f"Bearer {token}"}
    sessions = requests.get(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/users/{user_id}/sessions",
        headers=headers, proxies=NO_PROXY, timeout=10
    ).json()
    frappe.logger().info(f"KC SYNC: Terminating {len(sessions)} sessions for {email}")
    for session in sessions:
        requests.delete(
            f"{KEYCLOAK_URL}/admin/realms/{REALM}/sessions/{session['id']}",
            headers=headers, proxies=NO_PROXY, timeout=10
        )
    frappe.logger().info(f"KC SYNC: All sessions terminated for {email}")


def disable_keycloak_user(token, user_id, email):
    resp = requests.put(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/users/{user_id}",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"enabled": False}, proxies=NO_PROXY, timeout=10
    )
    if resp.status_code in [200, 204]:
        frappe.logger().info(f"KC SYNC: Revoked {email}")
        # Also terminate all active sessions immediately
        terminate_user_sessions(token, user_id, email)
    else:
        frappe.logger().error(f"KC SYNC: Failed to revoke {email}: {resp.text}")


def assign_realm_role(token, user_id, role_name, headers):
    """Assign a realm-level role to a user."""
    resp = requests.get(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/roles/{role_name}",
        headers=headers, proxies=NO_PROXY, timeout=10
    )
    if resp.status_code != 200:
        frappe.logger().warning(f"KC SYNC: Realm role not found: {role_name}")
        return False
    role_obj = resp.json()
    assign = requests.post(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/users/{user_id}/role-mappings/realm",
        headers=headers, json=[role_obj], proxies=NO_PROXY, timeout=10
    )
    if assign.status_code in [200, 204]:
        frappe.logger().info(f"KC SYNC: Realm role assigned: {role_name}")
        return True
    frappe.logger().error(f"KC SYNC: Failed to assign realm role {role_name}: {assign.text}")
    return False


def assign_client_role(token, user_id, client_id, role_name, headers):
    """Assign a client-level role to a user."""
    # Get client UUID
    client_uuid = get_client_uuid(token, client_id)
    if not client_uuid:
        frappe.logger().warning(f"KC SYNC: Client not found: {client_id}")
        return False

    # Get client role
    resp = requests.get(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/clients/{client_uuid}/roles/{role_name}",
        headers=headers, proxies=NO_PROXY, timeout=10
    )
    if resp.status_code != 200:
        # Role not found in client — try creating it
        create = requests.post(
            f"{KEYCLOAK_URL}/admin/realms/{REALM}/clients/{client_uuid}/roles",
            headers=headers, json={"name": role_name},
            proxies=NO_PROXY, timeout=10
        )
        if create.status_code == 201:
            frappe.logger().info(f"KC SYNC: Client role created: {role_name} in {client_id}")
            resp = requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{REALM}/clients/{client_uuid}/roles/{role_name}",
                headers=headers, proxies=NO_PROXY, timeout=10
            )
        else:
            frappe.logger().warning(f"KC SYNC: Client role not found and could not create: {role_name} in {client_id}")
            return False

    role_obj = resp.json()
    assign = requests.post(
        f"{KEYCLOAK_URL}/admin/realms/{REALM}/users/{user_id}/role-mappings/clients/{client_uuid}",
        headers=headers, json=[role_obj], proxies=NO_PROXY, timeout=10
    )
    if assign.status_code in [200, 204]:
        frappe.logger().info(f"KC SYNC: Client role assigned: {role_name} ({client_id})")
        return True
    frappe.logger().error(f"KC SYNC: Failed to assign client role {role_name}: {assign.text}")
    return False


def sync_roles_for_user(token, user_code, user_id):
    """
    Assign roles from Keycloak User Roles DocType.
    - client_id blank  → Realm Role
    - client_id filled → Client Role
    """
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    role_records = frappe.get_all(
        "Keycloak User Roles",
        filters={"user_code": user_code, "status": "Active"},
        fields=["role", "client_id"]
    )

    if not role_records:
        frappe.logger().info(f"KC SYNC: No roles for {user_code}")
        return {"assigned": 0, "failed": 0}

    assigned = 0
    failed   = 0

    # Deduplicate
    seen = set()
    for r in role_records:
        key = f"{r.client_id or ''}::{r.role}"
        if key in seen:
            continue
        seen.add(key)

        if not r.client_id:
            # Realm role
            ok = assign_realm_role(token, user_id, r.role, headers)
        else:
            # Client role
            ok = assign_client_role(token, user_id, r.client_id, r.role, headers)

        if ok: assigned += 1
        else:  failed += 1

    return {"assigned": assigned, "failed": failed}


def mark_synced(doc_name, synced=True):
    frappe.db.set_value("Keycloak User", doc_name, {
        "keycloak_synced": 1 if synced else 0,
        "last_synced":     now_datetime() if synced else None,
    })
    frappe.db.commit()


# ── PUBLIC FUNCTIONS ─────────────────────────────────────────

@frappe.whitelist()
def sync_all_users():
    """Sync all Keycloak User records + roles to Keycloak."""
    frappe.logger().info("KC SYNC: Starting full sync...")
    token = get_admin_token()
    if not token:
        return {"status": "error", "message": "Could not get admin token"}

    users   = frappe.get_all("Keycloak User",
                fields=["name", "user_code", "full_name", "email",
                        "designation", "company", "user_type", "level", "status"])
    results = {"created": 0, "updated": 0, "revoked": 0, "failed": 0, "roles_assigned": 0}

    for u in users:
        doc = frappe.get_doc("Keycloak User", u.name)
        frappe.logger().info(f"KC SYNC: Processing {doc.email} [{doc.status}]")

        user_id, action = create_or_update_keycloak_user(token, doc)
        if not user_id:
            results["failed"] += 1
            mark_synced(doc.name, synced=False)
            continue

        if action == "CREATED": results["created"] += 1
        else:                   results["updated"] += 1

        if doc.status == "Revoked":
            disable_keycloak_user(token, user_id, doc.email)
            results["revoked"] += 1
        else:
            role_result = sync_roles_for_user(token, doc.user_code, user_id)
            results["roles_assigned"] += role_result["assigned"]

        mark_synced(doc.name, synced=True)
        frappe.logger().info(f"KC SYNC: {action} — {doc.email}")

    frappe.logger().info(f"KC SYNC: Done — {results}")
    return {"status": "success", "results": results}


@frappe.whitelist()
def sync_single_user(doc=None, method=None, user_name=None):
    """Sync a single Keycloak User + roles. Works as hook and API."""
    token = get_admin_token()
    if not token:
        return {"status": "error", "message": "Could not get admin token"}

    if doc and hasattr(doc, "user_code"):
        user_doc = doc
    else:
        name = user_name or (doc if isinstance(doc, str) else None)
        if not name:
            return {"status": "error", "message": "No user_name provided"}
        user_doc = frappe.get_doc("Keycloak User", name)

    user_id, action = create_or_update_keycloak_user(token, user_doc)
    if not user_id:
        mark_synced(user_doc.name, synced=False)
        return {"status": "error", "message": f"Failed to sync {user_doc.email}"}

    if user_doc.status == "Revoked":
        disable_keycloak_user(token, user_id, user_doc.email)
    else:
        sync_roles_for_user(token, user_doc.user_code, user_id)

    mark_synced(user_doc.name, synced=True)
    return {"status": "success", "action": action, "email": user_doc.email}


@frappe.whitelist()
def sync_all_roles(doc=None, method=None):
    """Re-sync only roles for all users."""
    frappe.logger().info("KC SYNC: Starting role-only sync...")
    token = get_admin_token()
    if not token:
        return {"status": "error", "message": "Could not get admin token"}

    users   = frappe.get_all("Keycloak User", fields=["user_code", "email", "status"])
    results = {"success": 0, "failed": 0, "not_in_keycloak": 0}

    for u in users:
        if u.status == "Revoked":
            continue
        kc_user = get_keycloak_user(token, u.email)
        if not kc_user:
            frappe.logger().warning(f"KC SYNC: Not in Keycloak: {u.email}")
            results["not_in_keycloak"] += 1
            continue
        role_result = sync_roles_for_user(token, u.user_code, kc_user["id"])
        results["success"] += 1
        frappe.logger().info(f"KC SYNC: Roles synced for {u.email} — {role_result}")

    frappe.logger().info(f"KC SYNC: Role sync done — {results}")
    return {"status": "success", "results": results}
