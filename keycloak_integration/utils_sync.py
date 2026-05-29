import frappe
import requests
from frappe.utils import now_datetime
from keycloak_integration.keycloak_integration.doctype.kji_portal_settings.kji_portal_settings import get_settings

NO_PROXY = {"http": "", "https": ""}


# ── HELPERS ─────────────────────────────────────────────────

def get_admin_token():
    s = get_settings()
    resp = requests.post(
        f"{s.keycloak_base_url}/realms/master/protocol/openid-connect/token",
        data={"grant_type": "password", "client_id": "admin-cli",
              "username": s.keycloak_admin_user, "password": s.keycloak_admin_password},
        proxies=NO_PROXY, timeout=10
    )
    data = resp.json()
    if "access_token" not in data:
        frappe.logger().error(f"KC SYNC: Failed to get admin token: {data}")
        return None
    return data["access_token"]


def get_keycloak_user(token, email):
    s = get_settings()
    resp = requests.get(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users",
        params={"email": email, "exact": "true"},
        headers={"Authorization": f"Bearer {token}"},
        proxies=NO_PROXY, timeout=10
    )
    users = resp.json()
    return users[0] if users else None


def get_client_uuid(token, client_id):
    """Get Keycloak internal UUID for a client_id string."""
    s = get_settings()
    resp = requests.get(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/clients",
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
    s = get_settings()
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
            "locations":   [l.strip() for l in (doc.user_location or "").split(",") if l.strip()],
        },
    }
    existing = get_keycloak_user(token, doc.email)
    if existing:
        user_id = existing["id"]
        resp = requests.put(
            f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users/{user_id}",
            headers=headers, json=payload, proxies=NO_PROXY, timeout=10
        )
        action = "UPDATED"
    else:
        payload["credentials"] = [{"type": "password", "value": s.default_user_password, "temporary": True}]
        resp = requests.post(
            f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users",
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
    s = get_settings()
    headers = {"Authorization": f"Bearer {token}"}
    sessions = requests.get(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users/{user_id}/sessions",
        headers=headers, proxies=NO_PROXY, timeout=10
    ).json()
    frappe.logger().info(f"KC SYNC: Terminating {len(sessions)} sessions for {email}")
    for session in sessions:
        requests.delete(
            f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/sessions/{session['id']}",
            headers=headers, proxies=NO_PROXY, timeout=10
        )
    frappe.logger().info(f"KC SYNC: All sessions terminated for {email}")


def disable_keycloak_user(token, user_id, email):
    s = get_settings()
    resp = requests.put(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users/{user_id}",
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
    s = get_settings()
    resp = requests.get(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/roles/{role_name}",
        headers=headers, proxies=NO_PROXY, timeout=10
    )
    if resp.status_code != 200:
        frappe.logger().warning(f"KC SYNC: Realm role not found: {role_name}")
        return False
    role_obj = resp.json()
    assign = requests.post(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users/{user_id}/role-mappings/realm",
        headers=headers, json=[role_obj], proxies=NO_PROXY, timeout=10
    )
    if assign.status_code in [200, 204]:
        frappe.logger().info(f"KC SYNC: Realm role assigned: {role_name}")
        return True
    frappe.logger().error(f"KC SYNC: Failed to assign realm role {role_name}: {assign.text}")
    return False


def assign_client_role(token, user_id, client_id, role_name, headers):
    """Assign a client-level role to a user."""
    s = get_settings()
    # Get client UUID
    client_uuid = get_client_uuid(token, client_id)
    if not client_uuid:
        frappe.logger().warning(f"KC SYNC: Client not found: {client_id}")
        return False

    # Get client role
    resp = requests.get(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/clients/{client_uuid}/roles/{role_name}",
        headers=headers, proxies=NO_PROXY, timeout=10
    )
    if resp.status_code != 200:
        # Role not found in client — try creating it
        create = requests.post(
            f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/clients/{client_uuid}/roles",
            headers=headers, json={"name": role_name},
            proxies=NO_PROXY, timeout=10
        )
        if create.status_code == 201:
            frappe.logger().info(f"KC SYNC: Client role created: {role_name} in {client_id}")
            resp = requests.get(
                f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/clients/{client_uuid}/roles/{role_name}",
                headers=headers, proxies=NO_PROXY, timeout=10
            )
        else:
            frappe.logger().warning(f"KC SYNC: Client role not found and could not create: {role_name} in {client_id}")
            return False

    role_obj = resp.json()
    assign = requests.post(
        f"{s.keycloak_base_url}/admin/realms/{s.keycloak_realm}/users/{user_id}/role-mappings/clients/{client_uuid}",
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




def enrich_and_sync(doc: object, method: str=None):
    """Called on after_insert — enriches from CubeHR then syncs to Keycloak."""
    try:
        user_code = doc.user_code or doc.name
        frappe.logger().info(f"ENRICH: Processing {user_code}")

        # Parse locations if stored as comma-separated string in a text field
        # This handles Data Import where locations come as "Thrissur,Kochi"
        if hasattr(doc, 'locations_csv') and doc.locations_csv:
            loc_list = [l.strip() for l in doc.locations_csv.split(',') if l.strip()]
            doc.locations = []
            for loc in loc_list:
                doc.append('locations', {'location': loc})
            doc.db_update()
            frappe.db.commit()
            frappe.logger().info(f"ENRICH: Parsed locations: {loc_list}")

        # Extract numeric emp_code from user_code (KJ03582 -> 3582)
        # Handle both KJ05004 and 5004 formats
        if user_code.upper().startswith("KJ"):
            emp_code = user_code.upper().replace("KJ", "").lstrip("0") or "0"
        else:
            emp_code = user_code.lstrip("0") or "0"
        frappe.logger().info(f"ENRICH: emp_code extracted: {emp_code}")

        cubehr_token = get_cubehr_token()
        if cubehr_token:
            emp_data = get_employee_from_cubehr(cubehr_token, emp_code)
            if emp_data:
                frappe.logger().info(f"ENRICH: Got data from CubeHR: {emp_data}")
                frappe.db.set_value("Keycloak User", user_code, {
                    "full_name":   emp_data.get("name", "").title() or doc.full_name,
                    "designation": emp_data.get("designation", "") or doc.designation,
                    "company":     emp_data.get("branchName", "Kalyan Jewellers"),
                    "status":      map_emp_status(emp_data.get("empStatus", "Active")),
                })
                frappe.db.commit()
                doc.reload()
                frappe.logger().info(f"ENRICH: Updated {user_code} — {doc.full_name}")
            else:
                frappe.logger().warning(f"ENRICH: No CubeHR data for {emp_code}")
                frappe.logger().warning(f"ENRICH: Deleting {user_code} - not found in CubeHR")
                frappe.delete_doc("Keycloak User", user_code, ignore_permissions=True)
                frappe.db.commit()
                return
        else:
            frappe.logger().warning(f"ENRICH: Could not get CubeHR token")

    except Exception as e:
        frappe.logger().error(f"ENRICH: Error: {str(e)}")

    # Sync to Keycloak with email generation if needed
    try:
        doc.reload()
        if not doc.email:
            emp_code_num = (doc.user_code or "").upper().replace("KJ", "").lstrip("0") or "0"
            gen_email = generate_email(doc.full_name or doc.user_code, emp_code_num)
            frappe.db.set_value("Keycloak User", doc.user_code, "email", gen_email)
            frappe.db.commit()
            doc.reload()
            frappe.logger().info(f"ENRICH: Generated email {gen_email} for {doc.user_code}")
        sync_single_user(doc=doc, method=method)
    except Exception as e:
        frappe.logger().error(f"ENRICH: Sync error: {str(e)}")

@frappe.whitelist()
def sync_single_user(doc: object=None, method: str=None, user_name: str=None):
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
def sync_all_roles(doc: object=None, method: str=None):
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





# ── CUBEHR INTEGRATION ─────────────────────────────────────────

def get_cubehr_token():
    """Get JWT token from CubeHR API using curl subprocess."""
    import subprocess
    import json
    s = get_settings()
    try:
        result = subprocess.run([
            "curl", "-s",
            "-X", "POST",
            f"{s.cubehr_base_url}/ExternalIntegrationDatim/Token",
            "-H", "Content-Type: application/json",
            "-d", json.dumps({"data": {"username": s.cubehr_username, "password": s.cubehr_password}})
        ], capture_output=True, text=True, timeout=15)
        frappe.logger().info(f"CUBEHR: Token response: {result.stdout[:200]}")
        data = json.loads(result.stdout)
        if "token" not in data:
            frappe.logger().error(f"CUBEHR: No token in response: {data}")
            return None
        return data["token"]
    except Exception as e:
        frappe.logger().error(f"CUBEHR: Token error: {str(e)}")
        return None


def get_employee_from_cubehr(token, emp_code):
    """Get employee details from CubeHR by EmpCode using curl subprocess."""
    import subprocess
    import json
    s = get_settings()
    try:
        result = subprocess.run([
            "curl", "-s",
            "-X", "GET",
            f"{s.cubehr_base_url}/ExternalIntegrationKjIdentityRole/EmployeeInfoById?EmpCode={emp_code}",
            "-H", f"Authorization: Bearer {token}"
        ], capture_output=True, text=True, timeout=15)
        frappe.logger().info(f"CUBEHR: Employee {emp_code} response: {result.stdout[:200]}")
        data = json.loads(result.stdout)
        if data.get("statusCode") == 200 and data.get("data"):
            return data["data"][0]
        frappe.logger().error(f"CUBEHR: Employee {emp_code} not found: {data}")
        return None
    except Exception as e:
        frappe.logger().error(f"CUBEHR: Error fetching employee {emp_code}: {str(e)}")
        return None


def generate_email(full_name, emp_code):
    domain = get_settings().email_domain or "kalyanjewellers.net"
    try:
        parts = full_name.strip().lower().split()
        if len(parts) >= 2:
            return f"{parts[0]}.{parts[-1]}@{domain}"
        return f"{parts[0]}@{domain}"
    except Exception:
        return f"emp{emp_code}@{domain}"


def map_emp_status(emp_status):
    if emp_status and emp_status.lower() == "active":
        return "Active"
    return "Inactive"


@frappe.whitelist()
def sync_from_cubehr(emp_codes_json: str):
    """Sync employees from CubeHR to Keycloak."""
    import json
    frappe.logger().info("CUBEHR SYNC: Starting...")
    try:
        emp_list = json.loads(emp_codes_json)
    except Exception as e:
        return {"status": "error", "message": f"Invalid JSON: {str(e)}"}

    cubehr_token = get_cubehr_token()
    if not cubehr_token:
        return {"status": "error", "message": "Could not get CubeHR token"}

    kc_token = get_admin_token()
    if not kc_token:
        return {"status": "error", "message": "Could not get Keycloak admin token"}

    results = {"created": 0, "updated": 0, "failed": 0, "skipped": 0}

    for emp in emp_list:
        emp_code = str(emp.get("emp_code", "")).strip()
        if not emp_code:
            results["skipped"] += 1
            continue

        emp_data = get_employee_from_cubehr(cubehr_token, emp_code)
        if not emp_data:
            results["failed"] += 1
            continue

        user_code   = emp_code
        full_name   = emp_data.get("name", "").title()
        designation = emp_data.get("designation", "")
        company     = emp_data.get("branchName", "Kalyan Jewellers")
        status      = map_emp_status(emp_data.get("empStatus", "Active"))
        email       = emp.get("email") or generate_email(full_name, emp_code)
        user_type   = emp.get("user_type") or "Gold"
        level       = emp.get("level") or "Entry"

        frappe.logger().info(f"CUBEHR SYNC: Processing {user_code} - {full_name} - {email}")

        existing = frappe.db.exists("Keycloak User", user_code)
        if existing:
            doc = frappe.get_doc("Keycloak User", user_code)
            doc.full_name   = full_name
            doc.designation = designation
            doc.company     = company
            doc.status      = status
            if emp.get("email"):     doc.email     = email
            if emp.get("user_type"): doc.user_type = user_type
            if emp.get("level"):     doc.level     = level
            doc.save(ignore_permissions=True)
            frappe.db.commit()
            results["updated"] += 1
        else:
            doc = frappe.new_doc("Keycloak User")
            doc.user_code   = user_code
            doc.full_name   = full_name
            doc.email       = email
            doc.designation = designation
            doc.company     = company
            doc.user_type   = user_type
            doc.level       = level
            doc.status      = status
            doc.insert(ignore_permissions=True)
            frappe.db.commit()
            results["created"] += 1

        kc_doc = frappe.get_doc("Keycloak User", user_code)
        user_id, action = create_or_update_keycloak_user(kc_token, kc_doc)
        if user_id:
            mark_synced(user_code, synced=True)
            frappe.logger().info(f"CUBEHR SYNC: Keycloak {action} for {user_code}")
        else:
            mark_synced(user_code, synced=False)

    frappe.logger().info(f"CUBEHR SYNC: Done — {results}")
    return {"status": "success", "results": results}
