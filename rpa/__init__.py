"""OpenFlow AI RPA worker package (Phase 9, D42).

The worker runs outside the backend process. It claims approved-only queue rows from
`rpa_logs`, opens the banking portal through Playwright and records the outcome.
"""
