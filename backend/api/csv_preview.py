"""Bounded, read-only CSV normalization for the planner."""

import csv
import io
from uuid import UUID, uuid4

from pydantic import ValidationError

from backend.api.contracts import CsvIssue, CsvPreview, GuestInput
from backend.domain.seating import SeatingInput

CSV_BYTES = 128 * 1024
CSV_ROWS = 500
COLUMNS = {"guest_id", "name", "group_id", "prefers_heat", "requires_access", "preferred_zone_id", "status"}


class CsvError(ValueError):
    pass


def _boolean(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"", "false", "0", "no"}:
        return False
    if normalized in {"true", "1", "yes"}:
        return True
    raise ValueError("Use true or false.")


def preview_csv(raw: bytes, draft: SeatingInput) -> CsvPreview:
    existing = {guest.id for guest in draft.guests}
    zones = {zone.id for zone in draft.zones}
    result = CsvPreview(guests=[], issues=[])
    seen = set()
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        headers = reader.fieldnames or []
        if "name" not in headers or not set(headers) <= COLUMNS or len(set(headers)) != len(headers):
            raise CsvError("Use the approved headers and include name.")
        for index, row in enumerate(reader, start=2):
            if index > CSV_ROWS + 1:
                raise CsvError("CSV exceeds 500 rows.")
            line = reader.line_num
            if None in row or None in row.values():
                result.issues.append(CsvIssue(row=line, column="row", message="Column count does not match header."))
                continue
            values = {key: entry.strip() for key, entry in row.items()}
            try:
                identifier = UUID(values["guest_id"]) if values.get("guest_id") else uuid4()
            except ValueError:
                result.issues.append(CsvIssue(row=line, column="guest_id", message="Use a valid guest ID or leave blank."))
                continue
            if identifier in seen or (values.get("guest_id") and str(identifier) not in existing):
                result.issues.append(CsvIssue(row=line, column="guest_id", message="Duplicate or unknown guest ID."))
                continue
            seen.add(identifier)
            zone = values.get("preferred_zone_id") or None
            try:
                zone = UUID(zone) if zone else None
            except ValueError:
                result.issues.append(CsvIssue(row=line, column="preferred_zone_id", message="Use a valid zone ID."))
                continue
            if zone is not None and str(zone) not in zones:
                result.issues.append(CsvIssue(row=line, column="preferred_zone_id", message="Zone is not in the draft."))
                continue
            flags = {}
            for field in ("prefers_heat", "requires_access"):
                try:
                    flags[field] = _boolean(values.get(field, ""))
                except ValueError as exc:
                    result.issues.append(CsvIssue(row=line, column=field, message=str(exc)))
            if len(flags) != 2:
                continue
            try:
                result.guests.append(GuestInput(
                    guest_id=identifier, name=values["name"], group_id=values.get("group_id") or None,
                    preferred_zone_id=zone, status=values.get("status") or "active", **flags,
                ))
            except ValidationError as exc:
                result.issues.extend(CsvIssue(row=line, column=str(err["loc"][0]), message="Invalid field value.")
                                     for err in exc.errors())
    except (UnicodeError, csv.Error):
        raise CsvError("Provide a readable UTF-8 CSV.") from None
    return result
