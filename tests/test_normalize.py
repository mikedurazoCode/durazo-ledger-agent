"""Vendor normalization, dedupe and transfer pairing. All data synthetic; no client data."""
import datetime as dt
from decimal import Decimal

import pytest

from ledger.intake.ofx import OFXTransaction
from ledger.normalize import (clean_vendor, cut_at_store_number, load_normalizer, merge_downloads,
                              refine_batch)
from ledger.recon import pair_transfers

N = load_normalizer()
CHK, SAV, UNIT = "99:0000-S0050", "99:0000-S0001", "99:0000-S0058"
_seq = iter(range(10**6))


def txn(name, memo="", amount="-1.00", day=10, acct=CHK, fitid="auto", src="A", trntype="DEBIT"):
    i = next(_seq)
    return OFXTransaction(
        txn_id=f"{src}-{i}", source_sha256=src, source_index=i, account_ref=acct, trntype=trntype,
        date_posted=dt.date(2026, 3, day), date_posted_raw=f"202603{day:02d}", date_user=None,
        amount=Decimal(amount), fitid=(f"F{i}" if fitid == "auto" else fitid), check_no=None,
        name=name, memo=memo)


def norm(*a, **k):
    return N.normalize(txn(*a, **k))


# ------------------------------------------------------------------ vendor cleaning
@pytest.mark.parametrize("raw,clean", [
    ("EXAMPLE FUEL 625", "EXAMPLE FUEL"),
    ("example  store #123", "EXAMPLE STORE"),
    ("THE SHOP, INC.", "THE SHOP INC"),       # edge punctuation of each word removed
    ("ACME 12-34 PARTS", "ACME PARTS"),
])
def test_clean_vendor(raw, clean):
    assert clean_vendor(raw) == clean


def test_card_line_with_mcc_city_state():
    n = norm("DC 1234 Debit Card purch EXAMPL",
             "DC 1234 Debit Card purch EXAMPLE FUEL 625 5541 SOMEWHERE CIT UT")
    assert (n.rule_id, n.rail, n.vendor_norm) == ("cu_card_dc", "card", "EXAMPLE FUEL")
    assert (n.detail("mcc"), n.detail("city"), n.detail("state"), n.detail("last4")) == \
        ("5541", "SOMEWHERE CIT", "UT", "1234")


@pytest.mark.parametrize("rest,mcc,city,vendor", [
    # store number first, true MCC later
    ("EXAMPLE STOP 0436 INSIDE 5541 SOMEWHERE CIT UT", "5541", "SOMEWHERE CIT", "EXAMPLE STOP"),
    ("EXAMPLE GRILL 0080 TOWN LA 5812 WEST TOWN UT", "5812", "WEST TOWN", "EXAMPLE GRILL"),
    # street number in front of an address: no MCC, merchant still found
    ("EXAMPLE MART  1120 MAIN ST TOWN UT", None, None, "EXAMPLE MART"),
    # valid codes that are really addresses: reserved 3000-3999 range / city too long
    ("EXAMPLE STORE 1234  1111 S 3568 W WEST TOWN UT", None, None, "EXAMPLE STORE"),
    ("EXAMPLE FOOD 1234  2222 WEST 7800 SOUT WEST TOWN UT", None, None, "EXAMPLE FOOD"),
    # one run of digits where the city should be (card-not-present): MCC kept, number is not a city
    ("EXAMPLE INSURANCE 6300 4737 UT", "6300", None, "EXAMPLE INSURANCE"),
    # ...but not when the code is invalid or reserved
    ("EXAMPLE STORE 0436 4737 UT", None, None, "EXAMPLE STORE"),
    ("EXAMPLE STORE 3568 4737 UT", None, None, "EXAMPLE STORE"),
    ("EXAMPLE FUEL 377 5542 SOMEWHERE UT", "5542", "SOMEWHERE", "EXAMPLE FUEL"),
])
def test_mcc_validated(rest, mcc, city, vendor):
    n = norm("DC 1234 Debit Card purch EXAMPL", "DC 1234 Debit Card purch " + rest)
    assert (n.detail("mcc"), n.detail("city"), n.detail("state"), n.vendor_norm) == \
        (mcc, city, "UT", vendor)


@pytest.mark.parametrize("raw,cut", [
    ("EXAMPLE MART 1234  5678 S 900 E", "EXAMPLE MART"),
    ("EXAMPLE STOP 1  1531 NW STATE", "EXAMPLE STOP"),       # short number followed by a number
    ("EXAMPLE 1 ICE CREAM  AM", "EXAMPLE 1 ICE CREAM  AM"),  # short number inside a name: kept
    ("7EXAMPLE 1 309 E 400 SOUTH", "7EXAMPLE"),
    ("1234 EXAMPLE", "1234 EXAMPLE"),                       # first token never cut
])
def test_cut_at_store_number(raw, cut):
    assert cut_at_store_number(raw) == cut


def test_refine_batch_strips_known_city_and_expands_truncated_name():
    a = norm("DC 1234 Debit Card purch EXAMPL", "DC 1234 Debit Card purch EXAMPLE FUEL 625 5541 SOMEWHERE CIT UT")
    b = norm("Debit Card purch COMMENT EXAMPLE", "Debit Card purch COMMENT EXAMPLE FUEL SOMEWHERE CIT UT")
    full = norm("DC 1234 Debit Card purch EXAMPL", "DC 1234 Debit Card purch EXAMPLE SUPERSTORE 77 5411 OTHER TOWN UT")
    short = norm("Debit Withdrawal COMMENT EXAMPLE", "1234")          # NAME is exactly 32 chars
    assert len(short.txn.name) == 32 and short.vendor_norm == "EXAMPLE"
    unknown_city = norm("Debit Card purch COMMENT CAFE", "Debit Card purch COMMENT EXAMPLE CAFE NOWHERE UT")
    ra, rb, rf, rs, ru = refine_batch([a, b, full, short, unknown_city])
    assert rb.vendor_norm == "EXAMPLE FUEL" and rb.detail("city") == "SOMEWHERE CIT"
    assert ru.vendor_norm == "EXAMPLE CAFE NOWHERE"      # city never seen with a valid MCC: kept
    # "EXAMPLE" is a prefix of two vendors (EXAMPLE FUEL, EXAMPLE SUPERSTORE): not expanded
    assert rs.vendor_norm == "EXAMPLE"
    short2 = norm("Debit Withdrawal COMMENT EXAMPLE", "1234")
    short2 = type(short2)(**{**short2.__dict__, "vendor_norm": "EXAMPLE SUP"})
    assert refine_batch([a, full, short2])[2].vendor_norm == "EXAMPLE SUPERSTORE"
    assert refine_batch([a, full, short2])[2].detail("truncated_name") == "EXAMPLE SUP"


def test_refine_batch_keeps_a_cut_name_that_also_appears_in_full():
    full = norm("DC 1234 Debit Card purch EXAMPL", "DC 1234 Debit Card purch EXAMPLE 77 5411 OTHER TOWN UT")
    longer = norm("DC 1234 Debit Card purch EXAMPL", "DC 1234 Debit Card purch EXAMPLEFUEL 9 5542 OTHER TOWN UT")
    cut31 = norm("Debit Withdrawal COMMENT EXAMPL", "1234")          # 31 chars: may be cut
    assert len(cut31.txn.name) == 31
    cut31 = type(cut31)(**{**cut31.__dict__, "vendor_norm": "EXAMPLE"})
    # "EXAMPLE" is a prefix of EXAMPLEFUEL only, but EXAMPLE exists in full: keep it
    assert refine_batch([full, longer, cut31])[2].vendor_norm == "EXAMPLE"
    # without the full line it expands (31-char cut counts)
    assert refine_batch([longer, cut31])[1].vendor_norm == "EXAMPLEFUEL"


def test_numeric_city_slot_kept_as_ref():
    n = norm("DC 1234 Debit Card purch EXAMPL", "DC 1234 Debit Card purch EXAMPLE INSURANCE 6300 4737 UT")
    assert (n.detail("ref"), n.detail("city")) == ("4737", None)


def test_card_return_is_still_card():
    n = norm("DC 1234 Debit Card purch return",
             "DC 1234 Debit Card purch return Adjustment EXAMPLE MARKET  5812 TOWN UT", "15.31")
    assert n.rail == "card" and n.vendor_norm == "EXAMPLE MARKET" and n.direction == "in"


@pytest.mark.parametrize("merchant,processor,vendor", [
    ("SQ EXAMPLE TACOS", "Square", "EXAMPLE TACOS"),
    ("SQ *EXAMPLE TACOS", "Square", "EXAMPLE TACOS"),
    ("TST EXAMPLE GRILL", "Toast", "EXAMPLE GRILL"),
    ("TSTEXAMPLE GRILL", "Toast", "EXAMPLE GRILL"),
    ("DD DOORDASH EXAMPLEFOOD", "DoorDash", "EXAMPLEFOOD"),
    ("SQUARE ONE DINER", None, "SQUARE ONE DINER"),   # not a processor prefix
])
def test_processor_prefix_stripped(merchant, processor, vendor):
    n = norm("DC 1234 Debit Card purch X", f"DC 1234 Debit Card purch {merchant} 5812 TOWN UT")
    assert (n.processor, n.vendor_norm) == (processor, vendor)


def test_pin_debit_truncated_name_uses_name():
    n = norm("Debit Withdrawal COMMENT EXAMPL", "2113")
    assert (n.rule_id, n.rail, n.vendor_norm, n.detail("ref")) == ("cu_pin_debit", "card", "EXAMPL", "2113")


def test_ach_company_and_entry():
    n = norm("ACH Deposit COMPANY EXAMPLE FACT",
             "ACH Deposit COMPANY EXAMPLE FACTOR ENTRY DAILY ACH SOME CLIENT", "100.00", trntype="CREDIT")
    assert (n.rail, n.vendor_norm, n.detail("entry")) == ("ach", "EXAMPLE FACTOR", "DAILY ACH SOME CLIENT")


def test_ach_comment_type_takes_vendor_from_memo():
    n = norm("ACH Withdrawal COMMENT TYPE INS", "EXAMPLE INSURER")
    assert (n.rule_id, n.vendor_norm) == ("cu_ach_comment_type", "EXAMPLE INSURER")


def test_transfer_variants():
    to_share = norm("Home banking Withdrawal Transfer", "To Share 50")
    assert (to_share.rule_id, to_share.detail("share")) == ("cu_transfer_share", "50")
    member = norm("Home banking Withdrawal Transfer",
                  "Home banking Withdrawal Transfer to COMMENT To JANE EXAMPLE 1234 Share 50")
    assert (member.rule_id, member.vendor_norm, member.detail("member_ref")) == \
        ("cu_transfer_member", "JANE EXAMPLE", "1234")
    note = norm("Home banking Deposit Transfer fr", "Diesel", "50.00")
    assert (note.rule_id, note.rail, note.detail("share")) == ("cu_transfer_note", "transfer", None)


@pytest.mark.parametrize("name,memo,rail", [
    ("Draft Withdrawal DRAFT 152", "Draft Withdrawal DRAFT 152 TRACER 98", "check"),
    ("Check Withdrawal", "Check Withdrawal", "check"),
    ("ATM Withdrawal EXAMPLE CU", "ATM Withdrawal EXAMPLE CU 1 MAIN ST TOWN UT", "atm"),
    ("Cash Withdrawal", "Cash Withdrawal", "cash"),
    ("Fee Withdrawal Overdraft fee", "Overdraft fee", "fee"),
    ("Dividend Deposit", "Dividend Deposit", "interest"),
    ("Check Deposit COMMENT MOBILE", "Check Deposit COMMENT MOBILE CHECK DEPOSIT", "deposit"),
    ("Deposit  CLAIM PROVISIONAL CREDI", "CLAIM PROVISIONAL CREDIT  0936", "dispute"),
    ("Withdrawal CLAIM CREDIT REVERSA", "CLAIM CREDIT REVERSAL  0936", "dispute"),
    ("Deposit Adjustment Correction t", "Correction to duplicate posting for check 33", "adjustment"),
])
def test_other_rails(name, memo, rail):
    assert norm(name, memo).rail == rail


def test_draft_check_number_captured():
    assert norm("Draft Withdrawal DRAFT 152", "Draft Withdrawal DRAFT 152 TRACER 98").detail("check_no") == "152"


def test_dispute_claim_reference_captured():
    assert norm("Deposit  CLAIM PROVISIONAL CREDI", "CLAIM PROVISIONAL CREDIT  0936").detail("ref") == "0936"


def test_unrecognized_line_is_kept_and_marked():
    n = norm("SOMETHING NEW 77", "")
    assert (n.rule_id, n.rail, n.vendor_norm) == (None, "unknown", "SOMETHING NEW")


# ------------------------------------------------------------------ dedupe
def _fuel(amount, day, fitid, src):
    return norm("DC 1 Debit Card purch X", "DC 1111 Debit Card purch FUEL 5541 T UT", amount, day,
                fitid=fitid, src=src)


def test_dedupe_by_fitid_keeps_new_lines_and_same_day_twins():
    a1, a2 = _fuel("-600.00", 1, "X1", "old"), _fuel("-600.00", 1, "X2", "old")
    b1, b2 = _fuel("-600.00", 1, "X1", "new"), _fuel("-600.00", 1, "X2", "new")
    b3 = _fuel("-12.00", 2, "X3", "new")
    r = merge_downloads([[a1, a2], [b1, b2, b3]])
    assert len(r.kept) == 3 and len(r.dropped_exact) == 2 and not r.needs_review


def test_dedupe_within_one_file_never_drops_twins():
    twins = [_fuel("-600.00", 1, None, "only"), _fuel("-600.00", 1, None, "only")]
    assert len(merge_downloads([twins]).kept) == 2


def test_dedupe_fallback_when_bank_reissues_id():
    old = norm("Dividend Deposit", "Dividend Deposit", "1.04", 5, fitid="OLDID", src="old")
    new = norm("Dividend Deposit", "Dividend Deposit", "1.04", 6, fitid="NEWID", src="new")
    r = merge_downloads([[old], [new]])
    assert r.kept == [new] and len(r.dropped_fallback) == 1 and r.needs_review


def test_dedupe_reports_line_missing_from_newer_file_and_keeps_it():
    keep = norm("Dividend Deposit", "Dividend Deposit", "1.00", 10, fitid="K", src="new")
    gone = norm("Fee Withdrawal Overdraft fee", "Overdraft fee", "-30.00", 12, fitid="G", src="old")
    edge = norm("Dividend Deposit", "Dividend Deposit", "2.00", 20, fitid="E", src="new")
    r = merge_downloads([[gone], [keep, edge]])
    assert gone in r.kept and r.missing_from_newer == [gone] and r.needs_review


def test_dedupe_flags_same_id_different_amount():
    old = norm("Fee Withdrawal X", "X", "-30.00", 10, fitid="SAME", src="old")
    new = norm("Fee Withdrawal X", "X", "-35.00", 10, fitid="SAME", src="new")
    r = merge_downloads([[old], [new]])
    assert len(r.fitid_conflicts) == 1 and r.needs_review


def test_dedupe_rejects_mixed_accounts():
    with pytest.raises(ValueError):
        merge_downloads([[norm("Dividend Deposit", acct=CHK)], [norm("Dividend Deposit", acct=SAV)]])


# ------------------------------------------------------------------ transfers
ACCTS = [CHK, SAV, UNIT]


def xfer(memo, amount, day, acct):
    name = "Home banking Withdrawal Transfer" if Decimal(amount) < 0 else "Home banking Deposit Transfer fr"
    return norm(name, memo, amount, day, acct)


def test_pairs_same_amount_across_accounts_and_honours_share_hint():
    out = xfer("To Share 58", "-500.00", 3, SAV)
    decoy = xfer("Diesel", "500.00", 3, CHK)          # same amount, wrong account per the hint
    right = xfer("Diesel", "500.00", 4, UNIT)
    r = pair_transfers([out, decoy, right], ACCTS)
    assert [(p.out, p.inn, p.by_hint) for p in r.pairs] == [(out, right, True)]
    assert [(u.line, u.reason) for u in r.unpaired] == [(decoy, "no_counterpart")]


def test_window_and_one_to_one():
    o1, o2 = xfer("Gas", "-100.00", 1, CHK), xfer("Gas", "-100.00", 1, CHK)
    i1 = xfer("Gas", "100.00", 1, UNIT)
    late = xfer("Gas", "100.00", 9, UNIT)              # 8 days later: outside the 5-day window
    r = pair_transfers([o1, o2, i1, late], ACCTS)
    assert len(r.pairs) == 1
    assert sorted(u.reason for u in r.unpaired) == ["no_counterpart", "no_counterpart"]


def test_unpaired_reasons():
    owner = xfer("To Share 52", "-1000.00", 2, SAV)
    owner_back = xfer("From Share 52", "200.00", 3, SAV)
    member = xfer("Home banking Withdrawal Transfer to COMMENT To JANE EXAMPLE 1234 Share 50",
                  "-300.00", 2, SAV)
    missing = xfer("To Share 50", "-70.00", 2, SAV)     # our account, but nothing arrived
    unknown = xfer("To Share 77", "-40.00", 2, SAV)
    r = pair_transfers([owner, owner_back, member, missing, unknown], ACCTS,
                       owner_shares={"52": "Owner personal"})
    got = {u.line.txn.txn_id: (u.reason, u.counterpart) for u in r.unpaired}
    assert got[owner.txn.txn_id] == ("owner_account", "Owner personal")
    assert got[owner_back.txn.txn_id] == ("owner_account", "Owner personal")
    assert got[member.txn.txn_id] == ("other_member", "JANE EXAMPLE")
    assert got[missing.txn.txn_id] == ("partner_missing", CHK)
    assert got[unknown.txn.txn_id] == ("unknown_account", "Share 77")
    assert r.pairs == []


def test_member_transfer_never_pairs_even_if_amount_matches():
    member = xfer("Home banking Withdrawal Transfer to COMMENT To JANE EXAMPLE 1234 Share 50",
                  "-300.00", 2, SAV)
    lookalike = xfer("From Share 1", "300.00", 2, CHK)
    assert pair_transfers([member, lookalike], ACCTS).pairs == []
