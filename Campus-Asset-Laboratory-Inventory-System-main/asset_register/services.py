"""Business rules. Uses storage + models; knows nothing about input()/print()."""
from __future__ import annotations

from datetime import date
from typing import Callable, List, Optional, Tuple

from .models import (Asset, AssetNotFoundError, AssetStateError, Condition,
                     DuplicateAssetError, Status, Transaction, ValidationError,
                     normalise_asset_id, parse_date, parse_enum, require_text)
from .storage import JsonStorage


class AssetService:
    def __init__(self, storage: JsonStorage, today: Callable[[], date] = date.today,
                 actor: str = "unknown"):
        self.storage = storage
        self._today = today
        self.actor = actor

    # ------------------------------------------------------------ plumbing
    def _load(self) -> Tuple[dict, List[Transaction]]:
        """Fresh read for every operation, so we never act on a stale in-memory copy."""
        doc = self.storage.load()
        assets = {}
        for raw in doc["assets"]:
            a = Asset.from_dict(raw)
            if a.asset_id in assets:
                raise ValidationError(f"Stored file contains duplicate asset ID {a.asset_id}.")
            assets[a.asset_id] = a
        txns = [Transaction.from_dict(t) for t in doc["transactions"]]
        return assets, txns

    def _save(self, assets: dict, txns: List[Transaction]) -> None:
        doc = {
            "schema_version": 1,
            "assets": [a.to_dict() for a in sorted(assets.values(), key=lambda x: x.asset_id)],
            "transactions": [t.to_dict() for t in txns],
        }
        self.storage.save(doc)

    @staticmethod
    def _get(assets: dict, asset_id: str) -> Asset:
        key = normalise_asset_id(asset_id)
        if key not in assets:
            raise AssetNotFoundError(f"No asset with ID {key}.")
        return assets[key]

    @property
    def warnings(self) -> List[str]:
        return self.storage.warnings

    # ---------------------------------------------------------------- CRUD
    def create_asset(self, asset_id, name, category, purchase_date, condition,
                     status="available") -> Asset:
        assets, txns = self._load()
        key = normalise_asset_id(asset_id)
        if key in assets:
            raise DuplicateAssetError(f"Asset ID {key} already exists ({assets[key].name}).")
        bought = parse_date(purchase_date, "Purchase date")
        if bought > self._today():
            raise ValidationError("Purchase date cannot be in the future.")
        asset = Asset(key, require_text(name, "Name"), require_text(category, "Category"),
                      bought, parse_enum(Condition, condition, "Condition"),
                      parse_enum(Status, status, "Status"))
        if asset.status is Status.ISSUED:
            raise ValidationError("New assets cannot start as 'issued'; use the issue workflow.")
        assets[key] = asset
        self._save(assets, txns)
        self.storage.audit("create", key, asset.name, self.actor)
        return asset

    def list_assets(self, status: Optional[str] = None, category: Optional[str] = None) -> List[Asset]:
        assets, _ = self._load()
        result = sorted(assets.values(), key=lambda a: a.asset_id)
        if status:
            wanted = parse_enum(Status, status, "Status")
            result = [a for a in result if a.status is wanted]
        if category:
            result = [a for a in result if a.category.lower() == category.strip().lower()]
        return result

    def get_asset(self, asset_id) -> Asset:
        assets, _ = self._load()
        return self._get(assets, asset_id)

    def search(self, query: str) -> List[Asset]:
        q = require_text(query, "Search text")
        return [a for a in self.list_assets() if a.matches(q)]

    def update_asset(self, asset_id, /, **changes) -> Asset:
        """Editable: name, category, purchase_date, condition, status (non-issue statuses only)."""
        assets, txns = self._load()
        asset = self._get(assets, asset_id)
        allowed = {"name", "category", "purchase_date", "condition", "status"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValidationError(f"Cannot update field(s): {', '.join(sorted(unknown))}. "
                                  "The asset ID is permanent.")
        changes = {k: v for k, v in changes.items() if v is not None and str(v).strip() != ""}
        if not changes:
            raise ValidationError("Nothing to update: give at least one non-empty value.")

        if "status" in changes:
            new_status = parse_enum(Status, changes["status"], "Status")
            if new_status is Status.ISSUED:
                raise AssetStateError("Use the issue workflow to mark an asset as issued.")
            if asset.status is Status.ISSUED and new_status is not Status.ISSUED:
                raise AssetStateError(
                    f"{asset.asset_id} is currently issued; use the return workflow first.")
            asset.status = new_status
        if "name" in changes:
            asset.name = require_text(changes["name"], "Name")
        if "category" in changes:
            asset.category = require_text(changes["category"], "Category")
        if "purchase_date" in changes:
            bought = parse_date(changes["purchase_date"], "Purchase date")
            if bought > self._today():
                raise ValidationError("Purchase date cannot be in the future.")
            asset.purchase_date = bought
        if "condition" in changes:
            asset.condition = parse_enum(Condition, changes["condition"], "Condition")

        self._save(assets, txns)
        self.storage.audit("update", asset.asset_id, ", ".join(sorted(changes)), self.actor)
        return asset

    def delete_asset(self, asset_id) -> Asset:
        assets, txns = self._load()
        asset = self._get(assets, asset_id)
        if asset.status is Status.ISSUED:
            open_txn = next((t for t in txns if t.asset_id == asset.asset_id and t.is_open), None)
            who = f" to {open_txn.borrower} (due {open_txn.expected_return.isoformat()})" if open_txn else ""
            raise AssetStateError(
                f"Cannot delete {asset.asset_id}: it is currently ISSUED{who}. Deleting it would "
                "lose track of an item that is physically out of the lab. Return it first, "
                "or retire it after it comes back.")
        del assets[asset.asset_id]
        self._save(assets, txns)       # transaction history is kept for the audit trail
        self.storage.audit("delete", asset.asset_id, asset.name, self.actor)
        return asset

    # ------------------------------------------------------ issue / return
    def issue_asset(self, asset_id, borrower, expected_return, issue_date=None) -> Transaction:
        assets, txns = self._load()
        asset = self._get(assets, asset_id)
        if asset.status is not Status.AVAILABLE:
            raise AssetStateError(
                f"{asset.asset_id} cannot be issued: its status is '{asset.status.value}' "
                "(only 'available' assets can be issued).")
        who = require_text(borrower, "Borrower name")
        issued = parse_date(issue_date, "Issue date") if issue_date else self._today()
        due = parse_date(expected_return, "Expected return date")
        if due < issued:
            raise ValidationError("Expected return date cannot be before the issue date.")
        txn = Transaction(max((t.txn_id for t in txns), default=0) + 1,
                          asset.asset_id, who, issued, due)
        asset.status = Status.ISSUED
        txns.append(txn)
        self._save(assets, txns)
        self.storage.audit("issue", asset.asset_id, f"to {who}, due {due.isoformat()}", self.actor)
        return txn

    def return_asset(self, asset_id, return_date=None, condition=None) -> Transaction:
        assets, txns = self._load()
        asset = self._get(assets, asset_id)
        open_txn = next((t for t in txns if t.asset_id == asset.asset_id and t.is_open), None)
        if asset.status is not Status.ISSUED or open_txn is None:
            raise AssetStateError(f"{asset.asset_id} is not currently issued; nothing to return.")
        back = parse_date(return_date, "Return date") if return_date else self._today()
        if back < open_txn.issue_date:
            raise ValidationError("Return date cannot be before the issue date.")
        open_txn.returned_on = back
        if condition and str(condition).strip():
            open_txn.return_condition = parse_enum(Condition, condition, "Condition")
            asset.condition = open_txn.return_condition
        asset.status = Status.AVAILABLE
        self._save(assets, txns)
        late = " (LATE)" if back > open_txn.expected_return else ""
        self.storage.audit("return", asset.asset_id, f"from {open_txn.borrower}{late}", self.actor)
        return open_txn

    def history(self, asset_id=None) -> List[Transaction]:
        assets, txns = self._load()
        if asset_id:
            key = normalise_asset_id(asset_id)
            txns = [t for t in txns if t.asset_id == key]
        return txns

    def overdue(self) -> List[Transaction]:
        return [t for t in self.history() if t.is_open and t.expected_return < self._today()]
