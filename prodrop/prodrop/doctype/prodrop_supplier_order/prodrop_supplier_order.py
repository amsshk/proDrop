from frappe.model.document import Document


class ProDropSupplierOrder(Document):
    """A CJ order placed for one Sales Order.

    Placed Unpaid is the honest resting state: CJ creates the order but does not
    ship until it is paid. Payment is deliberately left to a person.
    """

    pass
