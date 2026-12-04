"""Check register (payees from check images) and how the cascade uses it. All data synthetic."""
import json
from decimal import Decimal as D

import pytest

from ledger.normalize import apply_check_register, fold, load_check_register
from ledger.normalize.checks import CheckRecord

from test_classify import CHK, SAV, line, ruling, run


def rec(no, amount, payee, memo="", account="S0050"):
    return CheckRecord.from_dict({"account": account, "check_no": no, "amount": amount,
                                  "payee": payee, "memo": memo})


def draft(no, amount, day=10, acct=CHK):
    return line(f"Draft Withdrawal DRAFT {no} TRACER", f"Draft Withdrawal DRAFT {no} TRACER 1234",
                amount, day, acct)


# ------------------------------------------------------------------ records
def test_record_validation_and_fold():
    assert fold("  Nómina  51 hrs ") == "NOMINA 51 HRS"
    r = rec("0025", "100.50", "Ana Pérez", "Reparación")
    assert r.check_no == "25" and r.amount == D("100.50")
    for bad in ({"amount": "-5.00"}, {"amount": "1.005"}, {"payee": " "}, {"check_no": "12A"},
                {"source": "guess"}, {"account": ""}):
        d = {"account": "S0050", "check_no": "1", "amount": "5.00", "payee": "X", **bad}
        with pytest.raises(ValueError):
            CheckRecord.from_dict(d)
    with pytest.raises(TypeError):
        CheckRecord.from_dict({"account": "S0050", "check_no": "1", "amount": 5.0, "payee": "X"})


def test_load_register_rejects_duplicates(tmp_path):
    p = tmp_path / "check_register.jsonl"
    row = {"account": "S0050", "check_no": "7", "amount": "20.00", "payee": "X"}
    p.write_text(json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_check_register(p)
    p.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert [r.amount for r in load_check_register(p)] == [D("20.00")]
    assert load_check_register(tmp_path / "missing.jsonl") == []


# ------------------------------------------------------------------ apply
def test_apply_needs_number_account_and_amount_to_agree():
    ok, wrong_amt, no_rec, other_acct = (draft(25, "-100.50"), draft(26, "-60.00"),
                                         draft(27, "-10.00"), draft(25, "-100.50", acct=SAV))
    regs = [rec("25", "100.50", "Ana Pérez", "Reparación"), rec("26", "61.00", "B Person"),
            rec("99", "5.00", "Unused Payee")]
    out, rep = apply_check_register([ok, wrong_amt, no_rec, other_acct], regs)
    got = {n.txn.txn_id: n for n in out}
    a = got[ok.txn.txn_id]
    assert a.vendor_norm == "ANA PEREZ" and a.rail == "check"
    assert a.detail("payee") == "Ana Pérez" and a.detail("check_memo") == "REPARACION"
    assert a.txn is ok.txn                                    # raw bank line untouched
    assert got[wrong_amt.txn.txn_id].detail("payee") is None
    assert [t for t, _ in rep.amount_mismatch] == [wrong_amt.txn.txn_id]
    assert set(rep.no_record) == {no_rec.txn.txn_id, other_acct.txn.txn_id}
    assert [r.check_no for r in rep.unused] == ["99"]


def test_duplicate_posting_is_reported_as_repeated():
    a, b = draft(33, "-50.00", day=1), draft(33, "-50.00", day=3)
    out, rep = apply_check_register([a, b], [rec("33", "50.00", "C Person")])
    assert all(n.vendor_norm == "C PERSON" for n in out)
    assert [r.check_no for r in rep.repeated] == ["33"]


# ------------------------------------------------------------------ cascade
def test_check_with_payee_leaves_hard_route_and_memo_rules_are_more_specific():
    lab = draft(40, "-500.00", day=5)
    fuel = draft(41, "-200.00", day=6)
    nobody = draft(42, "-75.00", day=7)
    lines, _ = apply_check_register([lab, fuel, nobody], [
        rec("40", "500.00", "Some Worker", "Nómina 20 hrs"),
        rec("41", "200.00", "Some Worker", "Diésel")])
    prop = dict(status="proposed", basis="researched", identity="0.95", purpose="0.95",
                scope="client")
    rules = [ruling("C-1", "SOME WORKER", 1220, match={"rail": "check", "direction": "out"}, **prop),
             ruling("C-2", "SOME WORKER", 6110,
                    match={"rail": "check", "direction": "out", "check_memo": ["diesel"]}, **prop)]
    res = run(lines, client=rules)
    assert res[nobody.txn.txn_id].reason == "check_no_payee"
    a, f = res[lab.txn.txn_id], res[fuel.txn.txn_id]
    # proposed client-scope rulings are research: 0.95 x 0.95 = 0.9025, first time -0.05
    assert (a.account, a.source, a.score.value) == (1220, "research", D("0.8525"))
    assert (f.account, f.ruling_id) == (6110, "C-2")
    assert f.score.value == D("0.9025")         # same vendor, not its first line


def test_active_client_ruling_still_scores_as_client():
    a = draft(50, "-80.00")
    lines, _ = apply_check_register([a], [rec("50", "80.00", "Shop Co", "repair")])
    r = ruling("C-1", "SHOP CO", 6700, scope="client", match={"rail": "check"})
    c = run(lines, client=[r])[a.txn.txn_id]
    # exact client ruling 0.98, first line of the vendor -0.05
    assert (c.account, c.source, c.score.value) == (6700, "client", D("0.93"))


def test_check_memo_ruling_validation_and_roundtrip():
    with pytest.raises(ValueError):
        ruling("C-1", "X", 6700, match={"check_memo": [""]})
    r = ruling("C-1", "X", 6700, match={"check_memo": "Reparación"})
    assert r.match["check_memo"] == ("REPARACION",) and r.specificity == 1
    assert r.to_dict()["match"]["check_memo"] == ["REPARACION"]


def test_superseded_firm_ruling_applies_before_successor_date():
    early = line("ACH Withdrawal COMPANY ACME ENTRY X", "", "-40.00", month=3)
    late = line("ACH Withdrawal COMPANY ACME ENTRY X", "", "-40.00", month=8)
    assert early.vendor_norm and early.vendor_norm == late.vendor_norm
    old = ruling("R-1", early.vendor_norm, 6700, status="superseded")
    new = ruling("R-2", early.vendor_norm, 6750, supersedes="R-1", effective_from="2026-07-01")
    res = run([early, late], firm=[old, new])
    assert res[early.txn.txn_id].account == 6700
    assert res[late.txn.txn_id].account == 6750


def test_other_member_transfer_needs_an_active_client_ruling_for_the_transfer_rail():
    mk = lambda d: line("Home banking Withdrawal Transfer to COMMENT To SISTER CO 1234 Share 1",
                        "", "-80.00", day=d)
    a, b, c = mk(5), mk(6), mk(7)
    v = a.vendor_norm
    assert v and a.rail == "transfer"
    # name-only ruling (no rail) and a proposed one never resolve a member transfer
    loose = ruling("C-1", v, 6700, scope="client")
    prop = ruling("C-2", v, 3020, scope="client", status="proposed", basis="researched",
                  identity="0.95", purpose="0.95", match={"rail": "transfer"})
    res = run([a], client=[loose, prop])
    assert res[a.txn.txn_id].reason == "transfer_other_member"
    ok = ruling("C-3", v, 3020, scope="client", match={"rail": "transfer", "direction": "out"})
    res = run([b, c], client=[loose, ok])
    x = res[b.txn.txn_id]
    assert (x.account, x.source, x.reason, x.ruling_id) == (3020, "client", "client_answer:transfer_other_member", "C-3")
    assert res[c.txn.txn_id].score.value == D("0.98")


def test_hard_routes_resolved_only_by_active_client_rule_for_their_rail():
    cash = line("Cash Withdrawal", "", "-400.00", day=3)
    chk = line("Draft Withdrawal DRAFT 77", "", "-90.00", day=4)
    assert cash.rail == "cash" and chk.rail == "check", (cash.rail, chk.rail)
    rules = [ruling("C-1", cash.vendor_norm, 3020, scope="client", match={"rail": "cash"}),
             ruling("C-2", chk.vendor_norm, 6700, scope="client", match={"rail": "check"})]
    res = run([cash, chk], client=rules)
    c = res[cash.txn.txn_id]
    assert (c.account, c.reason, c.score.value) == (3020, "client_answer:cash_withdrawal", D("0.93"))
    assert res[chk.txn.txn_id].reason == "check_no_payee"          # never by a name rule
    res = run([cash], client=[ruling("C-3", cash.vendor_norm, 3020, scope="client")])
    assert res[cash.txn.txn_id].reason == "cash_withdrawal"        # rule must name the rail
