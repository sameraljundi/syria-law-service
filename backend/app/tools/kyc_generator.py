# backend/app/agents/tools/kyc_generator.py

def generate_kyc_checklist(is_foreign: bool, capital_usd: float) -> list:
    """
    Generates a dynamic Anti-Money Laundering (AML) and KYC checklist.
    """
    # Baseline documents required for ALL companies
    checklist = [
        "1. Commercial Register Extract (Current within 3 months)",
        "2. Authenticated Articles of Incorporation",
        "3. Ultimate Beneficial Ownership (UBO) Declaration"
    ]
    
    # Enhanced Due Diligence for Foreigners
    if is_foreign:
        checklist.extend([
            "4. Foreign Ministry Security Clearance (Form 4A)",
            "5. Passport Copies of Non-Resident Board Members",
            "6. Cross-Border Capital Transfer Approval (Central Bank of Syria)"
        ])
        
    # High-Net-Worth Flag (Over $1 Million)
    if capital_usd >= 1000000:
        checklist.append("7. Enhanced AML/CFT Financial Source Declaration (High Capital Injection)")
        
    return checklist