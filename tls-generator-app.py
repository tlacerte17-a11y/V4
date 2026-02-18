import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Dict, Tuple, Set

import streamlit as st

st.set_page_config(page_title="ICP TLS Package Generator v1.3", layout="wide")

# =========================
# FILES
# =========================
APPROVED_PATH = Path("approved_packages.json")

# =========================
# TERMINOLOGY / RULE SETS
# =========================

# Hard-stop terms that correlate to your rejections / scope failures
HARD_STOP_TERMS = [
    "office", "office space", "modular office", "workstation", "administrative",
    "container", "sustainment container",
    "personnel tracking", "workflow", "accountability", "coordination",
    "containment", "liner", "barrier",
    "infrastructure", "facility upgrade", "retrofit", "fixed-position",
    "environmental protection",
]

# Generic anchor phrases that should be blocked unless paired with concrete equipment nouns
GENERIC_ANCHOR_PHRASES = [
    "mission readiness",
    "operational efficiency",
    "operational activities",
    "operational support",
    "readiness functions",
    "logistics support",
    "sustainment activities",
    "staging and organization",
    "support operations",
]

# Title forms that can be OK, but only if the title also contains a concrete noun
GENERIC_TITLE_FORMS = ["system", "suite", "package", "kit", "station", "ensemble"]

# Concrete nouns list (expand as you ingest more approvals)
CONCRETE_EQUIPMENT_NOUNS = {
    # dive / air / mechanical
    "compressor", "compressors", "filtration", "filter", "filters",
    "hose", "hoses", "fitting", "fittings", "coupling", "couplings",
    "regulator", "cylinder", "cylinders", "panel", "panels",
    "skid", "skids", "manifold", "valve", "valves", "gauge", "gauges",
    "frame", "frames", "pallet", "pallets",

    # staging/storage
    "shelving", "rack", "racks", "cabinet", "cabinets", "drawer", "drawers",
    "bin", "bins", "cart", "carts", "case", "cases",

    # power
    "generator", "inverter", "transformer", "battery", "batteries",
    "charger", "chargers", "power", "powerpack", "power pack",
    "voltmeter", "receptacles", "distributor", "leads",

    # lighting
    "light", "lights", "lamp", "lamps", "fixture", "fixtures",
    "led", "floodlight", "floodlights",

    # comms / surveillance
    "camera", "cameras", "recorder", "recorders", "monitor", "monitors",
    "antenna", "antennas", "cable", "cables", "switches",

    # breaching / tools
    "breaching", "ram", "cutter", "drawbar", "worklamp",

    # fire / safety
    "extinguisher", "extinguishers",

    # shelter/structure components (still can be risky depending on wording)
    "door", "doors", "guides", "hood", "base", "anchor",

    # generic-but-allowed (must not be only nouns)
    "tool", "tools", "equipment",
}

# Words that should not count as concrete if they are the only nouns present
NON_CONCRETE_WORDS = {
    "component", "components", "material", "materials", "hardware",
    "system", "suite", "package", "kit", "support", "readiness", "operations", "mission"
}

HIGH_RISK_CATEGORIES = {
    "office/workspace",
    "container/packaging",
    "admin/workflow/accountability",
    "environmental containment",
    "facility/infrastructure",
    "utility support (generic)",
}

SAFE_LANE_CATEGORIES = {
    "dive",
    "lighting",
    "communications",
    "ruggedized computing",
    "fire training",
    "shelter",
    "equipment staging",
    "maintenance support equipment",
    "power",
    "breaching",
    "fire safety",
    "security/surveillance",
    "security/access",
}

# =========================
# DATA MODEL
# =========================
@dataclass
class Inputs:
    manufacturer: str
    part_number: str
    item_title: str
    category: str
    operational_anchor: str
    contains_categories: str
    portable: bool
    non_structural: bool
    needs_installation: bool
    taa: bool
    bom_single: bool


# =========================
# UTILS
# =========================
def normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())

def lower(s: str) -> str:
    return (s or "").lower()

def tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-Z]+(?:[-'][a-zA-Z]+)?", lower(text))

def contains_any(text: str, terms: List[str]) -> List[str]:
    t = lower(text)
    return sorted(set(term for term in terms if term in t))

def extract_concrete_nouns(text: str) -> Set[str]:
    t = lower(text)
    found: Set[str] = set()

    # multi-word
    if "power pack" in t:
        found.add("power pack")

    for w in tokenize(text):
        if w in CONCRETE_EQUIPMENT_NOUNS and w not in NON_CONCRETE_WORDS:
            found.add(w)

    return found

def load_approved() -> List[Dict]:
    if not APPROVED_PATH.exists():
        return []
    try:
        data = json.loads(APPROVED_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def has_concrete_anchor(text: str) -> bool:
    nouns = extract_concrete_nouns(text)
    strong = [n for n in nouns if n not in {"equipment", "tools", "tool"}]
    return len(strong) >= 1

def anchor_too_generic(anchor: str) -> bool:
    a = lower(anchor)

    if len(tokenize(anchor)) < 3:
        return True

    generic_hit = any(p in a for p in GENERIC_ANCHOR_PHRASES)
    if generic_hit and not has_concrete_anchor(anchor):
        return True

    # blocks "support/readiness/efficiency" if no concrete nouns exist
    if any(x in a for x in ["support", "readiness", "efficiency"]) and not has_concrete_anchor(anchor):
        return True

    return False

def title_too_generic(title: str) -> bool:
    t = lower(title)
    words = set(tokenize(title))
    has_form = any(f in words for f in GENERIC_TITLE_FORMS)
    if has_form and not has_concrete_anchor(title):
        return True
    return False


# =========================
# TEXT CLEANING FOR OUTPUT QUALITY
# =========================
def clean_category_phrase(cat: str) -> str:
    """
    Prevents "equipment equipment".
    If category already contains 'equipment', don't append it.
    """
    c = normalize(cat)
    if re.search(r"\bequipment\b", c, flags=re.I):
        return c
    return f"{c} equipment"

def one_sentence_contains(contents: str) -> str:
    """
    Prevents "The package contains The package includes..."
    Strips leading repeated prefixes.
    """
    c = normalize(contents)
    c = re.sub(r"^(the\s+package\s+(contains|includes)\s+)+", "", c, flags=re.I)
    return c

def tighten_anchor(anchor: str) -> str:
    """
    Light cleanup to avoid awkward repeats like "support support operations".
    """
    a = normalize(anchor)
    a = re.sub(r"\bsupport\s+support\b", "support", a, flags=re.I)
    a = re.sub(r"\bsupport\s+operations\b", "operations", a, flags=re.I)
    return a


# =========================
# HARD STOP GATE (NO OVERRIDE)
# =========================
def hard_stop_gate(inp: Inputs) -> Tuple[bool, List[str], List[str]]:
    hard = []
    warn = []

    title = normalize(inp.item_title)
    anchor = normalize(inp.operational_anchor)
    contents = normalize(inp.contains_categories)

    # category gate
    if inp.category.lower() in HIGH_RISK_CATEGORIES:
        hard.append(f"Selected category '{inp.category}' is historically high-risk/out-of-scope for SOE TLS. Route to a different vehicle.")

    # red-flag terms in first impression
    first_impression = f"{title} {anchor}"
    hits = contains_any(first_impression, HARD_STOP_TERMS)
    if hits:
        hard.append("Hard-stop terms detected in Title/Anchor: " + ", ".join(hits))

    # anchor generic gate
    if anchor_too_generic(anchor):
        hard.append("Operational anchor is too generic. It must name the specific operational equipment/system being supported (not just mission readiness/efficiency).")

    # title generic gate
    if title_too_generic(title):
        hard.append("Title is too generic (System/Suite/Kit/Package/Station without a concrete anchor noun). Include a specific equipment/function noun.")

    # contents must be visualizable
    nouns = extract_concrete_nouns(contents)
    strong = [n for n in nouns if n not in {"equipment", "tools", "tool"}]
    if len(tokenize(contents)) < 5:
        hard.append("General contents is too thin. Add concrete component categories (e.g., control panels, leads, hoses, fittings, shelving, cameras, lights).")
    elif len(strong) < 3:
        hard.append(f"General contents must include at least 3 concrete equipment nouns. Currently detected: {sorted(strong) if strong else 'none'}")

    # warnings
    if not inp.non_structural:
        warn.append("Non-structural not checked — reviewers may interpret as facility/infrastructure. Ensure this is truly non-structural and portable.")
    if inp.needs_installation:
        warn.append("Requires installation checked — installation must be a separate line item/SOW. Do not embed install language in the equipment description.")
    if not inp.portable:
        warn.append("Portable not checked — if it is portable, check it. If not portable, ensure it does not drift into facility/infrastructure.")

    return (len(hard) == 0), hard, warn


# =========================
# GENERATORS
# =========================
def generate_column_h(inp: Inputs) -> str:
    return normalize(inp.item_title)[:120]

def generate_column_i(inp: Inputs) -> str:
    cat_phrase = clean_category_phrase(inp.category)
    anchor = tighten_anchor(inp.operational_anchor)

    p1 = f"This item consists of commercial {cat_phrase} used to support {anchor}."

    contents = one_sentence_contains(inp.contains_categories)
    p2 = f"This package contains {contents}."

    p3_parts = ["All components are commercial"]
    if inp.portable:
        p3_parts.append("portable")
    if inp.non_structural:
        p3_parts.append("non-structural")
    if inp.taa:
        p3_parts.append("TAA compliant")
    p3 = ", ".join(p3_parts) + ". No facility modifications, installation, or construction are required."

    parts = [p1, p2, p3]

    if normalize(inp.manufacturer).upper() == "ICP":
        parts.append("This item integrates commercial components from multiple manufacturers into a single operational support package.")

    if inp.bom_single:
        parts.append("This requirement shall be treated as a single Bill of Materials to ensure operational completeness.")

    return "\n\n".join(parts)

def generate_install_line_item(inp: Inputs) -> str:
    if not inp.needs_installation:
        return ""
    return (
        "INSTALLATION SERVICES (SEPARATE LINE ITEM): "
        "On-site placement/assembly and functional verification of provided equipment only. "
        "No construction or facility modification is included."
    )

def review_packet(inp: Inputs, col_h: str, col_i: str) -> str:
    lines = [
        f"MPN: {normalize(inp.part_number)}",
        f"Manufacturer: {normalize(inp.manufacturer)}",
        f"Category: {normalize(inp.category)}",
        f"Column H: {col_h}",
        "Column I:",
        col_i
    ]
    r = generate_install_line_item(inp)
    if r:
        lines.append("Install line item:")
        lines.append(r)
    return "\n".join(lines)


# =========================
# UI
# =========================
approved = load_approved()

tab_build, tab_library = st.tabs(["🛠 Build Package", "📚 Approved Library"])

# ---- TAB 1: BUILD ----
with tab_build:
    st.subheader("Build a new TLS package (hard-gated)")

    left, right = st.columns([1.1, 1.0])

    with left:
        manufacturer = st.text_input("Manufacturer", value=st.session_state.get("manufacturer", "ICP"), key="manufacturer")
        part_number = st.text_input("Manufacturer Part Number", value=st.session_state.get("part_number", ""), key="part_number")
        item_title = st.text_input("Column H Title", value=st.session_state.get("item_title", ""), key="item_title")

        category = st.selectbox(
            "Category",
            [
                "equipment staging",
                "maintenance support equipment",
                "dive",
                "communications",
                "lighting",
                "ruggedized computing",
                "fire training",
                "shelter",
                "power",
                "breaching",
                "fire safety",
                "security/surveillance",
                "security/access",
                "office/workspace",
                "container/packaging",
                "admin/workflow/accountability",
                "environmental containment",
                "facility/infrastructure",
                "utility support (generic)"
            ],
            index=0,
            key="category",
        )

        operational_anchor = st.text_input(
            "Used to support ______ (must name specific operational equipment/function)",
            value=st.session_state.get("operational_anchor", ""),
            key="operational_anchor",
        )

        contains_categories = st.text_area(
            "General contents (no part numbers; must include concrete equipment nouns)",
            value=st.session_state.get("contains_categories", ""),
            key="contains_categories",
            height=140,
        )

        portable = st.checkbox("Portable", value=st.session_state.get("portable", True), key="portable")
        non_structural = st.checkbox("Non-structural", value=st.session_state.get("non_structural", True), key="non_structural")
        needs_installation = st.checkbox("Requires installation (separate line item)", value=st.session_state.get("needs_installation", False), key="needs_installation")
        taa = st.checkbox("TAA compliant", value=st.session_state.get("taa", True), key="taa")
        bom_single = st.checkbox("Single BOM", value=st.session_state.get("bom_single", False), key="bom_single")

        inp = Inputs(
            manufacturer=manufacturer,
            part_number=part_number,
            item_title=item_title,
            category=category,
            operational_anchor=operational_anchor,
            contains_categories=contains_categories,
            portable=portable,
            non_structural=non_structural,
            needs_installation=needs_installation,
            taa=taa,
            bom_single=bom_single,
        )

        ok, hard_stops, warnings = hard_stop_gate(inp)

        st.markdown("### Gate Status")
        if ok:
            st.success("PASS — ready to generate.")
        else:
            st.error("FAIL — fix the hard stops below (generation disabled).")

        if hard_stops:
            st.markdown("#### Hard Stops")
            for h in hard_stops:
                st.write("- " + h)

        if warnings:
            st.markdown("#### Warnings")
            for w in warnings:
                st.write("- " + w)

        nouns = extract_concrete_nouns(contains_categories)
        strong = [n for n in nouns if n not in {"equipment", "tools", "tool"}]
        st.markdown("#### Concrete nouns detected (general contents)")
        st.write(", ".join(sorted(strong)) if strong else "[none]")

    with right:
        st.subheader("Outputs")

        gen = st.button("Generate TLS Text", disabled=not ok)

        if gen:
            col_h = generate_column_h(inp)
            col_i = generate_column_i(inp)
            install_line = generate_install_line_item(inp)

            st.markdown("### Column H")
            st.code(col_h)

            st.markdown("### Column I")
            st.code(col_i)

            st.markdown("### Install Line Item (if applicable)")
            st.code(install_line if install_line else "[none]")

            st.markdown("### Copy Review Packet")
            st.code(review_packet(inp, col_h, col_i))

# ---- TAB 2: APPROVED LIBRARY ----
with tab_library:
    st.subheader("Approved Package Library (Tiered precedent reference)")

    if not approved:
        st.info("No approved examples loaded yet. Ensure approved_packages.json exists in the same folder as this app.")
    else:
        q = st.text_input("Search (title or text)")

        tier1 = []
        tier2 = []

        for p in approved:
            title = (p.get("title") or "").strip()
            addl = (p.get("additional_info") or "").strip()
            tier = int(p.get("tier", 1))
            if not title:
                continue

            if q:
                if q.lower() not in title.lower() and q.lower() not in addl.lower():
                    continue

            if tier == 1:
                tier1.append(p)
            else:
                tier2.append(p)

        st.markdown("## 🟢 Tier 1 — Safe Lane Precedents")
        if not tier1:
            st.caption("No Tier 1 results for this search.")
        for i, p in enumerate(tier1):
            title = p.get("title", "")
            addl = p.get("additional_info", "")
            with st.expander(f"🟢 {title}"):
                st.write(addl)
                nouns = extract_concrete_nouns(addl)
                strong = [n for n in nouns if n not in {"equipment", "tools", "tool"}]
                if strong:
                    st.caption("Concrete nouns detected: " + ", ".join(sorted(strong)))

                if st.button("Use as Template", key=f"use_t1_{i}"):
                    st.session_state["item_title"] = title
                    st.session_state["contains_categories"] = addl
                    st.success("Loaded into Build Package tab (Column H + General Contents). Switch tabs to edit.")

        st.markdown("## 🟡 Tier 2 — Approved But Higher Scrutiny / Drift Risk")
        st.caption("These passed historically, but contain language patterns that can trigger scope scrutiny today (accountability, monitoring, workstation/admin, facility, install/structural framing).")
        if not tier2:
            st.caption("No Tier 2 results for this search.")
        for j, p in enumerate(tier2):
            title = p.get("title", "")
            addl = p.get("additional_info", "")
            notes = (p.get("risk_notes") or "").strip()

            with st.expander(f"🟡 {title} (Drift Risk)"):
                st.warning("Use with caution. If you template from this, remove admin/accountability/personnel monitoring language and keep the operational anchor concrete.")
                if notes:
                    st.caption(notes)
                st.write(addl)

                nouns = extract_concrete_nouns(addl)
                strong = [n for n in nouns if n not in {"equipment", "tools", "tool"}]
                if strong:
                    st.caption("Concrete nouns detected: " + ", ".join(sorted(strong)))

                if st.button("Use as Template", key=f"use_t2_{j}"):
                    st.session_state["item_title"] = title
                    st.session_state["contains_categories"] = addl
                    st.warning("Loaded from Tier 2 precedent. Review and remove drift-risk language before generating.")
