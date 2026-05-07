"""
csv_processor.py — Smart context-aware validation & auto-correction.
No SymSpell. Column-type detection drives all rules.

Key upgrades in this version:
  - Intelligent numeric extraction for marks/GPA (handles "8.4 CGPA", "78%", etc.)
  - Lakh notation support (1.5L → flagged as monetary)
  - Scale-aware GPA validation (10-point, 4-point, percentage)
  - Smarter phone validation with country-code awareness
  - More robust email regex
  - State-name misplacement detection without suppressing valid address data
  - Removed noisy whitespace validation
"""
from __future__ import annotations

import re
from typing import Any

import polars as pl

# ── Whitelists ────────────────────────────────────────────────────────────────
KNOWN_COURSES = {
    "be", "btech", "b.tech", "bsc", "b.sc", "ba", "bca", "bcom", "b.com",
    "bba", "bfa", "llb", "me", "mtech", "m.tech", "msc", "m.sc", "ma", "mca",
    "mba", "mfa", "llm", "phd", "ph.d", "pg", "ug", "diploma", "hsc", "sslc",
    "bpharm", "mpharm", "mbbs", "md", "ms", "bds", "mds", "bed", "med",
    "bped", "mped",
}

KNOWN_CITIES = {
    "trichy", "madurai", "coimbatore", "salem", "erode", "vellore",
    "tirunelveli", "tenkasi", "nagercoil", "kanyakumari", "thanjavur",
    "kumbakonam", "karur", "dindigul", "pudukkottai", "ramanathapuram",
    "sivagangai", "virudhunagar", "thoothukudi", "tuticorin", "chennai",
    "mumbai", "bengaluru", "bangalore", "hyderabad", "kolkata", "delhi",
    "pune", "ahmedabad", "surat", "jaipur", "lucknow", "kanpur", "nagpur",
    "patna", "bhopal", "indore", "vizag", "visakhapatnam", "mysuru",
    "mysore", "hubli", "mangalore", "kochi", "thiruvananthapuram",
    "thrissur", "kozhikode", "calicut",
}

KNOWN_STATES_NORMALIZED = {
    "tamilnadu", "andhrapradesh", "telangana", "karnataka", "kerala",
    "maharashtra", "gujarat", "rajasthan", "madhyapradesh", "uttarpradesh",
    "westbengal", "odisha", "chhattisgarh", "jharkhand", "bihar",
    "himachalpradesh", "uttarakhand", "punjab", "haryana", "delhi",
    "goa", "assam", "meghalaya", "manipur", "mizoram", "nagaland",
    "tripura", "arunachalpradesh", "sikkim", "jammuandkashmir",
}

AUTO_CORRECT_MAP = {
    # States
    "tamilnadu": "Tamil Nadu", "tamil naru": "Tamil Nadu",
    "andhrapradesh": "Andhra Pradesh", "himachalpradesh": "Himachal Pradesh",
    "uttarpradesh": "Uttar Pradesh", "madhyapradesh": "Madhya Pradesh",
    "westbengal": "West Bengal",
    # Common words
    "engneering": "Engineering", "enginering": "Engineering",
    "engineerng": "Engineering", "computre": "Computer", "compuer": "Computer",
    "sciecne": "Science", "scienc": "Science", "infromation": "Information",
    "informtion": "Information", "techonology": "Technology",
    "technolgy": "Technology", "managment": "Management",
    "managemen": "Management", "buisness": "Business",
    "bussiness": "Business", "adminstration": "Administration",
    "administartion": "Administration", "departement": "Department",
    "deparment": "Department", "recieved": "Received",
    "acheived": "Achieved", "calender": "Calendar",
    "febuary": "February", "januray": "January",
    "marraige": "Marriage", "adress": "Address", "addres": "Address",
    "acccount": "Account", "accomodation": "Accommodation",
    "occured": "Occurred", "independance": "Independence",
    "grammer": "Grammar", "writting": "Writing",
    "reccomend": "Recommend", "definately": "Definitely",
    "seperate": "Separate", "goverment": "Government",
}

_STATE_WORDS = {"Pradesh", "Nadu", "Bengal", "Karnataka", "Maharashtra",
                "Gujarat", "Rajasthan", "Telangana", "Kerala", "Odisha"}

GENDER_TOKENS = {
    "m": "Male", "f": "Female", "male": "Male", "female": "Female",
    "man": "Male", "woman": "Female", "boy": "Male", "girl": "Female",
    "transgender": "Transgender", "trans": "Transgender",
    "other": "Other", "others": "Other",
    "prefer not to say": "Prefer not to say",
}

# ── Column type detection ─────────────────────────────────────────────────────
COLUMN_KEYWORDS = {
    "name":    ["name", "fullname", "fname", "lname", "surname", "firstname",
                "lastname", "student", "candidate", "employee", "applicant", "person"],
    "email":   ["email", "mail", "emailid"],
    "phone":   ["phone", "mobile", "contact", "cell", "tel", "phno", "phoneno",
                "mobileno", "contactno"],
    "date":    ["date", "dob", "birth", "created", "updated", "joined",
                "admitteddate", "enrolldate"],
    "course":  ["course", "degree", "programme", "program", "qualification",
                "branch", "stream", "dept", "department", "specialization"],
    "city":    ["city", "town", "district", "location", "place", "hometown",
                "native", "taluk", "village"],
    "state":   ["state", "province", "region"],
    "country": ["country", "nation"],
    "gender":  ["gender", "sex"],
    "age":     ["age", "years"],
    "id":      ["id", "rollno", "regno", "regnum", "empid", "staffid",
                "studentid", "applicationno", "admissionno", "serial",
                "sno", "slno"],
    "marks":   ["mark", "marks", "score", "grade", "cgpa", "gpa",
                "percentage", "percent", "total"],
    "address": ["address", "addr", "street", "area", "pincode", "zip",
                "landmark"],
    "hobby":   ["hobby", "hobbies", "interest", "interests", "activity"],
    "url":     ["resume", "upload", "link", "url", "website", "portfolio", "attachment"],
}


def detect_column_type(col_name: str) -> str:
    key = col_name.lower().replace(" ", "").replace("_", "").replace("-", "")
    for col_type, keywords in COLUMN_KEYWORDS.items():
        for kw in keywords:
            kw_clean = kw.replace("_", "").replace("-", "")
            if kw_clean in key or key in kw_clean:
                return col_type
    return "text"


# ── Regex ─────────────────────────────────────────────────────────────────────
RE_EMAIL        = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._%+\-]*[a-zA-Z0-9]@[a-zA-Z0-9][a-zA-Z0-9.\-]*\.[a-zA-Z]{2,}$|^[a-zA-Z0-9]@[a-zA-Z0-9][a-zA-Z0-9.\-]*\.[a-zA-Z]{2,}$')
RE_DIGITS_ONLY  = re.compile(r'^\d+$')
RE_LOOKS_PHONE  = re.compile(r'\b\d{7,15}\b')
RE_DATE_ISO     = re.compile(r'^\d{4}-\d{2}-\d{2}$')
RE_DATE_SLASH   = re.compile(r'^\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}$')
RE_URL          = re.compile(r'^https?://[^\s]+$', re.I)

# Lakh notation e.g. 1.5L  (monetary — wrong field for marks)
RE_LAKH = re.compile(r'^(\d+(?:\.\d+)?)\s*[lL]$')

# Marks extraction patterns ordered most-specific first
_MARKS_PATTERNS = [
    (re.compile(r'(?:cgpa|gpa)\s*[:\-]?\s*(\d+(?:\.\d+)?)', re.I), "cgpa_prefix"),
    (re.compile(r'(\d+(?:\.\d+)?)\s*(?:cgpa|gpa)\b', re.I),          "cgpa_suffix"),
    (re.compile(r'(\d+(?:\.\d+)?)\s*%'),                               "percent_suffix"),
    (re.compile(r'(\d+(?:\.\d+)?)\s*percent\b', re.I),                "percent_word"),
    (re.compile(r'scored?\s+(\d+(?:\.\d+)?)', re.I),                  "scored_prefix"),
    (re.compile(r'(\d+(?:\.\d+)?)\s*out\s*of\s*\d+', re.I),          "out_of"),
    (re.compile(r'^(\d+(?:\.\d+)?)$'),                                 "bare_number"),
    # Negative numbers (must be last — always an error, but we want to catch them)
    (re.compile(r'^-(\d+(?:\.\d+)?)$'),                                "negative"),
]

COUNTRY_CODE_LENGTHS = {
    "+91": [10], "+1": [10], "+44": [10], "+61": [9], "+49": [10, 11],
    "+33": [9], "+81": [10, 11], "+86": [11], "+971": [9], "+65": [8],
    "+60": [9, 10], "+94": [9], "+880": [10], "+92": [10], "+977": [10],
}
_ALL_CODES = sorted(COUNTRY_CODE_LENGTHS.keys(), key=len, reverse=True)


# ── Helper ────────────────────────────────────────────────────────────────────
def _issue(row, col, val, problem, suggestion=None, auto_safe=False):
    return {
        "row": row + 1, "column": col,
        "value": str(val) if val is not None else "",
        "issue": problem,
        "suggestion": suggestion or "",
        "auto_safe": auto_safe,
    }


# ── Intelligent marks extraction ──────────────────────────────────────────────
def _extract_numeric_mark(raw: str):
    """
    Try to extract a meaningful numeric score from a free-text value.

    Returns (float, scale_hint, human_suggestion)  or  None.

    scale_hint: "percent" | "cgpa_10" | "cgpa_4" | "unknown"
    """
    s = raw.strip()
    if RE_LAKH.match(s):
        return None  # monetary lakh notation — not a mark

    for pattern, hint in _MARKS_PATTERNS:
        m = pattern.search(s)
        if not m:
            continue
        try:
            val = float(m.group(1))
        except (IndexError, ValueError):
            continue

        if hint in ("percent_suffix", "percent_word"):
            scale = "percent"
        elif hint in ("cgpa_prefix", "cgpa_suffix"):
            scale = "cgpa_10" if val <= 10 else "cgpa_4"
        elif hint == "negative":
            # Use original sign — the val captured only the digits
            val = -val
            scale = "unknown"
        else:
            # bare number — guess from magnitude
            scale = "percent" if val > 10 else "cgpa_10"

        if scale == "percent":
            suggestion = f"{val:.2f}% (percentage)"
        elif scale == "cgpa_10":
            suggestion = f"{val:.2f} / 10 (CGPA)"
        else:
            suggestion = f"{val:.2f} / 4.0 (GPA)"

        return val, scale, suggestion

    return None


def _validate_mark_range(val: float, scale: str, row, col, raw):
    """Return issues if the extracted value is out of range for its scale."""
    issues = []
    if val < 0:
        issues.append(_issue(row, col, raw, "Score cannot be negative"))
        return issues
    if scale == "percent" and val > 100:
        issues.append(_issue(row, col, raw,
            "Score too large for a percentage — verify scale"))
    elif scale == "cgpa_10" and val > 10:
        issues.append(_issue(row, col, raw,
            "CGPA too large for a 10-point scale — verify scale"))
    elif scale == "cgpa_4" and val > 4:
        issues.append(_issue(row, col, raw,
            "GPA too large for a 4-point scale — verify scale"))
    elif scale == "unknown" and val > 1000:
        issues.append(_issue(row, col, raw,
            "Score unusually large — verify scale"))
    return issues


# ── Per-type validators ───────────────────────────────────────────────────────
def _val_name(val, row, col):
    issues = []
    v = val.strip()
    if RE_LOOKS_PHONE.search(v):
        issues.append(_issue(row, col, val, "Looks like a phone number in Name column"))
    elif RE_DIGITS_ONLY.match(v):
        issues.append(_issue(row, col, val, "Name contains only digits"))
    elif RE_EMAIL.match(v):
        issues.append(_issue(row, col, val, "Looks like an email in Name column"))
    elif len(v) > 60:
        issues.append(_issue(row, col, val, "Name is unusually long"))
    return issues


def _val_email(val, row, col):
    v = val.strip()
    # Remove invisible Unicode characters (directional marks, zero-width chars, etc.)
    import unicodedata
    v = ''.join(c for c in v if unicodedata.category(c)[0] != 'C' or c in '\t\n\r')
    if not RE_EMAIL.match(v):
        lower = v.lower()
        suggestion = lower if RE_EMAIL.match(lower) else None
        return [_issue(row, col, val, "Invalid email format", suggestion)]
    return []


def _val_phone(val, row, col):
    issues = []
    v = val.strip()
    stripped = re.sub(r'[\s\-\(\)\.\/]', '', v)
    body = stripped.lstrip('+')
    if not body.isdigit():
        return [_issue(row, col, val,
            "Phone contains invalid characters (letters/symbols)")]
    found_code = None
    for code in _ALL_CODES:
        if stripped.startswith(code):
            found_code = code
            break
    if found_code:
        local = stripped[len(found_code):]
        expected = COUNTRY_CODE_LENGTHS.get(found_code, [])
        if expected and len(local) not in expected:
            issues.append(_issue(row, col, val,
                f"Phone with {found_code} should have "
                f"{' or '.join(map(str, expected))} digits after code, "
                f"got {len(local)}"))
    else:
        digs = re.sub(r'\D', '', v)
        if len(digs) < 7:
            issues.append(_issue(row, col, val, "Phone too short (< 7 digits)"))
        elif len(digs) > 15:
            issues.append(_issue(row, col, val, "Phone too long (> 15 digits)"))
        else:
            issues.append(_issue(row, col, val,
                "No country code detected — consider adding e.g. +91"))
    return issues


def _val_gender(val, row, col):
    key = val.strip().lower()
    if key in GENDER_TOKENS:
        std = GENDER_TOKENS[key]
        if val.strip() != std:
            return [_issue(row, col, val,
                f"Non-standard gender — use '{std}'", std, True)]
        return []
    return [_issue(row, col, val, "Unrecognised gender value")]


def _val_course(val, row, col):
    key = val.strip().lower().replace(".", "").replace(" ", "")
    if key in KNOWN_COURSES:
        return []
    low = val.strip().lower()
    if low in AUTO_CORRECT_MAP:
        return [_issue(row, col, val, "Possible spelling mistake in course",
            AUTO_CORRECT_MAP[low], True)]
    if RE_DIGITS_ONLY.match(val.strip()):
        return [_issue(row, col, val, "Course field contains only digits")]
    return []


def _val_city(val, row, col):
    key = val.strip().lower()
    if key in KNOWN_CITIES:
        return []
    low = val.strip().lower()
    if low in AUTO_CORRECT_MAP:
        return [_issue(row, col, val, "Possible formatting issue in city",
            AUTO_CORRECT_MAP[low], True)]
    if RE_DIGITS_ONLY.match(val.strip()):
        return [_issue(row, col, val,
            "City field has only digits — looks like a PIN code")]
    if RE_LOOKS_PHONE.search(val):
        return [_issue(row, col, val,
            "City field looks like a phone number — misplaced?")]
    return []


def _val_state(val, row, col):
    low = val.strip().lower().replace(" ", "")
    if low in AUTO_CORRECT_MAP:
        suggestion = AUTO_CORRECT_MAP[low]
        if suggestion != val.strip():
            return [_issue(row, col, val, "Formatting issue in state",
                suggestion, True)]
    return []


def _val_date(val, row, col):
    v = val.strip()
    if RE_DATE_ISO.match(v):
        return []
    if RE_DATE_SLASH.match(v):
        return [_issue(row, col, val, "Date not in YYYY-MM-DD format")]
    if not any(c.isdigit() for c in v):
        return [_issue(row, col, val, "Date field has no digits")]
    return []


def _val_marks(val, row, col):
    """
    Intelligent marks/GPA validator.

    Decision table:
    ┌─────────────────────────────────────┬────────────────────────────────────────────────────┐
    │ Input                               │ Outcome                                            │
    ├─────────────────────────────────────┼────────────────────────────────────────────────────┤
    │ "8.4 CGPA"                          │ auto_safe=True  suggestion="8.40 / 10 (CGPA)"      │
    │ "78%"                               │ auto_safe=True  suggestion="78.00% (percentage)"   │
    │ "Our inst. follows %; scored 78%"   │ auto_safe=True  suggestion="78.00% (percentage)"   │
    │ "8.4"  (bare float ≤ 10)            │ ✓ no issue (treated as valid CGPA)                 │
    │ "78"   (bare int 10–100)            │ ✓ no issue (treated as valid percentage)           │
    │ "72000"                             │ flagged Manual  "Score unusually large"             │
    │ "1.5L"                              │ flagged Manual  "Lakh notation — monetary value?"  │
    │ "No"                                │ flagged Manual  "non-numeric value"                │
    └─────────────────────────────────────┴────────────────────────────────────────────────────┘
    """
    raw = val.strip()

    # Lakh notation is clearly wrong in a marks column
    if RE_LAKH.match(raw):
        m = RE_LAKH.match(raw)
        amount = float(m.group(1)) * 100_000
        return [_issue(row, col, val,
            "Lakh notation in marks column — looks like a monetary value",
            f"Did you mean ₹{amount:,.0f}? This doesn't belong in a score column.")]

    result = _extract_numeric_mark(raw)

    if result is not None:
        num_val, scale, suggestion = result

        # Range check
        range_issues = _validate_mark_range(num_val, scale, row, col, val)
        if range_issues:
            return range_issues

        # If value came from free text (not a bare number), flag with extraction note
        if not re.match(r'^(\d+(?:\.\d+)?)$', raw):
            return [_issue(row, col, val,
                "Marks field contains descriptive text — extracted numeric value",
                suggestion, True)]  # auto_safe = True (extractable)

        # Bare number and in valid range — clean
        return []

    # Completely non-numeric / nonsensical
    return [_issue(row, col, val,
        "Marks/score column has non-numeric value — manual review needed")]


def _val_hobby(val, row, col):
    v = val.strip().lower()
    if v in KNOWN_CITIES:
        return [_issue(row, col, val,
            f"'{val}' looks like a city name in Hobby column")]
    if RE_LOOKS_PHONE.search(val) and len(re.sub(r'\D', '', val)) >= 7:
        return [_issue(row, col, val,
            "Hobby field has digit sequence resembling phone")]
    if RE_EMAIL.match(val.strip()):
        return [_issue(row, col, val, "Email in Hobby column — misplaced?")]
    return []


def _val_url(val, row, col):
    v = val.strip()
    if not RE_URL.match(v):
        # Check if it looks like a partial URL
        if v.lower().startswith(('www.', 'http', 'ftp')):
            return [_issue(row, col, val, "Malformed URL — check format")]
        return [_issue(row, col, val, "Invalid URL format — expected http:// or https://")]
    return []


def _val_text(val, row, col):
    v = val.strip()
    
    # Skip validation if it's a URL (valid in many text contexts)
    if RE_URL.match(v):
        return []

    if RE_LOOKS_PHONE.search(v) and len(re.sub(r'\D', '', v)) >= 10:
        return [_issue(row, col, val,
            "Looks like a phone number in a text column")]

    if RE_EMAIL.match(v):
        return [_issue(row, col, val,
            "Email in non-email column — misplaced?")]

    low_normalized = v.lower().replace(" ", "")
    if low_normalized in AUTO_CORRECT_MAP:
        corrected = AUTO_CORRECT_MAP[low_normalized]
        if any(word in corrected for word in _STATE_WORDS):
            return [_issue(row, col, val,
                "State name in wrong column — misplaced data")]
        return [_issue(row, col, val, "Possible spelling mistake", corrected, True)]

    return []


_VALIDATORS = {
    "name":    _val_name,
    "email":   _val_email,
    "phone":   _val_phone,
    "date":    _val_date,
    "course":  _val_course,
    "city":    _val_city,
    "state":   _val_state,
    "gender":  _val_gender,
    "marks":   _val_marks,
    "hobby":   _val_hobby,
    "url":     _val_url,
    "text":    _val_text,
}


# ── Public API ────────────────────────────────────────────────────────────────
def validate_csv(df: pl.DataFrame) -> dict:
    total_cells = len(df) * len(df.columns)
    issues, missing = [], []
    col_types = {}

    for col in df.columns:
        ct = detect_column_type(col)
        col_types[col] = ct
        validator = _VALIDATORS.get(ct, _val_text)
        for i, val in enumerate(df[col]):
            if val is None:
                missing.append({"row": i + 1, "column": col})
                continue
            issues.extend(validator(str(val), i, col))

    auto_fixable = sum(1 for x in issues if x["auto_safe"])
    flagged_only  = sum(1 for x in issues if not x["auto_safe"])
    missing_count = len(missing)
    clean = max(total_cells - len(issues) - missing_count, 0)

    return {
        "summary": {
            "total_rows":      len(df),
            "total_columns":   len(df.columns),
            "total_issues":    len(issues),
            "missing_values":  missing_count,
            "auto_fixable":    auto_fixable,
            "flagged_only":    flagged_only,
            "column_types":    col_types,
        },
        "issues":    issues,
        "missing":   missing,
        "pie_chart": {
            "clean":        clean,
            "auto_fixable": auto_fixable,
            "flagged_only": flagged_only,
            "missing":      missing_count,
        },
    }


def auto_correct_csv(df: pl.DataFrame) -> tuple[pl.DataFrame, list[dict]]:
    col_types   = {col: detect_column_type(col) for col in df.columns}
    corrections = []
    pdf         = df.fill_null("").to_pandas()

    for col in df.columns:
        ct = col_types[col]
        if ct in ("name", "phone", "id"):
            continue

        for i, val in enumerate(pdf[col]):
            s = str(val).strip() if val else ""
            if not s:
                continue
            corrected = None

            if ct == "gender":
                key = s.lower()
                if key in GENDER_TOKENS and s != GENDER_TOKENS[key]:
                    corrected = GENDER_TOKENS[key]

            elif ct == "marks":
                # Auto-correct free-text marks that contain extractable numbers
                result = _extract_numeric_mark(s)
                if result is not None:
                    num_val, scale, suggestion = result
                    # Only auto-correct if original is free text, not already bare number
                    if not re.match(r'^(\d+(?:\.\d+)?)$', s):
                        range_issues = _validate_mark_range(num_val, scale, 0, col, s)
                        if not range_issues:
                            corrected = suggestion

            elif ct not in ("phone", "name", "id", "date"):
                if ct == "course" and s.lower().replace(".", "").replace(" ", "") in KNOWN_COURSES:
                    continue
                if ct == "city" and s.lower() in KNOWN_CITIES:
                    continue
                low = s.lower().replace(" ", "")
                if low in AUTO_CORRECT_MAP:
                    suggestion = AUTO_CORRECT_MAP[low]
                    # Don't auto-correct state names into non-state columns
                    if ct != "state" and any(w in suggestion for w in _STATE_WORDS):
                        continue
                    corrected = suggestion

            if corrected is None and s != str(val):
                corrected = s
            if corrected is not None and corrected != str(val):
                corrections.append({
                    "row":      i + 1,
                    "column":   col,
                    "original": str(val),
                    "corrected": corrected,
                    "reason":   f"Auto-corrected ({ct})",
                })
                pdf.at[i, col] = corrected

    for col in pdf.columns:
        pdf[col] = pdf[col].replace({"": None})

    corrected_df = pl.from_pandas(pdf.astype(str))
    corrected_df = corrected_df.with_columns([
        pl.when(pl.col(c).is_in(["None", "nan", ""])).then(None).otherwise(pl.col(c)).alias(c)
        for c in corrected_df.columns
    ])
    return corrected_df, corrections
