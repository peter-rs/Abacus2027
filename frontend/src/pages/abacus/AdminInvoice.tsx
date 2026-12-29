import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { Helmet } from "react-helmet";
import { useParams } from "react-router-dom";

import DirectoryBreadcrumbs from "../components/DirectoryBreadcrumbs";
import MenuComponent from "../components/MenuComponent";

import "../../styling/AdminInvoice.scss";

// what GET /invoices/draft returns
type Draft = {
    letterhead: { header: string; footer: string[] };
    sender: { name: string; title: string; phone: string; email: string };
    date: string;
    recipient: { name: string; organization: string; addressLines: string[] };
    letter: { salutation: string; body: string; closing: string; signature: string };
    payment: { payee: string; instruction: string; remitTo: string[] };
    labels: Record<string, string>;
    items: { description: string; quantity: number; unitPrice: number }[];
};

type TeamInfo = {
    id: number;
    teamNumber: number;
    name: string;
    division: string | null;
    isOnline: boolean;
    memberCount: number;
    billable: boolean;
    reason: string;
};

type Meta = {
    usingExampleConfig: boolean;
    latexAvailable: boolean;
    logoFound: boolean;
    currencySymbol: string;
    teachers: { name: string; email: string }[];
    teams: TeamInfo[];
    limits: { fieldChars: number; bodyChars: number; blockLines: number; items: number; quantity: number };
};

type ItemRow = { description: string; quantity: string; unitPrice: string };

// keyed by the same dotted names the api uses in its field errors
type Values = Record<string, string>;

type PageError = { message: string; field?: string; detail?: string };

const SECTIONS = ["letterhead", "sender", "recipient", "letter", "payment", "labels"] as const;
const MULTI_LINE = new Set(["letterhead.footer", "recipient.addressLines", "payment.remitTo"]);
const RECIPIENT_FIELDS = ["recipient.name", "recipient.organization", "recipient.addressLines"];
const LETTER_FIELDS = ["date", "letter."];
const ISSUER_FIELDS = ["letterhead.", "sender.", "payment.", "labels."];

function draftToValues(draft: Draft): Values {
    const values: Values = { date: draft.date ?? "" };
    for (const section of SECTIONS) {
        for (const [key, value] of Object.entries(draft[section] ?? {})) {
            values[`${section}.${key}`] = Array.isArray(value) ? value.join("\n") : String(value ?? "");
        }
    }
    return values;
}

function draftToItems(draft: Draft): ItemRow[] {
    return (draft.items ?? []).map((item) => ({
        description: item.description,
        quantity: String(item.quantity),
        unitPrice: String(item.unitPrice),
    }));
}

function buildDraft(values: Values, items: ItemRow[]) {
    const draft: Record<string, any> = {
        items: items.map((item) => ({
            description: item.description,
            quantity: item.quantity.trim(),
            unitPrice: item.unitPrice.trim(),
        })),
    };
    for (const [path, value] of Object.entries(values)) {
        const [section, key] = path.split(".");
        if (!key) {
            draft[section] = value;
            continue;
        }
        draft[section] = draft[section] ?? {};
        draft[section][key] = MULTI_LINE.has(path) ? value.split("\n") : value;
    }
    return draft;
}

function toCents(text: string): number | null {
    const cleaned = text.replace(/,/g, "").trim();
    const amount = Number(cleaned);
    return cleaned === "" || !Number.isFinite(amount) ? null : Math.round(amount * 100);
}

function lineCents(item: ItemRow): number | null {
    const cents = toCents(item.unitPrice);
    const quantity = /^\d+$/.test(item.quantity.trim()) ? Number(item.quantity.trim()) : null;
    return cents === null || quantity === null ? null : cents * quantity;
}

// same style as the pdf: $80, $80.50, $1,250, -$20
function formatMoney(cents: number, symbol: string): string {
    const whole = Math.floor(Math.abs(cents) / 100).toLocaleString("en-US");
    const rest = Math.abs(cents) % 100;
    return `${cents < 0 ? "-" : ""}${symbol}${whole}${rest ? `.${String(rest).padStart(2, "0")}` : ""}`;
}

// can't read the api's file name across origins, so build the same one here
function invoiceFileName(schoolName: string, extension: string): string {
    const slug = schoolName.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60) || "School";
    const now = new Date();
    const day = [now.getFullYear(), now.getMonth() + 1, now.getDate()]
        .map((part) => String(part).padStart(2, "0"))
        .join("-");
    return `Invoice_${slug}_${day}.${extension}`;
}

async function readError(err: any, fallback: string): Promise<PageError> {
    const status = err?.response?.status;
    let data = err?.response?.data;
    if (data instanceof Blob) {
        // we ask for a blob, so errors come back as a blob too
        try {
            data = JSON.parse(await data.text());
        } catch {
            data = null;
        }
    }
    if (status === 401) return { message: "Your session has expired. Log in again." };
    if (status === 403) return { message: "You are not allowed to do that." };
    return { message: data?.message || fallback, field: data?.field, detail: data?.detail };
}

export default function AdminInvoice() {
    const apiBase = (import.meta.env.VITE_API_URL as string) || "";
    const { school_id } = useParams();
    const schoolId = Number(school_id) || 0;
    const storageKey = `ABACUS_INVOICE_RECIPIENT_${schoolId}`;

    const [schoolName, setSchoolName] = useState("");
    const [meta, setMeta] = useState<Meta | null>(null);
    const [defaults, setDefaults] = useState<Draft | null>(null);
    const [values, setValues] = useState<Values>({});
    const [items, setItems] = useState<ItemRow[]>([]);
    const [isLoading, setIsLoading] = useState(true);
    const [busy, setBusy] = useState("");
    const [error, setError] = useState<PageError | null>(null);
    const [notice, setNotice] = useState("");
    const [restored, setRestored] = useState(false);
    const [letterOpen, setLetterOpen] = useState(false);
    const [issuerOpen, setIssuerOpen] = useState(false);

    function authConfig() {
        const token = localStorage.getItem("AUTOTA_AUTH_TOKEN");
        return token ? { headers: { Authorization: `Bearer ${token}` } } : {};
    }

    function showError(info: PageError) {
        setError(info);
        const field = info.field || "";
        if (LETTER_FIELDS.some((prefix) => field.startsWith(prefix))) setLetterOpen(true);
        if (ISSUER_FIELDS.some((prefix) => field.startsWith(prefix))) setIssuerOpen(true);
    }

    useEffect(() => {
        let cancelled = false;

        async function load() {
            setIsLoading(true);
            setError(null);
            try {
                const res = await axios.get(`${apiBase}/invoices/draft`, {
                    ...authConfig(),
                    params: { school_id: schoolId },
                });
                if (cancelled) return;

                const draft = res.data.draft as Draft;
                const nextValues = draftToValues(draft);

                // the address isn't stored on the server, restore what this browser used last time
                let wasRestored = false;
                try {
                    const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
                    for (const field of RECIPIENT_FIELDS) {
                        if (saved && typeof saved[field] === "string") {
                            nextValues[field] = saved[field];
                            wasRestored = true;
                        }
                    }
                } catch {
                    // ignore a bad saved entry
                }

                setSchoolName(res.data.school?.name || "");
                setMeta(res.data.meta as Meta);
                setDefaults(draft);
                setValues(nextValues);
                setItems(draftToItems(draft));
                setRestored(wasRestored);
            } catch (err: any) {
                if (!cancelled) setError(await readError(err, "Failed to load the invoice."));
            } finally {
                if (!cancelled) setIsLoading(false);
            }
        }

        load();
        return () => {
            cancelled = true;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [apiBase, schoolId]);

    const symbol = meta?.currencySymbol || "$";
    const totalCents = useMemo(
        () => items.reduce((sum, item) => sum + (lineCents(item) ?? 0), 0),
        [items]
    );
    const skippedTeams = (meta?.teams || []).filter((team) => !team.billable);

    function setValue(path: string, value: string) {
        setValues((prev) => ({ ...prev, [path]: value }));
    }

    function setItem(index: number, key: keyof ItemRow, value: string) {
        setItems((prev) => prev.map((item, i) => (i === index ? { ...item, [key]: value } : item)));
    }

    function forgetRecipient() {
        localStorage.removeItem(storageKey);
        setRestored(false);
        if (defaults) {
            const fresh = draftToValues(defaults);
            setValues((prev) => {
                const next = { ...prev };
                for (const field of RECIPIENT_FIELDS) next[field] = fresh[field];
                return next;
            });
        }
    }

    function resetToDefaults() {
        if (!defaults) return;
        if (!window.confirm("Reset the line items and all wording to the defaults? The recipient is kept.")) return;
        const fresh = draftToValues(defaults);
        setValues((prev) => {
            for (const field of RECIPIENT_FIELDS) fresh[field] = prev[field];
            return fresh;
        });
        setItems(draftToItems(defaults));
        setError(null);
        setNotice("Defaults restored.");
    }

    async function generate(kind: "pdf" | "tex", preview = false) {
        setError(null);
        setNotice("");

        if (!(values["recipient.addressLines"] || "").trim()) {
            showError({ message: "Recipient address is required.", field: "recipient.addressLines" });
            return;
        }

        // open the tab before the request or the browser blocks it as a pop-up
        const previewTab = preview ? window.open("", "_blank") : null;

        setBusy(preview ? "preview" : kind);
        try {
            const res = await axios.post(
                `${apiBase}/invoices/${kind}`,
                { school_id: schoolId, draft: buildDraft(values, items) },
                { ...authConfig(), responseType: "blob" }
            );
            const blob = new Blob([res.data], { type: kind === "pdf" ? "application/pdf" : "application/x-tex" });
            const url = URL.createObjectURL(blob);

            if (previewTab) {
                previewTab.location.href = url;
                window.setTimeout(() => URL.revokeObjectURL(url), 60000);
            } else {
                const anchor = document.createElement("a");
                anchor.href = url;
                anchor.download = invoiceFileName(schoolName, kind);
                document.body.appendChild(anchor);
                anchor.click();
                document.body.removeChild(anchor);
                URL.revokeObjectURL(url);
                setNotice(preview ? "Pop-up blocked, so the invoice was downloaded instead." : "Invoice downloaded.");
            }

            // saving the recipient is optional, don't fail the invoice if localStorage is full or blocked
            try {
                const saved: Values = {};
                for (const field of RECIPIENT_FIELDS) saved[field] = values[field] || "";
                localStorage.setItem(storageKey, JSON.stringify(saved));
            } catch {
                // not saved this time
            }
        } catch (err: any) {
            previewTab?.close();
            showError(await readError(err, "Could not create the invoice."));
        } finally {
            setBusy("");
        }
    }

    const invalid = (path: string) => (error?.field === path ? " inv-input--invalid" : "");

    // plain functions instead of components so inputs keep focus while typing
    function textField(path: string, label: string, options: { hint?: string; list?: string; required?: boolean } = {}) {
        const id = `inv-${path.replace(/\W+/g, "-")}`;
        return (
            <div className="inv-field" key={path}>
                <label className="inv-label" htmlFor={id}>
                    {label}
                    {options.required ? <span className="inv-required"> (required)</span> : null}
                </label>
                <input
                    id={id}
                    className={`inv-input${invalid(path)}`}
                    value={values[path] ?? ""}
                    maxLength={meta?.limits.fieldChars}
                    list={options.list}
                    autoComplete="off"
                    onChange={(e) => setValue(path, e.target.value)}
                />
                {options.hint ? <div className="inv-hint">{options.hint}</div> : null}
            </div>
        );
    }

    function areaField(path: string, label: string, options: { hint?: string; rows?: number; placeholder?: string; required?: boolean } = {}) {
        const id = `inv-${path.replace(/\W+/g, "-")}`;
        return (
            <div className="inv-field" key={path}>
                <label className="inv-label" htmlFor={id}>
                    {label}
                    {options.required ? <span className="inv-required"> (required)</span> : null}
                </label>
                <textarea
                    id={id}
                    className={`inv-input inv-input--area${invalid(path)}`}
                    rows={options.rows ?? 4}
                    placeholder={options.placeholder}
                    value={values[path] ?? ""}
                    onChange={(e) => setValue(path, e.target.value)}
                />
                {options.hint ? <div className="inv-hint">{options.hint}</div> : null}
            </div>
        );
    }

    const ready = !isLoading && meta !== null && defaults !== null;
    const maxItems = meta?.limits.items ?? 20;

    return (
        <>
            <Helmet>
                <title>[Admin] Invoice</title>
            </Helmet>

            <MenuComponent />

            <div className="inv-root">
                <DirectoryBreadcrumbs
                    items={[
                        { label: "Admin Menu", to: "/admin" },
                        { label: "School List", to: "/admin/schools" },
                        { label: "Invoice" },
                    ]}
                    trailingSeparator={true}
                />

                <div className="pageTitle">Invoice{schoolName ? `: ${schoolName}` : ""}</div>

                <div className="inv-content">
                    {isLoading ? <div className="inv-banner">Loading...</div> : null}

                    {ready && meta.usingExampleConfig ? (
                        <div className="inv-banner inv-banner--warn" role="status">
                            <strong>Placeholder issuer details are in use.</strong> This server has no{" "}
                            <code>backend/invoicing/invoice.yaml</code>, so the invoice shows example names and
                            addresses. Create that file before sending an invoice to a school.
                        </div>
                    ) : null}

                    {ready && !meta.latexAvailable ? (
                        <div className="inv-banner inv-banner--warn" role="status">
                            <strong>PDF creation is unavailable.</strong> LaTeX is not installed on the server.
                            Rebuild the backend image, or download the .tex source and compile it yourself.
                        </div>
                    ) : null}

                    {ready && !meta.logoFound ? (
                        <div className="inv-banner" role="status">
                            No logo file was found on the server, so the university name is printed in its place.
                        </div>
                    ) : null}

                    {ready ? (
                        <form
                            className="inv-form"
                            onSubmit={(e) => {
                                e.preventDefault();
                                generate("pdf");
                            }}
                        >
                            <section className="inv-card">
                                <h2 className="inv-card__title">Recipient</h2>
                                <div className="inv-hint">
                                    Abacus does not store school addresses. What you enter here is remembered in
                                    this browser after you create an invoice.
                                </div>

                                {restored ? (
                                    <div className="inv-restored">
                                        Filled in from the last invoice made for this school in this browser.{" "}
                                        <button type="button" className="inv-link" onClick={forgetRecipient}>
                                            Forget it
                                        </button>
                                    </div>
                                ) : null}

                                <div className="inv-grid">
                                    {textField("recipient.name", "Contact name", { list: "inv-teachers" })}
                                    {textField("recipient.organization", "Organization", { required: true })}
                                </div>
                                <datalist id="inv-teachers">
                                    {meta.teachers
                                        .filter((teacher) => teacher.name)
                                        .map((teacher) => (
                                            <option key={`${teacher.name}-${teacher.email}`} value={teacher.name} />
                                        ))}
                                </datalist>

                                {areaField("recipient.addressLines", "Mailing address", {
                                    required: true,
                                    rows: 3,
                                    placeholder: "Street address\nCity, State ZIP",
                                    hint: `One line per row, up to ${meta.limits.blockLines}.`,
                                })}
                            </section>

                            <section className="inv-card">
                                <h2 className="inv-card__title">Line items</h2>

                                <div className="inv-items">
                                    <div className="inv-items__head" aria-hidden="true">
                                        <span>Description</span>
                                        <span>Quantity</span>
                                        <span>Unit price</span>
                                        <span className="inv-items__amount">Amount</span>
                                        <span />
                                    </div>

                                    {items.map((item, index) => {
                                        const cents = lineCents(item);
                                        return (
                                            <div className="inv-items__row" key={index}>
                                                <input
                                                    className={`inv-input${invalid(`items[${index}].description`)}`}
                                                    aria-label={`Line ${index + 1} description`}
                                                    value={item.description}
                                                    maxLength={meta.limits.fieldChars}
                                                    onChange={(e) => setItem(index, "description", e.target.value)}
                                                />
                                                <input
                                                    className={`inv-input inv-input--num${invalid(`items[${index}].quantity`)}`}
                                                    aria-label={`Line ${index + 1} quantity`}
                                                    inputMode="numeric"
                                                    value={item.quantity}
                                                    onChange={(e) => setItem(index, "quantity", e.target.value)}
                                                />
                                                <input
                                                    className={`inv-input inv-input--num${invalid(`items[${index}].unitPrice`)}`}
                                                    aria-label={`Line ${index + 1} unit price`}
                                                    inputMode="decimal"
                                                    value={item.unitPrice}
                                                    onChange={(e) => setItem(index, "unitPrice", e.target.value)}
                                                />
                                                <span className="inv-items__amount">
                                                    {cents === null ? "-" : formatMoney(cents, symbol)}
                                                </span>
                                                <button
                                                    type="button"
                                                    className="inv-remove"
                                                    aria-label={`Remove line ${index + 1}`}
                                                    title="Remove line"
                                                    onClick={() => setItems((prev) => prev.filter((_, i) => i !== index))}
                                                >
                                                    ✕
                                                </button>
                                            </div>
                                        );
                                    })}

                                    {items.length === 0 ? (
                                        <div className="inv-items__empty">
                                            No billable teams yet. Add a line to bill something by hand.
                                        </div>
                                    ) : null}

                                    <div className="inv-items__foot">
                                        <button
                                            type="button"
                                            className="inv-button"
                                            disabled={items.length >= maxItems}
                                            onClick={() =>
                                                setItems((prev) => [...prev, { description: "", quantity: "1", unitPrice: "" }])
                                            }
                                        >
                                            Add line
                                        </button>
                                        <div className="inv-total">
                                            <span>{values["labels.total"] || "Total"}</span>
                                            <strong>{formatMoney(totalCents, symbol)}</strong>
                                        </div>
                                    </div>
                                </div>

                                <div className="inv-hint">
                                    Use a negative unit price for a discount or credit. Lines are filled in from the
                                    school's teams and the prices in the server's invoice settings.
                                </div>

                                {skippedTeams.length > 0 ? (
                                    <div className="inv-banner inv-banner--note">
                                        Not billed by default:{" "}
                                        {skippedTeams
                                            .map((team) => `${team.name || `Team ${team.teamNumber}`} (${team.reason.toLowerCase()})`)
                                            .join(", ")}
                                        .
                                    </div>
                                ) : null}

                                <details className="inv-teams">
                                    <summary>Teams on file ({meta.teams.length})</summary>
                                    {meta.teams.length === 0 ? (
                                        <div className="inv-hint">This school has no teams.</div>
                                    ) : (
                                        <table className="inv-teams__table">
                                            <thead>
                                                <tr>
                                                    <th>Team</th>
                                                    <th>Division</th>
                                                    <th>Attendance</th>
                                                    <th>Students</th>
                                                    <th>Billed</th>
                                                </tr>
                                            </thead>
                                            <tbody>
                                                {meta.teams.map((team) => (
                                                    <tr key={team.id}>
                                                        <td>{team.name || `Team ${team.teamNumber}`}</td>
                                                        <td>{team.division || "-"}</td>
                                                        <td>{team.isOnline ? "Virtual" : "In-person"}</td>
                                                        <td>{team.memberCount}</td>
                                                        <td>{team.billable ? "Yes" : `No: ${team.reason.toLowerCase()}`}</td>
                                                    </tr>
                                                ))}
                                            </tbody>
                                        </table>
                                    )}
                                </details>
                            </section>

                            <details
                                className="inv-card"
                                open={letterOpen}
                                onToggle={(e) => setLetterOpen((e.currentTarget as HTMLDetailsElement).open)}
                            >
                                <summary className="inv-card__title">Letter text</summary>
                                <div className="inv-grid">
                                    {textField("date", "Date")}
                                    {textField("letter.salutation", "Salutation")}
                                </div>
                                {areaField("letter.body", "Body", {
                                    rows: 4,
                                    hint: "Leave a blank line between paragraphs.",
                                })}
                                <div className="inv-grid">
                                    {textField("letter.closing", "Closing")}
                                    {textField("letter.signature", "Signature")}
                                </div>
                            </details>

                            <details
                                className="inv-card"
                                open={issuerOpen}
                                onToggle={(e) => setIssuerOpen((e.currentTarget as HTMLDetailsElement).open)}
                            >
                                <summary className="inv-card__title">Issuer, letterhead and labels</summary>
                                <div className="inv-hint">
                                    These come from the server's invoice settings. Changes here apply to this invoice
                                    only.
                                </div>

                                {textField("letterhead.header", "Header line")}
                                {areaField("letterhead.footer", "Footer", {
                                    rows: 5,
                                    hint: "One entry per row. They print side by side at the bottom of the page.",
                                })}

                                <div className="inv-grid">
                                    {textField("sender.name", "Sender name")}
                                    {textField("sender.title", "Sender title")}
                                    {textField("sender.phone", "Sender phone")}
                                    {textField("sender.email", "Sender email")}
                                </div>

                                <div className="inv-grid">
                                    {textField("payment.payee", "Payee")}
                                    {textField("payment.instruction", "Payment instruction", {
                                        hint: "{payee} is replaced with the payee, in bold.",
                                    })}
                                </div>
                                {areaField("payment.remitTo", "Send payment to", { rows: 4, hint: "One line per row." })}

                                <div className="inv-grid inv-grid--three">
                                    {textField("labels.invoiceTo", "\"Invoice to\" label")}
                                    {textField("labels.description", "Description column")}
                                    {textField("labels.quantity", "Quantity column")}
                                    {textField("labels.unitPrice", "Unit price column")}
                                    {textField("labels.amount", "Amount column")}
                                    {textField("labels.total", "Total label")}
                                </div>
                            </details>

                            {error ? (
                                <div className="inv-banner inv-banner--error" role="alert">
                                    {error.message}
                                    {error.detail ? (
                                        <details className="inv-detail">
                                            <summary>Technical details</summary>
                                            <pre>{error.detail}</pre>
                                        </details>
                                    ) : null}
                                </div>
                            ) : null}
                            {notice ? (
                                <div className="inv-banner inv-banner--ok" role="status">
                                    {notice}
                                </div>
                            ) : null}

                            <div className="inv-actions">
                                <button
                                    type="submit"
                                    className="inv-button inv-button--primary"
                                    disabled={busy !== "" || !meta.latexAvailable}
                                >
                                    {busy === "pdf" ? "Creating..." : "Download PDF"}
                                </button>
                                <button
                                    type="button"
                                    className="inv-button"
                                    disabled={busy !== "" || !meta.latexAvailable}
                                    onClick={() => generate("pdf", true)}
                                >
                                    {busy === "preview" ? "Creating..." : "Preview"}
                                </button>
                                <button
                                    type="button"
                                    className="inv-button"
                                    disabled={busy !== ""}
                                    onClick={() => generate("tex")}
                                >
                                    {busy === "tex" ? "Creating..." : "Download .tex"}
                                </button>
                                <button
                                    type="button"
                                    className="inv-button inv-button--quiet"
                                    disabled={busy !== ""}
                                    onClick={resetToDefaults}
                                >
                                    Reset to defaults
                                </button>
                            </div>
                        </form>
                    ) : null}

                    {!ready && error ? (
                        <div className="inv-banner inv-banner--error" role="alert">
                            {error.message}
                        </div>
                    ) : null}
                </div>
            </div>
        </>
    );
}
