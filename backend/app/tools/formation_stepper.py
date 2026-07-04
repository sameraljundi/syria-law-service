# backend/app/tools/formation_stepper.py

def generate_formation_steps(company_type: str, nationality: str, sector: str, capital_usd: float, zone: str) -> dict:
    """
    Deterministically generates the Syrian company formation steps based on inputs.
    """
    company_type = company_type.lower()
    nationality = nationality.lower()
    zone = zone.lower()
    
    # Decree 29/2011 minimum capitals (in SYP) and USD approx
    if "joint stock" in company_type:
        min_capital_syp = 500_000_000
        min_capital_usd_approx = 50000
        comp_type_name = "Joint-Stock Company (JSC)"
        partners = "Founders limit determined by shares"
    elif "branch" in company_type:
        min_capital_syp = 50_000_000
        min_capital_usd_approx = 5000
        comp_type_name = "Foreign Branch Office"
        partners = "N/A"
    else:
        min_capital_syp = 50_000_000  # Default to LLC
        min_capital_usd_approx = 5000
        comp_type_name = "Limited Liability Company (LLC)"
        partners = "Minimum 2, Maximum 25"
        
    steps = [
        {"step": 1, "title": "Reserve Company Name", "ministry": "Ministry of Internal Trade and Consumer Protection (MITCP)", "est_days": 3},
        {"step": 2, "title": "Draft and Notarize Articles of Incorporation", "ministry": "Notary Public", "est_days": 2},
    ]
    
    if "foreign" in nationality or "non-syrian" in nationality:
        steps.append({"step": 3, "title": "Obtain Security Clearance for Foreign Founders", "ministry": "Ministry of Interior", "est_days": 14})
        
    if any(z in zone for z in ["border", "coastal"]):
        steps.append({"step": len(steps)+1, "title": "Law 41/2004 Border Municipality Approval", "ministry": "Ministry of Defense", "est_days": 20})
        
    steps.append({"step": len(steps)+1, "title": "Open Financial Record & Pay Stamp Duty (~0.4% of capital)", "ministry": "Ministry of Finance", "est_days": 3})
    steps.append({"step": len(steps)+1, "title": "Publish in Official Gazette", "ministry": "Official Gazette", "est_days": 1})
    steps.append({"step": len(steps)+1, "title": "Deposit Initial Capital (Minimum 40% upfront)", "ministry": "Commercial Bank of Syria", "est_days": 1})
    steps.append({"step": len(steps)+1, "title": "Register in Commercial Register", "ministry": "MITCP", "est_days": 5})
    steps.append({"step": len(steps)+1, "title": "Register for Tax ID", "ministry": "Ministry of Finance", "est_days": 3})
    steps.append({"step": len(steps)+1, "title": "Register Employees (Priority to Nationals)", "ministry": "Social Security Organization", "est_days": 2})
    
    if "telecom" in sector.lower():
        steps.append({"step": len(steps)+1, "title": "Obtain Sector License", "ministry": "Syrian Telecommunications and Post Regulatory Authority", "est_days": 30})
    elif "power" in sector.lower() or "energy" in sector.lower():
        steps.append({"step": len(steps)+1, "title": "Obtain Sector License", "ministry": "Ministry of Electricity", "est_days": 45})
    
    total_days = sum(s["est_days"] for s in steps)
    
    # Re-number steps linearly
    for idx, s in enumerate(steps):
        s["step"] = idx + 1
    
    return {
        "company_type": comp_type_name,
        "investor_nationality": nationality.title() if nationality else "Syrian",
        "minimum_capital_syp": min_capital_syp,
        "minimum_capital_usd": min_capital_usd_approx,
        "capital_meets_requirement": capital_usd >= min_capital_usd_approx,
        "foreign_ownership_limit": "100% permitted (Investment Law 18/2021) in most sectors",
        "partners_limit": partners,
        "total_est_days": total_days,
        "steps": steps
    }
