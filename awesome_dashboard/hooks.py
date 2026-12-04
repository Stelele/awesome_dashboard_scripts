app_name = "awesome_dashboard"
app_title = "Awesome Dashboard"
app_publisher = "Gift Mugweni"
app_description = "What if there's one dashboard to rule them all. withing reason of cause. "
app_email = "giftmugweni@gmail.com"
app_license = "mit"

# Fixtures
# ------------------

fixtures = [
	{"dt": "Role", "filters": [["name", "=", "Awesome Dashboard User"]]},
	{"dt": "Custom Field", "filters": [["name", "=", "Journal Entry-ops_line_id"]]},
]

# Apps
# ------------------

required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "awesome_dashboard",
# 		"logo": "/assets/awesome_dashboard/logo.png",
# 		"title": "Awesome Dashboard",
# 		"route": "/awesome_dashboard",
# 		"has_permission": "awesome_dashboard.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/awesome_dashboard/css/awesome_dashboard.css"
# app_include_js = "/assets/awesome_dashboard/js/awesome_dashboard.js"

# include js, css files in header of web template
# web_include_css = "/assets/awesome_dashboard/css/awesome_dashboard.css"
# web_include_js = "/assets/awesome_dashboard/js/awesome_dashboard.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "awesome_dashboard/public/scss/website"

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
# app_include_icons = "awesome_dashboard/public/icons.svg"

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
# 	"methods": "awesome_dashboard.utils.jinja_methods",
# 	"filters": "awesome_dashboard.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "awesome_dashboard.install.before_install"
after_install = "awesome_dashboard.installer.after_install"

# grant/keep the dashboard role permissions (idempotent, preserves standard perms)
after_migrate = ["awesome_dashboard.installer.after_migrate"]

# Uninstallation
# ------------

# before_uninstall = "awesome_dashboard.uninstall.before_uninstall"
# after_uninstall = "awesome_dashboard.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "awesome_dashboard.utils.before_app_install"
# after_app_install = "awesome_dashboard.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "awesome_dashboard.utils.before_app_uninstall"
# after_app_uninstall = "awesome_dashboard.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "awesome_dashboard.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "awesome_dashboard.notifications.get_notification_config"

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
# 		"awesome_dashboard.tasks.all"
# 	],
# 	"daily": [
# 		"awesome_dashboard.tasks.daily"
# 	],
# 	"hourly": [
# 		"awesome_dashboard.tasks.hourly"
# 	],
# 	"weekly": [
# 		"awesome_dashboard.tasks.weekly"
# 	],
# 	"monthly": [
# 		"awesome_dashboard.tasks.monthly"
# 	],
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
	"daily": ["awesome_dashboard.api.refunds.close_stale_dashboard_sessions"],
}

# Testing
# -------

# before_tests = "awesome_dashboard.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "awesome_dashboard.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "awesome_dashboard.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "awesome_dashboard.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["awesome_dashboard.utils.before_request"]
# after_request = ["awesome_dashboard.utils.after_request"]

# Job Events
# ----------
# before_job = ["awesome_dashboard.utils.before_job"]
# after_job = ["awesome_dashboard.utils.after_job"]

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
# 	"awesome_dashboard.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
