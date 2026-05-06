app_name = "keycloak_integration"
app_title = "Keycloak Integration"
app_publisher = "Kalyan"
app_description = "A new app for keycloak integartion"
app_email = "shravan.a.sahi.ext@kalyanj.onmicrosoft.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "keycloak_integration",
# 		"logo": "/assets/keycloak_integration/logo.png",
# 		"title": "Keycloak Integration",
# 		"route": "/keycloak_integration",
# 		"has_permission": "keycloak_integration.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/keycloak_integration/css/keycloak_integration.css"
app_include_js = ["/assets/keycloak_integration/js/keycloak_integration.js"]

# include js, css files in header of web template
# web_include_css = "/assets/keycloak_integration/css/keycloak_integration.css"
# web_include_js = "/assets/keycloak_integration/js/keycloak_integration.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "keycloak_integration/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "keycloak_integration/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "keycloak_integration.utils.jinja_methods",
# 	"filters": "keycloak_integration.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "keycloak_integration.install.before_install"
# after_install = "keycloak_integration.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "keycloak_integration.uninstall.before_uninstall"
# after_uninstall = "keycloak_integration.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "keycloak_integration.utils.before_app_install"
# after_app_install = "keycloak_integration.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "keycloak_integration.utils.before_app_uninstall"
# after_app_uninstall = "keycloak_integration.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "keycloak_integration.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"keycloak_integration.tasks.all"
# 	],
# 	"daily": [
# 		"keycloak_integration.tasks.daily"
# 	],
# 	"hourly": [
# 		"keycloak_integration.tasks.hourly"
# 	],
# 	"weekly": [
# 		"keycloak_integration.tasks.weekly"
# 	],
# 	"monthly": [
# 		"keycloak_integration.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "keycloak_integration.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "keycloak_integration.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "keycloak_integration.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "keycloak_integration.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["keycloak_integration.utils.before_request"]
# after_request = ["keycloak_integration.utils.after_request"]

# Job Events
# ----------
# before_job = ["keycloak_integration.utils.before_job"]
# after_job = ["keycloak_integration.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"keycloak_integration.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# Require all whitelisted methods to have type annotations
require_type_annotated_api_methods = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []


doc_events = {
    # Sync Keycloak User to Keycloak on save
    "Keycloak User": {
        "after_insert": "keycloak_integration.utils_sync.enrich_and_sync",
        "on_update":    "keycloak_integration.utils_sync.sync_single_user",
    },
    # Sync roles when role mapping is saved
    "Keycloak User Roles": {
        "after_insert": "keycloak_integration.utils_sync.sync_all_roles",
        "on_update":    "keycloak_integration.utils_sync.sync_all_roles",
    },
    # Assign Frappe roles on Frappe User creation via Keycloak SSO
    "User": {
        "after_insert": "keycloak_integration.utils.assign_keycloak_roles_on_creation"
    }
}

on_login = "keycloak_integration.utils.assign_keycloak_roles_on_login"
on_logout = ["keycloak_integration.utils.on_logout"]

# Fallback — also trigger on session creation (covers SSO logins)
on_session_creation = "keycloak_integration.utils.assign_keycloak_roles_on_login"

website_route_rules = [{'from_route': '/portal/<path:app_path>', 'to_route': 'portal'}, {'from_route': '/portal/<path:app_path>', 'to_route': 'portal'},]