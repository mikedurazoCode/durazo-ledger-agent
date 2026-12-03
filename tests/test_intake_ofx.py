"""OFX parser tests. All data below is synthetic; no client data."""
import datetime as dt
from decimal import Decimal

import pytest

from ledger.intake import OFXError, TieOutStatus, parse_ofx_bytes, parse_ofx_file, tie_out

SGML_HEADER = (
    "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nSECURITY:NONE\r\nENCODING:USASCII\r\n"
    "CHARSET:1252\r\nCOMPRESSION:NONE\r\nOLDFILEUID:NONE\r\nNEWFILEUID:NONE\r\n\r\n"
)


def sgml_bank(trns: str, *, ledger="150.00", asof="20260131120000.000",
              dtend="20260131", code="0") -> bytes:
    # Layout quirks copied from a real credit-union export: blank line after
    # TRNAMT, NAME with a trailing space, MEMO not indented, CRLF and LF mixed.
    return (SGML_HEADER + f"""<OFX>
\t<SIGNONMSGSRSV1>
\t\t<SONRS>
\t\t\t<STATUS>
\t\t\t\t<CODE>0
\t\t\t\t<SEVERITY>INFO
\t\t\t</STATUS>
\t\t\t<DTSERVER>20260201000000.000
\t\t\t<FI>
\t\t\t\t<ORG>99
\t\t\t\t<FID>99
\t\t\t</FI>
\t\t</SONRS>
\t</SIGNONMSGSRSV1>
\t<BANKMSGSRSV1>
\t\t<STMTTRNRS>
\t\t\t<TRNUID>1
\t\t\t<STATUS>
\t\t\t\t<CODE>{code}
\t\t\t\t<SEVERITY>INFO
\t\t\t</STATUS>
\t\t\t<STMTRS>
\t\t\t\t<CURDEF>USD
\t\t\t\t<BANKACCTFROM>
\t\t\t\t\t<BANKID>USA
\t\t\t\t\t<ACCTID>0000-S0001
\t\t\t\t\t<ACCTTYPE>CHECKING
\t\t\t\t</BANKACCTFROM>
\t\t\t\t<BANKTRANLIST>
\t\t\t\t\t<DTSTART>20260101
\t\t\t\t\t<DTEND>{dtend}
{trns}
\t\t\t\t</BANKTRANLIST>
\t\t\t\t<LEDGERBAL>
\t\t\t\t<BALAMT>{ledger}</BALAMT>
\t\t\t\t<DTASOF>{asof}</DTASOF>
\t\t\t\t</LEDGERBAL>
\t\t\t\t<AVAILBAL>
\t\t\t\t<BALAMT>140.00</BALAMT>
\t\t\t\t<DTASOF>{asof}</DTASOF>
\t\t\t\t</AVAILBAL>
\t\t\t</STMTRS>
\t\t</STMTTRNRS>
\t</BANKMSGSRSV1>
</OFX>
""").encode("cp1252")


def trn(trntype, posted, amount, fitid, name, memo, check=None):
    chk = f"\t\t\t\t\t\t<CHECKNUM>{check}\n" if check else ""
    return (f"\t\t\t\t\t<STMTTRN>\n\t\t\t\t\t\t<TRNTYPE>{trntype}\n\t\t\t\t\t\t<DTPOSTED>{posted}\n"
            f"\t\t\t\t\t\t<TRNAMT>{amount}\n\n\t\t\t\t\t\t<FITID>{fitid}\n{chk}"
            f"\t\t\t\t\t\t<NAME>{name}\n<MEMO>{memo}\n\t\t\t\t\t</STMTTRN>")


TWO = "\n".join([
    trn("CREDIT", "20260115000000.000[-07:MST]", "200.00", "F1", "ACH Deposit EXAMPLE FREIGHT ",
        "ACH Deposit EXAMPLE FREIGHT CO DAILY"),
    trn("DEBIT", "20260120000000.000[-07:MST]", "-50.00", "F2", "Debit Card purch EXAMPLE FUEL ",
        "Debit Card purch EXAMPLE FUEL 123 SOMEWHERE UT"),
])


def test_parses_sgml_statement_fields():
    [s] = parse_ofx_bytes(sgml_bank(TWO), "sample.ofx")
    assert s.kind == "bank"
    assert s.account_id == "0000-S0001" and s.account_type == "CHECKING"
    assert s.account_ref == "99:0000-S0001"
    assert (s.dt_start, s.dt_end) == (dt.date(2026, 1, 1), dt.date(2026, 1, 31))
    assert s.ledger_balance == Decimal("150.00") and s.available_balance == Decimal("140.00")
    assert s.ledger_balance_asof == dt.date(2026, 1, 31)
    assert len(s.transactions) == 2
    t0, t1 = s.transactions
    assert t0.amount == Decimal("200.00") and isinstance(t0.amount, Decimal)
    assert t1.amount == Decimal("-50.00")
    assert t0.name == "ACH Deposit EXAMPLE FREIGHT"            # trailing space is not data
    assert t0.memo == "ACH Deposit EXAMPLE FREIGHT CO DAILY"   # unindented MEMO still read
    assert t0.fitid == "F1" and t0.trntype == "CREDIT"
    assert t0.raw_descriptor == "ACH Deposit EXAMPLE FREIGHT | ACH Deposit EXAMPLE FREIGHT CO DAILY"
    assert s.activity == Decimal("150.00")


@pytest.mark.parametrize("raw,expected", [
    ("20261130000000.000[-07:MST]", dt.date(2026, 11, 30)),
    ("20261130200000.000[-05:EST]", dt.date(2026, 11, 30)),   # ofxparse would say Dec 1
    ("20261201060000[+10:AEST]", dt.date(2026, 12, 1)),       # ofxparse would say Nov 30
    ("20261130", dt.date(2026, 11, 30)),
])
def test_posting_date_is_bank_local_never_shifted(raw, expected):
    [s] = parse_ofx_bytes(sgml_bank(trn("DEBIT", raw, "-1.00", "X", "N", "M")))
    assert s.transactions[0].date_posted == expected
    assert s.transactions[0].date_posted_raw == raw


def test_check_number_and_entities():
    body = trn("CHECK", "20260110", "-75.25", "C1", "Check 1001 A &amp; B", "Check", check="1001")
    [s] = parse_ofx_bytes(sgml_bank(body))
    assert s.transactions[0].check_no == "1001"
    assert s.transactions[0].name == "Check 1001 A & B"


def test_txn_id_stable_and_unique_for_identical_lines():
    same = "\n".join([trn("DEBIT", "20260110", "-5.00", "", "SAME", "SAME")] * 2)
    data = sgml_bank(same)
    a = parse_ofx_bytes(data)[0].transactions
    b = parse_ofx_bytes(data)[0].transactions
    assert [t.txn_id for t in a] == [t.txn_id for t in b]          # reproducible
    assert a[0].txn_id != a[1].txn_id                               # row position differs
    assert a[0].fitid is None


def test_empty_sgml_name_does_not_swallow_memo():
    [s] = parse_ofx_bytes(sgml_bank(trn("DEBIT", "20260110", "-5.00", "X", "", "KEPT MEMO")))
    t = s.transactions[0]
    assert (t.name, t.memo, t.fitid) == ("", "KEPT MEMO", "X")


def test_empty_statement_has_no_transactions():
    [s] = parse_ofx_bytes(sgml_bank("", ledger="0.00"))
    assert s.transactions == () and s.activity == Decimal("0")


def test_error_status_raises():
    with pytest.raises(OFXError, match="status 2000"):
        parse_ofx_bytes(sgml_bank(TWO, code="2000"))


@pytest.mark.parametrize("bad", ["12.3.4", "abc", "", "1,234.56"])
def test_bad_amount_raises(bad):
    with pytest.raises(OFXError, match="TRNAMT"):
        parse_ofx_bytes(sgml_bank(trn("DEBIT", "20260110", bad, "X", "N", "M")))


def test_bad_date_raises():
    with pytest.raises(OFXError, match="DTPOSTED"):
        parse_ofx_bytes(sgml_bank(trn("DEBIT", "2026-01-10", "-1.00", "X", "N", "M")))


def test_not_ofx_raises():
    with pytest.raises(OFXError):
        parse_ofx_bytes(b"date,amount\n2026-01-01,1.00\n")


XML_CARD = b"""<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>
<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>
<DTSERVER>20260201</DTSERVER><FI><ORG>EXAMPLEBANK</ORG><FID>1</FID></FI></SONRS></SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>
<CCSTMTRS><CURDEF>USD</CURDEF><CCACCTFROM><ACCTID>XXXX1111</ACCTID></CCACCTFROM>
<BANKTRANLIST><DTSTART>20260101</DTSTART><DTEND>20260131</DTEND>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260105</DTPOSTED><TRNAMT>-30.10</TRNAMT><FITID>A1</FITID>
<NAME>EXAMPLE TIRES</NAME><MEMO></MEMO></STMTTRN>
<STMTTRN><TRNTYPE>CREDIT</TRNTYPE><DTPOSTED>20260125</DTPOSTED><TRNAMT>30.10</TRNAMT><FITID>A2</FITID>
<PAYEE><NAME>PAYMENT THANK YOU</NAME></PAYEE></STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>-10.00</BALAMT><DTASOF>20260131</DTASOF></LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>
"""


def test_parses_xml_credit_card_with_empty_memo_and_payee():
    [s] = parse_ofx_bytes(XML_CARD)
    assert s.kind == "creditcard" and s.account_id == "XXXX1111" and s.account_type is None
    assert [t.amount for t in s.transactions] == [Decimal("-30.10"), Decimal("30.10")]
    assert s.transactions[0].memo == ""
    assert s.transactions[1].name == "PAYMENT THANK YOU"
    assert s.ledger_balance == Decimal("-10.00")


def test_parse_file_records_name_and_hash(tmp_path):
    p = tmp_path / "sample.ofx"
    p.write_bytes(sgml_bank(TWO))
    [s] = parse_ofx_file(p)
    assert s.source_name == "sample.ofx" and len(s.source_sha256) == 64


# ------------------------------------------------------------------ tie-out
def test_tie_out_tied():
    [s] = parse_ofx_bytes(sgml_bank(TWO, ledger="150.00"))
    r = tie_out(s, Decimal("0.00"))
    assert r.status is TieOutStatus.TIED and r.passes and r.difference == 0


def test_tie_out_out_of_balance_reports_difference():
    [s] = parse_ofx_bytes(sgml_bank(TWO, ledger="150.00"))
    r = tie_out(s, Decimal("0.01"))
    assert r.status is TieOutStatus.OUT_OF_BALANCE and not r.passes
    assert r.difference == Decimal("0.01")


def test_tie_out_without_opening_is_derived_not_passed():
    [s] = parse_ofx_bytes(sgml_bank(TWO, ledger="1150.00"))
    r = tie_out(s)
    assert r.status is TieOutStatus.OPENING_DERIVED and not r.passes
    assert r.opening == Decimal("1000.00")


def test_tie_out_balance_dated_after_period_end_is_flagged():
    # The real-world case: file ends Nov 30, balance taken on Dec 2.
    [s] = parse_ofx_bytes(sgml_bank(TWO, asof="20260202202118.698", dtend="20260131"))
    r = tie_out(s, Decimal("0.00"))
    assert r.status is TieOutStatus.BALANCE_AFTER_PERIOD and not r.passes


def test_tie_out_rejects_float_opening():
    [s] = parse_ofx_bytes(sgml_bank(TWO))
    with pytest.raises(TypeError):
        tie_out(s, 0.0)
