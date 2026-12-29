import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from dependency_injector import providers

from src import permissions
from src.constants import COMPETITION_DATE
from src.repositories.models import AdminUsers
from src.services import invoice_service as inv

INVOICING = Path(__file__).resolve().parents[1] / "invoicing"
ADDRESS = ["635 W. Church St.", "Belleville, WI 53508"]
HOSTILE = "A&B_50% #1 \\input{/etc/passwd} {x}$ ~^"


@pytest.fixture()
def invoice_dir(tmp_path):
    shutil.copy(INVOICING / inv.EXAMPLE_CONFIG_NAME, tmp_path / inv.EXAMPLE_CONFIG_NAME)
    shutil.copytree(INVOICING / "templates", tmp_path / "templates")
    return tmp_path


@pytest.fixture()
def config(invoice_dir):
    return inv.load_invoice_config(invoice_dir)


def team(team_id, division, online=False):
    return SimpleNamespace(Id=team_id, TeamNumber=team_id, Name=f"Team {team_id}", Division=division, IsOnline=online)


def belleville(config, payload=None):
    teams = inv.summarize_teams([team(1, "Blue"), team(2, "Blue")], {1: 4, 2: 3}, config)
    defaults = inv.build_default_draft("Belleville High School", "Erin Treder", teams, config, today=date(2026, 4, 6))
    if payload is None:
        payload = {"recipient": {"addressLines": ADDRESS}}
    return defaults, inv.validate_draft(payload, defaults)


# ---- config ----

def test_example_config_loads_and_is_flagged(config):
    assert config["is_example"] is True
    assert config["logo_path"] is None
    assert config["pricing"]["per_team"]["in_person"] == {"Blue": Decimal("80"), "Gold": Decimal("60"), "Eagle": Decimal("60")}
    assert config["pricing"]["per_team"]["virtual"] == {"Blue": Decimal("60"), "Gold": Decimal("50"), "Eagle": Decimal("50")}


def test_real_config_wins_over_example(invoice_dir):
    text = (invoice_dir / inv.EXAMPLE_CONFIG_NAME).read_text(encoding="utf-8")
    (invoice_dir / inv.CONFIG_NAME).write_text(text.replace("Example University", "Real University"), encoding="utf-8")
    config = inv.load_invoice_config(invoice_dir)
    assert config["is_example"] is False
    assert config["issuer"]["university"] == "Real University"


def test_logo_is_used_only_when_the_file_exists(invoice_dir):
    assert inv.load_invoice_config(invoice_dir)["logo_path"] is None
    (invoice_dir / "assets").mkdir()
    (invoice_dir / "assets" / "logo.png").write_bytes(b"not really a png")
    assert inv.load_invoice_config(invoice_dir)["logo_path"].name == "logo.png"


@pytest.mark.parametrize("old,new,expected_key", [
    ("  university: Example University\n", "", "issuer.university"),
    ('accent_color: "003366"', "accent_color: 3366", "issuer.accent_color"),
    ("logo: assets/logo.png", "logo: ../../.env.backend", "issuer.logo"),
    ("logo: assets/logo.png", "logo: assets/logo.exe", "issuer.logo"),
    ("in_person: {Blue: 80, Gold: 60, Eagle: 60}", "in_person: {Blue: 80, Gold: 60}", "pricing.per_team.in_person.Eagle"),
    ("billable_min_members: 1", "billable_min_members: many", "pricing.billable_min_members"),
])
def test_bad_config_names_the_key(invoice_dir, old, new, expected_key):
    path = invoice_dir / inv.EXAMPLE_CONFIG_NAME
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(inv.InvoiceConfigError, match=expected_key.replace(".", r"\.")):
        inv.load_invoice_config(invoice_dir)


def test_missing_config_folder_is_a_clear_error(tmp_path):
    with pytest.raises(inv.InvoiceConfigError, match="invoice.yaml"):
        inv.load_invoice_config(tmp_path)


# ---- escaping ----

@pytest.mark.parametrize("raw,expected", [
    ("\\", r"\textbackslash{}"),
    ("{", r"\{"), ("}", r"\}"), ("$", r"\$"), ("&", r"\&"),
    ("#", r"\#"), ("_", r"\_"), ("%", r"\%"),
    ("~", r"\textasciitilde{}"), ("^", r"\textasciicircum{}"),
    ("Plain text, 123.", "Plain text, 123."),
    ("Zoë Nuñez", "Zoë Nuñez"),
])
def test_tex_escape(raw, expected):
    assert inv.tex_escape(raw) == expected


def test_tex_escape_leaves_no_live_commands():
    escaped = inv.tex_escape(HOSTILE)
    assert "\\input" not in escaped
    assert escaped == (
        r"A\&B\_50\% \#1 \textbackslash{}input\{/etc/passwd\} \{x\}\$ "
        r"\textasciitilde{}\textasciicircum{}"
    )


@pytest.mark.parametrize("raw,expected", [
    ("a--b", "a-{}-b"),  # would print as a dash
    ("<<x>>", "<{}<x>{}>"),  # guillemets
    ("a,,b", "a,{}, b".replace(" ", "")),
    ("?`", "?{}`"),  # inverted question mark
    ("a-b", "a-b"),
])
def test_tex_escape_breaks_ligatures(raw, expected):
    assert inv.tex_escape(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("中", "?"),  # no latin form
    ("ā", "a"),
    ("\uff04", r"\$"),  # full-width dollar still has to be escaped
    ("a\x00b\x07c", "abc"),
    ("a\nb\tc", "a b c"),
])
def test_tex_escape_never_emits_unsupported_characters(raw, expected):
    assert inv.tex_escape(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("Belle\u200bville", "Belleville"),  # zero-width space
    ("\u202aErin\u202c \ufeffTreder", "Erin Treder"),  # direction marks and a BOM
    ("x\u0304", "x"),
    ("a\u2028b\u00a0c", "a b c"),
    ("\u203c`", "!!{}`"),  # one char that turns into "!!"
])
def test_tex_escape_drops_what_cannot_be_seen(raw, expected):
    assert inv.tex_escape(raw) == expected


# ---- money ----

@pytest.mark.parametrize("amount,expected", [
    ("80", "$80"), ("80.5", "$80.50"), ("1250", "$1,250"), ("-20", "-$20"), ("0", "$0"), ("0.005", "$0.01"),
])
def test_format_money(amount, expected):
    assert inv.format_money(Decimal(amount)) == expected


@pytest.mark.parametrize("raw,expected", [(80, "80.00"), ("80", "80.00"), (80.5, "80.50"), ("1,250.50", "1250.50"), (-20, "-20.00")])
def test_parse_money_accepts(raw, expected):
    assert inv.parse_money(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [None, True, "abc", "", "nan", "inf", 10 ** 9, 10 ** 30, "1e30", "9" * 40, [80]])
def test_parse_money_rejects(raw):
    with pytest.raises(inv.InvoiceValidationError):
        inv.parse_money(raw)


# ---- defaults ----

def test_line_items_group_by_attendance_then_division(config):
    teams = [team(1, "Blue"), team(2, "Blue"), team(3, "Gold"), team(4, "Blue", online=True),
             team(5, "Eagle"), team(6, None)]
    members = {1: 4, 2: 3, 3: 2, 4: 3, 6: 2}  # team 5 has no students
    summaries = inv.summarize_teams(teams, members, config)

    assert inv.build_line_items(summaries, config) == [
        {"description": "Registration, Blue Division", "quantity": 2, "unitPrice": 80},
        {"description": "Registration, Gold Division", "quantity": 1, "unitPrice": 60},
        {"description": "Registration, Blue Division (Virtual)", "quantity": 1, "unitPrice": 60},
    ]
    skipped = {t["id"]: t["reason"] for t in summaries if not t["billable"]}
    assert skipped == {5: "No students", 6: "No division set"}


def test_min_members_zero_bills_empty_teams(config):
    config["pricing"]["billable_min_members"] = 0
    summaries = inv.summarize_teams([team(1, "Eagle")], {}, config)
    assert inv.build_line_items(summaries, config) == [
        {"description": "Registration, Eagle Division", "quantity": 1, "unitPrice": 60},
    ]


def test_default_draft(config):
    defaults, _ = belleville(config)
    assert defaults["date"] == "April 6, 2026"
    assert defaults["recipient"] == {"name": "Erin Treder", "organization": "Belleville High School", "addressLines": []}
    assert defaults["letter"]["signature"] == config["sender"]["name"]
    assert str(COMPETITION_DATE[0]) in defaults["letter"]["body"]
    assert "{" not in defaults["letter"]["body"]  # no placeholders left
    assert defaults["items"] == [{"description": "Registration, Blue Division", "quantity": 2, "unitPrice": 80}]


# ---- validation ----

def test_address_is_required(config):
    with pytest.raises(inv.InvoiceValidationError) as e:
        belleville(config, payload={})
    assert e.value.field == "recipient.addressLines"
    assert str(e.value) == "Recipient address is required."


def test_missing_keys_keep_defaults_and_present_keys_win(config):
    defaults, draft = belleville(config, {
        "recipient": {"addressLines": "635 W. Church St.\n\n  Belleville,   WI 53508 "},  # one string, messy
        "sender": {"title": ""},  # cleared on purpose
    })
    assert draft["recipient"]["addressLines"] == ADDRESS
    assert draft["recipient"]["organization"] == "Belleville High School"
    assert draft["sender"]["title"] == ""
    assert draft["sender"]["name"] == defaults["sender"]["name"]
    assert draft["items"] == [{"description": "Registration, Blue Division", "quantity": 2, "unitPrice": Decimal("80.00")}]


@pytest.mark.parametrize("payload,field", [
    ({"recipient": {"addressLines": ADDRESS, "organization": ""}}, "recipient.organization"),
    ({"recipient": {"addressLines": ADDRESS, "name": "x" * 201}}, "recipient.name"),
    ({"recipient": {"addressLines": ["line"] * 9}}, "recipient.addressLines"),
    ({"recipient": {"addressLines": ADDRESS}, "letter": {"body": "x" * 2001}}, "letter.body"),
    ({"recipient": {"addressLines": ADDRESS}, "sender": "nope"}, "sender"),
    ({"recipient": {"addressLines": ADDRESS}, "items": []}, "items"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": 1, "unitPrice": 1}] * 21}, "items"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "", "quantity": 1, "unitPrice": 1}]}, "items[0].description"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": 1000, "unitPrice": 1}]}, "items[0].quantity"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": 1.5, "unitPrice": 1}]}, "items[0].quantity"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": True, "unitPrice": 1}]}, "items[0].quantity"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": 1, "unitPrice": "abc"}]}, "items[0].unitPrice"),
    # these used to come back as a 500
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": "\u00b2", "unitPrice": 1}]}, "items[0].quantity"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": "9" * 5000, "unitPrice": 1}]}, "items[0].quantity"),
    ({"recipient": {"addressLines": ADDRESS}, "items": [{"description": "x", "quantity": 1, "unitPrice": "1e30"}]}, "items[0].unitPrice"),
])
def test_bad_input_names_the_field(config, payload, field):
    with pytest.raises(inv.InvoiceValidationError) as e:
        belleville(config, payload)
    assert e.value.field == field


@pytest.mark.parametrize("raw,expected", [(2, 2), ("2", 2), (" 007 ", 7), (3.0, 3), (0, 0), ("999", 999)])
def test_quantity_forms_that_are_accepted(config, raw, expected):
    _, draft = belleville(config, {
        "recipient": {"addressLines": ADDRESS},
        "items": [{"description": "x", "quantity": raw, "unitPrice": 1}],
    })
    assert draft["items"][0]["quantity"] == expected


# ---- rendering ----

def test_render_matches_the_paper_invoice(config):
    _, draft = belleville(config)
    tex = inv.render_tex(draft, config)
    assert "Registration, Blue Division & 2 & \\$80 & \\$160" in tex
    assert "\\textbf{Balance Due} & & & \\textbf{\\$160}" in tex
    assert "\\textbf{Example University} and send to:" in tex
    assert "Belleville, WI 53508" in tex
    assert "\\includegraphics" not in tex  # no logo file
    assert "\\VAR{" not in tex and "\\BLOCK{" not in tex


def test_render_totals_are_computed_from_the_items(config):
    _, draft = belleville(config, {
        "recipient": {"addressLines": ADDRESS},
        "items": [
            {"description": "Registration, Blue Division", "quantity": 2, "unitPrice": 80},
            {"description": "Workshop", "quantity": 3, "unitPrice": "12.50"},
            {"description": "Discount", "quantity": 1, "unitPrice": -20},
        ],
    })
    tex = inv.render_tex(draft, config)
    assert "Workshop & 3 & \\$12.50 & \\$37.50" in tex
    assert "Discount & 1 & -\\$20 & -\\$20" in tex
    assert "\\textbf{\\$177.50}" in tex


def test_render_escapes_everything_the_admin_or_a_school_typed(config):
    _, draft = belleville(config, {
        "recipient": {"name": HOSTILE, "organization": HOSTILE, "addressLines": [HOSTILE]},
        "letter": {"salutation": HOSTILE, "body": HOSTILE, "closing": HOSTILE, "signature": HOSTILE},
        "sender": {"name": HOSTILE, "title": HOSTILE, "phone": HOSTILE, "email": HOSTILE},
        "payment": {"payee": HOSTILE, "instruction": HOSTILE + " {payee}", "remitTo": [HOSTILE]},
        "letterhead": {"header": HOSTILE, "footer": [HOSTILE]},
        "labels": {key: HOSTILE for key in ("invoiceTo", "description", "quantity", "unitPrice", "amount", "total")},
        "date": HOSTILE,
        "items": [{"description": HOSTILE, "quantity": 1, "unitPrice": 1}],
    })
    tex = inv.render_tex(draft, config)
    assert "\\input" not in tex
    assert tex.count(inv.tex_escape(HOSTILE)) >= 20


def test_render_includes_the_logo_when_there_is_one(invoice_dir):
    (invoice_dir / "assets").mkdir()
    (invoice_dir / "assets" / "logo.png").write_bytes(b"png bytes")
    config = inv.load_invoice_config(invoice_dir)
    _, draft = belleville(config)
    assert "\\includegraphics[width=1.60in]{logo.png}" in inv.render_tex(draft, config)


def test_invoice_filename():
    assert inv.invoice_filename("St. Francis High School", "pdf", date(2026, 4, 6)) == "Invoice_St_Francis_High_School_2026-04-06.pdf"
    assert inv.invoice_filename("../../etc", "pdf", date(2026, 4, 6)) == "Invoice_etc_2026-04-06.pdf"
    assert inv.invoice_filename("", "tex", date(2026, 4, 6)) == "Invoice_School_2026-04-06.tex"


# ---- compiling ----

def test_missing_latex_is_reported(monkeypatch):
    monkeypatch.setattr(inv.shutil, "which", lambda name: None)
    assert inv.latex_available() is False
    with pytest.raises(inv.LatexUnavailableError):
        inv.compile_pdf("anything")


@pytest.mark.parametrize("payload", [
    None,
    {
        "recipient": {"name": HOSTILE + " <<>> -- ,, ?` [x] 中 \U0001F600", "organization": HOSTILE,
                      "addressLines": ["[1pt] starts with a bracket", "* starts with a star", "Zoë Nuñez Łódź"]},
        "letter": {"body": "First \\textbf{x} $y$.\n\nSecond: 100% & more_#."},
        "items": [{"description": HOSTILE, "quantity": 12, "unitPrice": "1250.5"},
                  {"description": "Discount", "quantity": 1, "unitPrice": -20}],
    },
], ids=["plain", "hostile"])
@pytest.mark.latex
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex not installed")
def test_pdf_builds(config, payload):
    _, draft = belleville(config, payload)
    pdf = inv.compile_pdf(inv.render_tex(draft, config), config["logo_path"])
    assert pdf.startswith(b"%PDF")


@pytest.mark.latex
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex not installed")
def test_long_item_list_continues_on_the_next_page(config, monkeypatch):
    logs = []
    real_run = inv.subprocess.run

    def run_and_keep_log(*args, **kwargs):
        result = real_run(*args, **kwargs)
        logs.append(result.stdout)
        return result

    monkeypatch.setattr(inv.subprocess, "run", run_and_keep_log)
    item = {"description": "A long description that wraps onto several lines of its column. " * 2, "quantity": 1, "unitPrice": 80}
    _, draft = belleville(config, {"recipient": {"addressLines": ADDRESS}, "items": [item] * inv.MAX_ITEMS})

    assert inv.compile_pdf(inv.render_tex(draft, config)).startswith(b"%PDF")
    assert b"Overfull \\vbox" not in logs[0]  # nothing ran off the page


@pytest.mark.latex
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex not installed")
def test_every_character_escape_claims_to_support_really_prints(config):
    supported = "".join(chr(code) for code in range(0xA1, 0x100)) + "".join(sorted(inv._EXTRA_SUPPORTED))
    lines = [supported[i:i + 60] for i in range(0, len(supported), 60)]
    _, draft = belleville(config, {"recipient": {"addressLines": lines[:8]}, "letterhead": {"footer": lines[8:]}})
    assert inv.compile_pdf(inv.render_tex(draft, config)).startswith(b"%PDF")


@pytest.mark.latex
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex not installed")
def test_compile_failure_carries_the_latex_error():
    broken = "\\documentclass{article}\\begin{document}\\nosuchcommand\\end{document}"
    with pytest.raises(inv.InvoiceCompileError) as e:
        inv.compile_pdf(broken)
    assert "Undefined control sequence" in e.value.log_tail


# ---- routes ----

class FakeSchools:
    def get_school_by_id(self, school_id):
        return SimpleNamespace(Id=7, Name="Belleville High School") if school_id == 7 else None


class FakeUsers:
    def get_teachers_by_school(self, school_id):
        return [SimpleNamespace(Firstname="Erin", Lastname="Treder", Email="erin@example.org")]

    def get_students_for_school(self, school_id):
        return [SimpleNamespace(TeamId=1)] * 4 + [SimpleNamespace(TeamId=2)] * 3


class FakeTeams:
    def get_teams_by_school(self, school_id):
        return [team(1, "Blue"), team(2, "Blue"), team(3, "Gold")]  # team 3 has no students


@pytest.fixture()
def login(app, monkeypatch, invoice_dir):
    monkeypatch.setenv("INVOICE_DIR", str(invoice_dir))
    container = app.container
    container.school_repo.override(providers.Object(FakeSchools()))
    container.user_repo.override(providers.Object(FakeUsers()))
    container.team_repo.override(providers.Object(FakeTeams()))

    def _login(role):
        monkeypatch.setattr("flask_jwt_extended.view_decorators.verify_jwt_in_request", lambda *a, **k: None)
        monkeypatch.setattr(permissions, "current_user", AdminUsers(Id=10, Email="staff@test", Role=role, SchoolId=None))

    yield _login
    container.school_repo.reset_override()
    container.user_repo.reset_override()
    container.team_repo.reset_override()


def test_price_list_is_public_and_comes_from_the_config(client, monkeypatch, invoice_dir):
    monkeypatch.setenv("INVOICE_DIR", str(invoice_dir))
    response = client.get("/api/invoices/prices")  # no login
    assert response.status_code == 200
    assert response.get_json() == {
        "currencySymbol": "$",
        "inPerson": [{"division": "Blue", "price": 80}, {"division": "Gold", "price": 60}, {"division": "Eagle", "price": 60}],
        "virtual": [{"division": "Blue", "price": 60}, {"division": "Gold", "price": 50}, {"division": "Eagle", "price": 50}],
    }


def test_price_list_ignores_mistakes_outside_the_prices(invoice_dir):
    path = invoice_dir / inv.EXAMPLE_CONFIG_NAME
    path.write_text(path.read_text(encoding="utf-8").replace("  university: Example University\n", ""), encoding="utf-8")
    with pytest.raises(inv.InvoiceConfigError):
        inv.load_invoice_config(invoice_dir)
    assert inv.load_price_list(invoice_dir)["per_team"]["in_person"]["Blue"] == Decimal("80")


def test_price_list_with_a_bad_price_gives_no_details(client, monkeypatch, invoice_dir):
    path = invoice_dir / inv.EXAMPLE_CONFIG_NAME
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("in_person: {Blue: 80, Gold: 60, Eagle: 60}", "in_person: {Blue: free}"), encoding="utf-8")
    monkeypatch.setenv("INVOICE_DIR", str(invoice_dir))
    response = client.get("/api/invoices/prices")
    assert response.status_code == 500
    assert response.get_json() == {"message": "Prices are unavailable."}


@pytest.mark.parametrize("method,path", [
    ("get", "/api/invoices/draft?school_id=7"),
    ("post", "/api/invoices/pdf"),
    ("post", "/api/invoices/tex"),
])
def test_invoice_routes_need_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


@pytest.mark.parametrize("role", [0, 2])
def test_only_system_admins_reach_invoices(client, login, role):
    login(role)
    assert client.get("/api/invoices/draft?school_id=7").status_code == 403
    assert client.post("/api/invoices/tex", json={"school_id": 7}).status_code == 403
    assert client.post("/api/invoices/pdf", json={"school_id": 7}).status_code == 403


def test_draft_route(client, login):
    login(1)
    response = client.get("/api/invoices/draft?school_id=7")
    assert response.status_code == 200
    data = response.get_json()
    assert data["school"] == {"id": 7, "name": "Belleville High School"}
    assert data["draft"]["recipient"] == {"name": "Erin Treder", "organization": "Belleville High School", "addressLines": []}
    assert data["draft"]["items"] == [{"description": "Registration, Blue Division", "quantity": 2, "unitPrice": 80}]
    assert data["meta"]["usingExampleConfig"] is True
    assert data["meta"]["logoFound"] is False
    assert [t["billable"] for t in data["meta"]["teams"]] == [True, True, False]
    assert data["meta"]["teachers"] == [{"name": "Erin Treder", "email": "erin@example.org"}]


@pytest.mark.parametrize("query", ["", "?school_id=999", "?school_id=abc"])
def test_unknown_school_is_404(client, login, query):
    login(1)
    assert client.get(f"/api/invoices/draft{query}").status_code == 404
    assert client.post("/api/invoices/tex", json={"school_id": 999}).status_code == 404


@pytest.mark.parametrize("school_id", ["Infinity", "true", "[7]", '"seven"'])
def test_school_id_that_is_not_a_number_is_404(client, login, school_id):
    login(1)
    response = client.post("/api/invoices/tex", data=f'{{"school_id": {school_id}}}', content_type="application/json")
    assert response.status_code == 404


def test_tex_route_and_validation_error(client, login):
    login(1)
    missing = client.post("/api/invoices/tex", json={"school_id": 7, "draft": {}})
    assert missing.status_code == 400
    assert missing.get_json() == {"message": "Recipient address is required.", "field": "recipient.addressLines"}

    ok = client.post("/api/invoices/tex", json={"school_id": 7, "draft": {"recipient": {"addressLines": ADDRESS}}})
    assert ok.status_code == 200
    assert "Belleville High School" in ok.get_data(as_text=True)
    assert "Invoice_Belleville_High_School_" in ok.headers["Content-Disposition"]


def test_pdf_route_without_latex_is_503(client, login, monkeypatch):
    login(1)
    monkeypatch.setattr(inv.shutil, "which", lambda name: None)
    response = client.post("/api/invoices/pdf", json={"school_id": 7, "draft": {"recipient": {"addressLines": ADDRESS}}})
    assert response.status_code == 503
    assert "LaTeX is not installed" in response.get_json()["message"]


@pytest.mark.latex
@pytest.mark.skipif(shutil.which("pdflatex") is None, reason="pdflatex not installed")
def test_pdf_route(client, login):
    login(1)
    response = client.post("/api/invoices/pdf", json={"school_id": 7, "draft": {"recipient": {"addressLines": ADDRESS}}})
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")
