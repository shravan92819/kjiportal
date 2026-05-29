import frappe
import requests
from frappe.utils.password import get_decrypted_password
from keycloak_integration.keycloak_integration.doctype.kji_portal_settings.kji_portal_settings import get_settings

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



def validate_user_location(email):
    """Validate if user company matches allowed locations."""
    try:
        user_code = frappe.db.get_value("Keycloak User", {"email": email}, "user_code")
        if not user_code:
            return
        kc_user = frappe.db.get_value("Keycloak User", user_code,
            ["company", "user_location", "status"], as_dict=True)
        if not kc_user or not kc_user.user_location or not kc_user.company:
            return
        LOCATION_ALIASES = {
            "TRISSUR": "THRISSUR",
            "TRICHUR": "THRISSUR",
            "COCHIN": "KOCHI",
            "TRIVANDRUM": "THIRUVANANTHAPURAM",
            "CALICUT": "KOZHIKODE",
            "BOMBAY": "MUMBAI",
            "MADRAS": "CHENNAI",
        }
        company_upper = kc_user.company.strip().upper()
        company_normalized = LOCATION_ALIASES.get(company_upper, company_upper)
        locations = [l.strip().upper() for l in kc_user.user_location.split(",") if l.strip()]
        locations_normalized = [LOCATION_ALIASES.get(l, l) for l in locations]
        frappe.logger().info(f"LOCATION VALIDATE: {user_code} company={company_normalized} locations={locations_normalized}")
        if company_normalized not in locations_normalized:
            frappe.logger().warning(f"LOCATION VALIDATE: {user_code} BLOCKED")
            # Delete session to force logout
            if hasattr(frappe.local, "session") and frappe.local.session:
                sid = frappe.local.session.get("sid")
                if sid:
                    frappe.db.sql("DELETE FROM `tabSessions` WHERE sid=%s", sid)
                    frappe.db.commit()
            # Clear session cookies
            frappe.local.cookie_manager.delete_cookie("sid")
            frappe.local.cookie_manager.delete_cookie("user_id")
            frappe.local.cookie_manager.delete_cookie("full_name")
            frappe.local.cookie_manager.delete_cookie("system_user")
            # Redirect to login with error
            import urllib.parse
            error = urllib.parse.quote("No location permission. Please contact HR.")
            frappe.local.response["type"] = "redirect"
            frappe.local.response["location"] = f"/login?error={error}"
        else:
            frappe.logger().info(f"LOCATION VALIDATE: {user_code} PASSED")
    except Exception as e:
        frappe.logger().error(f"LOCATION VALIDATE: Error for {email}: {str(e)}")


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


def on_session_creation_handler():
    """
    Called on every new session creation (SSO login).
    Handles role sync and location validation.
    """
    try:
        user = frappe.session.user
        if not user or user == "Guest":
            return

        frappe.logger().info(f"SESSION CREATION: {user}")

        # Check HR status
        check_hr_status_on_login(user)

        # Sync roles
        frappe_user = frappe.get_doc("User", user)
        _sync_roles(user, frappe_user)
        sync_location_roles(user, frappe_user)

        # Validate location AFTER session is created
        user_code = frappe.db.get_value("Keycloak User", {"email": user}, "user_code")
        if not user_code:
            return

        kc_user = frappe.db.get_value("Keycloak User", user_code,
            ["company", "user_location"], as_dict=True)

        if not kc_user or not kc_user.user_location or not kc_user.company:
            return

        LOCATION_ALIASES = {
            "TRISSUR": "THRISSUR",
            "TRICHUR": "THRISSUR",
            "COCHIN": "KOCHI",
            "TRIVANDRUM": "THIRUVANANTHAPURAM",
            "CALICUT": "KOZHIKODE",
            "BOMBAY": "MUMBAI",
            "MADRAS": "CHENNAI",
        }

        company_upper = kc_user.company.strip().upper()
        company_normalized = LOCATION_ALIASES.get(company_upper, company_upper)
        locations = [l.strip().upper() for l in kc_user.user_location.split(",") if l.strip()]
        locations_normalized = [LOCATION_ALIASES.get(l, l) for l in locations]

        if company_normalized not in locations_normalized:
            frappe.logger().warning(f"SESSION CREATION: {user_code} location blocked - {company_normalized} not in {locations_normalized}")
            # Set cache flag for redirect_post_login to pick up
            frappe.cache.set_value(f"location_denied_{user_code}", True, expires_in_sec=60)
            frappe.logger().info(f"SESSION CREATION: Cache flag set for {user_code}")
        else:
            frappe.logger().info(f"SESSION CREATION: {user_code} location validated OK")

    except Exception as e:
        frappe.logger().error(f"SESSION CREATION: Error: {str(e)}")

def assign_keycloak_roles_on_login():
    try:
        user = frappe.session.user
        if user == "Guest":
            return
        frappe.logger().info(f"DEBUG: on_login fired for: {user}")
        # HR handshake - check employment status on every login
        check_hr_status_on_login(user)
        # Validate user location
        # validate_user_location handled in on_session_creation
        frappe_user = frappe.get_doc("User", user)
        _sync_roles(user, frappe_user)
        sync_location_roles(user, frappe_user)
    except frappe.AuthenticationError:
        raise
    except Exception as e:
        frappe.logger().error(f"DEBUG: on_login failed: {str(e)}")


def logout_from_keycloak():
    s = get_settings()
    frappe.local.response["type"]     = "redirect"
    frappe.local.response["location"] = (
        f"{s.keycloak_base_url}/realms/{s.keycloak_realm}/protocol/openid-connect/logout"
        "?client_id=frappe-client"
        f"&post_logout_redirect_uri={s.frappe_login_url}"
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
            get_settings().portal_url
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
        s = get_settings()
        keycloak_logout_url = (
            f"{s.keycloak_base_url}/realms/{s.keycloak_realm}/protocol/openid-connect/logout"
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
        frappe.local.response["location"] = get_settings().portal_url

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
        s = get_settings()
        frappe.logger().info(f"FRAPPE LOGOUT: Redirecting to Keycloak login")
        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = (
            f"{s.keycloak_base_url}/realms/{s.keycloak_realm}/protocol/openid-connect/logout"
            "?client_id=frappe-client"
            f"&post_logout_redirect_uri={s.frappe_login_url}"
        )
    except Exception as e:
        frappe.logger().error(f"FRAPPE LOGOUT: Error: {str(e)}")


def on_logout():
    s = get_settings()
    frappe.local.response["redirect_to"] = (
        f"{s.keycloak_base_url}/realms/{s.keycloak_realm}/protocol/openid-connect/logout"
        "?client_id=frappe-client"
        f"&post_logout_redirect_uri={s.portal_url}/applications?no_access=1"
    )


@frappe.whitelist()
def custom_logout():
    s = get_settings()
    frappe.local.login_manager.logout()
    return {
        "redirect_url": f"{s.portal_url}/applications?no_access=1"
    }


@frappe.whitelist()
def get_keycloak_users(search=None, status=None, user_type=None):
    """
    API to list Keycloak Users with their details.
    Used by React portal team.
    
    URL: /api/method/keycloak_integration.utils.get_keycloak_users
    Params:
        search: search by user_code or full_name (optional)
        status: Active/Inactive/Revoked (optional)
        user_type: Gold/Silver/Diamond (optional)
    """
    try:
        filters = {}
        if status:
            filters["status"] = status
        if user_type:
            filters["user_type"] = user_type

        users = frappe.get_all(
            "Keycloak User",
            filters=filters,
            fields=[
                "user_code",
                "full_name",
                "email",
                "user_type",
                "status",
                "company",
                "user_location",
                "designation",
                "level",
                "last_synced"
            ],
            order_by="full_name asc"
        )

        # Apply search filter
        if search:
            search_lower = search.lower()
            users = [u for u in users if
                search_lower in (u.get("user_code") or "").lower() or
                search_lower in (u.get("full_name") or "").lower() or
                search_lower in (u.get("email") or "").lower()
            ]

        # Format response
        result = []
        for u in users:
            result.append({
                "user_code": u.get("user_code"),
                "full_name": u.get("full_name"),
                "email": u.get("email"),
                "user_type": u.get("user_type"),
                "status": u.get("status"),
                "primary_location": u.get("company"),
                "locations": [l.strip() for l in (u.get("user_location") or "").split(",") if l.strip()],
                "designation": u.get("designation"),
                "level": u.get("level"),
                "last_synced": str(u.get("last_synced")) if u.get("last_synced") else None
            })

        return {
            "status": "success",
            "count": len(result),
            "users": result
        }

    except Exception as e:
        frappe.logger().error(f"GET_KEYCLOAK_USERS: Error: {str(e)}")
        return {
            "status": "error",
            "message": str(e)
        }


@frappe.whitelist()
def get_keycloak_users(search=None, status=None, user_type=None):
    """
    API to list Keycloak Users with their details.
    Used by React portal team.
    
    URL: /api/method/keycloak_integration.utils.get_keycloak_users
    Params:
        search: search by user_code or full_name (optional)
        status: Active/Inactive/Revoked (optional)
        user_type: Gold/Silver/Diamond (optional)
    """
    try:
        filters = {}
        if status:
            filters["status"] = status
        if user_type:
            filters["user_type"] = user_type

        users = frappe.get_all(
            "Keycloak User",
            filters=filters,
            fields=[
                "user_code",
                "full_name",
                "email",
                "user_type",
                "status",
                "company",
                "user_location",
                "designation",
                "level",
                "last_synced"
            ],
            order_by="full_name asc"
        )

        # Apply search filter
        if search:
            search_lower = search.lower()
            users = [u for u in users if
                search_lower in (u.get("user_code") or "").lower() or
                search_lower in (u.get("full_name") or "").lower() or
                search_lower in (u.get("email") or "").lower()
            ]

        # Format response
        result = []
        for u in users:
            result.append({
                "user_code": u.get("user_code"),
                "full_name": u.get("full_name"),
                "email": u.get("email"),
                "user_type": u.get("user_type"),
                "status": u.get("status"),
                "primary_location": u.get("company"),
                "locations": [l.strip() for l in (u.get("user_location") or "").split(",") if l.strip()],
                "designation": u.get("designation"),
                "level": u.get("level"),
                "last_synced": str(u.get("last_synced")) if u.get("last_synced") else None
            })

        return {
            "status": "success",
            "count": len(result),
            "users": result
        }

    except Exception as e:
        frappe.logger().error(f"GET_KEYCLOAK_USERS: Error: {str(e)}")
        return {
            "status": "error",
            "message": str(e)
        }


@frappe.whitelist()
def get_frappe_keycloak_users(search=None, status=None, user_type=None):
    """
    API to list Keycloak Users with their details.
    Used by React portal team.
    
    URL: /api/method/keycloak_integration.utils.get_keycloak_users
    Params:
        search: search by user_code or full_name (optional)
        status: Active/Inactive/Revoked (optional)
        user_type: Gold/Silver/Diamond (optional)
    """
    try:
        filters = {}
        if status:
            filters["status"] = status
        if user_type:
            filters["user_type"] = user_type

        users = frappe.get_all(
            "Keycloak User",
            filters=filters,
            fields=[
                "user_code",
                "full_name",
                "email",
                "user_type",
                "status",
                "company",
                "user_location",
                "designation",
                "level",
                "last_synced"
            ],
            order_by="full_name asc"
        )

        # Apply search filter
        if search:
            search_lower = search.lower()
            users = [u for u in users if
                search_lower in (u.get("user_code") or "").lower() or
                search_lower in (u.get("full_name") or "").lower() or
                search_lower in (u.get("email") or "").lower()
            ]

        # Format response
        result = []
        for u in users:
            result.append({
                "user_code": u.get("user_code"),
                "full_name": u.get("full_name"),
                "email": u.get("email"),
                "user_type": u.get("user_type"),
                "status": u.get("status"),
                "primary_location": u.get("company"),
                "locations": [l.strip() for l in (u.get("user_location") or "").split(",") if l.strip()],
                "designation": u.get("designation"),
                "level": u.get("level"),
                "last_synced": str(u.get("last_synced")) if u.get("last_synced") else None
            })

        return {
            "status": "success",
            "count": len(result),
            "users": result
        }

    except Exception as e:
        frappe.logger().error(f"GET_KEYCLOAK_USERS: Error: {str(e)}")
        return {
            "status": "error",
            "message": str(e)
        }

@frappe.whitelist(allow_guest=True)
def get_central_portal_users(search: str = None, status: str = None, user_type: str = None):
    """
    API to list Keycloak Users with their details.
    Used by React portal team.

    URL: /api/method/keycloak_integration.utils.get_central_portal_users
    Params:
        search: search by user_code, full_name or email (optional)
        status: Active/Inactive/Revoked (optional)
        user_type: Gold/Silver/Diamond (optional)
    """
    try:
        filters = {}
        if status:
            filters["status"] = status
        if user_type:
            filters["user_type"] = user_type

        users = frappe.get_all(
            "Keycloak User",
            filters=filters,
            fields=[
                "user_code",
                "full_name",
                "email",
                "user_type",
                "status",
                "company",
                "user_location",
                "designation",
                "level",
                "last_synced"
            ],
            order_by="full_name asc"
        )

        if search:
            search_lower = search.lower()
            users = [u for u in users if
                search_lower in (u.get("user_code") or "").lower() or
                search_lower in (u.get("full_name") or "").lower() or
                search_lower in (u.get("email") or "").lower()
            ]

        result = []
        for u in users:
            result.append({
                "user_code": u.get("user_code"),
                "full_name": u.get("full_name"),
                "email": u.get("email"),
                "user_type": u.get("user_type"),
                "status": u.get("status"),
                "primary_location": u.get("company"),
                "locations": [l.strip() for l in (u.get("user_location") or "").split(",") if l.strip()],
                "designation": u.get("designation"),
                "level": u.get("level"),
                "last_synced": str(u.get("last_synced")) if u.get("last_synced") else None
            })

        return {
            "status": "success",
            "count": len(result),
            "users": result
        }

    except Exception as e:
        frappe.logger().error(f"GET_CENTRAL_PORTAL_USERS: Error: {str(e)}")
        return {
            "status": "error",
            "message": str(e)
        }


@frappe.whitelist(allow_guest=True)
def get_portal_applications():
    """
    Return all enabled portal applications with dynamically-built Keycloak auth URLs.

    The React portal calls this once on load instead of reading from .env vars.
    Response shape:
        {
          "status": "success",
          "apps": [
            {
              "app_name": "HR",
              "app_label": "HR Portal",
              "keycloak_client_id": "frappe-client",
              "frappe_site_url": "http://10.150.48.12:8001",
              "auth_url": "<full Keycloak OAuth2 authorize URL>",
              "required_roles": ["frappe_user", "hr_portal_user"],
              "icon_class": "",
              "logo": "/files/hr_logo.png",
              "app_description": "Manage HR operations"
            },
            ...
          ]
        }
    """
    try:
        s = get_settings()
        base = f"{s.keycloak_base_url}/realms/{s.keycloak_realm}/protocol/openid-connect/auth"

        apps = frappe.get_all(
            "KJI Portal Application",
            filters={"enabled": 1},
            fields=["app_name", "app_label", "keycloak_client_id",
                    "frappe_site_url", "required_roles", "icon_class",
                    "logo", "app_description"],
            order_by="creation asc",
        )

        result = []
        for app in apps:
            redirect_uri = (
                f"{app.frappe_site_url}/api/method"
                "/frappe.integrations.oauth2_logins.login_via_keycloak"
            )
            from urllib.parse import urlencode
            auth_url = base + "?" + urlencode({
                "response_type": "code",
                "scope": "openid email profile",
                "client_id": app.keycloak_client_id,
                "redirect_uri": redirect_uri,
            })
            roles = [r.strip() for r in (app.required_roles or "").split(",") if r.strip()]
            result.append({
                "app_name":          app.app_name,
                "app_label":         app.app_label or app.app_name,
                "keycloak_client_id": app.keycloak_client_id,
                "frappe_site_url":   app.frappe_site_url,
                "auth_url":          auth_url,
                "required_roles":    roles,
                "icon_class":        app.icon_class or "",
                "logo":              app.logo or "",
                "app_description":   app.app_description or "",
            })

        return {"status": "success", "apps": result}

    except Exception as e:
        frappe.logger().error(f"GET_PORTAL_APPLICATIONS: {str(e)}")
        return {"status": "error", "message": str(e)}
