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



def check_hr_status_on_login(email):
    """Check CubeHR status on every login and revoke if inactive."""
    try:
        # Find Keycloak User by email
        user_code = frappe.db.get_value('Keycloak User', {'email': email}, 'user_code')
        if not user_code:
            frappe.logger().info(f'HR CHECK: No Keycloak User found for {email}')
            return

        # Get CubeHR token and check status
        from keycloak_integration.utils_sync import (
            get_cubehr_token, get_employee_from_cubehr,
            map_emp_status, get_admin_token, get_keycloak_user,
            disable_keycloak_user, mark_synced
        )

        cubehr_token = get_cubehr_token()
        if not cubehr_token:
            frappe.logger().warning('HR CHECK: Could not get CubeHR token')
            return

        emp_code = str(user_code).lstrip('0') or '0'
        emp_data = get_employee_from_cubehr(cubehr_token, emp_code)
        
        if not emp_data:
            frappe.logger().warning(f'HR CHECK: Employee {emp_code} not found in CubeHR')
            return

        emp_status = emp_data.get('empStatus', 'Active')
        frappe.logger().info(f'HR CHECK: {email} empStatus={emp_status}')

        if emp_status.lower() != 'active':
            frappe.logger().warning(f'HR CHECK: {email} is {emp_status} — revoking access!')
            
            # Update Frappe status
            frappe.db.set_value('Keycloak User', user_code, 'status', 
                map_emp_status(emp_status))
            frappe.db.commit()

            # Disable in Keycloak
            kc_token = get_admin_token()
            if kc_token:
                kc_user = get_keycloak_user(kc_token, email)
                if kc_user:
                    disable_keycloak_user(kc_token, kc_user['id'], email)

            # Force logout current session
            frappe.local.login_manager.logout()
            frappe.throw('Your account has been deactivated. Please contact HR.')

    except frappe.ValidationError:
        raise
    except Exception as e:
        frappe.logger().error(f'HR CHECK: Error for {email}: {str(e)}')


def sync_location_roles(email, doc):
    """
    Creates and assigns combined role:location roles in Frappe.
    e.g. Stock Manager + Thrissur = Stock Manager:Thrissur role
    """
    try:
        # Get Keycloak User record to find locations
        user_code = frappe.db.get_value("Keycloak User", {"email": email}, "user_code")
        if not user_code:
            frappe.logger().info(f"LOCATION ROLES: No Keycloak User for {email}")
            return

        kc_user = frappe.db.get_value("Keycloak User", user_code, 
            ["user_location", "status"], as_dict=True)
        
        if not kc_user or not kc_user.user_location:
            frappe.logger().info(f"LOCATION ROLES: No locations for {user_code}")
            return

        if kc_user.status in ["Revoked", "Inactive"]:
            return

        # Parse locations
        locations = [l.strip() for l in kc_user.user_location.split(",") if l.strip()]
        if not locations:
            return

        frappe.logger().info(f"LOCATION ROLES: {email} locations={locations}")

        # Get current Frappe roles (non-location roles)
        base_roles = [r.role for r in doc.get("roles", []) 
                      if ":" not in r.role]

        frappe.logger().info(f"LOCATION ROLES: base_roles={base_roles}")

        existing_roles = [r.role for r in doc.get("roles", [])]
        roles_added = False

        # Create combined role:location for each base role + location
        for role in base_roles:
            for location in locations:
                combined = f"{role}:{location}"

                # Create Frappe role if not exists
                if not frappe.db.exists("Role", combined):
                    new_role = frappe.new_doc("Role")
                    new_role.role_name = combined
                    new_role.desk_access = 1
                    new_role.insert(ignore_permissions=True)
                    frappe.logger().info(f"LOCATION ROLES: Created role {combined}")

                # Assign to user if not already assigned
                if combined not in existing_roles:
                    doc.append("roles", {"role": combined})
                    frappe.logger().info(f"LOCATION ROLES: Assigned {combined} to {email}")
                    roles_added = True

        if roles_added:
            doc.save(ignore_permissions=True)
            frappe.db.commit()
            frappe.logger().info(f"LOCATION ROLES: Saved for {email}")

    except Exception as e:
        frappe.logger().error(f"LOCATION ROLES: Error for {email}: {str(e)}")

def assign_keycloak_roles_on_login():
    try:
        user = frappe.session.user
        if user == "Guest":
            return
        frappe.logger().info(f"DEBUG: on_login fired for: {user}")
        # HR handshake - check employment status on every login
        check_hr_status_on_login(user)
        frappe_user = frappe.get_doc("User", user)
        _sync_roles(user, frappe_user)
        sync_location_roles(user, frappe_user)
    except Exception as e:
        frappe.logger().error(f"DEBUG: on_login failed: {str(e)}")


def logout_from_keycloak():
    frappe.local.response["type"]     = "redirect"
    frappe.local.response["location"] = (
        "http://10.150.48.12:8080/realms/kalyan/protocol/openid-connect/logout"
        "?client_id=frappe-client"
        "&post_logout_redirect_uri=http://10.150.48.12:8001/login"
    )

@frappe.whitelist(allow_guest=True)
def sso_logout():
    """
    Complete SSO logout:
    1. Clear Frappe session
    2. Redirect to Keycloak logout (clears SSO session for ALL clients)
    3. Redirect back to React portal
    
    Supports both GET and POST.
    Call via: GET/POST /api/method/keycloak_integration.utils.sso_logout
    Optional param: redirect_to (default: React portal URL)
    """
    try:
        # Get redirect URL from request params or use default
        redirect_to = frappe.request.args.get(
            "redirect_to", 
            "https://10.150.48.12:5173"
        )

        # Get id_token_hint from session if available (better logout)
        id_token_hint = frappe.cache.hget(
            "keycloak_id_token", 
            frappe.session.user
        ) if frappe.session.user != "Guest" else None

        # Clear Frappe session first
        try:
            frappe.local.login_manager.logout()
            frappe.db.commit()
        except Exception as e:
            frappe.logger().warning(f"SSO LOGOUT: Frappe session clear error: {str(e)}")

        # Build Keycloak logout URL
        keycloak_logout_url = (
            "http://10.150.48.12:8080/realms/kalyan/protocol/openid-connect/logout"
            f"?client_id=frappe-client"
            f"&post_logout_redirect_uri={redirect_to}"
        )

        frappe.logger().info(f"SSO LOGOUT: Redirecting to {keycloak_logout_url}")
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = keycloak_logout_url

    except Exception as e:
        frappe.logger().error(f"SSO LOGOUT: Error: {str(e)}")
        # Fallback redirect to React portal
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = "https://10.150.48.12:5173"

@frappe.whitelist(allow_guest=True)
def keycloak_backchannel_logout():
    """
    Keycloak calls this endpoint when user logs out from ANY client.
    This invalidates the Frappe session for that user.
    """
    try:
        import jwt as pyjwt

        # Get logout token from request
        logout_token = frappe.request.form.get("logout_token", "")
        if not logout_token:
            frappe.logger().error("BACKCHANNEL: No logout_token received")
            return {"status": "error"}

        # Decode token (without verification for now - just get the subject)
        decoded = pyjwt.decode(logout_token, options={"verify_signature": False})
        frappe.logger().info(f"BACKCHANNEL: Logout token decoded: {decoded}")

        # Get email/subject from token
        email = decoded.get("email") or decoded.get("sub")
        if not email:
            return {"status": "error", "message": "No email in token"}

        # Find Frappe user by email
        frappe_user = frappe.db.get_value("User", {"email": email}, "name")
        if not frappe_user:
            # Try by username
            frappe_user = frappe.db.get_value("User", {"username": email}, "name")

        if frappe_user:
            # Delete all sessions for this user
            frappe.db.sql("DELETE FROM  WHERE user=%s", frappe_user)
            frappe.db.commit()
            frappe.logger().info(f"BACKCHANNEL: Logged out {frappe_user} from Frappe")
            return {"status": "success", "user": frappe_user}
        else:
            frappe.logger().warning(f"BACKCHANNEL: User not found for {email}")
            return {"status": "error", "message": "User not found"}

    except Exception as e:
        frappe.logger().error(f"BACKCHANNEL: Error: {str(e)}")
        return {"status": "error", "message": str(e)}

def on_frappe_logout():
    """Called on Frappe logout - redirects to Keycloak login page."""
    try:
        frappe.logger().info(f"FRAPPE LOGOUT: Redirecting to Keycloak login")
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = (
            "http://10.150.48.12:8080/realms/kalyan/protocol/openid-connect/logout"
            "?client_id=frappe-client"
            "&post_logout_redirect_uri=http://10.150.48.12:8001/login"
        )
    except Exception as e:
        frappe.logger().error(f"FRAPPE LOGOUT: Error: {str(e)}")


def on_logout():
    frappe.local.response["redirect_to"] = (
        "http://10.150.48.12:8080/realms/kalyan/protocol/openid-connect/logout"
        "?client_id=frappe-client"
        "&post_logout_redirect_uri=https://10.150.48.12:5173/applications?no_access=1"
    )


@frappe.whitelist()
def custom_logout():
    frappe.local.login_manager.logout()
    return {
        "redirect_url": (
            "http://10.150.48.12:8080/realms/kalyan/protocol/openid-connect/logout"
            "?client_id=frappe-client"
            "&post_logout_redirect_uri=" + 
            "https://10.150.48.12:5173/applications?no_access=1"
        )
    }
