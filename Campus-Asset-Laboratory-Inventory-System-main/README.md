# Campus Asset and Laboratory Inventory System

A searchable, JSON-backed asset register for laptops, projectors, routers and lab kits.
Pure standard library, Python 3.9+ (developed and tested on 3.12.3). No dependencies.

## Run
```bash
python main.py                      # uses ./assets.json (created if missing)
python main.py --file /path/to/other.json
python -m unittest discover -s tests -v     # 34 tests
python demo_file_errors.py          # missing / empty / malformed / unwritable file
python verify_claims.py             # executable checks behind AI_VERIFICATION_LOG.md
```

## Layout
| File | Responsibility |
|------|----------------|
| `asset_register/models.py` | `Asset`, `Transaction`, enums, validators, exceptions. No I/O. |
| `asset_register/storage.py` | `JsonStorage`: load/save, atomic replace, backup, checksum, audit log. No business rules. |
| `asset_register/services.py` | `AssetService`: create/list/search/update/delete, issue/return, all rules. No `input()`/`print()`. |
| `asset_register/cli.py` | Menu, one function per operation, role-based menu, error display. |
| `tests/test_register.py` | 34 unit tests. |
| `assets.json` | Sample data produced by the real CLI (see workflow below). |

## Rules enforced
* Unique asset ID (trimmed, upper-cased: `lap-001` and `LAP-001` are the same asset). The ID can never be edited.
* Empty fields, unknown IDs, duplicate IDs, bad dates (`YYYY-MM-DD` only; real calendar dates; no future purchase dates; return date not before issue date), and unknown condition/status values are all rejected with a plain message.
* An **issued** asset cannot be deleted; the message names the borrower and due date and says why.
* Status `issued` can only be reached through the issue workflow and left through the return workflow, so the register and the transaction log cannot disagree.
* Only `available` assets can be issued.

## Sample issue / return workflow (real output from the CLI, as administrator)
```
Issued: #1 LAP-001 -> Dr. Meera Rao (issued 2026-11-27, due 2026-12-04, NOT returned)
Error: Cannot delete LAP-001: it is currently ISSUED to Dr. Meera Rao (due 2026-12-04). Deleting it would lose track of an item that is physically out of the lab. Return it first, or retire it after it comes back.
Error: LAP-001 cannot be issued: its status is 'issued' (only 'available' assets can be issued).
Returned: #1 LAP-001 -> Dr. Meera Rao (issued 2026-11-27, due 2026-12-04, returned 2026-12-02)
Error: Expected return date '2026-13-45' is not a valid date; use YYYY-MM-DD (e.g. 2025-07-31).
```

## Behaviour when the file is bad
| Situation | What happens |
|-----------|--------------|
| Missing | Created with `{"schema_version":1,"assets":[],"transactions":[]}`; a notice is shown. |
| Empty (0 bytes) | Nothing to lose, so it is re-initialised; a notice is shown. |
| Malformed JSON / wrong shape / binary junk | `StorageError` with the parser's position. **The file is not overwritten**; the program refuses to start (or shows the error in the menu) and points to the `.bak`. |
| Not writable / disk full | `StorageError: Cannot write ...`; old file intact; temp file cleaned up; menu continues. |
| Valid JSON but bad record (e.g. missing field) | `ValidationError`; nothing is changed. |

## Is JSON tamper-proof? No.
JSON is plain text. Anyone who can write to the file (or the folder) can change a status, delete an item or alter a borrower with a text editor, and the program would load it as normal data. Python has no switch that changes this (the vendor's `tamper_proof=True` raises `TypeError`; see the verification log). "Immutable" Python objects only protect memory, not the file.

**Limitations of what I added**
* The SHA-256 sidecar detects *accidental* corruption and *casual* edits. Someone who can edit `assets.json` can also recompute `assets.json.sha256`; a test shows this (`test_checksum_is_not_tamper_proof`).
* The audit log is append-only by convention, not by enforcement. The same person can edit it.
* The role menu is **not authentication**. It stops honest mistakes, not a determined user.

**Realistic controls (in order of value for a college)**
1. **Access control**: file in a folder only the register program/service account can write; saved files are created `0600` on POSIX. Staff use the program, not the file.
2. **Backups**: rolling `.bak` (included) plus scheduled off-machine copies; test restoring.
3. **Audit log**: who/what/when for each change (included); ship it to a separate system the editor cannot change.
4. **Checksums**: included. Stronger: an HMAC with a key kept outside the data folder, or a signed/ hashed copy stored elsewhere.
5. **If real tamper-resistance is required**: use a database with permissions and write-ahead logging (e.g. SQLite/PostgreSQL), and a periodic physical stock-check against the register.

## Viva answers
**Why is a unique asset ID better than list position?** Positions change whenever an item is deleted or the list is sorted, so "item 3" can silently become a different laptop. An ID is a stable key: it is on the sticker, in the transaction log, and it lets us detect duplicates. Position-based references would corrupt history.

**What happens if JSON parsing fails?** `json.loads` raises `JSONDecodeError`; `storage.py` converts it to `StorageError` with the line/column. The file is **not** rewritten (rewriting would destroy the only copy of recoverable data). The CLI prints the message and either refuses to start or continues with the menu; it never crashes with a traceback.

**Why separate storage logic from menu logic?** So each can change and be tested alone: services are tested without typing into a menu, storage without business rules, and we could replace JSON with SQLite or the CLI with a web UI without rewriting the rules. It also stops `print`/`input` from leaking into code that should just raise exceptions.

**What does `__str__` improve?** A readable one-line description for users and logs (`LAP-001 Dell ... [issued]`) instead of `<Asset object at 0x...>`; `__repr__` gives an unambiguous debug view that shows up in test failures and tracebacks.

**What does an atomic replace protect against, and where does that guarantee stop?** It protects against a *half-written file*: we write a complete temp file, then swap names in one step, so a crash leaves either the old or the new file, never a mix. It does **not** guarantee: durability without `fsync` (power loss can lose the data or the rename), atomicity across different filesystems (`OSError`), behaviour on some network filesystems, or identical semantics on Windows (and it can fail if another program has the file open). It protects against nothing about *who* edits the file, or about two programs writing at once (the last writer wins; there is no locking here).

## Known limitations
No concurrent-user locking; single machine. Deleted assets' transactions are kept (history), so the log can mention IDs no longer in the register. Dates are local-date, no time zones.
