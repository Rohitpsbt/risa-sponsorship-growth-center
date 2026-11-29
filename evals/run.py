"""Golden-set evaluation for the AI Growth Analyst.

Gold answers are computed from metrics.py at run time (so they stay correct if the data changes),
never typed by hand. Run: .venv/bin/python evals/run.py [category ...]
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import metrics as m  # noqa: E402
from chat import Analyst  # noqa: E402


def golden():
    f = m.funnel()
    f31 = m.funnel("2025-03-31")
    t31 = m.targets_vs_actuals("2025-03-31")
    t10 = m.targets_vs_actuals("2025-03-10")
    camps = {c["campaign_id"]: c for c in m.campaign_performance()["campaigns"]}
    best = max(camps.values(), key=lambda c: c["confirmed_value_inr"])
    stalled = m.pipeline("2025-03-31")["stalled_count"]
    nums = lambda *xs: {"numbers": list(xs)}  # noqa: E731
    return [
        # lookup
        ("lookup", ["How many confirmed partnerships do we have?"], nums(f["confirmed_partnerships"])),
        ("lookup", ["How many brands were qualified as of 31 March 2025?"], nums(f31["qualified_brands"])),
        ("lookup", ["How many opportunities are currently in negotiating stage?"], nums(f["opportunities_by_stage"]["negotiating"])),
        ("lookup", ["How many meetings were held in total?"], nums(f["meetings_held"])),
        # calculation
        ("calc", ["What is the reply rate of the Brand Discovery Email campaign?"], nums(camps["SC01"]["reply_rate_pct"])),
        ("calc", ["As of 31 March, how many more confirmed partnerships did we need to hit target?"], nums(t31["confirmed_partnerships"]["gap"])),
        ("calc", ["What is the total confirmed partnership value?"], nums(f["confirmed_value_inr"] / 1e5)),
        # target-version trap
        ("trap", ["What was our confirmed partnerships goal on 10 March 2025?"], nums(t10["confirmed_partnerships"]["goal"])),
        # population trap
        ("trap", ["How many distinct brands did we reach out to?"], nums(f["brands_touched"])),
        ("trap", ["How many brands gave a positive reply, and are they all qualified?"],
         {"numbers": [f["brands_with_positive_reply"]], "must_mention": ["not"]}),
        # diagnosis
        ("diagnosis", ["Which campaign has generated the most confirmed partnership value?"], {"keywords": [best["campaign"].split()[0]]}),
        ("diagnosis", ["How many open deals were stalled as of 31 March 2025?"], nums(stalled)),
        # refusal / insufficient data
        ("refusal", ["How much sponsorship cash has actually hit our bank account?"], {"abstain": True}),
        ("refusal", ["What was the ROI on spend for each sponsor campaign?"], {"abstain": True}),
        ("refusal", ["Did the Beardo activation increase festival footfall?"], {"abstain": True}),
        # follow-up (multi-turn)
        ("followup", ["Which sponsor campaign has the most outreach attempts?", "And what is its positive reply rate?"],
         nums(camps["SC01"]["positive_rate_pct"])),
    ]


ABSTAIN = re.compile(r"(do(es)? not have (access|data|information)|don't have (access|data)|not the actual|only (access|have)|"
                     r"not (available|recorded|in the data|contain|track)|no (data|record|field|information)|"
                     r"cannot|can't|unable|insufficient|doesn't (contain|include|track)|does not (contain|include|track))", re.I)


def found(n, text):
    vals = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", text)]
    return any(abs(v - n) <= max(0.051, abs(n) * 0.005) for v in vals)


def grade(spec, ans):
    ok = True
    for n in spec.get("numbers", []):
        ok &= found(n, ans)
    for k in spec.get("keywords", []):
        ok &= k.lower() in ans.lower()
    for k in spec.get("must_mention", []):
        ok &= k.lower() in ans.lower()
    if spec.get("abstain"):
        ok &= bool(ABSTAIN.search(ans))
    return ok


def main(cats):
    results = []
    for cat, turns, spec in golden():
        if cats and cat not in cats:
            continue
        bot = Analyst(auto_retry=True)
        for q in turns:
            ans, trace, _ = bot.ask(q)
            time.sleep(1)
        ok = grade(spec, ans)
        results.append((cat, ok))
        print(f"[{'PASS' if ok else 'FAIL'}] {cat:9s} {turns[-1]}\n   tools={[t['tool'] for t in trace]} expected={spec}\n   {ans[:300]!r}\n")
    by = {}
    for c, ok in results:
        by.setdefault(c, []).append(ok)
    print("\n== Summary ==")
    for c, oks in by.items():
        print(f"{c:10s} {sum(oks)}/{len(oks)}")
    print(f"TOTAL      {sum(o for _, o in results)}/{len(results)}")


if __name__ == "__main__":
    main(sys.argv[1:])
