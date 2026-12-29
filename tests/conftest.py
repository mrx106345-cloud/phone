"""Test env must be set before ANY test module imports main (its module-level
constants like TWILIO_AUTH_TOKEN are captured at first import)."""
import os

os.environ["API_KEY"] = "test-key-123"
os.environ["TWILIO_AUTH_TOKEN"] = "test-token"
os.environ["ENVIRONMENT"] = "development"
os.environ["DATABASE_PATH"] = ":memory:"
