# Invoicing

Admins make a PDF invoice for a school from Admin Menu > School List > Invoice.
The PDF is built with LaTeX each time. Nothing is stored.

Files in this folder:

| File | In git | What it is |
|---|---|---|
| `invoice.example.yaml` | yes | Placeholder settings and the price list. Used when `invoice.yaml` is missing. |
| `invoice.yaml` | no | Your real details. Copy the example and edit it. |
| `assets/logo.png` | no | Your logo (png, jpg or pdf). The file name is set in `issuer.logo`. |
| `templates/invoice.tex.j2` | yes | The LaTeX letter. Only edit it to change the layout. |

## Setup

```bash
cd backend/invoicing
cp invoice.example.yaml invoice.yaml     # then edit: issuer, sender, payment, event.venue
cp /path/to/your-logo.png assets/logo.png
```

No restart needed, the files are read on every request. Without a logo the university name is printed instead.
Without `invoice.yaml` the page still works but warns that placeholder details are in use.

To keep these files somewhere else, set `INVOICE_DIR` in `backend/.env.backend` to a folder with the same layout.

## Prices

Edit `pricing.per_team` in `invoice.yaml` (and in `invoice.example.yaml` so the default stays right).
The home page shows the same prices. Divisions with the same price share a row there.

## What the admin can change

Everything on the invoice page: recipient, date, letter text, sender, payee and remit-to address, header and
footer, column labels, and the line items. Amounts and the total are always calculated on the server.
A long list of line items continues on the next page.

## LaTeX

The backend image installs `texlive-latex-base`, `texlive-latex-recommended`, `texlive-fonts-recommended` and
`lmodern`. If `pdflatex` is missing, Download PDF is disabled but Download .tex still works.

The template only uses packages from that set. If you add a `\usepackage`, make sure the Dockerfiles and CI
install it.

## Template

`templates/invoice.tex.j2` is a Jinja2 template with its own delimiters:

- `\VAR{name}` prints a value. Values are escaped automatically, so don't escape by hand.
- `\BLOCK{ for x in xs } ... \BLOCK{ endfor }` and `\BLOCK{ if x } ... \BLOCK{ endif }` for loops and conditions.

The variables come from `render_tex()` in `backend/src/services/invoice_service.py`.
