from evident.verify import check_quote

SRC = "Rx\nTab. Telvanta 40 (Telmisartan 40 mg) — 1 OD x 30 days\nReview after 1 month"


def test_exact():
    assert check_quote("Telmisartan 40 mg", SRC).method == "exact"


def test_normalised_case_whitespace_and_dash():
    qc = check_quote("tab. telvanta 40 (telmisartan 40 mg) - 1 od   x 30 days", SRC)
    assert qc.found and qc.method == "normalised"


def test_fuzzy_small_typo():
    qc = check_quote("Tab. Telvanta 40 (Telmisartan 40mg) — 1 OD x 30 days", SRC)
    assert qc.found and qc.method == "fuzzy" and qc.score >= 90


def test_fabricated_quote_rejected():
    qc = check_quote("Diagnosed with essential hypertension", SRC)
    assert not qc.found and qc.method == "none"


def test_empty_quote_rejected():
    assert not check_quote("   ", SRC).found
