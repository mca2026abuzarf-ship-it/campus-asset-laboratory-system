"""Domain models, enums, validation helpers and exceptions (no I/O here)."""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional


# ---------------------------------------------------------------- exceptions
class AssetError(Exception):
    """Base class for every expected, user-facing error."""


class ValidationError(AssetError):
    """Empty field, bad date, bad enum value, etc."""


class DuplicateAssetError(AssetError):
    """An asset with this ID already exists."""


class AssetNotFoundError(AssetError):
    """No asset with this ID."""


class AssetStateError(AssetError):
    """Operation not allowed in the asset's current status."""


class StorageError(AssetError):
    """The JSON file could not be read, parsed or written."""


# -------------------------------------------------------------------- enums
class Status(str, Enum):
    AVAILABLE = "available"
    ISSUED = "issued"
    UNDER_REPAIR = "under_repair"
    RETIRED = "retired"


class Condition(str, Enum):
    NEW = "new"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"


def parse_enum(enum_cls, raw: str, field: str):
    value = require_text(raw, field).lower().replace(" ", "_")
    try:
        return enum_cls(value)
    except ValueError:
        allowed = ", ".join(m.value for m in enum_cls)
        raise ValidationError(f"{field} must be one of: {allowed} (got {raw!r}).") from None


# --------------------------------------------------------------- validators
DATE_FORMAT = "%Y-%m-%d"


def require_text(raw: object, field: str) -> str:
    if raw is None or not str(raw).strip():
        raise ValidationError(f"{field} must not be empty.")
    return str(raw).strip()


def parse_date(raw: object, field: str) -> date:
    text = require_text(raw, field)
    try:
        return datetime.strptime(text, DATE_FORMAT).date()
    except ValueError:
        raise ValidationError(
            f"{field} {text!r} is not a valid date; use YYYY-MM-DD (e.g. 2025-07-31)."
        ) from None


def normalise_asset_id(raw: object) -> str:
    asset_id = require_text(raw, "Asset ID").upper()
    if any(ch.isspace() for ch in asset_id):
        raise ValidationError("Asset ID must not contain spaces.")
    return asset_id


# ------------------------------------------------------------------- Asset
class Asset:
    """One physical item (laptop, projector, router, lab kit...)."""

    def __init__(self, asset_id: str, name: str, category: str, purchase_date: date,
                 condition: Condition, status: Status = Status.AVAILABLE):
        self.asset_id = asset_id
        self.name = name
        self.category = category
        self.purchase_date = purchase_date
        self.condition = condition
        self.status = status

    def to_dict(self) -> dict:
        return {
            "asset_id": self.asset_id,
            "name": self.name,
            "category": self.category,
            "purchase_date": self.purchase_date.isoformat(),
            "condition": self.condition.value,
            "status": self.status.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Asset":
        try:
            return cls(
                asset_id=normalise_asset_id(data["asset_id"]),
                name=require_text(data["name"], "Name"),
                category=require_text(data["category"], "Category"),
                purchase_date=parse_date(data["purchase_date"], "Purchase date"),
                condition=parse_enum(Condition, data["condition"], "Condition"),
                status=parse_enum(Status, data["status"], "Status"),
            )
        except KeyError as exc:
            raise ValidationError(f"Stored asset is missing field {exc}.") from None

    def matches(self, query: str) -> bool:
        q = query.strip().lower()
        return any(q in text.lower() for text in
                   (self.asset_id, self.name, self.category, self.status.value, self.condition.value))

    def __str__(self) -> str:
        return (f"{self.asset_id:<10} {self.name:<24} {self.category:<12} "
                f"bought {self.purchase_date.isoformat()}  {self.condition.value:<5} "
                f"[{self.status.value}]")

    def __repr__(self) -> str:
        return (f"Asset(asset_id={self.asset_id!r}, name={self.name!r}, "
                f"category={self.category!r}, status={self.status.value!r})")


# ------------------------------------------------------------- Transaction
class Transaction:
    """One issue (and, later, return) of an asset to a borrower."""

    def __init__(self, txn_id: int, asset_id: str, borrower: str, issue_date: date,
                 expected_return: date, returned_on: Optional[date] = None,
                 return_condition: Optional[Condition] = None):
        self.txn_id = txn_id
        self.asset_id = asset_id
        self.borrower = borrower
        self.issue_date = issue_date
        self.expected_return = expected_return
        self.returned_on = returned_on
        self.return_condition = return_condition

    @property
    def is_open(self) -> bool:
        return self.returned_on is None

    def to_dict(self) -> dict:
        return {
            "txn_id": self.txn_id,
            "asset_id": self.asset_id,
            "borrower": self.borrower,
            "issue_date": self.issue_date.isoformat(),
            "expected_return": self.expected_return.isoformat(),
            "returned_on": self.returned_on.isoformat() if self.returned_on else None,
            "return_condition": self.return_condition.value if self.return_condition else None,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Transaction":
        try:
            returned = data.get("returned_on")
            cond = data.get("return_condition")
            return cls(
                txn_id=int(data["txn_id"]),
                asset_id=normalise_asset_id(data["asset_id"]),
                borrower=require_text(data["borrower"], "Borrower"),
                issue_date=parse_date(data["issue_date"], "Issue date"),
                expected_return=parse_date(data["expected_return"], "Expected return date"),
                returned_on=parse_date(returned, "Returned on") if returned else None,
                return_condition=parse_enum(Condition, cond, "Return condition") if cond else None,
            )
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, ValidationError):
                raise
            raise ValidationError(f"Stored transaction is malformed ({exc!r}).") from None

    def __str__(self) -> str:
        back = f"returned {self.returned_on.isoformat()}" if self.returned_on else "NOT returned"
        return (f"#{self.txn_id} {self.asset_id} -> {self.borrower} "
                f"(issued {self.issue_date.isoformat()}, due {self.expected_return.isoformat()}, {back})")

    def __repr__(self) -> str:
        return (f"Transaction(txn_id={self.txn_id}, asset_id={self.asset_id!r}, "
                f"borrower={self.borrower!r}, open={self.is_open})")
