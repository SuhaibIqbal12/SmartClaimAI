import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from claim_platform.database import Database
from schemas import ClaimNarrative
from agent import blank_claim


class MigrationTests(unittest.TestCase):
    def test_upgrade_downgrade_upgrade_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            url = "sqlite:///" + str(Path(directory) / "migration.db")
            with patch.dict(os.environ, SMARTCLAIM_DATABASE_URL=url):
                config = Config("alembic.ini")
                command.upgrade(config, "head")
                engine = create_engine(url)
                tables = inspect(engine).get_table_names()
                self.assertTrue({"claimants", "accounts", "login_sessions", "policies", "claims", "evidence", "conversation_turns"}.issubset(tables))
                constraints = inspect(engine).get_foreign_keys("claims")
                self.assertTrue(any(c["name"] == "fk_claim_policy_owner" for c in constraints))
                command.downgrade(config, "base")
                self.assertEqual(inspect(engine).get_table_names(), ["alembic_version"])
                command.upgrade(config, "head")
                self.assertIn("evidence", inspect(engine).get_table_names())
                engine.dispose()

    def test_product_mode_refuses_sqlite_fallback(self):
        with self.assertRaises(ValueError):
            Database("sqlite://")

    def test_model_output_cannot_exceed_storage_column_length(self):
        facts = blank_claim()
        facts["loss_location"] = "x" * 1001
        with self.assertRaises(ValueError):
            ClaimNarrative.model_validate(facts)
