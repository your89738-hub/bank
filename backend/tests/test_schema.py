"""Schema definitions must stay complete and consistent. No database needed."""

from app.core.schema import COLLECTIONS

EXPECTED = {
    "users",
    "roles",
    "customers",
    "bank_forms",
    "extracted_data",
    "verification_logs",
    "processing_status",
    "rpa_logs",
    "audit_logs",
    "notifications",
    "training_samples",
}


def test_all_eleven_collections_are_defined() -> None:
    assert set(COLLECTIONS) == EXPECTED


def test_every_collection_has_at_least_one_index() -> None:
    for name, indexes in COLLECTIONS.items():
        assert indexes, f"{name} has no index"


def test_index_names_are_unique_per_collection() -> None:
    for name, indexes in COLLECTIONS.items():
        names = [index.document["name"] for index in indexes]
        assert len(names) == len(set(names)), f"{name} has duplicate index names"


def test_every_collection_is_indexed_by_its_business_id() -> None:
    unique_keys = {
        "customers": "customer_id",
        "bank_forms": "form_id",
        "training_samples": "sample_id",
    }
    for collection, field in unique_keys.items():
        unique_fields = [
            tuple(index.document["key"])
            for index in COLLECTIONS[collection]
            if index.document.get("unique")
        ]
        assert (field,) in unique_fields, f"{collection} is not unique on {field}"


def test_owner_scoped_indexes_exist_for_dashboard_queries() -> None:
    """A user sees only their own rows (D11), so the owner index must lead with the owner."""
    for collection, owner_field in (("customers", "created_by"), ("bank_forms", "owner_id")):
        first_keys = [
            next(iter(index.document["key"])) for index in COLLECTIONS[collection]
        ]
        assert owner_field in first_keys, f"{collection} cannot query by {owner_field}"


def test_soft_delete_is_not_an_index_key() -> None:
    """`deleted_at` filters live rows; it is intentionally not the leading key."""
    for name, indexes in COLLECTIONS.items():
        for index in indexes:
            first_key = next(iter(index.document["key"]))
            assert first_key != "deleted_at", f"{name} leads with deleted_at"
