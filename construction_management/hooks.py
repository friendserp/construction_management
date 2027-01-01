app_name = "construction_management"
app_title = "Construction Management"
app_publisher = "Friends ERP"
app_description = "Frappe app for construction firms"
app_email = "friendserpnext@gmail.com"
app_license = "mit"

# Apps
# ------------------

# # Only list apps bench can resolve from GitHub. klc_custom is a private/local app —
# install it manually on the server; see install/before_install.py for a reminder.
required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "construction_management",
# 		"logo": "/assets/construction_management/logo.png",
# 		"title": "Construction Management",
# 		"route": "/construction_management",
# 		"has_permission": "construction_management.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/construction_management/css/construction_management.css"
# app_include_js = "/assets/construction_management/js/construction_management.js"

# include js, css files in header of web template
# web_include_css = "/assets/construction_management/css/construction_management.css"
# web_include_js = "/assets/construction_management/js/construction_management.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "construction_management/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js: Project and Timesheet have no client scripts in this app (the files never existed).

# boq_decimals.js: qty, unit rate and amount shown with up to 7 decimals, only those not zero
doctype_js = {"Task": "public/js/boq_decimals.js"}
doctype_list_js = {"Task": "public/js/boq_decimals.js"}
doctype_tree_js = {
	"Task": ["public/js/boq_decimals.js", "public/js/task_tree.js"]
}

# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "construction_management/public/icons.svg"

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
jinja = {
	"methods": [
		"construction_management.construction_management.doctype.daily_monitoring.daily_monitoring.dr_summary_blocks",
		"construction_management.construction_management.doctype.daily_monitoring.daily_monitoring.dr_summary_report",
		"construction_management.construction_management.doctype.daily_monitoring.daily_monitoring.project_detail_report",
	],
}
# jinja = {
# 	"methods": "construction_management.utils.jinja_methods",
# 	"filters": "construction_management.utils.jinja_filters"
# }

# Installation
# ------------

before_install = "construction_management.install.before_install.execute"
after_install = "construction_management.install.setup_workspaces.execute"

after_migrate = [
	"construction_management.dashboard_fixtures.setup_all",
	"construction_management.task_tree.ensure_task_subject_text",
]

# Uninstallation
# ------------

# before_uninstall = "construction_management.uninstall.before_uninstall"
# after_uninstall = "construction_management.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "construction_management.utils.before_app_install"
# after_app_install = "construction_management.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "construction_management.utils.before_app_uninstall"
# after_app_uninstall = "construction_management.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "construction_management.notifications.get_notification_config"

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

doc_events = {
	"Task": {
		"before_insert": [
			"construction_management.task_hooks.copy_fields_from_template",
			# Work Type (Normal / Structure): a new task takes its parent group's, and a group
			# passes a change on to every task under it.
			"construction_management.report_type.inherit_from_parent",
		],
		"on_update": "construction_management.report_type.cascade_on_change",
	},
	"Timesheet": {
		"on_submit": "construction_management.task_hooks.update_task_todate_values",
		"on_cancel": "construction_management.task_hooks.update_task_todate_values"
	}
}


# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"construction_management.tasks.all"
# 	],
# 	"daily": [
# 		"construction_management.tasks.daily"
# 	],
# 	"hourly": [
# 		"construction_management.tasks.hourly"
# 	],
# 	"weekly": [
# 		"construction_management.tasks.weekly"
# 	],
# 	"monthly": [
# 		"construction_management.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "construction_management.install.before_tests"

# BOQ amount, and a Task delete that does not go in circles (see task_tree.py).
override_doctype_class = {"Task": "construction_management.task_tree.BOQTask"}

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "construction_management.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "construction_management.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "construction_management.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["construction_management.utils.before_request"]
# after_request = ["construction_management.utils.after_request"]

# Job Events
# ----------
# before_job = ["construction_management.utils.before_job"]
# after_job = ["construction_management.utils.after_job"]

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
# 	"construction_management.auth.validate"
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

# Task and Project custom fields and property setters this app relies on (BOQ fields, CBD link,
# resource tables, contract dates, cost roll-ups). `total_expense_claim` is HRMS's own field.
fixtures = [
	{
		"dt": "Custom Field",
		"filters": [["dt", "in", ["Task", "Project"]], ["fieldname", "!=", "total_expense_claim"]],
	},
	{
		"dt": "Property Setter",
		"filters": [["doc_type", "in", ["Task", "Project"]]],
	},
]
