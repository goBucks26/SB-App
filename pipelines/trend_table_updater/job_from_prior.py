"""Build this wave's WinCross job from the prior wave's job (the launcher's Build Job).

Inputs: the prior job (Job\\NPA####.job of the earlier wave), the trend merge's
record (Data\\Merge\\merge_runs\\merge_*.json: earlier waves' column -> this
wave's column) and Table Gen's TABLES.autogen.txt for this wave.

- [VERSION], [PREFERENCES], [SIGFOOTER], [SIDEBYSIDE], [TITLE] and anything
  else are kept as they are.
- [GLOSSARY] and [BANNERS] are kept line for line, with every variable the
  merge renamed swapped to this wave's name (Q7 -> Q8). All swaps happen at
  once, so Q7 -> Q8 and Q8 -> Q9 never chain. Unmapped names stay as they are.
- [TABLES] follows Table Gen's (this wave's question) order. Each Table Gen
  table uses the prior job's matching table when there is one (its formatting,
  number and rows, with variables and the title's question number swapped, and
  Table Gen's table name); otherwise Table Gen's own table. A prior table with
  no match is dropped when it reads an earlier-wave question not mapped this
  wave; any other (trend tables, separators, derived tables) stays right after
  the table it followed in the prior job.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from trend_table_updater_core import (
    CARRIED_METHODS,
    _is_trend_table_chunk,
    clean_line_breaks,
    split_lines,
    split_table_chunks,
)

SECTION_HEADER_RE = re.compile(r"^\[([A-Z0-9_ ]+)\][ \t]*\r?\n", re.MULTILINE)
TABLE_ID_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<name>T[^\^\r\n]*)\^(?P<number>\d+)(?P<rest>[ \t]*)$")
TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[()]|[^A-Za-z0-9_()]+")
# Words in expressions that are never variables.
KEYWORDS = frozenset({"and", "or", "not", "timeseries", "tn", "calc", "if", "assign", "compute", "declare"})
# A title's question label: "Q4.", "Q3/Q4.", "Q9/10.", "Q16-Q17.", "*Q12." (asterisks kept).
TITLE_LABEL_RE = re.compile(r"^(?P<lead>\s*\**)(?P<label>Q\w+(?:\s*[/-]\s*Q?\w+)*)(?P<dot>\.)")
LABEL_PART_RE = re.compile(r"(Q?)(\w+)")
BANNER_CONTROL_RE = re.compile(r"^\s*[A-Z]{2}:")
GLOSSARY_DEFINED_RE = re.compile(r"\b(?:assign|compute)\s+([A-Za-z0-9_]+)\s*=", re.IGNORECASE)


# --- the merge's mapping -----------------------------------------------------

@dataclass(frozen=True)
class JobMapping:
    """Earlier waves' column names -> this wave's, from a trend merge record."""

    # Casefolded earlier name -> its name in the merged data: every mapping, including
    # columns only carried over, which the merge may rename too (q19 -> 3880_q19 when
    # this wave has its own q19), so old-wave glossary lines keep reading them.
    renames: dict[str, str]
    carried: frozenset[str]  # casefolded earlier names only carried over (not asked this wave)
    earlier_columns: frozenset[str]  # casefolded columns of the earlier data, when its file is there
    earlier_code: str = ""
    merged_path: str = ""  # the merge's output (this wave's merged data)

    @classmethod
    def read(cls, record_path: Path | str) -> "JobMapping":
        record = json.loads(Path(record_path).read_text(encoding="utf-8"))
        renames: dict[str, str] = {}
        asked: set[str] = set()
        carried: set[str] = set()
        for row in record.get("column_mappings") or []:
            earlier = str(row.get("secondary_col") or "").strip()
            current = str(row.get("primary_col") or "").strip()
            if not earlier:
                continue
            if earlier.casefold() == "timeseries" and current.casefold() != "timeseries":
                continue  # every wave's TIMESERIES is the merged data's TIMESERIES (an old record renamed it)
            if current:
                renames.setdefault(earlier.casefold(), current)
            if str(row.get("method") or "") in CARRIED_METHODS:
                carried.add(earlier.casefold())
            elif current:
                asked.add(earlier.casefold())
                renames[earlier.casefold()] = current  # a real mapping wins over a carried one
        return cls(renames=renames, carried=frozenset(carried - asked),
                   earlier_columns=_csv_columns(record.get("secondary_path")),
                   earlier_code=str(record.get("secondary_code") or ""),
                   merged_path=str(record.get("output_path") or ""))

    def is_missing_column(self, name: str, defined: frozenset[str]) -> bool:
        """An earlier-wave column the merged data does not have at all (neither
        mapped nor carried over): a glossary or banner line reading it breaks."""
        key = name.casefold()
        if key in self.renames or key in defined:
            return False
        if self.earlier_columns:
            return key in self.earlier_columns
        return bool(re.fullmatch(r"q\d+[a-z]?", key))  # without the earlier data: question-like names

    def is_dropped_question(self, name: str, defined: frozenset[str]) -> bool:
        """An earlier-wave data column not asked this wave (only carried over, or
        missing), so a question table reading it has nothing this wave. Names the
        glossary defines never are."""
        return name.casefold() in self.carried or self.is_missing_column(name, defined)


def _csv_columns(path) -> frozenset[str]:
    try:
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as handle:
            header = next(csv.reader(handle), [])
    except (OSError, TypeError):
        return frozenset()
    return frozenset(name.strip().casefold() for name in header if name.strip())


# --- renaming --------------------------------------------------------------

def _cased(new: str, old: str) -> str:
    if old.isupper():
        return new.upper()
    if old.islower():
        return new.lower()
    return new


def rename_expression(text: str, renames: dict[str, str]) -> str:
    """Swap every variable name in an expression for this wave's, in one pass.
    Only names outside parentheses are touched: inside them are codes (D, R, 1-2)."""
    out: list[str] = []
    depth = 0
    for match in TOKEN_RE.finditer(text):
        token = match.group(0)
        if token == "(":
            depth += 1
        elif token == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and not token.isdigit():
            new = renames.get(token.casefold())
            if new is not None:
                token = _cased(new, token)
        out.append(token)
    return "".join(out)


def expression_names(text: str) -> list[str]:
    """Variable names an expression reads (outside parentheses), in order."""
    if text.strip().upper().startswith("CALC"):
        return []
    names: list[str] = []
    depth = 0
    for match in TOKEN_RE.finditer(text):
        token = match.group(0)
        if token == "(":
            depth += 1
        elif token == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and re.match(r"[A-Za-z0-9_]+$", token) and not token.isdigit():
            if token.casefold() not in KEYWORDS:
                names.append(token)
    return names


def _rename_label_part(part: str, renames: dict[str, str]) -> str:
    match = LABEL_PART_RE.fullmatch(part)
    if not match:
        return part
    prefix, body = match.groups()
    new = renames.get(f"q{body}".casefold())
    if new is None or not re.fullmatch(r"[qQ]\w+", new):
        return part
    return f"{prefix}{new[1:]}"


def rename_label(label: str, renames: dict[str, str]) -> str:
    """'Q3/Q4' -> 'Q4/Q5', 'Q9/10' -> 'Q10/11' (each number by the mapping)."""
    return re.sub(r"Q?\w+", lambda m: _rename_label_part(m.group(0), renames), label)


def rename_title(title_line: str, renames: dict[str, str]) -> str:
    match = TITLE_LABEL_RE.match(title_line)
    if not match:
        return title_line
    return (title_line[: match.start("label")] + rename_label(match.group("label"), renames)
            + title_line[match.end("label"):])


# --- extending TIMESERIES lists to this wave --------------------------------

SERIES_LIST_RE = re.compile(r"(?P<head>TIMESERIES\s*\()(?P<spec>[^)]*)(?P<tail>\))", re.IGNORECASE)


def extend_series_list(spec: str, prior: int, current: int) -> str | None:
    """'8-11' -> '8-12', '8,9,10,11' -> '8,9,10,11,12', '2-4,8-11' -> '2-4,8-12' (prior
    11, current 12); None when the list does not end at the prior wave or names one
    wave only (a wave-specific line, e.g. that wave's weight)."""
    parts = spec.split(",")
    last = parts[-1]
    match = re.fullmatch(r"(\s*)(\d+)(\s*-\s*)(\d+)(\s*)", last)
    if match and int(match.group(4)) == prior:
        if current == prior + 1:
            parts[-1] = f"{match.group(1)}{match.group(2)}{match.group(3)}{current}{match.group(5)}"
        else:
            parts[-1] = f"{last.rstrip()},{current}{last[len(last.rstrip()):]}"
        return ",".join(parts)
    single = re.fullmatch(r"(\s*)(\d+)(\s*)", last)
    if single and int(single.group(2)) == prior and len(parts) > 1:
        gap = re.match(r"\s*", parts[-1]).group(0)  # keep "8, 9" spacing
        parts[-1] = f"{single.group(1)}{single.group(2)}"
        return ",".join(parts) + f",{gap}{current}{single.group(3)}"
    return None


def extend_line_waves(line: str, prior: int, current: int) -> str:
    """The line with each TIMESERIES list ending at the prior wave extended to the current."""
    def replace(match: re.Match[str]) -> str:
        extended = extend_series_list(match.group("spec"), prior, current)
        return match.group(0) if extended is None else f"{match.group('head')}{extended}{match.group('tail')}"

    return SERIES_LIST_RE.sub(replace, line)


# --- tables ----------------------------------------------------------------

@dataclass
class Table:
    text: str
    indent: str
    name: str
    number: int
    rest: str
    lines: list[str]  # with line endings
    trend: bool

    @property
    def title(self) -> str:
        return self.lines[2].strip() if len(self.lines) > 2 else ""

    @property
    def label(self) -> str:
        """The question in the title ("Q4", "Q3/Q4"), or ""."""
        match = TITLE_LABEL_RE.match(self.lines[2]) if len(self.lines) > 2 else None
        return match.group("label") if match else ""

    def names(self) -> list[str]:
        found: list[str] = []
        for line in self.lines[3:]:
            parts = line.rstrip("\r\n").split("^")
            if len(parts) >= 2:
                found.extend(expression_names(parts[1]))
        return found

    def describe(self) -> str:
        return f"{self.name}^{self.number} {self.title[:70]}"


def parse_table(chunk: str) -> Table | None:
    lines = split_lines(chunk, keepends=True)
    if not lines:
        return None
    match = TABLE_ID_RE.match(lines[0].rstrip("\r\n"))
    if not match:
        return None
    return Table(text=chunk, indent=match.group("indent"), name=match.group("name"),
                 number=int(match.group("number")), rest=match.group("rest"), lines=lines,
                 trend=_is_trend_table_chunk(chunk))


def split_sections(text: str) -> list[tuple[str, str]]:
    """[(header line or "" for text before the first section, body)], in order."""
    matches = list(SECTION_HEADER_RE.finditer(text))
    if not matches:
        return [("", text)]
    sections = [("", text[: matches[0].start()])] if matches[0].start() else []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections.append((match.group(0), text[match.end():end]))
    return sections


def _section_name(header: str) -> str:
    match = SECTION_HEADER_RE.match(header)
    return match.group(1) if match else ""


def _tables_of(body: str) -> tuple[str, list[Table]]:
    chunks = split_table_chunks(body)
    preamble = chunks[0] if chunks and parse_table(chunks[0]) is None else ""
    tables = [table for chunk in chunks if (table := parse_table(chunk)) is not None]
    return preamble, tables


def table_gen_tables(text: str) -> list[Table]:
    """Tables from Table Gen's TABLES.autogen.txt (``` fences and [TABLES] dropped)."""
    text = "\n".join(line for line in split_lines(text) if line.strip() != "```") + "\n"
    match = re.search(r"^\[TABLES\][ \t]*\r?\n", text, re.MULTILINE)
    body = text[match.end():] if match else text
    following = re.search(r"^\[[A-Z0-9_ ]+\][ \t]*$", body, re.MULTILINE)
    return _tables_of(body[: following.start()] if following else body)[1]


def glossary_defined(glossary: str) -> frozenset[str]:
    """Names the job's glossary makes (DECLARE, assign/compute targets), casefolded."""
    names: set[str] = set()
    for line in split_lines(glossary):
        stripped = line.strip()
        if stripped.upper().startswith("DECLARE"):
            for item in stripped[len("DECLARE"):].split(","):
                name = item.split(":")[0].strip()
                if name:
                    names.add(name.casefold())
        names.update(name.casefold() for name in GLOSSARY_DEFINED_RE.findall(line))
    return frozenset(names)


# --- the build -------------------------------------------------------------

@dataclass
class BuildResult:
    text: str
    matched: list[str] = field(default_factory=list)  # "new <- prior"
    new: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)  # prior tables kept beside their neighbour
    unmapped_lines: list[str] = field(default_factory=list)  # glossary/banner lines reading dropped questions
    renamed: int = 0  # distinct names swapped
    extended: list[str] = field(default_factory=list)  # glossary lines whose TIMESERIES list now has this wave
    not_extended: list[str] = field(default_factory=list)  # ...that would have, but read a column not asked
    weight_line: str = ""  # this wave's "if timeseries(N) assign WEIGHT = (1)", when added
    prior_question_tables: int = 0  # the prior job's question (non-trend) tables

    @property
    def warning(self) -> str:
        """Why the result needs a look before it is used, or ""."""
        if self.prior_question_tables and not self.matched:
            return ("None of the prior job's tables matched a Table Gen table: check that Job\\Table Gen "
                    "holds this job's TABLES file and that the prior job is the right one.")
        return ""

    def report(self) -> str:
        blocks = [
            ("WARNING", [self.warning] if self.warning else []),
            ("This wave's weight placeholder", [self.weight_line] if self.weight_line else []),
            (f"Tables from the prior job, adapted ({len(self.matched)})", self.matched),
            (f"New tables from Table Gen ({len(self.new)})", self.new),
            (f"Prior tables kept beside the table they followed ({len(self.kept)})", self.kept),
            (f"Prior tables dropped ({len(self.dropped)})", self.dropped),
            (f"Glossary/banner lines reading a column the merged data does not have ({len(self.unmapped_lines)})",
             self.unmapped_lines),
            (f"Glossary TIMESERIES lists extended to this wave ({len(self.extended)})", self.extended),
            (f"Glossary TIMESERIES lists not extended: they read a column not asked this wave "
             f"({len(self.not_extended)})", self.not_extended),
        ]
        return "\n\n".join(f"{title}:\n" + "\n".join(f"  {line}" for line in lines or ["(none)"])
                           for title, lines in blocks if lines or title != "WARNING") + "\n"


def _adapt(table: Table, renames: dict[str, str], newline: str, *, name: str | None = None,
           number: int | None = None) -> str:
    """The table with this wave's variables, question number in its title and (unless
    it is a trend table) name; rows' labels and options untouched."""
    lines = [line.replace("\r\n", "\n").rstrip("\n") for line in table.lines]
    if name is None:
        name = table.name if table.trend or not table.name.startswith("TQ") else "T" + rename_label(table.name[1:], renames)
    lines[0] = f"{table.indent}{name}^{table.number if number is None else number}{table.rest}"
    if len(lines) > 2 and not table.trend:
        lines[2] = rename_title(lines[2], renames)
    for index in range(3, len(lines)):
        parts = lines[index].split("^")
        if len(parts) >= 2:
            parts[1] = rename_expression(parts[1], renames)
            lines[index] = "^".join(parts)
    return newline.join(lines) + newline


def _keys(table: Table, renames: dict[str, str] | None) -> tuple[frozenset[str], str, str, str]:
    """(variable set, first variable, title question, table name), in this wave's names."""
    def cur(name: str) -> str:
        return (renames.get(name.casefold(), name) if renames is not None else name).casefold()

    names = table.names()
    label = table.label
    name = table.name
    if renames is not None:
        label = rename_label(label, renames)
        if name.startswith("TQ"):
            name = "T" + rename_label(name[1:], renames)
    return (frozenset(cur(n) for n in names), cur(names[0]) if names else "",
            re.sub(r"\s+", "", label).casefold(), name.casefold())


def build_job(prior_text: str, table_gen_text: str, mapping: JobMapping,
              waves: tuple[int, int] | None = None) -> BuildResult:
    """``waves`` = (prior wave, this wave): glossary TIMESERIES lists ending at the
    prior wave are extended to this one (see extend_series_list), unless the line
    reads a column not asked this wave."""
    prior_text, table_gen_text = clean_line_breaks(prior_text), clean_line_breaks(table_gen_text)
    newline = "\r\n" if "\r\n" in prior_text else "\n"
    renames = mapping.renames
    sections = split_sections(prior_text)
    glossary = next((body for header, body in sections if _section_name(header) == "GLOSSARY"), "")
    defined = glossary_defined(glossary)
    result = BuildResult(text="")
    result.renamed = sum(1 for old, new in renames.items() if old != new.casefold())

    def rename_lines(body: str, section: str) -> str:
        out = []
        for line in split_lines(body, keepends=True):
            content = line.rstrip("\r\n")
            ending = line[len(content):]
            if section == "BANNERS":
                if BANNER_CONTROL_RE.match(content) or "^" not in content or content.lstrip().startswith("*"):
                    out.append(line)
                    continue
                head, tail = content.split("^", 1)
                checked, new = head, rename_expression(head, renames) + "^" + tail
            else:
                checked, new = content, rename_expression(content, renames)
                if waves is not None and not content.lstrip().startswith("*"):
                    extended = extend_line_waves(new, *waves)
                    if extended != new:
                        not_asked = sorted({n for n in expression_names(content)
                                            if mapping.is_dropped_question(n, defined)}, key=str.casefold)
                        if not_asked:
                            result.not_extended.append(f"{new.strip()[:90]}  ({', '.join(not_asked)})")
                        else:
                            result.extended.append(extended.strip()[:110])
                            new = extended
            dropped = sorted({n for n in expression_names(checked) if mapping.is_missing_column(n, defined)},
                             key=str.casefold)
            if dropped and not content.lstrip().startswith("*"):
                result.unmapped_lines.append(f"[{section}] {content.strip()[:90]}  ({', '.join(dropped)})")
            out.append(new + ending)
        return "".join(out)

    pieces: list[str] = []
    for header, body in sections:
        section = _section_name(header)
        if section in ("GLOSSARY", "BANNERS"):
            body = rename_lines(body, section)
        if section == "GLOSSARY" and waves is not None:
            body, result.weight_line = add_current_weight(body, waves[1], newline)
        elif section == "TABLES":
            body = _build_tables(body, table_gen_text, mapping, defined, newline, result)
        pieces.append(header + body)
    result.text = "".join(pieces)
    return result


def add_current_weight(glossary: str, wave: int, newline: str) -> tuple[str, str]:
    """The glossary with "if timeseries(<wave>) assign WEIGHT = (1)" after its DECLARE
    lines (a weight of 1 for this wave until it is weighted), and the line added;
    unchanged, with "", when the glossary already assigns this wave's WEIGHT."""
    existing = re.compile(rf"^\s*if\s+timeseries\s*\(\s*{wave}\s*\)\s+assign\s+WEIGHT\s*=", re.IGNORECASE)
    lines = split_lines(glossary, keepends=True)
    if any(existing.match(line) for line in lines):
        return glossary, ""
    declares = [index for index, line in enumerate(lines) if line.lstrip().upper().startswith("DECLARE")]
    # The first run of DECLARE lines; one further down (a later section's) is not the block.
    declares = [index for offset, index in enumerate(declares) if index == declares[0] + offset]
    indent = re.match(r"[ \t]*", lines[declares[-1]]).group(0) if declares else " "
    added = f"{indent}if timeseries({wave}) assign WEIGHT = (1)"
    position = declares[-1] + 1 if declares else 0
    if position and not lines[position - 1].endswith(("\n", "\r")):
        lines[position - 1] += newline
    insert = [f"{indent}{newline}", added + newline] if declares else [added + newline]
    lines[position:position] = insert
    return "".join(lines), added.strip()


def _build_tables(body: str, table_gen_text: str, mapping: JobMapping, defined: frozenset[str],
                  newline: str, result: BuildResult) -> str:
    renames = mapping.renames
    preamble, prior = _tables_of(body)
    new_tables = table_gen_tables(table_gen_text)
    if not new_tables:
        raise ValueError("Table Gen's TABLES file has no tables.")
    result.prior_question_tables = sum(1 for table in prior if not table.trend)

    droppable = {
        id(table) for table in prior
        if not table.trend and any(mapping.is_dropped_question(n, defined) for n in table.names())
    }
    prior_keys = {id(table): _keys(table, renames) for table in prior}
    used: set[int] = set()
    match_of: dict[int, Table] = {}  # Table Gen table -> prior table

    def find(new_key, position: int, allow_droppable: bool) -> Table | None:
        for table in prior:
            if id(table) in used or table.trend or (id(table) in droppable and not allow_droppable):
                continue
            value = prior_keys[id(table)][position]
            if value and value == new_key:
                return table
        return None

    for new in new_tables:
        keys = _keys(new, None)
        hit = None
        if keys[0]:
            hit = find(keys[0], 0, allow_droppable=False)
        for position in (3, 2, 1):  # table name, title's question, first variable
            if hit is None and keys[position]:
                hit = find(keys[position], position, allow_droppable=False)
        if hit is not None:
            used.add(id(hit))
            match_of[id(new)] = hit

    # Prior tables with no match: dropped, or kept right after the table they followed.
    followers: dict[int | None, list[Table]] = {}
    anchor: int | None = None
    for table in prior:
        if id(table) in used:
            anchor = id(table)
        elif id(table) in droppable:
            names = sorted({n for n in table.names() if mapping.is_dropped_question(n, defined)}, key=str.casefold)
            result.dropped.append(f"{table.describe()}  (reads {', '.join(names)}, not mapped this wave)")
        else:
            followers.setdefault(anchor, []).append(table)

    taken = {table.number for table in prior if id(table) in used} | {
        table.number for tables in followers.values() for table in tables}

    out: list[str] = [preamble]

    def emit_followers(key: int | None) -> None:
        for table in followers.get(key, []):
            out.append(_adapt(table, renames, newline))
            result.kept.append(table.describe())

    emit_followers(None)
    for new in new_tables:
        prior_table = match_of.get(id(new))
        if prior_table is not None:
            out.append(_adapt(prior_table, renames, newline, name=new.name))
            result.matched.append(f"{new.name}^{prior_table.number} {new.title[:60]}  <- prior "
                                  f"{prior_table.name}^{prior_table.number}")
            emit_followers(id(prior_table))
            continue
        number = new.number
        while number in taken:
            number += 1
        taken.add(number)
        lines = [line.rstrip("\r\n") for line in new.lines]
        lines[0] = f"{new.indent}{new.name}^{number}{new.rest}"
        out.append(newline.join(lines) + newline)
        moved = "" if number == new.number else f" (Table Gen's {new.number} was taken)"
        result.new.append(f"{new.name}^{number} {new.title[:60]}{moved}")
    return "".join(out)
