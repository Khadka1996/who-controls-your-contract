# SPDX-License-Identifier: MIT
"""Cases 1 and 2: compare Slither's vars-and-auth table before and after a change."""
import subprocess, sys

def table(folder):
    out = subprocess.run(["slither", "Vault.sol", "--print", "vars-and-auth"],
                         cwd=f"/source/{folder}", capture_output=True, text=True)
    rows = {}
    for line in (out.stdout + out.stderr).splitlines():
        line = line.strip()
        if not (line.startswith("|") and line.endswith("|")):
            continue
        # split on " | " so that "||" inside a condition stays in its cell
        cells = [c.strip() for c in line[1:-1].split(" | ")]
        if len(cells) == 3 and cells[0] != "Function":
            rows[cells[0]] = cells[2]
    if not {"setFee", "pause", "addAdmin"} <= rows.keys():
        sys.exit(f"Slither gave no table for {folder}:\n{out.stderr}")
    return rows

before = table("before")
failed = False
for case, title, expected in [
    ("case1", "Case 1: a function loses its owner check", {"setFee"}),
    ("case2", "Case 2: a check is weakened but keeps its name", {"pause"}),
]:
    after = table(case)
    changed = {f for f in before.keys() | after.keys() if before.get(f) != after.get(f)}
    print(f"\n{title}")
    for f in sorted(changed):
        print(f"  {f}\n    before: {before.get(f)}\n    after:  {after.get(f)}")
    ok = changed == expected
    failed |= not ok
    print("  AS EXPECTED" if ok else f"  UNEXPECTED: changed {changed}, wanted {expected}")

print("\nControl: unchanged contract")
ok = table("before") == before
failed |= not ok
print("  no change reported" if ok else "  UNEXPECTED difference")
sys.exit(failed)
