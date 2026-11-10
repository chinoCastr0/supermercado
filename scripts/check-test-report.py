"""CI must not silently pass while PostgreSQL tests are skipped."""
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
cases = list(root.iter("testcase"))
bad = [case for case in cases if any(case.find(tag) is not None for tag in ("skipped", "failure", "error"))]
if not cases or bad:
    raise SystemExit(f"Expected executed, passing tests only: cases={len(cases)}, incomplete={len(bad)}")
print(f"Verified {len(cases)} executed test cases; no skips or failures")
