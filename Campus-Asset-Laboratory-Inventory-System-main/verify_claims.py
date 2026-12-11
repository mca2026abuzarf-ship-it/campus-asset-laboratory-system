"""Executable checks for each claim in the vendor note (Python stdlib only)."""
import sys, importlib, importlib.util, inspect, json, io, os, functools, dataclasses, tempfile

print("Python", sys.version.split()[0])

# 1-2, 4, 6: names that should be importable / present if the claims were true
for mod in ["quantumcsv", "QuantumCSV", "jsonseal", "pyassetguard", "PyAssetGuard"]:
    print(f"import {mod!r:16} ->", "FOUND" if importlib.util.find_spec(mod) else "not found")

# 3: AssetRecord.auto_reconcile_quantum() - not a stdlib class; check stdlib for the names
import pkgutil
std = sorted(sys.stdlib_module_names)
print("stdlib has a module named like quantum/seal/assetguard:",
      [m for m in std if any(k in m.lower() for k in ("quantum", "seal", "assetguard"))])

# 4: json.dump(tamper_proof=True)
try:
    json.dump({"a": 1}, io.StringIO(), tamper_proof=True)
except TypeError as e:
    print("json.dump(tamper_proof=True) ->", type(e).__name__, ":", e)
print("json.dump signature:", inspect.signature(json.dump))

# 5: @immutable_record in stdlib?
print("immutable_record in functools:", hasattr(functools, "immutable_record"))
print("immutable_record in dataclasses:", hasattr(dataclasses, "immutable_record"))
print("real stdlib alternative: @dataclass(frozen=True) ->", dataclasses.dataclass(frozen=True) is not None)
# Note: frozen only stops attribute assignment in memory; it does nothing for the file on disk.

# 8: os.replace behaviour
print("os.replace doc first line:", os.replace.__doc__.strip().splitlines()[0])
print(os.replace.__doc__)
