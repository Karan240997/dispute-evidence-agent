"""Seed a two-revision, synthetic trace comparison for the configured demo tenant."""
from evidence import Store, load
from handoff import ReviewDesk, configured, initialize

CASE = "case-001"


def corrected_store(delta):
    case = next(row for row in load("heldout_cases") if row["id"] == CASE)
    capture = next(r for r in case["records"] if r["kind"] == "captured" and r["payment_id"] == case["payment_id"])
    capture["amount_minor"] += delta
    return Store([case])


if __name__ == "__main__":
    desk = configured(Store())
    if not desk:
        raise SystemExit("Set REVIEW_DATABASE_URL, REVIEW_TENANT, and REVIEW_CASES.")
    initialize(desk.dsn)
    desk.propose(CASE, "capture-original")
    update = ReviewDesk(desk.dsn, desk.tenant_id, desk.allowed_cases, corrected_store(17))
    update.revise(CASE, "capture-original", "capture-corrected")
    print("Open case-001 on the review desk and choose View saved handoff.")
