import random
from datetime import date, timedelta

from faker import Faker

from invoice_pipeline.schema import Invoice, TaxLine


def random_invoice(rng: random.Random) -> Invoice:
    fake = Faker("ja_JP")
    fake.seed_instance(rng.randrange(2**32))
    rates = rng.choice([(10,), (8,), (8, 10)])
    lines = []
    for rate in rates:
        taxable = rng.randrange(1_000, 500_000)
        lines.append(TaxLine(rate=rate, taxable_amount=taxable, tax_amount=taxable * rate // 100))
    issue = date(2024, 1, 1) + timedelta(days=rng.randrange(900))
    reg = None if rng.random() < 0.1 else "T" + "".join(str(rng.randrange(10)) for _ in range(13))
    return Invoice(
        issuer_name=fake.company(),
        registration_number=reg,
        issue_date=issue,
        due_date=issue + timedelta(days=rng.randrange(14, 61)),
        total_amount=sum(t.taxable_amount + t.tax_amount for t in lines),
        tax_lines=lines,
    )
