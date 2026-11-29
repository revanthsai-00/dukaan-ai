import unittest

from pydantic import ValidationError

from app.core.config import Settings


class SettingsTests(unittest.TestCase):
    def test_does_not_require_authentication_settings(self):
        settings = Settings(_env_file=None, database_url="sqlite://")

        self.assertFalse(hasattr(settings, "api_access_token"))
        self.assertFalse(hasattr(settings, "app_environment"))

    def test_requires_database_url_instead_of_defaulting_to_localhost(self):
        with self.assertRaises(ValidationError):
            Settings(_env_file=None)

    def test_rejects_empty_database_url_with_clear_message(self):
        with self.assertRaisesRegex(
            ValidationError,
            "DATABASE_URL is empty or missing; no PostgreSQL connection was attempted.",
        ):
            Settings(_env_file=None, database_url="")

    def test_normalizes_railway_postgresql_url_for_psycopg(self):
        settings = Settings(
            _env_file=None,
            database_url="postgresql://user:password@postgres.railway.internal:5432/app",
        )
        self.assertEqual(
            settings.database_url,
            "postgresql+psycopg://user:password@postgres.railway.internal:5432/app",
        )

    def test_keeps_explicit_psycopg_url_unchanged(self):
        url = "postgresql+psycopg://user:password@db.example:5432/app"
        self.assertEqual(Settings(_env_file=None, database_url=url).database_url, url)
