"""Shows what the program does for missing / empty / malformed / unwritable storage."""
import os
import stat
import tempfile
from pathlib import Path
from unittest import mock

from asset_register.models import AssetError
from asset_register.services import AssetService
from asset_register.storage import JsonStorage


def attempt(label, path, action):
    print(f"\n--- {label}")
    svc = AssetService(JsonStorage(path), actor="demo")
    try:
        result = action(svc)
        print("OK:", result)
    except AssetError as exc:
        print(f"{type(exc).__name__}: {exc}")
    for w in svc.warnings:
        print("Warning:", w)


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    count = lambda s: f"{len(s.list_assets())} assets"

    attempt("1. File MISSING", d / "missing.json", count)
    print("   file now contains:", (d / "missing.json").read_text().replace("\n", " "))

    (d / "empty.json").write_text("")
    attempt("2. File EMPTY (0 bytes)", d / "empty.json", count)

    (d / "bad.json").write_text('{"assets": [ {"asset_id": "A-1", ')
    attempt("3. File MALFORMED", d / "bad.json", count)
    print("   file left untouched:", (d / "bad.json").read_text())

    attempt("4. Valid JSON, wrong shape", d / "shape.json", count) if (d / "shape.json").write_text("[1,2,3]") else None

    # 5. Not writable: real permissions when possible, simulated when running as root
    p = d / "ro.json"
    JsonStorage(p).load()
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        os.chmod(d, stat.S_IRUSR | stat.S_IXUSR)
        attempt("5. Folder NOT WRITABLE (real chmod)", p,
                lambda s: s.create_asset("X-1", "n", "c", "2024-01-01", "good"))
        os.chmod(d, stat.S_IRWXU)
    else:
        with mock.patch("asset_register.storage.tempfile.mkstemp",
                        side_effect=PermissionError(13, "Permission denied")):
            attempt("5. Folder NOT WRITABLE (simulated; running as root/Windows)", p,
                    lambda s: s.create_asset("X-1", "n", "c", "2024-01-01", "good"))
