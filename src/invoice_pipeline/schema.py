from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class TaxLine(BaseModel):
    rate: Literal[8, 10] = Field(description="Consumption tax rate in percent")
    taxable_amount: int = Field(description="Taxable amount for this rate, integer yen, tax excluded")
    tax_amount: int = Field(description="Consumption tax for this rate, integer yen")


class Invoice(BaseModel):
    issuer_name: str = Field(description="Name of the company that issued the invoice")
    # Format (T + 13 digits) is checked by week-2 validation rules, not here, so bad OCR still parses.
    registration_number: str | None = Field(description="Qualified invoice issuer registration number, e.g. T1234567890123")
    issue_date: date
    due_date: date | None
    total_amount: int = Field(description="Total amount billed, integer yen, tax included")
    tax_lines: list[TaxLine] = Field(description="One entry per tax rate that appears on the invoice")
