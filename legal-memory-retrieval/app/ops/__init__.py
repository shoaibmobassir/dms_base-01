"""MatterOps (plan 48): matter codes, time, pending matters, rates, billing, invoices, payments, reminders,
intake, readiness and the partner dashboard.

Every write follows the firm write-layer contract (``app.firm``): permission check, validation, one transaction
with an ``emit()``ed domain event (the live-update stream), commit, then an audit record. Money is integer minor
units with an ISO currency; never floats.
"""
