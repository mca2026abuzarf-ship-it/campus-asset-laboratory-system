import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from asset_register import cli
from asset_register.models import (Asset, AssetNotFoundError, AssetStateError, Condition,
                                   DuplicateAssetError, Status, StorageError, Transaction,
                                   ValidationError)
from asset_register.services import AssetService
from asset_register.storage import JsonStorage

TODAY = date(2026, 11, 27)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "assets.json"
        self.storage = JsonStorage(self.path)
        self.svc = AssetService(self.storage, today=lambda: TODAY, actor="test")

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, asset_id="LAP-001", **kw):
        args = dict(name="Dell Latitude", category="Laptop", purchase_date="2024-08-01",
                    condition="good")
        args.update(kw)
        return self.svc.create_asset(asset_id, **args)


class TestModels(unittest.TestCase):
    def test_str_and_repr_are_meaningful(self):
        a = Asset("LAP-001", "Dell", "Laptop", date(2024, 1, 2), Condition.GOOD)
        self.assertIn("LAP-001", str(a))
        self.assertIn("[available]", str(a))
        self.assertIn("asset_id='LAP-001'", repr(a))
        t = Transaction(1, "LAP-001", "Asha", date(2026, 1, 1), date(2026, 1, 8))
        self.assertIn("NOT returned", str(t))
        self.assertIn("open=True", repr(t))

    def test_round_trip(self):
        a = Asset("R-1", "Router", "Network", date(2023, 5, 5), Condition.FAIR, Status.UNDER_REPAIR)
        b = Asset.from_dict(a.to_dict())
        self.assertEqual(a.to_dict(), b.to_dict())


class TestCrud(Base):
    def test_create_list_search(self):
        self.add()
        self.add("PRJ-001", name="Epson Projector", category="Projector")
        self.assertEqual(len(self.svc.list_assets()), 2)
        self.assertEqual([a.asset_id for a in self.svc.search("projector")], ["PRJ-001"])
        self.assertEqual(self.svc.search("zzz"), [])

    def test_id_is_normalised(self):
        a = self.add("  lap-001 ")
        self.assertEqual(a.asset_id, "LAP-001")
        with self.assertRaises(DuplicateAssetError):
            self.add("LAP-001")

    def test_duplicate_id_rejected(self):
        self.add()
        with self.assertRaises(DuplicateAssetError):
            self.add()

    def test_empty_fields_rejected(self):
        for bad in ({"asset_id": ""}, {"name": "  "}, {"category": ""}):
            kw = {"asset_id": "X-1", "name": "n", "category": "c"}
            kw.update(bad)
            with self.assertRaises(ValidationError, msg=str(bad)):
                self.svc.create_asset(kw["asset_id"], kw["name"], kw["category"], "2024-01-01", "good")

    def test_invalid_dates_rejected(self):
        for bad in ("31-12-2024", "2024-02-30", "yesterday", "2099-01-01", ""):
            with self.assertRaises(ValidationError, msg=bad):
                self.add("D-1", purchase_date=bad)

    def test_invalid_enum_rejected(self):
        with self.assertRaises(ValidationError):
            self.add(condition="shiny")
        with self.assertRaises(ValidationError):
            self.add(status="issued")           # must go through the workflow

    def test_unknown_id(self):
        with self.assertRaises(AssetNotFoundError):
            self.svc.get_asset("NOPE-1")
        with self.assertRaises(AssetNotFoundError):
            self.svc.delete_asset("NOPE-1")
        with self.assertRaises(AssetNotFoundError):
            self.svc.update_asset("NOPE-1", name="x")

    def test_update(self):
        self.add()
        a = self.svc.update_asset("LAP-001", name="Dell XPS", status="under_repair")
        self.assertEqual((a.name, a.status), ("Dell XPS", Status.UNDER_REPAIR))
        with self.assertRaises(ValidationError):
            self.svc.update_asset("LAP-001", asset_id="LAP-999")
        with self.assertRaises(ValidationError):
            self.svc.update_asset("LAP-001", name="")       # nothing to update

    def test_delete(self):
        self.add()
        self.svc.delete_asset("LAP-001")
        self.assertEqual(self.svc.list_assets(), [])


class TestWorkflow(Base):
    def test_issue_return_cycle(self):
        self.add()
        t = self.svc.issue_asset("LAP-001", "Dr. Rao", "2026-12-04")
        self.assertEqual(self.svc.get_asset("LAP-001").status, Status.ISSUED)
        self.assertEqual((t.borrower, t.issue_date), ("Dr. Rao", TODAY))
        r = self.svc.return_asset("LAP-001", "2026-12-01", "fair")
        self.assertEqual(r.returned_on, date(2026, 12, 1))
        a = self.svc.get_asset("LAP-001")
        self.assertEqual((a.status, a.condition), (Status.AVAILABLE, Condition.FAIR))

    def test_delete_blocked_when_issued_and_explains(self):
        self.add()
        self.svc.issue_asset("LAP-001", "Dr. Rao", "2026-12-04")
        with self.assertRaises(AssetStateError) as ctx:
            self.svc.delete_asset("LAP-001")
        msg = str(ctx.exception)
        self.assertIn("ISSUED", msg)
        self.assertIn("Dr. Rao", msg)
        self.assertEqual(len(self.svc.list_assets()), 1)     # still there

    def test_cannot_double_issue_or_issue_unavailable(self):
        self.add()
        self.svc.issue_asset("LAP-001", "A", "2026-12-04")
        with self.assertRaises(AssetStateError):
            self.svc.issue_asset("LAP-001", "B", "2026-12-05")
        self.add("RT-1", category="Router", status="under_repair")
        with self.assertRaises(AssetStateError):
            self.svc.issue_asset("RT-1", "A", "2026-12-04")

    def test_issue_validation(self):
        self.add()
        with self.assertRaises(ValidationError):
            self.svc.issue_asset("LAP-001", "", "2026-12-04")
        with self.assertRaises(ValidationError):
            self.svc.issue_asset("LAP-001", "A", "not-a-date")
        with self.assertRaises(ValidationError):
            self.svc.issue_asset("LAP-001", "A", "2026-11-01")   # due before issue
        self.assertEqual(self.svc.get_asset("LAP-001").status, Status.AVAILABLE)

    def test_return_not_issued(self):
        self.add()
        with self.assertRaises(AssetStateError):
            self.svc.return_asset("LAP-001")

    def test_status_cannot_be_edited_around_the_workflow(self):
        self.add()
        self.svc.issue_asset("LAP-001", "A", "2026-12-04")
        with self.assertRaises(AssetStateError):
            self.svc.update_asset("LAP-001", status="available")
        with self.assertRaises(AssetStateError):
            self.svc.update_asset("LAP-001", status="issued")

    def test_overdue(self):
        self.add()
        self.svc.issue_asset("LAP-001", "A", "2026-11-20", issue_date="2026-11-10")
        self.assertEqual(len(self.svc.overdue()), 1)

    def test_audit_log_written(self):
        self.add()
        self.svc.issue_asset("LAP-001", "A", "2026-12-04")
        lines = self.storage.audit_path.read_text().splitlines()
        self.assertEqual([json.loads(x)["action"] for x in lines], ["create", "issue"])


class TestStorageFailures(Base):
    def test_missing_file_is_created_with_valid_structure(self):
        self.assertFalse(self.path.exists())
        doc = self.storage.load()
        self.assertTrue(self.path.exists())
        self.assertEqual(json.loads(self.path.read_text()),
                         {"schema_version": 1, "assets": [], "transactions": []})
        self.assertEqual(doc["assets"], [])
        self.assertTrue(self.storage.warnings)

    def test_empty_file_is_reinitialised(self):
        self.path.write_text("")
        self.assertEqual(self.svc.list_assets(), [])
        self.assertEqual(json.loads(self.path.read_text())["assets"], [])

    def test_malformed_json_raises_and_does_not_overwrite(self):
        bad = '{"assets": [ {"asset_id": "A-1", '
        self.path.write_text(bad)
        with self.assertRaises(StorageError) as ctx:
            self.svc.list_assets()
        self.assertIn("not valid JSON", str(ctx.exception))
        self.assertEqual(self.path.read_text(), bad)         # untouched, recoverable

    def test_wrong_structure(self):
        for content in ("[]", '{"assets": 1, "transactions": []}', '"hello"'):
            self.path.write_text(content)
            with self.assertRaises(StorageError, msg=content):
                self.svc.list_assets()

    def test_invalid_record_inside_valid_json(self):
        self.path.write_text(json.dumps({"assets": [{"asset_id": "A-1"}], "transactions": []}))
        with self.assertRaises(ValidationError):
            self.svc.list_assets()

    def test_not_writable_does_not_crash_and_keeps_old_data(self):
        self.add()
        before = self.path.read_text()
        with mock.patch("asset_register.storage.os.replace", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(StorageError) as ctx:
                self.add("LAP-002")
        self.assertIn("Cannot write", str(ctx.exception))
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual([p.name for p in Path(self.tmp.name).glob("*.tmp")], [])  # no litter

    def test_unreadable_file(self):
        self.path.write_text("{}")
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(StorageError):
                self.storage.load()

    def test_binary_garbage(self):
        self.path.write_bytes(b"\xff\xfe\x00garbage")
        with self.assertRaises(StorageError):
            self.storage.load()

    def test_external_edit_triggers_integrity_warning(self):
        self.add()
        text = self.path.read_text().replace("Dell Latitude", "Hacked Name")
        self.path.write_text(text)                           # valid JSON, silently altered
        self.storage.load()
        self.assertTrue(any("INTEGRITY" in w for w in self.storage.warnings))

    def test_checksum_is_not_tamper_proof(self):
        """Honest limit: someone who can edit the file can also rewrite the checksum."""
        import hashlib
        self.add()
        text = self.path.read_text().replace("Dell Latitude", "Hacked Name")
        self.path.write_text(text)
        self.storage.checksum_path.write_text(hashlib.sha256(text.encode()).hexdigest())
        self.storage.load()
        self.assertEqual(self.storage.warnings, [])          # undetected!

    def test_backup_holds_previous_version(self):
        self.add()
        self.add("LAP-002")
        backup = json.loads(self.storage.backup_path.read_text())
        self.assertEqual([a["asset_id"] for a in backup["assets"]], ["LAP-001"])


class TestCli(Base):
    def run_cli(self, answers, perms=None):
        perms = perms or cli.ROLES["3"][1]
        out = []
        with mock.patch("builtins.input", side_effect=answers), \
             mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(" ".join(map(str, a)))):
            cli.run_menu(self.svc, perms)
        return "\n".join(out)

    def test_add_then_blocked_delete_shows_reason_and_does_not_crash(self):
        out = self.run_cli([
            "1", "LAP-001", "Dell", "Laptop", "2024-08-01", "good", "available",   # add
            "6", "LAP-001", "Dr. Rao", "2026-12-04", "",                           # issue
            "5", "LAP-001", "yes",                                                 # delete -> blocked
            "0"])
        self.assertIn("Error: Cannot delete LAP-001", out)
        self.assertIn("ISSUED", out)

    def test_bad_input_shows_error_and_menu_continues(self):
        out = self.run_cli(["1", "", "x", "y", "2024-01-01", "good", "available", "2", "", "", "0"])
        self.assertIn("Error: Asset ID must not be empty.", out)
        self.assertIn("Goodbye.", out)

    def test_role_hides_delete(self):
        out = self.run_cli(["5", "0"], perms=cli.ROLES["1"][1])
        self.assertIn("Invalid choice for your role.", out)

    def test_main_refuses_to_start_on_corrupt_file(self):
        self.path.write_text("{oops")
        with mock.patch("builtins.print"):
            self.assertEqual(cli.main(["--file", str(self.path)]), 1)
        self.assertEqual(self.path.read_text(), "{oops")


if __name__ == "__main__":
    unittest.main()
