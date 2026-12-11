# AI Verification Log

**Rule applied:** a name is not evidence. Nothing from the vendor note was implemented until it was
shown to exist in Python's documentation or by running code. Checks were run on **Python 3.12.3**
(the version the note claims contains these features) with `python verify_claims.py`.

| # | Claim in vendor note | How I checked | Result | Decision |
|---|----------------------|---------------|--------|----------|
| 1 | "QuantumCSV Sync Engine" is built into Python 3.12 | `importlib.util.find_spec("quantumcsv")`; scanned `sys.stdlib_module_names` for quantum / seal / assetguard | Not found. Python's real CSV support is the `csv` module, and this project uses JSON anyway. | **Rejected**: not implemented |
| 2 | `AssetRecord.auto_reconcile_quantum()` | `AssetRecord` is not a stdlib class. A method on it can only exist in code *we* write. Nothing in the stdlib resembles it. | No such API. "Quantum reconcile" has no defined meaning. | **Rejected**. Real reconciliation is done by `issue_asset`/`return_asset` rules. |
| 3 | "JSONSeal v3 campus schema" | `find_spec("jsonseal")`; checked stdlib. The JSON standard has no sealing or schema feature. | Not found. (JSON Schema is a real, separate, third-party spec; I did not use it.) | **Rejected**. I define my own `schema_version: 1` field and validate in `models.py`. |
| 4 | `json.dump(..., tamper_proof=True)` | Ran it. Read `inspect.signature(json.dump)`. | `TypeError: JSONEncoder.__init__() got an unexpected keyword argument 'tamper_proof'`. The extra `**kw` is passed to `JSONEncoder`, which does not accept it. | **Rejected**: it crashes |
| 5 | `@immutable_record`, "added to the standard library in 3.12" | `hasattr(functools, ...)`, `hasattr(dataclasses, ...)` | `False` for both. Closest real thing is `@dataclass(frozen=True)`, which only blocks attribute assignment *in memory*. It does nothing for the file on disk. | **Rejected**. Not needed: `Asset` is mutable on purpose (status changes). |
| 6 | "PyAssetGuard Hybrid Registry" | `find_spec("pyassetguard")`; web search | Not in stdlib, not installed. I found no evidence of a standard-library or documented project by this name. A third-party package could be named this, but the note says it is built in. | **Rejected**. I would not install an unknown package on the strength of a note. |
| 7 | "ISO/IEC 27099:2025 Asset Integrity Profile" | Web search of ISO and national standards-body catalogues | ISO/IEC 27099 **exists, but it is the 2022 first edition, "Public key infrastructure - Practices and policy framework"**. It is about PKI trust service providers, not asset registers, and no 2025 "Asset Integrity Profile" turned up. The number is real; the title and year are wrong. | **Rejected as a source of requirements**. Lesson: a real-looking standard number can be attached to a false description. |
| 8 | "`os.replace()` always gives an atomic update on every OS and filesystem" | Read `os.replace.__doc__` and the Python docs. | **Partly true, overclaimed.** The rename is atomic on POSIX when source and destination are on the same filesystem. It is *not* guaranteed across filesystems (raises `OSError`), on some network filesystems, or in the face of power loss unless data **and the directory entry** are fsynced. On Windows it overwrites the destination but the guarantee is weaker and fails if the file is open elsewhere. | **Used with care**: temp file in the *same directory*, `flush` + `fsync`, then `os.replace`, then fsync of the directory. Limits documented below. |
| 9 | "guarantee tamper-proof storage" | Reasoned from how files work, then tested (`test_checksum_is_not_tamper_proof`). | **False.** Plain JSON is editable by anyone with write access. A checksum stored beside it can be recomputed by the same person. My test demonstrates a silent edit passing the check. | **Mitigated, not solved**: see README "Is JSON tamper-proof?" |

## What I actually used instead (all verified standard library)
`json`, `os.replace`, `os.fsync`, `tempfile.mkstemp`, `hashlib.sha256`, `pathlib`, `enum`, `datetime.strptime`, `unittest`.

## Prompts that would have produced these false claims
Asking an AI for "tamper-proof JSON in Python 3.12" invites it to invent plausible API names. The defence used here was: (1) import it, (2) call it, (3) look at the signature, (4) search the standard's real title, (5) write a test that tries to break the claim.

## Raw output of `verify_claims.py`
```
Python 3.12.3
import 'quantumcsv'     -> not found
import 'QuantumCSV'     -> not found
import 'jsonseal'       -> not found
import 'pyassetguard'   -> not found
import 'PyAssetGuard'   -> not found
stdlib has a module named like quantum/seal/assetguard: []
json.dump(tamper_proof=True) -> TypeError : JSONEncoder.__init__() got an unexpected keyword argument 'tamper_proof'
json.dump signature: (obj, fp, *, skipkeys=False, ensure_ascii=True, check_circular=True, allow_nan=True, cls=None, indent=None, separators=None, default=None, sort_keys=False, **kw)
immutable_record in functools: False
immutable_record in dataclasses: False
real stdlib alternative: @dataclass(frozen=True) -> True
os.replace doc first line: Rename a file or directory, overwriting the destination.
Rename a file or directory, overwriting the destination.

If either src_dir_fd or dst_dir_fd is not None, it should be a file
  descriptor open to a directory, and the respective path string (src or dst)
  should be relative; the path will then be relative to that directory.
src_dir_fd and dst_dir_fd, may not be implemented on your platform.
  If they are unavailable, using them will raise a NotImplementedError.
```
