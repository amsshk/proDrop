app_name = "prodrop"
app_title = "proDrop"
app_publisher = "EzDevSoft"
app_description = "Automated dropshipping for ERPNext"
app_email = "admin@ezdevsoft.net"
app_license = "mit"

required_apps = ["erpnext"]

# Both hooks below are inert until CJ Settings is configured:
# on_submit returns immediately unless "Place CJ orders when a Sales Order is
# submitted" is ticked, and the status sync returns immediately unless CJ
# integration is enabled. Installing this app changes no behaviour on its own.
doc_events = {
	"Sales Order": {"on_submit": "prodrop.orders.on_sales_order_submit"},
}

scheduler_events = {
	"hourly": ["prodrop.orders.sync_supplier_order_status"],
}

# Still deliberately off: these change prices and product selection, so they wait
# until a manual run has been reviewed.
#
# scheduler_events = {
# 	"hourly": ["prodrop.tasks.sync_supplier_stock"],
# 	"daily": ["prodrop.tasks.refresh_trends"],
# }
