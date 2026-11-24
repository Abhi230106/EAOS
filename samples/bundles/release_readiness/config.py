"""Service configuration (demo: contains planted FAKE secrets)."""
import os

DATABASE_URL = "postgresql://payments:Sup3rS3cretPwd@db.internal:5432/payments"
AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLQ"
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY")
webhook_signing_secret = "whsec_9fK2LmQ8vRt4XyZ7pN3aB6cD1eF0gH5j"
FEATURE_FLAGS = {"new_checkout": True}
