"""Command-line menu. Only prompts, prints and error display live here."""
from __future__ import annotations

import argparse
import sys
from typing import Callable, Dict, List, Optional

from .models import Asset, AssetError, Transaction
from .services import AssetService
from .storage import JsonStorage

ROLES = {
    "1": ("Lab assistant", {"list", "search", "history", "add", "update", "issue", "return"}),
    "2": ("Faculty member", {"list", "search", "history", "issue"}),
    "3": ("Department administrator", {"list", "search", "history", "add", "update",
                                       "issue", "return", "delete", "overdue"}),
}


def ask(prompt: str, default: Optional[str] = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or (default or "")


def show_assets(assets: List[Asset]) -> None:
    if not assets:
        print("  (no matching assets)")
        return
    for a in assets:
        print("  " + str(a))
    print(f"  -- {len(assets)} asset(s)")


def show_txns(txns: List[Transaction]) -> None:
    if not txns:
        print("  (no transactions)")
    for t in txns:
        print("  " + str(t))


# One function per operation --------------------------------------------------
def add_asset_menu(svc: AssetService) -> None:
    a = svc.create_asset(ask("Asset ID (e.g. LAP-001)"), ask("Name"), ask("Category"),
                         ask("Purchase date (YYYY-MM-DD)"),
                         ask("Condition (new/good/fair/poor)", "good"),
                         ask("Status (available/under_repair/retired)", "available"))
    print("Created:", a)


def list_assets_menu(svc: AssetService) -> None:
    status = ask("Filter by status (blank = all)")
    category = ask("Filter by category (blank = all)")
    show_assets(svc.list_assets(status or None, category or None))


def search_assets_menu(svc: AssetService) -> None:
    show_assets(svc.search(ask("Search text (ID, name, category, status, condition)")))


def update_asset_menu(svc: AssetService) -> None:
    asset = svc.get_asset(ask("Asset ID to update"))
    print("Current:", asset, "\nPress Enter to keep a value.")
    a = svc.update_asset(
        asset.asset_id,
        name=ask("New name"), category=ask("New category"),
        purchase_date=ask("New purchase date (YYYY-MM-DD)"),
        condition=ask("New condition"), status=ask("New status (not 'issued')"))
    print("Updated:", a)


def delete_asset_menu(svc: AssetService) -> None:
    asset = svc.get_asset(ask("Asset ID to delete"))
    if ask(f"Really delete {asset.asset_id} - {asset.name}? (yes/no)", "no").lower() != "yes":
        print("Cancelled.")
        return
    svc.delete_asset(asset.asset_id)
    print(f"Deleted {asset.asset_id}.")


def issue_asset_menu(svc: AssetService) -> None:
    t = svc.issue_asset(ask("Asset ID to issue"), ask("Borrower name"),
                        ask("Expected return date (YYYY-MM-DD)"),
                        ask("Issue date (blank = today)") or None)
    print("Issued:", t)


def return_asset_menu(svc: AssetService) -> None:
    t = svc.return_asset(ask("Asset ID being returned"),
                         ask("Return date (blank = today)") or None,
                         ask("Condition on return (blank = unchanged)") or None)
    print("Returned:", t)


def history_menu(svc: AssetService) -> None:
    show_txns(svc.history(ask("Asset ID (blank = all)") or None))


def overdue_menu(svc: AssetService) -> None:
    show_txns(svc.overdue())


ACTIONS: Dict[str, tuple] = {
    "1": ("Add asset", "add", add_asset_menu),
    "2": ("List assets", "list", list_assets_menu),
    "3": ("Search assets", "search", search_assets_menu),
    "4": ("Update asset", "update", update_asset_menu),
    "5": ("Delete asset", "delete", delete_asset_menu),
    "6": ("Issue asset", "issue", issue_asset_menu),
    "7": ("Return asset", "return", return_asset_menu),
    "8": ("Transaction history", "history", history_menu),
    "9": ("Overdue items", "overdue", overdue_menu),
}


def choose_role() -> tuple:
    print("Role (this selects which menu items you see; it is NOT authentication):")
    for k, (name, _) in ROLES.items():
        print(f"  {k}. {name}")
    while True:
        pick = ask("Choose role")
        if pick in ROLES:
            return ROLES[pick]
        print("Please enter 1, 2 or 3.")


def run_menu(svc: AssetService, permissions: set) -> None:
    while True:
        print("\n=== Campus Asset Register ===")
        for key, (label, perm, _) in ACTIONS.items():
            if perm in permissions:
                print(f"  {key}. {label}")
        print("  0. Exit")
        choice = ask("Choice")
        if choice == "0":
            print("Goodbye.")
            return
        action = ACTIONS.get(choice)
        if action is None or action[1] not in permissions:
            print("Invalid choice for your role.")
            continue
        try:
            action[2](svc)
        except AssetError as exc:                      # every expected failure ends up here
            print(f"Error: {exc}")
        for w in svc.warnings:
            print(f"Warning: {w}")
        svc.warnings.clear()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Campus Asset and Laboratory Inventory System")
    parser.add_argument("--file", default="assets.json", help="path to the JSON register")
    args = parser.parse_args(argv)

    storage = JsonStorage(args.file)
    try:
        storage.load()                                  # fail early, with a clear message
    except AssetError as exc:
        print(f"Cannot start: {exc}")
        return 1
    for w in storage.warnings:
        print(f"Warning: {w}")

    role_name, permissions = choose_role()
    svc = AssetService(storage, actor=role_name)
    try:
        run_menu(svc, permissions)
    except (KeyboardInterrupt, EOFError):
        print("\nInterrupted - no data was lost (every change is saved immediately).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
