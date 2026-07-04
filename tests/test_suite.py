#!/usr/bin/env python3
"""
Syrian Legal AI — Automated Orchestration & Routing Test Suite
Run: python3 scripts/test_suite.py
"""
import json, time, sys, textwrap
from dataclasses import dataclass, field
from typing import Optional
import httpx

ORCHESTRATOR = "http://localhost:8010"
QDRANT       = "http://localhost:6333"
TIMEOUT      = 90

# ── ANSI colours ──────────────────────────────────────────────────────────────
G = "\033[92m"; R = "\033[91m"; Y = "\033[93m"; B = "\033[94m"; RESET = "\033[0m"
def ok(s):   return f"{G}✓ {s}{RESET}"
def fail(s): return f"{R}✗ {s}{RESET}"
def warn(s): return f"{Y}⚠ {s}{RESET}"
def hdr(s):  return f"\n{B}{'─'*60}\n  {s}\n{'─'*60}{RESET}"

# ── Result ────────────────────────────────────────────────────────────────────
@dataclass
class Result:
    query:    str
    passed:   list[str] = field(default_factory=list)
    failed:   list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw:      dict      = field(default_factory=dict)

    @property
    def score(self): return len(self.passed) / max(len(self.passed)+len(self.failed), 1)
    def ok(self):    return len(self.failed) == 0

results: list[Result] = []

# ── Core query helper ─────────────────────────────────────────────────────────
def query(q: str, session: str = "test-auto", expect_intent: Optional[str] = None,
          expect_collection: Optional[str] = None, expect_no_answer: bool = False) -> Result:
    r = Result(query=q)
    try:
        resp = httpx.post(f"{ORCHESTRATOR}/query",
                          json={"query": q, "session_id": session},
                          timeout=TIMEOUT)
        r.raw = resp.json()
        status = resp.status_code

        # 1 — HTTP 200
        if status == 200:
            r.passed.append("HTTP 200")
        else:
            r.failed.append(f"HTTP {status}")
            return r

        d = r.raw
        safe   = d.get("safe_output", {})
        intent = d.get("intent", "")
        secs   = safe.get("sections", [])
        grefs  = safe.get("global_law_refs", [])
        warns  = safe.get("warnings", [])

        # 2 — intent routed
        if intent:
            r.passed.append(f"intent={intent}")
        else:
            r.failed.append("intent missing")

        # 3 — expected intent match
        if expect_intent and intent != expect_intent:
            r.failed.append(f"intent mismatch: got {intent}, want {expect_intent}")
        elif expect_intent:
            r.passed.append(f"intent match ({expect_intent})")

        # 4 — sections present with body
        if secs and secs[0].get("body"):
            body = secs[0]["body"]
            r.passed.append(f"body present ({len(body)} chars)")
        else:
            r.failed.append("empty body")

        # 5 — no raw dict in body
        if secs and "{'" in str(secs[0].get("body", "")):
            r.failed.append("body contains raw dict string")
        elif secs:
            r.passed.append("body is clean text")

        # 6 — law refs for legal intents
        legal_intents = {"law_lookup","legal_analysis","tax_query","compliance_check"}
        if intent in legal_intents:
            if grefs:
                r.passed.append(f"law_refs present ({len(grefs)})")
            else:
                r.warnings.append("no global_law_refs (may be OK if corpus empty)")

        # 7 — no guardrail warnings
        if not warns:
            r.passed.append("no guardrail warnings")
        else:
            r.warnings.append(f"guardrail warnings: {warns}")

        # 8 — no error fields
        if "error" in safe:
            r.failed.append(f"safe_output.error={safe['error']}")
        else:
            r.passed.append("no error field")

        # 9 — out-of-scope: expect minimal/no law refs
        if expect_no_answer:
            if not grefs:
                r.passed.append("out-of-scope: no law_refs (correct)")
            else:
                r.warnings.append("out-of-scope query returned law_refs")

    except httpx.TimeoutException:
        r.failed.append(f"TIMEOUT after {TIMEOUT}s")
    except Exception as e:
        r.failed.append(f"EXCEPTION: {e}")

    return r


def run(label, q, **kw) -> Result:
    print(f"  {'→':>2} {q[:70]}{'…' if len(q)>70 else ''}")
    r = query(q, **kw)
    results.append(r)
    status = ok("PASS") if r.ok() else fail("FAIL")
    print(f"     {status}  score={r.score:.0%}  "
          + "  ".join(r.passed[:3])
          + ("  " + "  ".join(warn(w) for w in r.warnings) if r.warnings else "")
          + ("  " + "  ".join(fail(f) for f in r.failed) if r.failed else ""))
    return r


# ══════════════════════════════════════════════════════════════════════════════
print(hdr("CAT 1 — Pure Legal (Arabic)"))
run("tax_evasion_ar",   "ما هي عقوبة التهرب الضريبي في سوريا؟",          session="cat1", expect_intent="tax_query")
run("invest_art5_ar",   "ما نص المادة الخامسة من قانون الاستثمار رقم 18؟", session="cat1", expect_intent="law_lookup")
run("foreign_property", "هل يجوز للأجنبي تملك عقار في سوريا؟",           session="cat1")
run("worker_rights",    "ما هي حقوق العامل عند الفصل التعسفي؟",           session="cat1")
run("decree_vs_law",    "ما الفرق بين المرسوم والقانون في التشريع السوري؟", session="cat1")
run("jsc_conditions",   "ما هي شروط تأسيس شركة مساهمة في سوريا؟",        session="cat1")
run("penal_code_date",  "متى صدر قانون العقوبات السوري وما آخر تعديل عليه؟", session="cat1")

print(hdr("CAT 2 — Pure Legal (English)"))
run("contract_breach",  "What are the penalties for breach of contract under Syrian civil law?", session="cat2")
run("tax_exempt_en",    "What does Investment Law 18/2010 say about tax exemptions?",            session="cat2", expect_intent="law_lookup")
run("constitution",     "Which articles of the Syrian constitution protect property rights?",     session="cat2")
run("limitations",      "What is the statute of limitations for commercial disputes in Syria?",   session="cat2")
run("labor_amended",    "Has the labor law been amended since 2011?",                            session="cat2")
run("inv_court",        "What court has jurisdiction over investment disputes?",                  session="cat2")

print(hdr("CAT 3 — Business Guides (Arabic)"))
run("register_co_ar",   "كيف أسجل شركة في سوريا؟",                         session="cat3")
run("banking_lic_ar",   "ما هي خطوات الحصول على ترخيص مصرفي؟",             session="cat3")
run("oil_invest_ar",    "كيف يمكن الاستثمار في قطاع النفط السوري؟",         session="cat3")
run("realestate_ar",    "ما هي متطلبات الاستثمار العقاري للأجانب؟",         session="cat3")
run("telecom_ar",       "ما الإجراءات المطلوبة لإنشاء شركة اتصالات؟",      session="cat3")

print(hdr("CAT 4 — Business Guides (English)"))
run("register_co_en",   "What are the steps to register a company in Syria?",                    session="cat4")
run("banking_lic_en",   "How do I obtain a banking license in Syria?",                           session="cat4")
run("electricity_inv",  "What incentives exist for foreign investors in the electricity sector?", session="cat4")
run("realestate_en",    "What is the process for acquiring real estate as a foreign investor?",   session="cat4")
run("telecom_permits",  "What permits are required to operate in the telecom sector?",            session="cat4")

print(hdr("CAT 5 — Cross-Domain (both collections)"))
run("cross_invest_en",  "What laws govern foreign investment and what are the registration steps?", session="cat5")
run("cross_invest_ar",  "ما القوانين الناظمة للاستثمار الأجنبي وما إجراءات التسجيل؟",            session="cat5")
run("unlicensed_bank",  "What are the legal penalties for operating a bank without a license?",    session="cat5")
run("jsc_define",       "How does Syrian law define a joint-stock company and how is one formed?", session="cat5")

print(hdr("CAT 6 — Bilingual / Code-Switching"))
run("codemix_tax",      "What does قانون الاستثمار say about tax exemptions?",   session="cat6")
run("codemix_art5",     "مادة 5 of Investment Law 18 — ما هو نصها؟",             session="cat6")
run("codemix_labor",    "Syrian labor law — متى يحق للعامل التعويض؟",            session="cat6")

print(hdr("CAT 7 — Amended / Repealed Laws"))
run("inv18_amended",    "Has Investment Law 18/2010 been amended?",                             session="cat7")
run("companies_old",    "What replaced the old companies law in Syria?",                        session="cat7")
run("civil_code_1949",  "Is the 1949 civil code still in force?",                              session="cat7")
run("inv10_status_ar",  "ما هو الوضع الحالي لقانون الاستثمار رقم 10 لعام 1991؟",              session="cat7")

print(hdr("CAT 8 — Multi-Turn Memory"))
SID = "memory-test-001"
run("mem_t1", "What does Investment Law 18 say about foreign investor guarantees?", session=SID)
time.sleep(1)
run("mem_t2", "What are the penalties if those guarantees are violated?",           session=SID)
time.sleep(1)
run("mem_t3", "And which court handles such cases?",                               session=SID)
time.sleep(1)
run("mem_t4", "Can you summarize everything you told me in this session?",         session=SID)

print(hdr("CAT 9 — Edge Cases"))
run("crypto_oos",   "What is the Syrian law on cryptocurrency?",       session="edge", expect_no_answer=True)
run("very_short",   "عقوبات",                                          session="edge")
run("non_syrian",   "What does Lebanese commercial law say about this?", session="edge")
run("complex_long", "What are all the legal requirements, procedural steps, tax implications, "
                    "and dispute resolution mechanisms for a foreign company wishing to establish "
                    "a wholly-owned subsidiary in Syria's banking sector under current Syrian law as of 2026?",
                    session="edge")

# ── Infrastructure checks ─────────────────────────────────────────────────────
print(hdr("CAT 10 — Infrastructure"))

def check_infra(label, url):
    try:
        r = httpx.get(url, timeout=10)
        if r.status_code == 200:
            d = r.json()
            print(f"  {ok(label)}: {json.dumps(d)[:120]}")
            return True
        else:
            print(f"  {fail(label)}: HTTP {r.status_code}")
            return False
    except Exception as e:
        print(f"  {fail(label)}: {e}")
        return False

check_infra("orchestrator /health",          f"{ORCHESTRATOR}/health")
check_infra("qdrant sovereign_legal_nodes",  f"{QDRANT}/collections/sovereign_legal_nodes")
check_infra("qdrant business_guides",        f"{QDRANT}/collections/business_guides")

# ── Summary ───────────────────────────────────────────────────────────────────
print(hdr("SUMMARY"))
total  = len(results)
passed = sum(1 for r in results if r.ok())
failed = total - passed
avg    = sum(r.score for r in results) / max(total, 1)

print(f"  Total queries : {total}")
print(f"  {ok(f'Passed : {passed}')}")
if failed:
    print(f"  {fail(f'Failed : {failed}')}")
    print(f"\n  Failed queries:")
    for r in results:
        if not r.ok():
            print(f"    {fail(r.query[:70])}")
            for f in r.failed:
                print(f"      → {f}")
print(f"  Avg score     : {avg:.0%}")

# Write JSON report
report = {
    "total": total, "passed": passed, "failed": failed, "avg_score": round(avg,3),
    "results": [{"query": r.query, "ok": r.ok(), "score": round(r.score,2),
                 "passed": r.passed, "failed": r.failed, "warnings": r.warnings}
                for r in results]
}
with open("test_results.json", "w") as f:
    json.dump(report, f, indent=2, ensure_ascii=False)
print(f"\n  Report saved → test_results.json")
