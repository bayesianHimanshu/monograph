"""`monograph h5 fetch`: the real temporal data behind the H5 world, cached, then condensed into fixtures.

* Label history: DailyMed's SPL version history for a seeded sample of prescription labels, and each version's
  document. Endpoints, checked against https://dailymed.nlm.nih.gov/dailymed/app-support-web-services.cfm:
    GET /dailymed/services/v2/spls/{SETID}/history.json   fields spl_version, published_date (pagesize max 100)
    GET /dailymed/getFile.cfm?type=zip&setid={setid}&version={n}   "download any version of a label as a ZIP file"
  Everything is cached under data/raw/dailymed_history/<setid>/ (history.json and v<n>.xml, the XML inside the
  ZIP), written once, then only read.
* Recalls: openFDA enforcement records already cached by the H6 ingest, with their real dates.
* Organizations: real name pairs of one labeler code from the H2 alias data (the alias data has no dates).
* Batches: the H8 QMS reference products.
* Filler: narrative sections of other cached SPLs and cached openFDA adverse event reports.

The result is `fixtures/h5/world.json` and `fixtures/h5/filler.json`, which every later step reads, so the build,
the sessions and the tests never need the network or the raw caches.
"""

from __future__ import annotations

import io
import json
import random
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from monograph.extract.sources.dailymed import BASE, NS, DailyMedClient, DailyMedError, parse_spl

ARCHIVE_URL = "https://dailymed.nlm.nih.gov/dailymed/getFile.cfm"
HISTORY_DIR = "dailymed_history"
WORLD = Path("fixtures/h5/world.json")
FILLER = Path("fixtures/h5/filler.json")
SEED = 5

BOXED_WARNING = "34066-1"
CONTRAINDICATIONS = "34070-3"
PRESCRIPTION = "HUMAN PRESCRIPTION DRUG LABEL"

LABELS_WANTED = 40
MIN_VERSIONS = 4
VERSIONS_KEPT = 6  # the latest versions of each label whose documents are fetched
RECALLS_TERMINATED = 40
RECALLS_ONGOING = 15

# Real name pairs from the H2 alias data: (labeler code, earlier name, current name). Both names are in the alias
# data for that labeler code (checked by `check_renames`); which name is earlier, and when the change happened,
# the data does not say, so the order follows the H2 canonical name (the current one) and the dates are synthetic.
RENAMES: tuple[tuple[str, str, str], ...] = (
    ("0037", "Meda Pharmaceuticals", "Viatris Specialty LLC"),
    ("0121", "Pharmaceutical Associates, Inc.", "PAI Holdings, LLC dba PAI Pharma"),
    ("68210", "Spirit Pharmaceuticals, LLC", "Prodose, Inc."),
    ("54828", "Life Molecular Imaging, Ltd", "Lantheus Biosciences Ltd., a Lantheus company"),
    ("51672", "Taro Pharmaceuticals U.S.A., Inc.", "Sun Pharmaceutical Industries, Inc."),
    ("45541", "Gedeon Richter Plc.", "Richter Gedeon Nyrt."),
    ("16571", "Rising Pharmaceuticals, Inc.", "Rising Pharma Holdings, Inc."),
    ("0615", "Vangard Labs", "NCS HealthCare of KY, LLC dba Vangard Labs"),
    ("21130", "Better Living Brands, LLC", "Safeway"),
    ("0169", "Novo Nordisk Pharmaceutical Industries, LP", "Novo Nordisk"),
    ("49035", "Walmart Inc.", "Wal-Mart Stores Inc"),
    ("51862", "Mayne Pharma Commercial LLC", "Mayne Pharma"),
    (
        "49452",
        "Spectrum Laboratory Products Inc dba SPECTRUM CHEMICAL MFG. CORP.",
        "Spectrum Laboratory Products, Inc.",
    ),
)


# ------------------------------------------------------------------------------------------- cache


class HistoryCache:
    """`data/raw/dailymed_history/<setid>/history.json` and `v<n>.xml`, each written once, then only read."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def history_path(self, set_id: str) -> Path:
        return self._directory / set_id / "history.json"

    def version_path(self, set_id: str, version: int) -> Path:
        return self._directory / set_id / f"v{version}.xml"

    def missing_path(self, set_id: str, version: int) -> Path:
        return self._directory / set_id / f"v{version}.missing"

    @staticmethod
    def write_once(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(data)


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    version: int
    published: date


def parse_published(text: str) -> date:
    """DailyMed writes published_date as "Sep 26, 2012"."""
    return datetime.strptime(text.strip(), "%b %d, %Y").date()


def fetch_history(client: DailyMedClient, cache: HistoryCache, set_id: str) -> list[HistoryEntry]:
    """Every version of a set ID with its published date, oldest first (every page of the history service)."""
    path = cache.history_path(set_id)
    if path.exists():
        pages = json.loads(path.read_text(encoding="utf-8"))
    else:
        pages = []
        page = 1
        while True:
            data = client.get_json(f"{BASE}/spls/{set_id}/history.json", {"pagesize": "100", "page": str(page)})
            if "data" not in data or "metadata" not in data:
                raise DailyMedError("history.json has no 'data' or 'metadata'; has the endpoint changed?")
            pages.append(data)
            if int(data["metadata"].get("total_pages") or 1) <= page:
                break
            page += 1
        cache.write_once(path, json.dumps(pages, sort_keys=True).encode("utf-8"))
    entries = {}
    for data in pages:
        items = data["data"].get("history", []) if isinstance(data["data"], dict) else data["data"]
        for item in items:
            entries[int(item["spl_version"])] = HistoryEntry(
                int(item["spl_version"]), parse_published(item["published_date"])
            )
    return [entries[v] for v in sorted(entries)]


def fetch_version(client: DailyMedClient, cache: HistoryCache, set_id: str, version: int) -> bytes | None:
    """The SPL XML of one version, from the documented ZIP download; None if DailyMed does not serve it."""
    path = cache.version_path(set_id, version)
    if path.exists():
        return path.read_bytes()
    if cache.missing_path(set_id, version).exists():
        return None
    status, body = client.get_bytes(ARCHIVE_URL, {"type": "zip", "setid": set_id, "version": str(version)})
    if status == 404 or not body.startswith(b"PK"):
        cache.write_once(cache.missing_path(set_id, version), f"status {status}".encode())
        return None
    if status != 200:
        raise DailyMedError(f"{set_id} v{version}: getFile.cfm answered {status}")
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = sorted(n for n in archive.namelist() if n.lower().endswith(".xml"))
        if not names:
            raise DailyMedError(f"{set_id} v{version}: the ZIP holds no XML document")
        xml = archive.read(names[0])
    if b"urn:hl7-org:v3" not in xml[:2000]:
        raise DailyMedError(f"{set_id} v{version}: the ZIP's XML is not an HL7 v3 SPL document")
    cache.write_once(path, xml)
    return xml


# ------------------------------------------------------------------------------------------- facts

_SPACE = re.compile(r"\s+")


def _text(el: ET.Element) -> str:
    return _SPACE.sub(" ", "".join(el.itertext())).strip()


def _sections(root: ET.Element, code: str) -> list[ET.Element]:
    out = []
    for section in root.iter("{urn:hl7-org:v3}section"):
        c = section.find("v3:code", NS)
        if c is not None and c.get("code") == code:
            out.append(section)
    return out


def _is_none(text: str) -> bool:
    return text.rstrip(".").strip().lower() in ("none", "none known", "")


def count_contraindications(root: ET.Element) -> int:
    """List items in the Contraindications section(s) (subsections included); with no list, its non-empty
    paragraphs that do not say "None"; with no paragraphs either, one if the section has any other text."""
    sections = _sections(root, CONTRAINDICATIONS)
    if not sections:
        return 0
    top = sections[0]
    items = [i for i in top.iter("{urn:hl7-org:v3}item") if not _is_none(_text(i))]
    if items:
        return len(items)
    paragraphs = [p for p in top.iter("{urn:hl7-org:v3}paragraph") if not _is_none(_text(p))]
    if paragraphs:
        return len(paragraphs)
    body = " ".join(_text(t) for t in top.iter("{urn:hl7-org:v3}text"))
    return 0 if _is_none(body) else 1


@dataclass(frozen=True, slots=True)
class VersionFacts:
    version: int
    published: str  # ISO date
    boxed_warning: bool
    contraindications: int


def version_facts(xml: bytes, entry: HistoryEntry) -> VersionFacts:
    root = ET.fromstring(xml)
    return VersionFacts(
        entry.version,
        entry.published.isoformat(),
        bool(_sections(root, BOXED_WARNING)),
        count_contraindications(root),
    )


def label_name(xml: bytes) -> str | None:
    """The first product's name and dosage form, title-cased ("Lisinopril Tablet")."""
    doc = parse_spl(xml)
    if not doc.products:
        return None
    p = doc.products[0]
    form = (p.dosage_form or "").split(",")[0].strip()
    name = f"{p.name} {form}".strip()
    return _SPACE.sub(" ", name).title() if name else None


# ------------------------------------------------------------------------------------------- labels


def label_candidates(spl_dir: Path, seed: int = SEED) -> list[str]:
    """Cached prescription labels (H2 and H4 caches), in a seeded order."""
    out = []
    for path in sorted(spl_dir.glob("*.xml")):
        data = path.read_bytes()
        if b"34391-3" not in data[:4000] and PRESCRIPTION.encode() not in data[:6000]:
            continue
        doc = parse_spl(data)
        if doc.document_type == PRESCRIPTION and not doc.legacy_schema and doc.products:
            out.append(doc.set_id)
    random.Random(seed).shuffle(out)
    return out


def fetch_labels(
    client: DailyMedClient,
    cache: HistoryCache,
    candidates: Sequence[str],
    log: Callable[[str], None],
    wanted: int = LABELS_WANTED,
) -> list[dict[str, Any]]:
    labels: list[dict[str, Any]] = []
    for set_id in candidates:
        if len(labels) >= wanted:
            break
        history = fetch_history(client, cache, set_id)
        if len(history) < MIN_VERSIONS:
            continue
        kept = history[-VERSIONS_KEPT:]
        facts: list[VersionFacts] = []
        name = None
        for entry in kept:
            xml = fetch_version(client, cache, set_id, entry.version)
            if xml is None:
                continue
            facts.append(version_facts(xml, entry))
            name = label_name(xml) or name
        if len(facts) < MIN_VERSIONS or name is None:
            continue
        if len({f.published for f in facts}) != len(facts):
            continue  # two versions published the same day: "the version in effect on D" would be ambiguous
        labels.append({"set_id": set_id, "name": name, "versions": [asdict(f) for f in facts]})
        log(f"label {set_id} {name}: {len(facts)} versions")
    if len(labels) < wanted:
        raise DailyMedError(f"only {len(labels)} labels with {MIN_VERSIONS}+ fetchable versions; {wanted} wanted")
    return labels


# ------------------------------------------------------------------------------------------- recalls


def _iso(yyyymmdd: str | None) -> str | None:
    if not yyyymmdd or len(yyyymmdd) != 8:
        return None
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}"


def read_enforcement(raw: Path) -> list[dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for path in sorted(raw.glob("enforcement/**/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for r in data if isinstance(data, list) else data.get("results", []):
            records[str(r["recall_number"])] = r
    return [records[k] for k in sorted(records)]


def select_recalls(records: Iterable[Mapping[str, Any]], seed: int = SEED) -> list[dict[str, Any]]:
    """Recalls whose dates are complete and in order: initiation, then classification, then termination (for
    terminated ones). Seeded sample of terminated and ongoing ones."""
    terminated, ongoing = [], []
    for r in records:
        init, classified = _iso(r.get("recall_initiation_date")), _iso(r.get("center_classification_date"))
        cls = str(r.get("classification", "")).replace("Class ", "")
        if not init or not classified or cls not in ("I", "II", "III") or not init < classified:
            continue
        if not re.fullmatch(r"D-\d{3,4}-\d{4}", str(r["recall_number"])):
            continue
        row = {
            "recall_number": r["recall_number"],
            "firm": r.get("recalling_firm", ""),
            "reason": _SPACE.sub(" ", str(r.get("reason_for_recall", "")))[:300],
            "product": _SPACE.sub(" ", str(r.get("product_description", "")))[:160],
            "initiated": init,
            "classified": classified,
            "classification": cls,
            "terminated": None,
        }
        term = _iso(r.get("termination_date"))
        if r.get("status") == "Terminated" and term and classified < term:
            terminated.append({**row, "terminated": term})
        elif r.get("status") == "Ongoing" and not term:
            ongoing.append(row)
    rng = random.Random(seed)
    rng.shuffle(terminated)
    rng.shuffle(ongoing)
    firms: set[str] = set()
    out = []
    for group, n in ((terminated, RECALLS_TERMINATED), (ongoing, RECALLS_ONGOING)):
        taken = 0
        for row in group:
            if taken == n:
                break
            if row["firm"] in firms:
                continue  # one recall per firm, so a firm's name never points at two recalls in one session
            firms.add(row["firm"])
            out.append(row)
            taken += 1
    return out


# ------------------------------------------------------------------------------------------- organizations


def check_renames(aliases: Mapping[str, set[str]]) -> list[dict[str, str]]:
    """Each rename's two names must be the canonical name or an alias of one organization in the H2 data whose
    alias evidence names its labeler code. `aliases`: canonical name -> {canonical name, aliases with that code}."""
    out = []
    for code, old, new in RENAMES:
        names = aliases.get(f"{new}|{code}") or aliases.get(f"{old}|{code}")
        if not names or old not in names or new not in names:
            raise ValueError(f"rename {old!r} -> {new!r} (labeler {code}) is not in the H2 alias data")
        out.append({"labeler_code": code, "old_name": old, "new_name": new})
    return out


def h2_aliases(root: Path) -> dict[str, set[str]]:
    """`<name>|<labeler code>` -> every name of that organization recorded with that labeler code."""
    from monograph.ablation.data import build_cells_dataset

    out: dict[str, set[str]] = {}
    for org in build_cells_dataset(root, identity=True).instances["Organization"]:
        by_code: dict[str, set[str]] = {}
        for alias in getattr(org, "aliases", ()):
            m = re.search(r"labeler code (\d+)", alias.evidence or "")
            if m:
                by_code.setdefault(m.group(1), {str(getattr(org, "name", ""))}).add(alias.name)
        for code, names in by_code.items():
            for n in names:
                out[f"{n}|{code}"] = names
    return out


# ------------------------------------------------------------------------------------------- filler


FILLER_MIN_CHARS, FILLER_MAX_CHARS = 600, 8000
FILLER_SECTIONS = 6000
SECTIONS_PER_LABEL = 5
FILLER_EVENTS = 2000


def filler_sections(spl_dir: Path, exclude: set[str], seed: int = SEED) -> list[dict[str, str]]:
    paths = sorted(spl_dir.glob("*.xml"))
    random.Random(seed + 1).shuffle(paths)
    out: list[dict[str, str]] = []
    for path in paths:
        if len(out) >= FILLER_SECTIONS:
            break
        if path.stem in exclude:
            continue
        data = path.read_bytes()
        doc = parse_spl(data)
        product = label_name(data)
        if product is None:
            continue
        taken = 0
        for s in doc.sections:
            if FILLER_MIN_CHARS <= len(s.text) <= FILLER_MAX_CHARS and taken < SECTIONS_PER_LABEL:
                text = s.text.replace("\u2014", " - ")  # the repository carries no em-dashes outside verbatim output
                out.append({"kind": "label_text", "product": product, "section": s.title.title(), "text": text})
                taken += 1
    return out


def _event_text(r: Mapping[str, Any]) -> str | None:
    patient = r.get("patient") or {}
    drugs = [d.get("medicinalproduct") for d in patient.get("drug", []) if d.get("medicinalproduct")]
    reactions = [x.get("reactionmeddrapt") for x in patient.get("reaction", []) if x.get("reactionmeddrapt")]
    if not drugs or not reactions:
        return None
    sex = {"1": "male", "2": "female"}.get(str(patient.get("patientsex")), "unknown sex")
    age = patient.get("patientonsetage")
    lines = [
        f"Safety report {r.get('safetyreportid')}, received {_iso(r.get('receivedate')) or 'unknown'}.",
        f"Patient: {sex}" + (f", age {age}" if age else "") + ".",
        "Suspect and concomitant products: " + "; ".join(str(d) for d in drugs[:8]) + ".",
        "Reactions (MedDRA PT): " + "; ".join(str(x).lower() for x in reactions[:10]) + ".",
        "Serious: " + ("yes" if str(r.get("serious")) == "1" else "no") + ".",
    ]
    return " ".join(lines)


def filler_events(raw: Path, seed: int = SEED) -> list[dict[str, str]]:
    seen: dict[str, str] = {}
    for path in sorted(raw.glob("event/**/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for r in data if isinstance(data, list) else data.get("results", []):
            text = _event_text(r)
            if text:
                seen[str(r.get("safetyreportid"))] = text
    keys = sorted(seen)
    random.Random(seed + 2).shuffle(keys)
    return [{"kind": "adverse_event", "text": seen[k].replace("\u2014", " - ")} for k in keys[:FILLER_EVENTS]]


# ------------------------------------------------------------------------------------------- products


def h8_products(root: Path) -> list[dict[str, Any]]:
    """The H8 QMS reference products the synthetic batches are made of."""
    data = json.loads((root / "fixtures/h8/reference.json").read_text(encoding="utf-8"))
    return [
        {"product_ndc": p["product_ndc"], "name": p["name"], "dosage_form": p["dosage_form"]} for p in data["Product"]
    ]


def write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
