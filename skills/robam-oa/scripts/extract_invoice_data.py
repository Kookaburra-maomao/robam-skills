#!/usr/bin/env python3
"""Read Chinese invoice PDF text locally and emit reviewable JSON.

Requires pdfplumber. No OCR, uploads, project matching, or reimbursement totals
are performed. Invoice identifiers are strings; monetary values use Decimal.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys
import unicodedata


NUMBER_LABEL = re.compile(
    r"发\s*票\s*(?:号\s*码|编\s*号)\s*[:：]?\s*"
    r"([0-9](?:[ \t]*[0-9]){7,19})(?![ \t]*[0-9])"
)
MONEY = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\.[0-9]{2}(?![0-9])"
MONEY_PATTERN = re.compile(MONEY)
SMALL_TOTAL = re.compile(r"小\s*写\s*[)）]?\s*[:：]?\s*[¥￥]?\s*(" + MONEY + r")")


def unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def money_string(value: str) -> str:
    """Normalize only already-recognized two-decimal amounts, without floats."""
    try:
        amount = Decimal(value.replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError("Invalid monetary token") from exc
    if not amount.is_finite():
        raise ValueError("Non-finite monetary token")
    return format(amount, ".2f")


def parse_pages(page_texts: list[str]) -> dict:
    """Extract labeled fields, refusing ambiguous or unlabeled identifiers."""
    numbers: list[str] = []
    gross: list[str] = []
    net: list[str] = []
    tax: list[str] = []
    unlabeled_numbers: list[str] = []
    evidence: list[dict] = []
    warnings: list[str] = []
    review = False
    text_present = False

    for page_number, raw_text in enumerate(page_texts, start=1):
        text = unicodedata.normalize("NFKC", raw_text or "")
        text_present = text_present or bool(text.strip())
        for match in NUMBER_LABEL.finditer(text):
            number = re.sub(r"[ \t]", "", match.group(1))
            if len(number) not in (8, 20):
                warnings.append("An invoice-number label has an unsupported digit count; review the PDF.")
                review = True
                continue
            numbers.append(number)
            evidence.append({"page": page_number, "field": "invoice_number", "text": match.group(0).strip()})

        # Unlabeled 20-digit numbers are possible clues only, never an answer.
        unlabeled_numbers.extend(re.findall(r"(?<![0-9])[0-9]{20}(?![0-9])", text))
        lines = text.splitlines()
        for index, line in enumerate(lines):
            compact = re.sub(r"\s", "", line)
            if "价税合计" in compact:
                # The small-writing amount can occur on the following line.
                block = "\n".join(lines[index : index + 2])
                matches = list(SMALL_TOTAL.finditer(block))
                values = [money_string(match.group(1)) for match in matches]
                if not values:
                    # Accept a single currency-prefixed amount on this labeled
                    # line; never derive the gross total from item unit prices.
                    values = [
                        money_string(value)
                        for value in re.findall(r"[¥￥]\s*(" + MONEY + r")", line)
                    ]
                if values:
                    gross.extend(values)
                    evidence.append({"page": page_number, "field": "amount_including_tax", "text": block.strip()})
            elif compact.startswith("合计"):
                values = MONEY_PATTERN.findall(line)
                # A two-column total row represents amount and tax. Unknown
                # or exemption markers are not silently converted to zero.
                if len(values) == 2:
                    net.append(money_string(values[0]))
                    tax.append(money_string(values[1]))
                    evidence.append({"page": page_number, "field": "net_and_tax_totals", "text": line.strip()})
                elif values:
                    warnings.append("The amount/tax total row is not a clear two-amount pair; net and tax were not inferred.")

    numbers, gross, net, tax = map(unique, (numbers, gross, net, tax))
    number = numbers[0] if len(numbers) == 1 else None
    gross_value = gross[0] if len(gross) == 1 else None
    net_value = net[0] if len(net) == 1 else None
    tax_value = tax[0] if len(tax) == 1 else None

    if not text_present:
        warnings.append("No text layer was extracted; use local OCR or visually review the PDF.")
        review = True
    if len(numbers) != 1:
        warnings.append("No unique labeled invoice number; review the PDF instead of using the filename or guessing.")
        review = True
    if len(gross) != 1:
        warnings.append("No unique labeled tax-inclusive total; review the PDF.")
        review = True
    if len(net) > 1 or len(tax) > 1:
        warnings.append("Multiple net/tax totals found; the PDF may contain multiple invoices.")
        review = True
    if net_value is None or tax_value is None:
        warnings.append("Net amount or tax amount is unconfirmed; missing values were not replaced with zero.")
        review = True
    if all(value is not None for value in (gross_value, net_value, tax_value)):
        if Decimal(net_value) + Decimal(tax_value) != Decimal(gross_value):
            warnings.append("Net amount plus tax does not equal the tax-inclusive total; review all amounts.")
            review = True
    if gross_value is not None and Decimal(gross_value) <= 0:
        warnings.append("The tax-inclusive total is non-positive; do not treat it as a normal reimbursement invoice.")
        review = True

    return {
        "status": "needs_review" if review else "ok",
        "invoice_number": number,
        "invoice_last8": number[-8:] if number is not None else None,
        "amount_including_tax": gross_value,
        "amount_excluding_tax": net_value,
        "tax_amount": tax_value,
        "candidates": {
            "invoice_numbers": numbers,
            "unlabeled_20_digit_numbers": [value for value in unique(unlabeled_numbers) if value not in numbers],
            "amounts_including_tax": gross,
            "amounts_excluding_tax": net,
            "tax_amounts": tax,
        },
        "evidence": evidence,
        "warnings": unique(warnings),
    }


def read_pdf(path: Path) -> dict:
    source = str(path.expanduser().resolve())
    try:
        import pdfplumber

        with pdfplumber.open(source) as pdf:
            page_texts = [page.extract_text() or "" for page in pdf.pages]
        result = parse_pages(page_texts)
        return {"source_file": source, "page_count": len(page_texts), "text_extraction": "pdfplumber", **result}
    except Exception as exc:
        # A bad file must not prevent the remaining attachments being read.
        return {
            "source_file": source,
            "status": "error",
            "invoice_number": None,
            "invoice_last8": None,
            "amount_including_tax": None,
            "amount_excluding_tax": None,
            "tax_amount": None,
            "error": {"type": type(exc).__name__, "message": str(exc)},
            "warnings": ["File was not parsed; no values were inferred from its filename."],
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdfs", type=Path, nargs="+", help="One or more local invoice PDF files")
    args = parser.parse_args(argv)
    invoices = [read_pdf(path) for path in args.pdfs]
    by_number: dict[str, list[int]] = defaultdict(list)
    for index, invoice in enumerate(invoices):
        if invoice["invoice_number"] is not None:
            by_number[invoice["invoice_number"]].append(index)
    duplicates = []
    for number, indexes in by_number.items():
        if len(indexes) > 1:
            duplicates.append({"invoice_number": number, "source_files": [invoices[i]["source_file"] for i in indexes]})
            for index in indexes:
                invoices[index]["status"] = "needs_review"
                invoices[index]["warnings"].append("The full invoice number also occurs in another input file; do not reimburse it twice.")
    json.dump(
        {
            "invoices": invoices,
            "duplicates": duplicates,
            "notes": [
                "The last eight digits are a search key, not a unique invoice identity.",
                "No reimbursement or project totals have been calculated; verify PDF values against OA results before selection.",
            ],
        },
        sys.stdout,
        ensure_ascii=False,
        indent=2,
    )
    sys.stdout.write("\n")
    return 1 if any(invoice["status"] == "error" for invoice in invoices) else 0


if __name__ == "__main__":
    raise SystemExit(main())
