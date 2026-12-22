"""Shopify: signed webhooks, order/customer/product sync and policy-gated writes.

Development stores only. Our database stays the system of record that policy reads; Shopify
is refetched before any write so decisions never use stale facts.
"""
