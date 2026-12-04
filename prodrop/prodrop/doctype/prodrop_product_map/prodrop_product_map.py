import frappe
from frappe.model.document import Document


class ProDropProductMap(Document):
    def validate(self):
        self.cj_pid = (self.cj_pid or "").strip()
        self.cj_vid = (self.cj_vid or "").strip()
        if not self.cj_vid:
            frappe.throw("A CJ variant id is required.")
        if self.weight_g is not None and self.weight_g < 0:
            frappe.throw("Weight cannot be negative.")
