"""Read the review assignment from trusted local operator configuration."""
import os


def configured_scope():
    cases = os.getenv("REVIEW_CASES", "").split(",")
    return os.getenv("REVIEW_TENANT", ""), [case.strip() for case in cases if case.strip()]
