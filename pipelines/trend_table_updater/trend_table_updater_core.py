from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re


# Glossary table IDs are not limited to TQ/TTREND (for example, Party ID
# trends can use TTT).  Split at every table record, then use its title to
# decide whether it is a trend table.  This also prevents an intervening
# non-trend record such as TXX from being absorbed by the preceding table.
TABLE_HEADER_PATTERN = r"[ \t]*T[^\r\n^]*\^\d+[ \t]*(?:\r?$)"
TABLE_HEADER_RE = re.compile(
    rf"^{TABLE_HEADER_PATTERN}",
    re.MULTILINE | re.IGNORECASE,
)
TABLE_START_RE = re.compile(
    rf"(?=^{TABLE_HEADER_PATTERN})",
    re.MULTILINE | re.IGNORECASE,
)
WAVE_RE = re.compile(
    # Wave labels vary between month/year ("AUG 2026") and compact field
    # dates ("SEP 15-17" or "OCT 1").  The following caret distinguishes a
    # wave header from its response rows, whose TIMESERIES expression is
    # followed by an AND clause.
    r"^(?P<indent>\s*)(?P<label>[^\^\r\n]*\S)"
    r"\^TIMESERIES\s*\((?P<series>\d+)\)(?P<tail>\^.*)$",
    re.IGNORECASE,
)
FILTERED_WAVE_RE = re.compile(
    # Some trend tables contain a second wave sequence under a banner such as
    # AMONG VOTERS.  Its wave header carries the base condition after the
    # TIMESERIES expression and therefore is intentionally not a WAVE_RE row.
    r"^(?P<indent>\s*)(?P<label>[^\^\r\n]*\S)"
    r"\^TIMESERIES\s*\((?P<series>\d+)\)"
    r"(?P<filter>\s+AND\s+[^\^\r\n]+)(?P<tail>\^[^\r\n]*DV)$",
    re.IGNORECASE,
)
POSITION_RE = re.compile(r"\^(?P<position>\d+)(?P<tail>,[^\r\n]*)$")
CALC_RE = re.compile(r"(\^CALC\s+)V\d+(\s*-\s*)V\d+", re.IGNORECASE)
ARCHIVE_TITLE_RE = re.compile(r"Trend Table\s*-\s*\[\d{4}\]", re.IGNORECASE)


@dataclass(frozen=True)
class TrendUpdateResult:
    text: str
    updated_tables: int
    skipped_tables: int
    messages: tuple[str, ...]
    prior_series: int
    new_series: int
    new_label: str


# Characters str.splitlines() treats as line breaks besides \r and \n. Job and Table Gen
# text only uses \r\n / \n, so these come from garbled or pasted text (Word's soft line
# break is U+2028) and would cut a table's line in two. The visible-gap ones become a
# space; the control characters are dropped.
ODD_BREAKS_RE = re.compile("[\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")
_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z")


def clean_line_breaks(text: str) -> str:
    """Text without the rare line-break characters (see ODD_BREAKS_RE)."""
    return ODD_BREAKS_RE.sub(lambda match: " " if match.group(0) in "\x85\u2028\u2029" else "", text)


def split_lines(text: str, keepends: bool = False) -> list[str]:
    """Lines split at \\r\\n, \\r or \\n only (str.splitlines() also splits at \\x85,
    U+2028 and other rare characters)."""
    lines = _LINE_RE.findall(text)
    return lines if keepends else [line.rstrip("\r\n") for line in lines]


def read_glossary_text(path: Path | str) -> tuple[str, str]:
    """A job, glossary or Table Gen file's text and encoding, with rare line-break
    characters cleaned out (clean_line_breaks)."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return clean_line_breaks(raw.decode("utf-8-sig")), "utf-8-sig"
    for encoding in ("utf-8", "cp1252"):
        try:
            return clean_line_breaks(raw.decode(encoding)), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Could not decode glossary text: {path}")


def write_glossary_text(path: Path | str, text: str, encoding: str = "utf-8-sig") -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding=encoding, newline="") as handle:
        handle.write(text)


def split_table_chunks(text: str) -> list[str]:
    return TABLE_START_RE.split(text)


TITLE_LINE_INDEX = 2  # a table is its ID line, its banner/options line, then its title
TREND_TITLE_PREFIX = "trend table -"


def _title_line(lines: list[str]) -> str:
    return lines[TITLE_LINE_INDEX].strip() if len(lines) > TITLE_LINE_INDEX else ""


def _table_title(lines: list[str]) -> str:
    return _title_line(lines) or (lines[0].strip() if lines else "Unknown trend table")


def _is_trend_table_chunk(chunk: str) -> bool:
    """Only a table whose title (its name) starts with "Trend Table - " is a trend table;
    the words elsewhere in a table never make it one."""
    if not TABLE_HEADER_RE.match(chunk):
        return False
    return _title_line(split_lines(chunk)).casefold().startswith(TREND_TITLE_PREFIX)


def _wave_rows(lines: list[str]) -> list[tuple[int, re.Match[str]]]:
    rows: list[tuple[int, re.Match[str]]] = []
    for index, line in enumerate(lines):
        match = WAVE_RE.match(line.rstrip("\r\n"))
        if match:
            rows.append((index, match))
    return rows


def infer_prior_series(text: str, skip_bracketed_year_titles: bool = True) -> int:
    latest_series: list[int] = []
    for chunk in split_table_chunks(text):
        if not _is_trend_table_chunk(chunk):
            continue
        lines = split_lines(chunk, keepends=True)
        title = _table_title(lines)
        if skip_bracketed_year_titles and ARCHIVE_TITLE_RE.search(title):
            continue
        waves = _wave_rows(lines)
        if waves:
            latest_series.append(int(waves[-1][1].group("series")))
    if not latest_series:
        raise ValueError("No trend-table timeseries headers were found.")
    counts = Counter(latest_series)
    return max(counts, key=lambda value: (counts[value], value))


def _response_label(line: str) -> str:
    return line.split("^", 1)[0].strip().casefold()


def _match_net_label(net_label: str, response_labels: set[str]) -> str | None:
    if net_label in response_labels:
        return net_label
    aliases = {
        alias.strip()
        for alias in re.split(r"\s*/\s*", net_label)
        if alias.strip() in response_labels
    }
    return next(iter(aliases)) if len(aliases) == 1 else None


def _replace_position(line: str, new_start: int) -> str:
    ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
    content = line[: -len(ending)] if ending else line
    match = POSITION_RE.search(content)
    if not match:
        raise ValueError(f"No vertical position found: {content.strip()}")
    updated = POSITION_RE.sub(
        lambda found: f"^{new_start}{found.group('tail')}",
        content,
    )
    return updated + ending


def _extend_series_selector(
    line: str,
    *,
    prior_series: int,
    new_series: int,
) -> str:
    """Extend an aggregate TIMESERIES selector while retaining compact ranges."""
    selector_re = re.compile(r"(TIMESERIES\s*\()([^)]*)(\))", re.IGNORECASE)

    def replace(match: re.Match[str]) -> str:
        parts = [part.strip() for part in match.group(2).split(",")]
        if not parts:
            return match.group(0)
        last = parts[-1]
        range_match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", last)
        if range_match and int(range_match.group(2)) == prior_series:
            start = int(range_match.group(1))
            parts[-1] = f"{start}-{new_series}" if new_series == prior_series + 1 else f"{start}-{prior_series},{new_series}"
        elif last.isdigit() and int(last) == prior_series:
            parts[-1] = f"{prior_series}-{new_series}" if new_series == prior_series + 1 else f"{prior_series},{new_series}"
        else:
            return match.group(0)
        return f"{match.group(1)}{','.join(parts)}{match.group(3)}"

    return selector_re.sub(replace, line)


def _is_separator(line: str) -> bool:
    return line.strip().upper() == "^ ^NS,DV"


DIVIDER_RE = re.compile(r"^(?P<lead>\s*\^\s*\^)(?P<options>[^\r\n^]*?)(?P<end>\r?\n?)$")


def _plain_divider(line: str) -> str:
    """A divider row without HR (hidden): ' ^ ^HR,NS,DV' -> ' ^ ^NS,DV'. Others unchanged."""
    match = DIVIDER_RE.match(line)
    if not match:
        return line
    options = [option for option in match.group("options").split(",") if option.strip().upper() != "HR"]
    return f"{match.group('lead')}{','.join(options)}{match.group('end')}"


def _plain_dividers_before(text: str, series: int) -> str:
    """The divider right above each header of wave ``series`` made plain: the row
    between the prior wave and the new one is a visible ' ^ ^NS,DV', while the
    table's last divider (before NET CHANGE, copied with the new wave) keeps its HR."""
    lines = split_lines(text, keepends=True)
    for index, line in enumerate(lines):
        content = line.rstrip("\r\n")
        match = WAVE_RE.match(content) or FILTERED_WAVE_RE.match(content)
        if match and int(match.group("series")) == series and index and DIVIDER_RE.match(lines[index - 1]):
            lines[index - 1] = _plain_divider(lines[index - 1])
    return "".join(lines)


def _body_end_after_separator(lines: list[str], start: int, limit: int) -> int:
    for index in range(start, limit):
        if _is_separator(lines[index]):
            return index + 1
    return limit


def _append_filtered_waves(
    table: str,
    *,
    prior_series: int,
    new_series: int,
    new_label: str,
) -> tuple[str, int]:
    lines = split_lines(table, keepends=True)
    candidates: list[tuple[int, re.Match[str]]] = []
    for index, line in enumerate(lines):
        match = FILTERED_WAVE_RE.match(line.rstrip("\r\n"))
        if match and int(match.group("series")) == prior_series:
            candidates.append((index, match))

    added_rows = 0
    for header_index, header_match in reversed(candidates):
        body_end = _body_end_after_separator(lines, header_index + 1, len(lines))
        body = lines[header_index + 1 : body_end]
        response_indices = [
            index
            for index, line in enumerate(body)
            if re.search(rf"TIMESERIES\s*\({prior_series}\)", line, re.IGNORECASE)
            and POSITION_RE.search(line.rstrip("\r\n"))
        ]
        if not response_indices:
            continue
        positions = [
            int(POSITION_RE.search(body[index].rstrip("\r\n")).group("position"))
            for index in response_indices
        ]
        if len(set(positions)) != 1:
            raise ValueError(
                "Filtered wave has inconsistent vertical positions: "
                f"{header_match.group('label')}: {positions}"
            )

        new_start = positions[0] + max(response_indices) + 3
        newline = "\r\n" if lines[header_index].endswith("\r\n") else "\n"
        new_header = (
            f"{header_match.group('indent')}{new_label}^TIMESERIES ({new_series})"
            f"{header_match.group('filter')}{header_match.group('tail')}{newline}"
        )
        series_re = re.compile(
            rf"(TIMESERIES\s*\(){prior_series}(\))",
            re.IGNORECASE,
        )
        new_body: list[str] = []
        for line in body:
            cloned = series_re.sub(rf"\g<1>{new_series}\2", line)
            if POSITION_RE.search(cloned.rstrip("\r\n")) and re.search(
                rf"TIMESERIES\s*\({new_series}\)", cloned, re.IGNORECASE
            ):
                cloned = _replace_position(cloned, new_start)
            new_body.append(cloned)
        separator = (
            next(
                (line for line in reversed(lines[:header_index]) if _is_separator(line)),
                f"{header_match.group('indent')} ^ ^NS,DV{newline}",
            )
        )
        bridge = [] if body and _is_separator(body[-1]) else [separator]
        if body_end > 0 and not lines[body_end - 1].endswith(("\r", "\n")):
            lines[body_end - 1] += newline
        lines[body_end:body_end] = bridge + [new_header] + new_body
        added_rows += len(response_indices)
    return "".join(lines), added_rows


def _update_table(
    table: str,
    *,
    prior_series: int,
    new_series: int,
    new_label: str,
    skip_bracketed_year_titles: bool,
) -> tuple[str, bool, str]:
    updated, changed, message = _add_wave(
        table, prior_series=prior_series, new_series=new_series, new_label=new_label,
        skip_bracketed_year_titles=skip_bracketed_year_titles,
    )
    return (_plain_dividers_before(updated, new_series) if changed else updated), changed, message


def _add_wave(
    table: str,
    *,
    prior_series: int,
    new_series: int,
    new_label: str,
    skip_bracketed_year_titles: bool,
) -> tuple[str, bool, str]:
    lines = split_lines(table, keepends=True)
    title = _table_title(lines)
    if skip_bracketed_year_titles and ARCHIVE_TITLE_RE.search(title):
        return table, False, f"Skipped archive: {title}"

    waves = _wave_rows(lines)
    if not waves:
        filtered_update, filtered_rows = _append_filtered_waves(
            table,
            prior_series=prior_series,
            new_series=new_series,
            new_label=new_label,
        )
        if filtered_rows:
            return (
                filtered_update,
                True,
                f"Updated {filtered_rows} filtered row(s) only: {title}",
            )
        return table, False, f"Skipped; no timeseries headers: {title}"
    wave_index, wave_match = waves[-1]
    last_series = int(wave_match.group("series"))
    if last_series != prior_series:
        filtered_update, filtered_rows = _append_filtered_waves(
            table,
            prior_series=prior_series,
            new_series=new_series,
            new_label=new_label,
        )
        if filtered_rows:
            return (
                filtered_update,
                True,
                f"Updated {filtered_rows} filtered row(s) only: {title}",
            )
        return table, False, f"Skipped; latest timeseries is {last_series}: {title}"

    net_index = next(
        (
            index
            for index in range(wave_index + 1, len(lines))
            if lines[index].strip().startswith("NET CHANGE^")
        ),
        None,
    )
    body_end = (
        net_index
        if net_index is not None
        else _body_end_after_separator(lines, wave_index + 1, len(lines))
    )
    latest_body = lines[wave_index + 1 : body_end]
    response_indices = [
        index
        for index, line in enumerate(latest_body)
        if re.search(rf"TIMESERIES\s*\({prior_series}\)", line, re.IGNORECASE)
    ]
    if not response_indices:
        raise ValueError(f"No response rows found in the latest wave of {title}")

    positions: list[int] = []
    for index in response_indices:
        match = POSITION_RE.search(latest_body[index].rstrip("\r\n"))
        if not match:
            raise ValueError(f"No vertical position found in {title}: {latest_body[index].strip()}")
        positions.append(int(match.group("position")))
    if len(set(positions)) != 1:
        raise ValueError(f"Latest wave has inconsistent vertical positions in {title}: {positions}")

    old_start = positions[0]
    # Vertical positions include blank/divider rows between responses, but
    # hidden HR rows after the responses do not consume a position.  The last
    # response's body offset captures the former without counting the latter.
    new_start = old_start + max(response_indices) + 3
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    new_header = (
        f"{wave_match.group('indent')}{new_label}^TIMESERIES ({new_series})"
        f"{wave_match.group('tail')}{newline}"
    )

    new_body: list[str] = []
    new_series_re = re.compile(
        rf"(TIMESERIES\s*\(){prior_series}(\))",
        re.IGNORECASE,
    )
    for line in latest_body:
        cloned = new_series_re.sub(rf"\g<1>{new_series}\2", line)
        if re.search(rf"TIMESERIES\s*\({new_series}\)", cloned, re.IGNORECASE):
            cloned = _replace_position(cloned, new_start)
        new_body.append(cloned)

    latest_rows = [latest_body[index] for index in response_indices]
    labels = [_response_label(line) for line in latest_rows]
    if len(set(labels)) != len(labels):
        raise ValueError(f"Latest wave has duplicate response labels in {title}")
    label_positions = {
        label: (
            new_start + response_index + 1,
            old_start + response_index + 1,
        )
        for label, response_index in zip(labels, response_indices)
    }

    # Specialized trend tables can scope TOTAL ANSWERING to a compact series
    # list, e.g. TIMESERIES (2-4,8-10).  Carry that selector through the new
    # wave as well.
    for index in range(waves[0][0]):
        lines[index] = _extend_series_selector(
            lines[index],
            prior_series=prior_series,
            new_series=new_series,
        )

    if net_index is None:
        separator = next(
            (
                line
                for line in reversed(lines[:wave_index])
                if line.strip().upper() == "^ ^NS,DV"
            ),
            f"{wave_match.group('indent')} ^ ^NS,DV{newline}",
        )
        prefix = list(lines[:body_end])
        if prefix and not prefix[-1].endswith(("\r", "\n")):
            prefix[-1] += newline
        bridge = [] if latest_body and latest_body[-1].strip().upper() == "^ ^NS,DV" else [separator]
        updated = "".join(prefix + bridge + [new_header] + new_body + lines[body_end:])
        updated, filtered_rows = _append_filtered_waves(
            updated,
            prior_series=prior_series,
            new_series=new_series,
            new_label=new_label,
        )
        return (
            updated,
            True,
            f"Updated {len(response_indices) + filtered_rows} row(s) without NET rows: {title}",
        )

    net_lines = list(lines[net_index:])
    changed_nets = 0
    for index, line in enumerate(net_lines[1:], start=1):
        if "^CALC" not in line.upper():
            continue
        net_label = _response_label(line)
        label = _match_net_label(net_label, set(label_positions))
        if label is None:
            raise ValueError(f"NET row does not match a response in {title}: {line.strip()}")
        new_v, old_v = label_positions[label]
        updated, count = CALC_RE.subn(
            lambda found: f"{found.group(1)}V{new_v}{found.group(2)}V{old_v}",
            line,
            count=1,
        )
        if count != 1:
            raise ValueError(f"Could not rewrite NET formula in {title}: {line.strip()}")
        net_lines[index] = updated
        changed_nets += 1

    if changed_nets == 0:
        raise ValueError(f"No NET formulas found in {title}")

    updated = "".join(lines[:net_index] + [new_header] + new_body + net_lines)
    return (
        updated,
        True,
        f"Updated {len(response_indices)} row(s) and {changed_nets} NET(s): {title}",
    )


def update_trend_tables(
    text: str,
    *,
    prior_series: int | None,
    new_series: int,
    new_label: str,
    skip_bracketed_year_titles: bool = True,
) -> TrendUpdateResult:
    text = clean_line_breaks(text)  # e.g. glossary text pasted into the window
    label = re.sub(r"\s+", " ", str(new_label)).strip().upper()
    if not label:
        raise ValueError("Enter a new wave label.")
    if new_series < 1:
        raise ValueError("New timeseries must be at least 1.")
    effective_prior = (
        infer_prior_series(text, skip_bracketed_year_titles)
        if prior_series is None
        else prior_series
    )
    if effective_prior < 1:
        raise ValueError("Prior timeseries must be at least 1.")
    if new_series == effective_prior:
        raise ValueError("New timeseries must differ from the prior timeseries.")

    output: list[str] = []
    messages: list[str] = []
    updated_count = 0
    skipped_count = 0
    for chunk in split_table_chunks(text):
        if not _is_trend_table_chunk(chunk):
            output.append(chunk)
            continue
        updated, changed, message = _update_table(
            chunk,
            prior_series=effective_prior,
            new_series=new_series,
            new_label=label,
            skip_bracketed_year_titles=skip_bracketed_year_titles,
        )
        output.append(updated)
        messages.append(message)
        if changed:
            updated_count += 1
        else:
            skipped_count += 1

    if updated_count == 0:
        raise ValueError(f"No tables ended at TIMESERIES ({effective_prior}).")
    return TrendUpdateResult(
        text="".join(output),
        updated_tables=updated_count,
        skipped_tables=skipped_count,
        messages=tuple(messages),
        prior_series=effective_prior,
        new_series=new_series,
        new_label=label,
    )


# --- WinCross job files (Job\NPA####.job) -----------------------------------
# A job file is INI-like ([GLOSSARY], [TABLES], [BANNERS], ...). Only tables in
# [TABLES] whose title starts with "Trend Table - " are read or changed; every
# other byte of the job is written back as it was.

SECTION_RE = re.compile(r"^\[[A-Z0-9_ ]+\][ \t]*\r?$", re.MULTILINE)
# A variable name before its "(codes)": Q109, q6c, 3787_Q18A (may start with a digit, never all digits).
VARIABLE_RE = re.compile(r"\b(\w*[A-Za-z_]\w*)\s*\(")
FILTERED_HEADER_RE = re.compile(
    r"^\s*[^\^\r\n]*\S\^TIMESERIES\s*\((?P<series>\d+)\)\s+AND\s+[^\^\r\n]+\^[^\r\n]*DV\s*$", re.IGNORECASE,
)


def tables_section(text: str) -> tuple[int, int]:
    """(start, end) of the [TABLES] section's body in a job file."""
    match = re.search(r"^\[TABLES\][ \t]*\r?\n", text, re.MULTILINE)
    if match is None:
        raise ValueError("No [TABLES] section in this job file.")
    following = SECTION_RE.search(text, match.end())
    return match.end(), following.start() if following else len(text)


def _wave_headers(lines: list[str]) -> list[tuple[int, int]]:
    """(line index, series) of every wave header: plain and filtered (… AND Q109 (1-3))."""
    headers = []
    for index, line in enumerate(lines):
        content = line.rstrip("\r\n")
        match = WAVE_RE.match(content) or FILTERED_HEADER_RE.match(content)
        if match:
            headers.append((index, int(match.group("series"))))
    return headers


def table_latest_series(chunk: str) -> int | None:
    headers = _wave_headers(split_lines(chunk, keepends=True))
    return max(series for _index, series in headers) if headers else None


def latest_wave_variables(chunk: str) -> set[str]:
    """Data variables the table's latest wave rows read (Q109, 3787_Q18A, ...), TIMESERIES aside."""
    lines = split_lines(chunk, keepends=True)
    headers = _wave_headers(lines)
    if not headers:
        return set()
    latest = max(series for _index, series in headers)
    names: set[str] = set()
    series_re = re.compile(rf"TIMESERIES\s*\(\s*{latest}\s*\)", re.IGNORECASE)
    for line in lines:
        parts = line.split("^")
        if len(parts) < 3 or not series_re.search(parts[1]):
            continue
        names.update(name for name in VARIABLE_RE.findall(parts[1]) if name.casefold() != "timeseries")
    return names


@dataclass(frozen=True)
class JobTrendResult:
    text: str
    new_series: int
    new_label: str
    prior_series: int
    updated: tuple[str, ...]  # one line per table changed
    skipped: tuple[str, ...]  # one line per trend table left as it was

    @property
    def changed(self) -> bool:
        return bool(self.updated)


def job_trend_series(text: str, skip_bracketed_year_titles: bool = True) -> int | None:
    """The newest wave any of the job's trend tables reaches (archive tables aside),
    or None without trend tables. Tables for questions not asked every wave end
    earlier, so the newest wave, not the commonest, is the job's current one."""
    start, end = tables_section(text)
    latest = []
    for chunk in split_table_chunks(text[start:end]):
        if not _is_trend_table_chunk(chunk):
            continue
        if skip_bracketed_year_titles and ARCHIVE_TITLE_RE.search(_table_title(split_lines(chunk))):
            continue
        series = table_latest_series(chunk)
        if series is not None:
            latest.append(series)
    return max(latest) if latest else None


def _job_prior(text: str, new_series: int, skip_bracketed_year_titles: bool) -> int:
    prior = job_trend_series(text, skip_bracketed_year_titles)
    if prior is None:
        raise ValueError('No "Trend Table - " tables with waves in the job\'s [TABLES].')
    if new_series < prior:
        raise ValueError(
            f"The data's newest wave is {new_series}, but the job's trend tables already reach wave {prior}. "
            "Check the merged data is this job's."
        )
    return prior


@dataclass(frozen=True)
class OlderTable:
    """A trend table ending before the job's latest wave (a question not asked every
    wave): whether to add the new wave is the user's choice, suggested from evidence."""

    title: str
    last_series: int
    variables: tuple[str, ...]
    suggested: bool
    evidence: tuple[str, ...]  # one line per variable


def older_trend_tables(
    text: str, *, new_series: int, evidence, skip_bracketed_year_titles: bool = True,
) -> list[OlderTable]:
    """The job's trend tables that end before its latest wave. ``evidence(variable)``
    returns (asked this wave: True / False / None for can't tell, a note); a table
    is suggested when every variable its latest wave reads was asked."""
    prior = _job_prior(text, new_series, skip_bracketed_year_titles)
    start, end = tables_section(text)
    tables: list[OlderTable] = []
    for chunk in split_table_chunks(text[start:end]):
        if not _is_trend_table_chunk(chunk):
            continue
        title = _table_title(split_lines(chunk))
        last = table_latest_series(chunk)
        if (skip_bracketed_year_titles and ARCHIVE_TITLE_RE.search(title)) or last is None or last >= prior:
            continue
        variables = tuple(sorted(latest_wave_variables(chunk), key=str.casefold))
        verdicts = [evidence(name) for name in variables]
        tables.append(OlderTable(
            title=title, last_series=last, variables=variables,
            suggested=bool(verdicts) and all(asked is True for asked, _note in verdicts),
            evidence=tuple(note for _asked, note in verdicts) or ("no variables found in its rows",),
        ))
    return tables


def update_job_trend_tables(
    text: str,
    *,
    new_series: int,
    new_label: str,
    add_older=(),
    skip_bracketed_year_titles: bool = True,
) -> JobTrendResult:
    """Add wave ``new_series`` to each "Trend Table - " table in the job's [TABLES].

    A table ending at the newest wave any trend table reaches gets the new wave. One
    ending earlier (a question not asked every wave) gets it, after its own last
    wave, only when its title is in ``add_older`` (the user's choice; see
    older_trend_tables). A table that already has the wave is left alone, so
    running again changes nothing."""
    text = clean_line_breaks(text)
    label = re.sub(r"\s+", " ", str(new_label)).strip().upper()
    if not label:
        raise ValueError("Enter a label for the new wave.")
    start, end = tables_section(text)
    section = text[start:end]
    prior = _job_prior(text, new_series, skip_bracketed_year_titles)
    chosen = set(add_older)
    output: list[str] = []
    updated: list[str] = []
    skipped: list[str] = []
    for chunk in split_table_chunks(section):
        if not _is_trend_table_chunk(chunk):
            output.append(chunk)
            continue
        title = _table_title(split_lines(chunk))
        last = table_latest_series(chunk)
        if skip_bracketed_year_titles and ARCHIVE_TITLE_RE.search(title):
            reason = "archive table"
        elif last is None:
            reason = "no waves found"
        elif last >= new_series:
            reason = f"already has wave {last}"
        elif last == prior or title in chosen:
            reason = ""
        else:
            reason = f"ends at wave {last}; not chosen"
        if reason:
            output.append(chunk)
            skipped.append(f"{title} ({reason})")
            continue
        changed, did_change, message = _update_table(
            chunk, prior_series=last, new_series=new_series, new_label=label,
            skip_bracketed_year_titles=skip_bracketed_year_titles,
        )
        output.append(changed)
        if did_change:
            updated.append(message if last == prior else f"{message} (added after wave {last})")
        else:
            skipped.append(f"{title} ({message})")
    return JobTrendResult(
        text=text[:start] + "".join(output) + text[end:],
        new_series=new_series, new_label=label, prior_series=prior,
        updated=tuple(updated), skipped=tuple(skipped),
    )


@dataclass(frozen=True)
class WaveData:
    """What a merged (timeseries) data file holds: its newest wave, and per wave
    the columns with at least one answer."""

    newest_series: int
    columns: frozenset[str]  # casefolded
    answered: dict[int, frozenset[str]]

    def asked(self, series: int):
        """A function: were all these variables answered in ``series``? (None: not data columns)"""
        answered = self.answered.get(series, frozenset())

        def check(variables: set[str]) -> bool | None:
            names = {name.casefold() for name in variables}
            if not names or not names <= self.columns:
                return None  # not columns of the data (e.g. defined in WinCross): can't tell
            return names <= answered

        return check


def read_wave_data(path: Path | str) -> WaveData:
    import csv

    raw = Path(path).read_bytes()
    try:
        raw_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Survey exports mix encodings; only blank vs. answered matters here,
        # and Latin-1 decodes every byte.
        raw_text = raw.decode("latin-1")
    # A CSV stream, not text split into lines: a quoted verbatim may hold a line break,
    # and str.splitlines() also breaks at rare characters (\x85, U+2028) that garbled
    # or pasted text carries, which cut a respondent's row in two.
    import io

    reader = csv.reader(io.StringIO(raw_text, newline=""))
    header = next(reader, None)
    if not header:
        raise ValueError(f"{Path(path).name} is empty.")
    names = [name.strip().casefold() for name in header]
    if "timeseries" not in names:
        raise ValueError(f"{Path(path).name} has no timeseries column; merge this wave's data first.")
    ts_index = names.index("timeseries")
    answered: dict[int, set[str]] = {}
    for row in reader:
        if len(row) <= ts_index:
            continue
        try:
            series = int(float(row[ts_index]))
        except ValueError:
            continue
        seen = answered.setdefault(series, set())
        for name, value in zip(names, row):
            if value.strip():
                seen.add(name)
    if not answered:
        raise ValueError(f"{Path(path).name} has no timeseries values.")
    return WaveData(
        newest_series=max(answered), columns=frozenset(names),
        answered={series: frozenset(seen) for series, seen in answered.items()},
    )


# Merge mappings that only carry an earlier wave's column on, with no column of
# this wave behind them (the Table Merger's derived methods, join aside).
CARRIED_METHODS = frozenset({"timeseries_extra", "timeseries_system", "secondary_extra"})


@dataclass(frozen=True)
class MergeMapping:
    """A trend merge's record (Data\\Merge\\merge_runs\\merge_*.json). The merged
    data keeps this wave's (the primary's) column names, so a trend column is
    looked up by primary_col; secondary_col is the earlier waves' name for it."""

    by_trend_column: dict[str, tuple[str, str, bool]]  # casefolded -> (earlier waves' column, method, confirmed)

    @classmethod
    def read(cls, path: Path | str) -> "MergeMapping":
        import json

        record = json.loads(Path(path).read_text(encoding="utf-8"))
        mapped: dict[str, tuple[str, str, bool]] = {}
        for row in record.get("column_mappings") or []:
            trend_column = str(row.get("primary_col") or "").strip()
            if trend_column:
                mapped[trend_column.casefold()] = (
                    str(row.get("secondary_col") or "").strip(),
                    str(row.get("method") or "").strip(),
                    bool(row.get("manual_confirmed")),
                )
        return cls(mapped)

    def evidence(self, variable: str) -> tuple[bool, str] | None:
        """(asked this wave, note), or None when the variable is not a mapped column."""
        hit = self.by_trend_column.get(variable.casefold())
        if hit is None:
            return None
        earlier, method, confirmed = hit
        if method in CARRIED_METHODS:
            return False, f"{variable}: carried over in the merge, not asked this wave"
        how = "confirmed" if confirmed else method.replace("_", " ") or "mapped"
        origin = f", earlier waves' {earlier}" if earlier and earlier.casefold() != variable.casefold() else ""
        return True, f"{variable}: mapped this wave ({how}{origin})"


def wave_evidence(mapping: MergeMapping | None, wave_data: WaveData | None, series: int):
    """``evidence`` for older_trend_tables: the merge mapping first; a variable it
    does not list is checked in the merged data (answered in ``series``)."""
    asked = wave_data.asked(series) if wave_data is not None else None

    def check(variable: str) -> tuple[bool | None, str]:
        found = mapping.evidence(variable) if mapping is not None else None
        if found is not None:
            return found
        verdict = asked({variable}) if asked is not None else None
        if verdict is None:
            return None, f"{variable}: not in the merge mapping or the data (can't tell)"
        if verdict:
            return True, f"{variable}: answered in this wave's data (not in the merge mapping)"
        return False, f"{variable}: no answers in this wave's data"

    return check


GLOSSARY_TARGET_RE = re.compile(r"\b(?:assign|compute)\s+([A-Za-z0-9_]+)\s*=", re.IGNORECASE)
GLOSSARY_SERIES_RE = re.compile(r"TIMESERIES\s*\(([^)]*)\)", re.IGNORECASE)
NAME_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[()]|[^A-Za-z0-9_()]+")
NOT_VARIABLES = frozenset({"and", "or", "not", "timeseries", "tn", "if", "assign", "compute", "declare"})


def _section_body(text: str, name: str) -> str:
    match = re.search(rf"^\[{name}\][ \t]*\r?\n", text, re.MULTILINE)
    if match is None:
        return ""
    following = SECTION_RE.search(text, match.end())
    return text[match.end(): following.start() if following else len(text)]


def _line_names(line: str) -> list[str]:
    """Variables a glossary line reads or sets (outside parentheses, which hold codes)."""
    names: list[str] = []
    depth = 0
    for match in NAME_TOKEN_RE.finditer(line):
        token = match.group(0)
        if token == "(":
            depth += 1
        elif token == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and re.fullmatch(r"\w*[A-Za-z_]\w*", token) and token.casefold() not in NOT_VARIABLES:
            names.append(token)
    return names


def _series_in(spec: str) -> set[int]:
    waves: set[int] = set()
    for part in spec.split(","):
        bounds = [piece.strip() for piece in part.split("-")]
        if len(bounds) == 2 and all(b.isdigit() for b in bounds):
            waves.update(range(int(bounds[0]), int(bounds[1]) + 1))
        elif len(bounds) == 1 and bounds[0].isdigit():
            waves.add(int(bounds[0]))
    return waves


def with_glossary(text: str, evidence):
    """``evidence`` that also handles variables the job's glossary computes (PID from
    Q104-Q106): such a variable counts as asked this wave when every variable its
    glossary lines read was (following glossary variables down to data columns).
    Only its most recent definition is read: its lines with no TIMESERIES condition,
    plus those covering the newest wave any of its lines mention (TIMESERIES (8-11)
    over (2-4)), as the glossary may not be extended for the new wave yet. A
    variable the glossary does not compute goes to ``evidence``."""
    by_target: dict[str, list[tuple[str, set[int]]]] = {}
    for line in split_lines(_section_body(text, "GLOSSARY")):
        if line.lstrip().startswith("*"):
            continue
        target = GLOSSARY_TARGET_RE.search(line)
        if target is None:
            continue
        waves: set[int] = set()
        for spec in GLOSSARY_SERIES_RE.findall(line):
            waves |= _series_in(spec)
        by_target.setdefault(target.group(1).casefold(), []).append((line, waves))
    computed: dict[str, list[str]] = {}
    for key, lines in by_target.items():
        newest = max((max(waves) for _line, waves in lines if waves), default=None)
        computed[key] = [line for line, waves in lines if not waves or newest in waves]

    def check(variable: str, seen: frozenset[str] = frozenset()) -> tuple[bool | None, str]:
        key = variable.casefold()
        lines = computed.get(key)
        if not lines:
            return evidence(variable)
        sources: list[str] = []
        for line in lines:
            for name in _line_names(line):
                if name.casefold() not in seen | {key} and name.casefold() not in {s.casefold() for s in sources}:
                    sources.append(name)
        if not sources:
            return None, f"{variable}: computed in the glossary from no variables (can't tell)"
        verdicts = [(name, *check(name, seen | {key})) for name in sources]
        shown = ", ".join(name for name, _asked, _note in verdicts)
        failed = next(((asked, note) for _name, asked, note in verdicts if asked is False), None) or next(
            ((asked, note) for _name, asked, note in verdicts if asked is None), None)
        if failed is None:
            return True, f"{variable}: computed in the glossary from {shown}, all mapped this wave"
        return failed[0], f"{variable}: computed in the glossary from {shown}; {failed[1]}"

    return check


def suggested_output_path(input_path: Path | str, new_label: str) -> Path:
    source = Path(input_path)
    clean_label = re.sub(r"[^A-Za-z0-9]+", " ", new_label).strip().title()
    suffix = source.suffix or ".txt"
    return source.with_name(f"{source.stem} - {clean_label}{suffix}")
