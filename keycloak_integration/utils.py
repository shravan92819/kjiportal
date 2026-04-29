import frappe
import requests
from frappe.utils.password import get_decrypted_password

NO_PROXY = {"http": "", "https": ""}

KEYCLOAK_INTERNAL_ROLES = [
    "offline_access",
    "uma_authorization",
    "manage-account",
    "manage-account-links",
    "view-profile",
    "frappe_user",
]


def get_keycloak_clients():
    try:
        clients = frappe.get_all(
            "Social Login Key",
            filters={"enable_social_login": 1},
            fields=["name", "client_id", "base_url", "api_endpoint"]
        )
        for client in clients:
            client["client_secret"] = get_decrypted_password(
                "Social Login Key", client["name"], "client_secret"
            )
        return clients
    except Exception as e:
        frappe.logger().error(f"DEBUG: Failed to fetch clients: {str(e)}")
        return []


def get_realm_from_api_endpoint(api_endpoint):
    try:
        parts = api_endpoint.split("/realms/")
        if len(parts) > 1:
            return parts[1].split("/")[0]
    except Exception as e:
        frappe.logger().error(f"DEBUG: Failed to extract realm: {str(e)}")
    return None


def get_admin_token(base_url, realm, client_id, client_secret):
    """Get admin token using client credentials."""
    token_url = f"{base_url}/realms/{realm}/protocol/openid-connect/token"
    token_response = requests.post(
        token_url,
        data={
            "grant_type":    "client_credentials",
            "client_id":     client_id,
            "client_secret": client_secret,
        },
        timeout=10,
        proxies=NO_PROXY
    )
    token_data = token_response.json()
    access_token = token_data.get("access_token")
    if not access_token:
        frappe.logger().error(f"DEBUG: No access token: {token_data}")
        return None
    return access_token


def get_keycloak_roles_for_user(client, email):
    """
    Get roles for a user from Keycloak.
    Returns both realm roles AND client-specific roles for this client.
    """
    try:
        base_url      = client.get("base_url")
        client_id     = client.get("client_id")
        client_secret = client.get("client_secret")
        api_endpoint  = client.get("api_endpoint")

        realm = get_realm_from_api_endpoint(api_endpoint)
        if not realm:
            frappe.logger().error(f"DEBUG: Could not extract realm from {api_endpoint}")
            return []

        # Get admin token
        access_token = get_admin_token(base_url, realm, client_id, client_secret)
        if not access_token:
            return []

        # Find user by email
        users_response = requests.get(
            f"{base_url}/admin/realms/{realm}/users?email={email}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
            proxies=NO_PROXY
        )
        users = users_response.json()
        frappe.logger().info(f"DEBUG: Found users: {users}")

        if not users:
            frappe.logger().error(f"DEBUG: No user found in Keycloak for email {email}")
            return []

        user_id = users[0]["id"]

        # Get ALL role mappings (realm + client)
        mappings_response = requests.get(
            f"{base_url}/admin/realms/{realm}/users/{user_id}/role-mappings",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
            proxies=NO_PROXY
        )
        mappings = mappings_response.json()

        all_roles = []

        # 1. Realm roles
        for r in mappings.get("realmMappings", []):
            all_roles.append(r["name"])
        frappe.logger().info(f"DEBUG: Realm roles: {all_roles}")

        # 2. Client-specific roles (only for THIS client)
        client_mappings = mappings.get("clientMappings", {})
        if client_id in client_mappings:
            client_roles = [r["name"] for r in client_mappings[client_id].get("mappings", [])]
            frappe.logger().info(f"DEBUG: Client roles for {client_id}: {client_roles}")
            all_roles.extend(client_roles)

        frappe.logger().info(f"DEBUG: Raw roles from Keycloak: {all_roles}")

        # Filter internal roles
        frappe_roles = [
            role for role in all_roles
            if role not in KEYCLOAK_INTERNAL_ROLES
            and not role.startswith("default-roles-")
        ]
        frappe.logger().info(f"DEBUG: Filtered roles: {frappe_roles}")
        return frappe_roles

    except Exception as e:
        frappe.logger().error(f"DEBUG: Exception in get_keycloak_roles_for_user: {str(e)}")
        return []


def _sync_roles(email, doc):
    try:
        clients = get_keycloak_clients()
        if not clients:
            frappe.logger().info("DEBUG: No Social Login Keys found!")
            return

        all_roles = []
        for client in clients:
            roles = get_keycloak_roles_for_user(client, email)
            all_roles.extend(roles)

        all_roles = list(set(all_roles))
        frappe.logger().info(f"DEBUG: Final roles to assign to {email}: {all_roles}")

        if not all_roles:
            frappe.logger().info(f"DEBUG: No roles to assign for {email}")
            return

        existing_roles  = [r.role for r in doc.get("roles", [])]
        roles_added     = False

        for role in all_roles:
            if frappe.db.exists("Role", role) and role not in existing_roles:
                doc.append("roles", {"role": role})
                frappe.logger().info(f"DEBUG: Assigned role {role} to {email}")
                roles_added = True
            elif not frappe.db.exists("Role", role):
                frappe.logger().warning(f"DEBUG: Role {role} does not exist in Frappe")

        if roles_added:
            doc.save(ignore_permissions=True)
            frappe.db.commit()
            frappe.logger().info(f"DEBUG: Roles saved for {email}")
        else:
            frappe.logger().info(f"DEBUG: No new roles to add for {email}")

    except Exception as e:
        frappe.logger().error(f"DEBUG: _sync_roles failed: {str(e)}")


def assign_keycloak_roles_on_creation(doc, method=None):
    try:
        email = doc.name
        frappe.logger().info(f"DEBUG: after_insert fired for: {email}")
        _sync_roles(email, doc)
    except Exception as e:
        frappe.logger().error(f"DEBUG: after_insert failed: {str(e)}")


def assign_keycloak_roles_on_login():
    try:
        user = frappe.session.user
        if user == "Guest":
            return
        frappe.logger().info(f"DEBUG: on_login fired for: {user}")
        frappe_user = frappe.get_doc("User", user)
        _sync_roles(user, frappe_user)
    except Exception as e:
        frappe.logger().error(f"DEBUG: on_login failed: {str(e)}")


def logout_from_keycloak():
    frappe.local.response["type"]     = "redirect"
    frappe.local.response["location"] = (
        "http://10.150.48.12:8080/realms/kalyan/protocol/openid-connect/logout"
        "?client_id=frappe-client"
        "&post_logout_redirect_uri=http://10.150.48.12:8001/login"
    )
