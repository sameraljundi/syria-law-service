# backend/app/tools/tax_calculator.py

def calculate_law18_benefits(capital_usd: float, sector: str, zone: str = "") -> dict:
    """
    Deterministically calculates standard corporate tax vs Law 18 exemptions based on zone and sector.
    """
    base_tax_rate = 0.28  # 28% Standard Syrian Corporate Tax
    
    zone = zone.lower()
    
    # Determine tax holiday duration based on Law 18 Articles 19-21
    if any(z in zone for z in ["adra", "hassia", "sheikh najjar", "industrial city"]):
        holiday_years = 10
        tax_discount = 1.0  # 100% off
        zone_type = "Industrial City"
    elif "development" in zone:
        holiday_years = 7
        tax_discount = 1.0  # 100% off
        zone_type = "Development Zone"
    else:
        holiday_years = 5
        tax_discount = 0.5  # 50% off
        zone_type = "Standard Zone"
    
    # Assume a standard 15% annual ROI for the projection
    projected_annual_revenue = capital_usd * 0.15
    standard_tax_liability = projected_annual_revenue * base_tax_rate
    law18_tax_liability = standard_tax_liability * (1 - tax_discount)
    annual_savings = standard_tax_liability - law18_tax_liability
    
    return {
        "zone_type": zone_type,
        "holiday_duration_years": holiday_years,
        "base_rate_applied": f"{base_tax_rate * 100:.0f}%",
        "law18_rate_applied": f"{(base_tax_rate * (1 - tax_discount)) * 100:.0f}%",
        "tax_discount_ratio": tax_discount,
        "projected_revenue": projected_annual_revenue,
        "standard_tax_usd": standard_tax_liability,
        "law18_tax_usd": law18_tax_liability,
        "annual_savings_usd": annual_savings,
        "customs_status": "0% (Full Law 18 Exemption on Machinery Imports)"
    }