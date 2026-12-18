"""Collection and index definitions for §6 (D31).

Indexes live in code so the database can be rebuilt identically on any machine:

    ..\\.venv\\Scripts\\python.exe ..\\scripts\\init-db.py

Rules:

- Business identifiers are unique (`customer_id`, `form_id`); Mongo's `_id` stays internal.
- Listing indexes lead with the field the dashboard filters on and end with `created_at`
  so the newest-first sort is served by the index (D11: a user sees only their own rows).
- Soft delete (§4.3) is a filter, not an index key: `deleted_at` is null for live rows.
- `audit_logs` is append-only (D32, D44, D45): the application only inserts. Production
  should run the backend with a MongoDB Atlas database user whose role grants
  `insert`/`find` on the application database and **no** `update`/`delete`/`drop` on
  `audit_logs` (or a custom role built from `read` + `insert` only), so the append-only
  rule is enforced by the database, not just by code review. A separate migration/admin
  user is used by `scripts/init-db.py` and `scripts/create-admin.py`.
"""

from pymongo import ASCENDING, DESCENDING, IndexModel

CREATED_DESC = ("created_at", DESCENDING)
CREATED_ASC = ("created_at", ASCENDING)

COLLECTIONS: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel([("email", ASCENDING)], unique=True, name="uq_email"),
        IndexModel([("role", ASCENDING), ("is_active", ASCENDING)], name="ix_role_active"),
    ],
    "roles": [
        IndexModel([("name", ASCENDING)], unique=True, name="uq_name"),
    ],
    "customers": [
        IndexModel([("customer_id", ASCENDING)], unique=True, name="uq_customer_id"),
        # One live approved record per form (D41); soft-deleted rows are excluded so a
        # compensation rollback never blocks a later retry.
        IndexModel(
            [("form_id", ASCENDING)],
            unique=True,
            name="uq_form_id",
            partialFilterExpression={"deleted_at": None},
        ),
        IndexModel(
            [("created_by", ASCENDING), CREATED_DESC], name="ix_owner_created"
        ),
        IndexModel([("branch", ASCENDING), CREATED_DESC], name="ix_branch_created"),
        IndexModel([("nrc_number", ASCENDING)], name="ix_nrc"),
    ],
    "bank_forms": [
        IndexModel([("form_id", ASCENDING)], unique=True, name="uq_form_id"),
        IndexModel([("owner_id", ASCENDING), CREATED_DESC], name="ix_owner_created"),
        IndexModel([("sha256", ASCENDING)], name="ix_sha256"),
        # One live copy per owner per checksum (D38). Soft-deleted rows are excluded so
        # the same scan can be uploaded again later without resurrecting a closed row.
        IndexModel(
            [("owner_id", ASCENDING), ("sha256", ASCENDING)],
            unique=True,
            name="uq_owner_sha256",
            partialFilterExpression={"deleted_at": None},
        ),
    ],
    "extracted_data": [
        IndexModel(
            [("form_id", ASCENDING), ("attempt", ASCENDING)],
            unique=True,
            name="uq_form_attempt",
        ),
    ],
    "verification_logs": [
        IndexModel([("form_id", ASCENDING), CREATED_ASC], name="ix_form_created"),
        IndexModel([("actor_id", ASCENDING), CREATED_DESC], name="ix_actor_created"),
    ],
    "processing_status": [
        IndexModel(
            [("form_id", ASCENDING), ("stage", ASCENDING)],
            unique=True,
            name="uq_form_stage",
        ),
        IndexModel([("state", ASCENDING), ("updated_at", DESCENDING)], name="ix_state"),
    ],
    "rpa_logs": [
        IndexModel(
            [("customer_id", ASCENDING), ("attempt", ASCENDING)],
            unique=True,
            name="uq_customer_attempt",
        ),
        IndexModel([("customer_id", ASCENDING), CREATED_DESC], name="ix_customer_created"),
        IndexModel([("owner_id", ASCENDING), CREATED_DESC], name="ix_owner_created"),
        IndexModel([("status", ASCENDING), CREATED_ASC], name="ix_status_created"),
    ],
    "audit_logs": [
        IndexModel([CREATED_DESC], name="ix_created"),
        IndexModel([("actor_id", ASCENDING), CREATED_DESC], name="ix_actor_created"),
        IndexModel([("entity", ASCENDING), ("entity_id", ASCENDING)], name="ix_entity"),
    ],
    "notifications": [
        IndexModel([("user_id", ASCENDING), CREATED_DESC], name="ix_user_created"),
        IndexModel([("user_id", ASCENDING), ("read_at", ASCENDING)], name="ix_user_read"),
    ],
    # D50: explicit hard-delete exception to D31 for consent/retention erasure.
    "training_samples": [
        IndexModel([("sample_id", ASCENDING)], unique=True, name="uq_sample_id"),
        IndexModel([("form_id", ASCENDING), ("kind", ASCENDING)], name="ix_form_kind"),
        IndexModel(
            [("field", ASCENDING), ("kind", ASCENDING), ("status", ASCENDING)],
            name="ix_field_kind_status",
        ),
        IndexModel([("status", ASCENDING), ("expires_at", ASCENDING)], name="ix_status_expiry"),
        IndexModel([("expires_at", ASCENDING)], name="ix_expiry"),
    ],
}
