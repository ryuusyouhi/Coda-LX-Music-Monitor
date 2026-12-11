#!/usr/bin/env python3
# Apply the LX source contract-check upgrade to the existing discovery script.
from pathlib import Path

path = Path("scripts/discover_sources.py")
if not path.exists():
    raise SystemExit("ERROR: run this from the Coda-LX-Music-Monitor repository root.")

source = path.read_text(encoding="utf-8")
anchor = "# ------------------------------ Static analysis ----------------------------\n"
contract_code = r'''
def inspect_lx_contract(content):
    # Static check against the documented LX custom-source event contract.
    sample = content[:200000]
    checks = {
        "lx_host_api": bool(re.search(
            r"(?:globalThis|window)\s*\.\s*lx\b|"
            r"(?:const|let|var)\s*\{[^}]{0,600}\}\s*=\s*(?:globalThis\s*\.\s*)?lx\b",
            sample, re.IGNORECASE | re.DOTALL,
        )),
        "inited_event": bool(re.search(
            r"\bsend\s*\(\s*(?:(?:[\w$]+\s*\.\s*)?EVENT_NAMES\s*\.\s*inited|['\"]inited['\"])",
            sample, re.IGNORECASE,
        )),
        "request_handler": bool(re.search(
            r"\bon\s*\(\s*(?:(?:[\w$]+\s*\.\s*)?EVENT_NAMES\s*\.\s*request|['\"]request['\"])",
            sample, re.IGNORECASE,
        )),
        "sources_declaration": bool(re.search(r"\bsources\s*:\s*\{", sample, re.IGNORECASE)),
        "music_url_action": bool(re.search(
            r"['\"]musicUrl['\"]|\bmusicUrl\s*[:(]", sample, re.IGNORECASE
        )),
        "qualitys_descriptor": bool(re.search(r"\bqualitys\b", sample, re.IGNORECASE)),
    }
    required = ("lx_host_api", "inited_event", "request_handler",
                "sources_declaration", "music_url_action")
    missing = [name for name in required if not checks[name]]
    return {
        "complete": not missing,
        "checks": checks,
        "missing": missing,
        "warnings": [] if checks["qualitys_descriptor"] else ["qualitys_descriptor_not_detected"],
    }


'''
def replace_once(old, new, label):
    global source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"ERROR: expected exactly one {label} anchor, found {count}; no file written.")
    source = source.replace(old, new, 1)

replace_once(anchor, anchor + contract_code, "static-analysis insertion")

replace_once(
    "def inspect_repository(repo, errors, grade_counts, security_counts):",
    "def inspect_repository(repo, errors, grade_counts, security_counts, completeness_counts, incomplete_candidates):",
    "inspect_repository signature",
)

old_block = '''        grade, score, reasons, metadata = classify_source(path, content)
        grade_counts[grade] += 1
        if grade == "D":
            continue

        known_id = find_known_source_id(path)
'''
new_block = '''        contract = inspect_lx_contract(content)
        if not contract["complete"]:
            completeness_counts["INCOMPLETE"] += 1
            incomplete_candidates.append({
                "repository": full_name,
                "path": path,
                "source_url": raw_url,
                "metadata": extract_metadata(content),
                "contract_checks": contract["checks"],
                "missing_contract_parts": contract["missing"],
                "warnings": contract["warnings"],
                "status": "INCOMPLETE",
            })
            continue

        completeness_counts["COMPLETE"] += 1
        grade, score, reasons, metadata = classify_source(path, content)
        grade_counts[grade] += 1
        if grade == "D":
            continue

        known_id = find_known_source_id(path)
'''
replace_once(old_block, new_block, "candidate scan block")

replace_once(
    '''    grade_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
    security_counts = {}
''',
    '''    grade_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
    security_counts = {}
    completeness_counts = {"COMPLETE": 0, "INCOMPLETE": 0}
    incomplete_candidates = []
''',
    "main counters",
)

replace_once(
    '''            found, file_count = inspect_repository(
                repo, errors, grade_counts, security_counts
            )
''',
    '''            found, file_count = inspect_repository(
                repo, errors, grade_counts, security_counts,
                completeness_counts, incomplete_candidates
            )
''',
    "inspect_repository call",
)

replace_once(
    '''        "files_scanned": files_scanned,
        "raw_candidate_count": len(all_candidates),
''',
    '''        "files_scanned": files_scanned,
        "complete_file_count": completeness_counts["COMPLETE"],
        "incomplete_file_count": completeness_counts["INCOMPLETE"],
        "completeness_counts": completeness_counts,
        "incomplete_candidates": incomplete_candidates,
        "raw_candidate_count": len(all_candidates),
''',
    "output fields",
)

replace_once(
    '''    print(f"Files scanned: {files_scanned}")
    print(f"Raw candidates: {len(all_candidates)}")
''',
    '''    print(f"Files scanned: {files_scanned}")
    print(f"Complete source files: {completeness_counts['COMPLETE']}")
    print(f"Incomplete files excluded: {completeness_counts['INCOMPLETE']}")
    print(f"Raw candidates: {len(all_candidates)}")
''',
    "summary output",
)

compile(source, str(path), "exec")
path.write_text(source, encoding="utf-8")
print("SUCCESS: scripts/discover_sources.py upgraded; Python syntax check passed.")
print("Incomplete files are stored separately in incomplete_candidates and excluded from candidates.")
