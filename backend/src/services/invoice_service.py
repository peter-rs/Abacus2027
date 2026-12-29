"""
Invoice generation: config loading, default line items, input validation, LaTeX rendering and PDF compile.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError

from src.config import optional_env
from src.constants import COMPETITION_DATE, Division

DIVISIONS = [d.value for d in Division]  # Blue, Gold, Eagle

MAX_FIELD_CHARS = 200
MAX_BODY_CHARS = 2000
MAX_BLOCK_LINES = 8
MAX_ITEMS = 20
MAX_QUANTITY = 999
MAX_UNIT_PRICE = Decimal("100000")
COMPILE_TIMEOUT_SECONDS = 20  # keep under gunicorn's 30s worker timeout

CONFIG_NAME = "invoice.yaml"
EXAMPLE_CONFIG_NAME = "invoice.example.yaml"
TEMPLATE_NAME = "invoice.tex.j2"
LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf"}

_CENT = Decimal("0.01")


class InvoiceConfigError(RuntimeError):
    pass


class InvoiceValidationError(ValueError):
    # field is the path of the bad value, like items[2].unitPrice
    def __init__(self, message: str, field: str = ""):
        super().__init__(message)
        self.field = field


class LatexUnavailableError(RuntimeError):
    pass


class InvoiceCompileError(RuntimeError):
    def __init__(self, message: str, log_tail: str = ""):
        super().__init__(message)
        self.log_tail = log_tail


# ---- config ----

def invoice_dir() -> Path:
    override = optional_env("INVOICE_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "invoicing"


def _lookup(raw: Any, dotted: str) -> Any:
    node = raw
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _cfg_str(raw: dict, dotted: str, default: Optional[str] = None, strip: bool = True) -> str:
    value = _lookup(raw, dotted)
    if value is None:
        if default is None:
            raise InvoiceConfigError(f"Invoice config: '{dotted}' is required.")
        return default
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise InvoiceConfigError(f"Invoice config: '{dotted}' must be text.")
    text = str(value).strip() if strip else str(value)
    if len(text) > MAX_BODY_CHARS:
        raise InvoiceConfigError(f"Invoice config: '{dotted}' is too long.")
    return text


def _cfg_lines(raw: dict, dotted: str) -> list[str]:
    value = _lookup(raw, dotted)
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvoiceConfigError(f"Invoice config: '{dotted}' must be a list of lines.")
    lines = []
    for entry in value:
        if isinstance(entry, bool) or not isinstance(entry, (str, int, float)):
            raise InvoiceConfigError(f"Invoice config: every entry of '{dotted}' must be text.")
        text = str(entry).strip()
        if text:
            lines.append(text)
    if len(lines) > MAX_BLOCK_LINES:
        raise InvoiceConfigError(f"Invoice config: '{dotted}' can have at most {MAX_BLOCK_LINES} lines.")
    return lines


def _cfg_prices(raw: dict, dotted: str) -> dict[str, Decimal]:
    table = _lookup(raw, dotted)
    if not isinstance(table, dict):
        raise InvoiceConfigError(f"Invoice config: '{dotted}' must list a price for each division.")
    prices = {}
    for division in DIVISIONS:
        if division not in table:
            raise InvoiceConfigError(f"Invoice config: '{dotted}.{division}' is required.")
        try:
            price = parse_money(table[division])
        except InvoiceValidationError as e:
            raise InvoiceConfigError(f"Invoice config: '{dotted}.{division}' is not a valid price.") from e
        if price < 0:
            raise InvoiceConfigError(f"Invoice config: '{dotted}.{division}' cannot be negative.")
        prices[division] = price
    return prices


def _price_list(raw: dict) -> dict:
    return {
        "currency_symbol": _cfg_str(raw, "pricing.currency_symbol", "$"),
        "per_team": {
            "in_person": _cfg_prices(raw, "pricing.per_team.in_person"),
            "virtual": _cfg_prices(raw, "pricing.per_team.virtual"),
        },
    }


def _normalize_config(raw: dict) -> dict:
    accent = _lookup(raw, "issuer.accent_color")
    accent = "003366" if accent is None else accent
    if not isinstance(accent, str) or not re.fullmatch(r"[0-9A-Fa-f]{6}", accent.strip()):
        raise InvoiceConfigError(
            "Invoice config: 'issuer.accent_color' must be six hex digits in quotes, for example \"003366\"."
        )

    width = _lookup(raw, "issuer.logo_width_in")
    width = 1.6 if width is None else width
    if isinstance(width, bool) or not isinstance(width, (int, float)) or not 0.3 <= float(width) <= 6:
        raise InvoiceConfigError("Invoice config: 'issuer.logo_width_in' must be a number from 0.3 to 6.")

    minimum = _lookup(raw, "pricing.billable_min_members")
    minimum = 1 if minimum is None else minimum
    if isinstance(minimum, bool) or not isinstance(minimum, int) or not 0 <= minimum <= 4:
        raise InvoiceConfigError("Invoice config: 'pricing.billable_min_members' must be a whole number from 0 to 4.")

    return {
        "issuer": {
            "university": _cfg_str(raw, "issuer.university"),
            "header": _cfg_str(raw, "issuer.header", ""),
            "footer": _cfg_lines(raw, "issuer.footer"),
            "logo": _cfg_str(raw, "issuer.logo", ""),
            "logo_width_in": float(width),
            "accent_color": accent.strip().upper(),
        },
        "sender": {
            "name": _cfg_str(raw, "sender.name"),
            "title": _cfg_str(raw, "sender.title", ""),
            "phone": _cfg_str(raw, "sender.phone", ""),
            "email": _cfg_str(raw, "sender.email", ""),
        },
        "payment": {
            "payee": _cfg_str(raw, "payment.payee"),
            "instruction": _cfg_str(raw, "payment.instruction", "Please make payment to {payee} and send to:"),
            "remit_to": _cfg_lines(raw, "payment.remit_to"),
        },
        "event": {
            "name": _cfg_str(raw, "event.name"),
            "venue": _cfg_str(raw, "event.venue", ""),
        },
        "letter": {
            "salutation": _cfg_str(raw, "letter.salutation", "To Whom It May Concern,"),
            "body": _cfg_str(raw, "letter.body"),
            "closing": _cfg_str(raw, "letter.closing", "Best Regards,"),
        },
        "labels": {
            "invoice_to": _cfg_str(raw, "labels.invoice_to", "Invoice To:"),
            "description": _cfg_str(raw, "labels.description", "Description of Service"),
            "quantity": _cfg_str(raw, "labels.quantity", "Quantity"),
            "unit_price": _cfg_str(raw, "labels.unit_price", "Unit Price"),
            "amount": _cfg_str(raw, "labels.amount", "Amount"),
            "total": _cfg_str(raw, "labels.total", "Balance Due"),
        },
        "pricing": {
            **_price_list(raw),
            "item_label": _cfg_str(raw, "pricing.item_label", "Registration, {division} Division"),
            "virtual_suffix": _cfg_str(raw, "pricing.virtual_suffix", " (Virtual)", strip=False),
            "billable_min_members": minimum,
        },
    }


def _resolve_logo(base: Path, logo: str) -> Optional[Path]:
    # a missing logo is fine, the template prints the university name instead
    if not logo:
        return None
    root = base.resolve()
    candidate = (root / logo).resolve()
    if root != candidate and root not in candidate.parents:
        raise InvoiceConfigError("Invoice config: 'issuer.logo' must point inside the invoicing folder.")
    if candidate.suffix.lower() not in LOGO_EXTENSIONS:
        raise InvoiceConfigError("Invoice config: 'issuer.logo' must be a .png, .jpg, .jpeg or .pdf file.")
    return candidate if candidate.is_file() else None


def _read_config(base: Path) -> tuple[dict, bool]:
    real, example = base / CONFIG_NAME, base / EXAMPLE_CONFIG_NAME
    path = real if real.is_file() else example
    if not path.is_file():
        raise InvoiceConfigError(f"No {CONFIG_NAME} or {EXAMPLE_CONFIG_NAME} found in {base}.")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise InvoiceConfigError(f"{path.name} could not be read: {e}") from e
    if not isinstance(raw, dict):
        raise InvoiceConfigError(f"{path.name} must be a YAML mapping.")
    return raw, path == example


def load_invoice_config(base_dir: Optional[Path] = None) -> dict:
    # read on every call so edits apply without a restart
    base = Path(base_dir) if base_dir else invoice_dir()
    raw, is_example = _read_config(base)
    config = _normalize_config(raw)
    config["is_example"] = is_example
    config["base_dir"] = base
    config["logo_path"] = _resolve_logo(base, config["issuer"]["logo"])
    return config


def load_price_list(base_dir: Optional[Path] = None) -> dict:
    # only reads the pricing keys, so a mistake elsewhere in the file doesn't break the home page
    raw, _ = _read_config(Path(base_dir) if base_dir else invoice_dir())
    return _price_list(raw)


# ---- money and dates ----

def parse_money(value: Any, field: str = "") -> Decimal:
    label = _field_label(field) if field else "Price"
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise InvoiceValidationError(f"{label} must be a number.", field)
    try:
        amount = Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation as e:
        raise InvoiceValidationError(f"{label} must be a number.", field) from e
    if not amount.is_finite():
        raise InvoiceValidationError(f"{label} must be a number.", field)
    # check before rounding too, quantize() raises on huge values
    if not -MAX_UNIT_PRICE <= amount <= MAX_UNIT_PRICE:
        raise InvoiceValidationError(f"{label} is out of range.", field)
    amount = amount.quantize(_CENT, rounding=ROUND_HALF_UP)
    if not -MAX_UNIT_PRICE <= amount <= MAX_UNIT_PRICE:
        raise InvoiceValidationError(f"{label} is out of range.", field)
    return amount


def format_money(amount: Decimal, symbol: str = "$") -> str:
    # $80, $80.50, $1,250, -$20
    amount = amount.quantize(_CENT, rounding=ROUND_HALF_UP)
    text = f"{abs(amount):,.2f}"
    if text.endswith(".00"):
        text = text[:-3]
    return f"{'-' if amount < 0 else ''}{symbol}{text}"


def money_to_json(amount: Decimal):
    return int(amount) if amount == amount.to_integral_value() else float(amount)


def format_long_date(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def format_event_date(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


# ---- defaults from the database ----

def summarize_teams(teams: Iterable[Any], member_counts: dict, config: dict) -> list[dict]:
    minimum = config["pricing"]["billable_min_members"]
    summaries = []
    for team in teams:
        division = str(getattr(team, "Division", "") or "").strip()
        members = int(member_counts.get(int(team.Id), 0))
        if division not in DIVISIONS:
            reason = "No division set"
        elif members < minimum:
            reason = "No students" if minimum == 1 else f"Fewer than {minimum} students"
        else:
            reason = ""
        summaries.append({
            "id": int(team.Id),
            "teamNumber": int(getattr(team, "TeamNumber", 0) or 0),
            "name": str(getattr(team, "Name", "") or ""),
            "division": division,
            "isOnline": bool(getattr(team, "IsOnline", False)),
            "memberCount": members,
            "billable": not reason,
            "reason": reason,
        })
    summaries.sort(key=lambda t: (t["teamNumber"], t["id"]))
    return summaries


def build_line_items(team_summaries: Iterable[dict], config: dict) -> list[dict]:
    # one line per division, in-person first then virtual
    pricing = config["pricing"]
    counts: dict = {}
    for team in team_summaries:
        if team["billable"]:
            key = (team["isOnline"], team["division"])
            counts[key] = counts.get(key, 0) + 1

    items = []
    for is_online in (False, True):
        prices = pricing["per_team"]["virtual" if is_online else "in_person"]
        for division in DIVISIONS:
            quantity = counts.get((is_online, division), 0)
            if quantity == 0:
                continue
            description = pricing["item_label"].replace("{division}", division)
            if is_online:
                description += pricing["virtual_suffix"]
            items.append({
                "description": description,
                "quantity": quantity,
                "unitPrice": money_to_json(prices[division]),
            })
    return items


def build_default_draft(
    school_name: str,
    contact_name: str,
    team_summaries: Iterable[dict],
    config: dict,
    today: Optional[date] = None,
) -> dict:
    issuer, sender, payment = config["issuer"], config["sender"], config["payment"]
    labels, letter, event = config["labels"], config["letter"], config["event"]
    event_day = date(*COMPETITION_DATE)

    body = letter["body"]
    for placeholder, value in {
        "{year}": str(event_day.year),
        "{event_name}": event["name"],
        "{venue}": event["venue"],
        "{event_date}": format_event_date(event_day),
    }.items():
        body = body.replace(placeholder, value)

    return {
        "letterhead": {"header": issuer["header"], "footer": list(issuer["footer"])},
        "sender": dict(sender),
        "date": format_long_date(today or date.today()),
        "recipient": {"name": contact_name or "", "organization": school_name or "", "addressLines": []},
        "letter": {
            "salutation": letter["salutation"],
            "body": body,
            "closing": letter["closing"],
            "signature": sender["name"],
        },
        "payment": {
            "payee": payment["payee"],
            "instruction": payment["instruction"],
            "remitTo": list(payment["remit_to"]),
        },
        "labels": {
            "invoiceTo": labels["invoice_to"],
            "description": labels["description"],
            "quantity": labels["quantity"],
            "unitPrice": labels["unit_price"],
            "amount": labels["amount"],
            "total": labels["total"],
        },
        "items": build_line_items(team_summaries, config),
    }


# ---- validation ----

# section -> {key: required}
_LINE_FIELDS = {
    "letterhead": {"header": False},
    "sender": {"name": False, "title": False, "phone": False, "email": False},
    "recipient": {"name": False, "organization": True},
    "letter": {"salutation": False, "closing": False, "signature": False},
    "payment": {"payee": False, "instruction": False},
    "labels": {
        "invoiceTo": False, "description": False, "quantity": False,
        "unitPrice": False, "amount": False, "total": False,
    },
}
_BLOCK_FIELDS = {
    "letterhead": {"footer": False},
    "recipient": {"addressLines": True},
    "payment": {"remitTo": False},
}

_FIELD_LABELS = {
    "letterhead.header": "Header line",
    "letterhead.footer": "Footer",
    "sender.name": "Sender name",
    "sender.title": "Sender title",
    "sender.phone": "Sender phone",
    "sender.email": "Sender email",
    "date": "Date",
    "recipient.name": "Recipient name",
    "recipient.organization": "Recipient organization",
    "recipient.addressLines": "Recipient address",
    "letter.salutation": "Salutation",
    "letter.body": "Letter body",
    "letter.closing": "Closing",
    "letter.signature": "Signature",
    "payment.payee": "Payee",
    "payment.instruction": "Payment instruction",
    "payment.remitTo": "Remit-to address",
    "labels.invoiceTo": "\"Invoice to\" label",
    "labels.description": "Description column label",
    "labels.quantity": "Quantity column label",
    "labels.unitPrice": "Unit price column label",
    "labels.amount": "Amount column label",
    "labels.total": "Total label",
    "items": "Line items",
}

_ITEM_FIELD = re.compile(r"items\[(\d+)\]\.(\w+)")
_ITEM_PARTS = {"description": "description", "quantity": "quantity", "unitPrice": "unit price"}


def _field_label(field: str) -> str:
    if field in _FIELD_LABELS:
        return _FIELD_LABELS[field]
    match = _ITEM_FIELD.fullmatch(field)
    if match:
        return f"Line {int(match.group(1)) + 1} {_ITEM_PARTS.get(match.group(2), match.group(2))}"
    return field or "Value"


def _clean_line(value: Any, field: str, required: bool = False) -> str:
    if value is None:
        value = ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise InvoiceValidationError(f"{_field_label(field)} must be text.", field)
    text = " ".join(str(value).split())
    if len(text) > MAX_FIELD_CHARS:
        raise InvoiceValidationError(
            f"{_field_label(field)} must be {MAX_FIELD_CHARS} characters or fewer.", field
        )
    if required and not text:
        raise InvoiceValidationError(f"{_field_label(field)} is required.", field)
    return text


def _clean_block(value: Any, field: str, required: bool = False) -> list[str]:
    # takes a list of lines or one string with newlines
    if value is None:
        value = []
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, (list, tuple)):
        raise InvoiceValidationError(f"{_field_label(field)} must be a list of lines.", field)
    lines = [line for line in (_clean_line(entry, field) for entry in value) if line]
    if len(lines) > MAX_BLOCK_LINES:
        raise InvoiceValidationError(
            f"{_field_label(field)} can have at most {MAX_BLOCK_LINES} lines.", field
        )
    if required and not lines:
        raise InvoiceValidationError(f"{_field_label(field)} is required.", field)
    return lines


def _clean_text(value: Any, field: str) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise InvoiceValidationError(f"{_field_label(field)} must be text.", field)
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_BODY_CHARS:
        raise InvoiceValidationError(
            f"{_field_label(field)} must be {MAX_BODY_CHARS} characters or fewer.", field
        )
    return text


def _parse_quantity(value: Any, field: str) -> int:
    label = _field_label(field)
    if isinstance(value, str):
        text = value.strip()
        if text.isascii() and text.isdigit():  # isdigit() alone lets "²" through and int() chokes on it
            digits = text.lstrip("0") or "0"
            # too many digits is out of range anyway, and int() refuses very long strings
            value = int(digits) if len(digits) <= len(str(MAX_QUANTITY)) else MAX_QUANTITY + 1
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvoiceValidationError(f"{label} must be a whole number.", field)
    if not 0 <= value <= MAX_QUANTITY:
        raise InvoiceValidationError(f"{label} must be from 0 to {MAX_QUANTITY}.", field)
    return value


def _clean_items(value: Any) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        raise InvoiceValidationError("Line items must be a list.", "items")
    if not value:
        raise InvoiceValidationError("Add at least one line item.", "items")
    if len(value) > MAX_ITEMS:
        raise InvoiceValidationError(f"An invoice can have at most {MAX_ITEMS} line items.", "items")
    items = []
    for index, raw in enumerate(value):
        field = f"items[{index}]"
        if not isinstance(raw, dict):
            raise InvoiceValidationError(f"Line {index + 1} is not a valid line item.", field)
        items.append({
            "description": _clean_line(raw.get("description"), f"{field}.description", required=True),
            "quantity": _parse_quantity(raw.get("quantity"), f"{field}.quantity"),
            "unitPrice": parse_money(raw.get("unitPrice"), f"{field}.unitPrice"),
        })
    return items


def validate_draft(payload: Any, defaults: dict) -> dict:
    # missing keys keep the default, keys that are present win even when empty
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise InvoiceValidationError("The invoice draft is not valid.", "draft")

    def section_of(name: str) -> dict:
        given = payload.get(name)
        if given is None:
            return {}
        if not isinstance(given, dict):
            raise InvoiceValidationError("The invoice draft is not valid.", name)
        return given

    draft: dict = {}
    for section, keys in _LINE_FIELDS.items():
        given = section_of(section)
        target = draft.setdefault(section, {})
        for key, required in keys.items():
            value = given[key] if key in given else defaults[section][key]
            target[key] = _clean_line(value, f"{section}.{key}", required)

    for section, keys in _BLOCK_FIELDS.items():
        given = section_of(section)
        target = draft.setdefault(section, {})
        for key, required in keys.items():
            value = given[key] if key in given else defaults[section][key]
            target[key] = _clean_block(value, f"{section}.{key}", required)

    draft["date"] = _clean_line(payload["date"] if "date" in payload else defaults["date"], "date")

    letter = section_of("letter")
    draft["letter"]["body"] = _clean_text(
        letter["body"] if "body" in letter else defaults["letter"]["body"], "letter.body"
    )

    draft["items"] = _clean_items(payload["items"] if "items" in payload else defaults["items"])
    return draft


# ---- latex ----

class TexSafe(str):
    # already latex, don't escape it again
    pass


_TEX_SPECIALS = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "%": r"\%",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}

# pairs that tex joins into one glyph (-- becomes a dash, << a guillemet)
_LIGATURE_CHARS = set("-<>,`'")

# non-ascii characters pdflatex can print, anything else is reduced to its base letter or "?"
_EXTRA_SUPPORTED = set("‘’“”–—…" "ĂăĄąĆćČčĎďĐđĘęĚěĞğİıĹĺĽľŁłŃńŇňŐőŒœŔŕŘřŚśŞşŠšŢţŤťŮůŰűŸŹźŻżŽž")


def _is_supported(char: str) -> bool:
    return 0xA1 <= ord(char) <= 0xFF or char in _EXTRA_SUPPORTED


def _printable(text: str) -> Iterable[str]:
    for char in unicodedata.normalize("NFC", text):
        if char in "\r\n\t":
            yield " "
        elif 0x20 <= ord(char) < 0x7F or _is_supported(char):
            yield char
        else:
            category = unicodedata.category(char)
            if category in ("Cc", "Cf", "Mn", "Me"):
                # control chars and invisible ones from pasted text (zero-width spaces, direction marks)
                continue
            if category.startswith("Z"):
                yield " "
                continue
            plain = [c for c in unicodedata.normalize("NFKD", char) if 0x20 <= ord(c) < 0x7F]
            yield from plain or "?"


def tex_escape(value: Any) -> str:
    # escape everything so user text can never run as latex
    out: list[str] = []
    previous = ""
    for char in _printable(str(value)):
        if (char in _LIGATURE_CHARS and char == previous) or (char == "`" and previous in ("?", "!")):
            out.append("{}")
        out.append(_TEX_SPECIALS.get(char, char))
        previous = char
    return "".join(out)


def _finalize(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, TexSafe):
        return str(value)
    return tex_escape(value)


def _template_environment(templates_dir: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(templates_dir)),
        block_start_string=r"\BLOCK{",
        block_end_string="}",
        variable_start_string=r"\VAR{",
        variable_end_string="}",
        comment_start_string=r"\#{",
        comment_end_string="}",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
        undefined=StrictUndefined,
        finalize=_finalize,
    )


def invoice_totals(items: Iterable[dict]) -> tuple[list[Decimal], Decimal]:
    amounts = [(item["unitPrice"] * item["quantity"]).quantize(_CENT, rounding=ROUND_HALF_UP) for item in items]
    return amounts, sum(amounts, Decimal("0"))


def logo_build_name(logo_path: Optional[Path]) -> str:
    return f"logo{logo_path.suffix.lower()}" if logo_path else ""


def render_tex(draft: dict, config: dict) -> str:
    symbol = config["pricing"]["currency_symbol"]
    amounts, total = invoice_totals(draft["items"])
    rows = [
        {
            "description": item["description"],
            "quantity": str(item["quantity"]),
            "unit_price": format_money(item["unitPrice"], symbol),
            "amount": format_money(amount, symbol),
        }
        for item, amount in zip(draft["items"], amounts)
    ]

    sender, recipient, letter, payment = draft["sender"], draft["recipient"], draft["letter"], draft["payment"]
    labels = draft["labels"]
    before, placeholder, after = payment["instruction"].partition("{payee}")

    context = {
        "accent_color": config["issuer"]["accent_color"],
        "university": config["issuer"]["university"],
        "logo_file": logo_build_name(config["logo_path"]),
        "logo_width": f"{config['issuer']['logo_width_in']:.2f}in",
        "header": draft["letterhead"]["header"],
        "footer_parts": draft["letterhead"]["footer"],
        "sender_lines": [line for line in (sender["name"], sender["title"], sender["phone"], sender["email"]) if line],
        "date": draft["date"],
        "labels": {
            "invoice_to": labels["invoiceTo"],
            "description": labels["description"],
            "quantity": labels["quantity"],
            "unit_price": labels["unitPrice"],
            "amount": labels["amount"],
            "total": labels["total"],
        },
        "recipient_lines": [
            line for line in (recipient["name"], recipient["organization"], *recipient["addressLines"]) if line
        ],
        "salutation": letter["salutation"],
        "body_paragraphs": [
            " ".join(paragraph.split()) for paragraph in re.split(r"\n\s*\n", letter["body"]) if paragraph.strip()
        ],
        "closing": letter["closing"],
        "signature": letter["signature"],
        "pay_before": before,
        "payee": payment["payee"] if placeholder else "",
        "pay_after": after,
        "remit_lines": payment["remitTo"],
        "rows": rows,
        "total": format_money(total, symbol),
    }

    templates_dir = Path(config["base_dir"]) / "templates"
    try:
        template = _template_environment(templates_dir).get_template(TEMPLATE_NAME)
        return template.render(**context)
    except TemplateError as e:
        raise InvoiceConfigError(f"Invoice template problem ({TEMPLATE_NAME}): {e}") from e


def latex_available() -> bool:
    return shutil.which("pdflatex") is not None


def _log_tail(log: str) -> str:
    # pdflatex error lines start with "!", otherwise take the last lines
    lines = log.splitlines()
    picked: list[str] = []
    for index, line in enumerate(lines):
        if line.startswith("!"):
            picked.extend(lines[index:index + 4])
    if not picked:
        picked = lines[-15:]
    return "\n".join(picked)[:1500]


def compile_pdf(tex: str, logo_path: Optional[Path] = None) -> bytes:
    # runs in a temp folder with shell escape off
    engine = shutil.which("pdflatex")
    if engine is None:
        raise LatexUnavailableError("pdflatex is not installed on the server.")

    with tempfile.TemporaryDirectory(prefix="invoice-") as tmp:
        work = Path(tmp)
        (work / "invoice.tex").write_text(tex, encoding="utf-8")
        if logo_path is not None:
            shutil.copyfile(logo_path, work / logo_build_name(logo_path))

        keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TEXMFCNF")
        env = {name: os.environ[name] for name in keep if name in os.environ}
        env.update({"HOME": tmp, "openout_any": "p"})

        try:
            result = subprocess.run(
                [engine, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "invoice.tex"],
                cwd=tmp,
                env=env,
                capture_output=True,
                timeout=COMPILE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as e:
            raise InvoiceCompileError("LaTeX took too long to build the invoice.") from e

        pdf = work / "invoice.pdf"
        if result.returncode != 0 or not pdf.is_file():
            log = result.stdout.decode("utf-8", errors="replace")
            raise InvoiceCompileError("LaTeX could not build the invoice.", _log_tail(log))
        return pdf.read_bytes()


def invoice_filename(school_name: str, extension: str, today: Optional[date] = None) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", school_name or "").strip("_")[:60] or "School"
    return f"Invoice_{slug}_{(today or date.today()).isoformat()}.{extension}"
