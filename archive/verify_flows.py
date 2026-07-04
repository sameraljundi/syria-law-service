#!/usr/bin/env python3
import sys
import httpx
import json

URL = "http://localhost:8010/query"

def run_test(name, payload):
    print(f"\n========================================\nTEST: {name}\n========================================")
    try:
        resp = httpx.post(URL, json=payload, timeout=120.0)
        if resp.status_code != 200:
            print(f"FAILED (status={resp.status_code}): {resp.text}")
            return False
            
        data = resp.json()
        
        # Check intermediate step 0 language mode
        intermediate = data.get("intermediate") or []
        step_0 = next((s for s in intermediate if s.get("step_id") == 0), {})
        lang_mode = step_0.get("language_mode")
        print(f"Resolved Language Mode: {lang_mode}")
        
        # Check response structure
        raw = data.get("raw_output") or {}
        print(f"Primary Language: {raw.get('primary_language')}")
        print(f"Answer EN: {str(raw.get('answer_en'))[:100]}...")
        print(f"Answer AR: {str(raw.get('answer_ar'))[:100]}...")
        
        # Invariants validations
        if lang_mode == "en":
            assert raw.get("answer_ar") == "", "AR answer must be empty for English-only mode"
            assert raw.get("answer_en") != "", "EN answer must not be empty for English-only mode"
        elif lang_mode == "ar":
            assert raw.get("answer_en") == "", "EN answer must be empty for Arabic-only mode"
            assert raw.get("answer_ar") != "", "AR answer must not be empty for Arabic-only mode"
            
        print("PASS")
        return True
    except Exception as e:
        print(f"CRASHED: {e}")
        return False

# Test 1: English-only lookup
t1 = run_test("English-only Lookup", {
    "query": "requirements for foreign ownership of real estate",
    "lang": "en",
    "persona": "investor"
})

# Test 2: Arabic-only lookup
t2 = run_test("Arabic-only Lookup", {
    "query": "ما هي شروط تملك العقارات للأجانب بموجب القانون السوري؟",
    "lang": "ar",
    "persona": "general"
})

# Test 3: Bilingual/Investor lookup (Query in Arabic, Interface in English)
t3 = run_test("Bilingual/Investor Lookup", {
    "query": "ما هي شروط تملك العقارات للأجانب؟",
    "lang": "en",
    "intent_hint": "investment_query",
    "persona": "investor"
})

if not (t1 and t2 and t3):
    print("\nSome tests failed!")
    sys.exit(1)
else:
    print("\nAll flow verifications passed successfully!")
