# Repository guidance

## Review guidelines

- Treat any cross-account access to review jobs, customers, reports, exports, agent profiles, or deletion jobs as a P1 privacy issue. Cross-tenant resource lookups must return `404`.
- Treat any fallback from an unconnected tester account to the legacy administrator Hermes connector, or assignment of the `default` connector to a tester, as a P1 data-leak issue.
- Treat exposure of PDF passwords, session cookies, invitation/reset codes, service tokens, customer names, personal server addresses, or operator-specific paths in tracked files, URLs, logs, errors, or CI output as a P1 security issue.
- Invitation and password-reset codes must be one-time, expiring, stored only as hashes, and transported in URL fragments rather than query strings.
- Password change/reset, account disablement, and account deletion must invalidate existing sessions. Testers must not inherit administrator AI access.
- Existing v0.6.2 records must migrate to the legacy administrator account. Once tester data exists, do not propose application rollback to v0.6.2 because it lacks tenant filtering.
- Amounts, dates, policy status, and report totals must remain deterministic parser/domain outputs; AI must not become their factual source.
- Before accepting a change, expect `uv run ruff check .`, `uv run pytest`, `npm test -- --run`, the frontend production build, release-version validation, and tracked-source secret/infrastructure scanning to pass.
