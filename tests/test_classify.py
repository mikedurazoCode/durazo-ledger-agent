"""Chart, rulings, confidence and the classification cascade. All data synthetic."""
import datetime as dt
import json
from decimal import Decimal as D

import pytest

from ledger.classify import (ClientContext, HistoryEntry, Ruling, RulingStore, band_for,
                             classify_all, load_multi_purpose, load_store, score)
from ledger.intake.ofx import OFXTransaction
from ledger.ledger import load_chart
from ledger.normalize import load_normalizer
from ledger.recon import pair_transfers

N = load_normalizer()
MP = load_multi_purpose()
CHART = load_chart("schedule_c", "484")
CHK, SAV = "99:0000-S0050", "99:0000-S0001"
_seq = iter(range(10**6))


def line(name, memo="", amount="-10.00", day=10, acct=CHK, month=3):
    i = next(_seq)
    t = OFXTransaction(txn_id=f"T{i:05d}", source_sha256="S", source_index=i, account_ref=acct,
                       trntype="DEBIT", date_posted=dt.date(2026, month, day),
                       date_posted_raw=f"2026{month:02d}{day:02d}", date_user=None,
                       amount=D(amount), fitid=f"F{i}", check_no=None, name=name, memo=memo)
    return N.normalize(t)


def card(merchant, amount="-10.00", day=10, mcc="5541", city="SOMEWHERE"):
    return line("DC 1234 Debit Card purch X", f"DC 1234 Debit Card purch {merchant} {mcc} {city} UT",
                amount, day)


def ruling(rid, vendor, account, scope="firm", status="active", basis="firm_approved", **kw):
    d = {"ruling_id": rid, "scope": scope, "match": {"vendor_norm": vendor, **kw.pop("match", {})},
         "result": {"account": account}, "confidence_basis": basis, "created_by": "agent",
         "effective_from": kw.pop("effective_from", "2026-01-01"), "status": status, **kw}
    return Ruling.from_dict(d)


def run(lines, client=(), firm=(), history=(), owner=None, chart=CHART):
    ctx = ClientContext(chart, owner_shares=owner or {})
    rep = pair_transfers(lines, [CHK, SAV], owner_shares=owner or {})
    out = classify_all(lines, ctx, rep, RulingStore(None, list(client)),
                       RulingStore(None, list(firm), firmwide_only=True), MP, history)
    return {c.line.txn.txn_id: c for c in out}


# ------------------------------------------------------------------ chart
def test_chart_entity_filter_and_overlay_inheritance():
    assert 3020 in CHART and 3100 not in CHART and 6960 not in CHART
    fuel = CHART.get(6110)
    assert fuel.parent == 6100 and fuel.tax_line("sch_c") == "9" and fuel.type == "expense"
    assert 6110 not in load_chart("schedule_c")             # no NAICS: no trucking add-on
    assert 4200 not in load_chart("schedule_c")             # industry-only master account
    with pytest.raises(ValueError):
        load_chart("llc")
    with pytest.raises(KeyError):
        CHART.get(3100)


# ------------------------------------------------------------------ rulings
def test_ruling_validation():
    with pytest.raises(ValueError):
        ruling("R-1", "X", 6110, scope="global")
    with pytest.raises(ValueError):
        ruling("R-1", "", 6110)
    with pytest.raises(ValueError):            # researched needs identity and purpose
        ruling("R-1", "X", 6110, status="proposed", basis="researched")
    with pytest.raises(TypeError):             # no floats
        ruling("R-1", "X", 6110, match={"amount_range": [1.5, None]})
    with pytest.raises(ValueError):
        ruling("R-1", "X", 6110, match={"amount_range": ["9", "1"]})
    r = ruling("R-1", ["a fuel", "A FUEL CO"], "6110-Fuel")
    assert r.account == 6110 and r.match["vendor_norm"] == ("A FUEL", "A FUEL CO")


def test_firmwide_store_refuses_client_rulings():
    with pytest.raises(ValueError):
        RulingStore(None, [ruling("C-1", "X", 6110, scope="client")], firmwide_only=True)


def test_store_roundtrip_and_next_id(tmp_path):
    p = tmp_path / "rulings.jsonl"
    s = load_store(p)
    s.add(ruling(s.next_id(), "A FUEL", 6110, scope="industry:484", status="proposed",
                 basis="researched", identity="0.95", purpose="0.90",
                 evidence=[{"url": "https://example.com", "note": "fuel", "retrieved": "2026-12-03"}]))
    s.add(ruling(s.next_id(), "B PARTS", 6700, match={"rail": "card", "amount_range": ["0", "2500"]}))
    s.save()
    t = load_store(p)
    assert [r.ruling_id for r in t.rulings] == ["R-000001", "R-000002"]
    assert t.rulings[0].identity == D("0.95") and t.rulings[1].match["amount_range"] == (D("0"), D("2500"))
    assert json.loads(p.read_text().splitlines()[0])["identity"] == "0.95"


def test_supersession_applies_going_forward():
    old = ruling("R-1", "X", 6700, status="superseded")
    new = ruling("R-2", "X", 6750, supersedes="R-1", effective_from="2026-07-01")
    s = RulingStore(None, [old, new])
    assert [r.ruling_id for r in s.in_force(dt.date(2026, 6, 30))] == ["R-1"]
    assert [r.ruling_id for r in s.in_force(dt.date(2026, 7, 1))] == ["R-2"]
    orphan = RulingStore(None, [ruling("R-9", "Y", 6700, status="superseded")])
    assert orphan.in_force(dt.date(2026, 12, 1)) == []


# ------------------------------------------------------------------ confidence
@pytest.mark.parametrize("v,band", [("0.90", "post"), ("0.8999", "flag"), ("0.70", "flag"),
                                    ("0.6999", "question")])
def test_band_edges(v, band):
    assert band_for(D(v)) == band


def test_confidence_rules():
    a = D("-10")
    assert score("structural", amount=D("-9000")).value == D("0.99")
    assert score("research", amount=a, identity=D("1"), purpose=D("1")).value == D("0.92")
    assert score("research", amount=a, identity=D("0.9"), purpose=D("0.9")).value == D("0.81")
    mp = score("firm", amount=a, multi_purpose=True)
    assert mp.value == D("0.60") and mp.band == "question" and "multi_purpose" in mp.flags
    assert score("client_exact", amount=a, multi_purpose=True).value == D("0.98")
    big_out = score("firm", amount=D("-2500.01"))
    assert big_out.value == D("0.80") and "over_cap_threshold" in big_out.flags
    assert score("firm", amount=D("-2500.00")).value == D("0.95")     # threshold is "above"
    assert score("firm", amount=D("9000")).value == D("0.95")          # money in: no cap check
    both = score("firm", amount=D("-3000"), outlier=True)
    assert both.value == D("0.80")                                     # one -0.15, two flags
    assert score("firm", amount=a, first_time=True).value == D("0.90")
    with pytest.raises(TypeError):
        score("firm", amount=-10.0)


# ------------------------------------------------------------------ cascade
def test_structural_routes_and_hard_routes():
    out_x = line("Home banking Withdrawal Transfer to Share 1", "", "-100.00", acct=CHK)
    in_x = line("Home banking Deposit Transfer from Share 50", "", "100.00", acct=SAV)
    owner_out = line("Home banking Withdrawal Transfer to Share 52", "", "-40.00")
    owner_in = line("Home banking Deposit Transfer from Share 52", "", "15.00")
    div = line("Dividend Deposit", "", "0.50")
    fee = line("Fee Withdrawal", "", "-5.00")
    chk = line("Draft Withdrawal DRAFT 101", "", "-700.00")
    atm = line("ATM Withdrawal COMMENT SOMEWHERE UT", "", "-60.00")
    member = line("Home banking Withdrawal Transfer to COMMENT To SOME PERSON 1234 Share 1", "", "-80.00")
    res = run([out_x, in_x, owner_out, owner_in, div, fee, chk, atm, member], owner={"52": "Share 52"})
    acct = {k: (c.account, c.reason) for k, c in res.items()}
    assert acct[out_x.txn.txn_id] == (1210, "transfer_pair") and acct[in_x.txn.txn_id][0] == 1210
    assert acct[owner_out.txn.txn_id] == (3020, "owner_account_out")
    assert acct[owner_in.txn.txn_id] == (3010, "owner_account_in")
    assert acct[div.txn.txn_id][0] == 7000 and acct[fee.txn.txn_id][0] == 6050
    assert acct[chk.txn.txn_id] == (None, "check_no_payee")
    assert acct[atm.txn.txn_id] == (None, "atm_withdrawal")
    assert acct[member.txn.txn_id] == (None, "transfer_other_member")
    assert res[div.txn.txn_id].score.value == D("0.99")


def test_client_beats_firm_and_fuzzy_client():
    a, b = card("EXAMPLE FUEL 12"), card("EXAMPLE FUEL WEST", day=11)
    firm = [ruling("R-1", "EXAMPLE FUEL", 6100)]
    client = [ruling("C-1", "EXAMPLE FUEL", 6110, scope="client", basis="client_answer")]
    res = run([a, b], client=client, firm=firm)
    assert (res[a.txn.txn_id].account, res[a.txn.txn_id].source) == (6110, "client")
    assert res[b.txn.txn_id].reason == "client_ruling_fuzzy"
    # 0.93 fuzzy - 0.05: a new name variant is a first appearance (keyed on the exact name)
    assert res[b.txn.txn_id].score.value == D("0.88")


def test_industry_ruling_needs_matching_naics():
    a = card("EXAMPLE FUEL")
    ind = [ruling("R-1", "EXAMPLE FUEL", 6110, scope="industry:484")]
    assert run([a], firm=ind)[a.txn.txn_id].account == 6110
    other = load_chart("schedule_c", "722")
    assert run([a], firm=ind, chart=other)[a.txn.txn_id].reason == "no_ruling"


def test_conflict_is_a_question_and_specific_beats_general():
    a = card("EXAMPLE PARTS", "-50.00")
    general = ruling("R-1", "EXAMPLE PARTS", 6700)
    specific = ruling("R-2", "EXAMPLE PARTS", 6750, match={"rail": "card"})
    assert run([a], firm=[general, specific])[a.txn.txn_id].account == 6750
    rival = ruling("R-3", "EXAMPLE PARTS", 6130, match={"direction": "out"})
    assert run([a], firm=[general, specific, rival])[a.txn.txn_id].reason == "ruling_conflict:firm"


def test_research_ruling_scores_and_multi_purpose_cap():
    a = card("EXAMPLE FUEL")
    w = card("WM SUPERCENTER", mcc="5411", day=12)
    prop = [ruling("R-1", "EXAMPLE FUEL", 6110, scope="industry:484", status="proposed",
                   basis="researched", identity="0.95", purpose="0.95"),
            ruling("R-2", "WM SUPERCENTER", 6750, status="proposed", basis="researched",
                   identity="0.99", purpose="0.95")]
    res = run([a, w], client=prop)
    c = res[a.txn.txn_id]
    # 0.95 x 0.95 = 0.9025 -> 0.9025 (under the 0.92 cap) - 0.05 first time = 0.8525 -> flag
    assert (c.account, c.source, c.score.value, c.band) == (6110, "research", D("0.8525"), "flag")
    q = res[w.txn.txn_id]
    assert (q.account, q.suggested, q.reason) == (None, 6750, "low_confidence:proposed_ruling")


def test_ruling_to_account_outside_chart_is_a_question():
    a = card("EXAMPLE CORP PAY")
    res = run([a], firm=[ruling("R-1", "EXAMPLE CORP PAY", 6960)])
    assert res[a.txn.txn_id].reason == "ruling_account_not_in_chart:6960"


def test_learned_pattern_needs_three_consistent_entries():
    a = card("EXAMPLE TIRES", day=20)
    h = [HistoryEntry("EXAMPLE TIRES", "card", "out", 6130, dt.date(2026, 1, d)) for d in (5, 6, 7)]
    c = run([a], history=h)[a.txn.txn_id]
    assert (c.account, c.source, c.score.value) == (6130, "learned", D("0.92"))   # not first time
    h2 = h[:2] + [HistoryEntry("EXAMPLE TIRES", "card", "out", 6700, dt.date(2026, 1, 8))]
    assert run([a], history=h2)[a.txn.txn_id].reason == "no_ruling"


def test_first_time_only_on_first_line_and_outlier_flag():
    lines = [card("EXAMPLE FUEL", "-50.00", day=d) for d in range(1, 8)] + \
            [card("EXAMPLE FUEL", "-900.00", day=20)]
    res = run(lines, firm=[ruling("R-1", "EXAMPLE FUEL", 6110)])
    vals = [res[n.txn.txn_id].score for n in lines]
    assert "first_time_vendor" in vals[0].flags and all("first_time_vendor" not in v.flags for v in vals[1:])
    assert "amount_outlier" in vals[-1].flags and vals[-1].value == D("0.80")
