# backend/app/tools/roi_calculator.py

def calculate_roi_projection(capital_usd: float, projected_annual_revenue: float, holiday_years: int, tax_discount: float) -> dict:
    """
    Calculates ROI, NPV, and Break-even timeline over the tax holiday period.
    """
    base_tax_rate = 0.28
    
    if projected_annual_revenue <= 0:
        projected_annual_revenue = capital_usd * 0.15
        
    annual_profit_standard = projected_annual_revenue * (1 - base_tax_rate)
    annual_profit_law18 = projected_annual_revenue * (1 - (base_tax_rate * (1 - tax_discount)))
    
    # Break-even in years
    break_even_standard = capital_usd / annual_profit_standard if annual_profit_standard > 0 else 0
    break_even_law18 = capital_usd / annual_profit_law18 if annual_profit_law18 > 0 else 0
    
    # Simple NPV (10% discount rate) over the holiday period
    discount_rate = 0.10
    npv_standard = sum([annual_profit_standard / ((1 + discount_rate) ** year) for year in range(1, holiday_years + 1)]) - capital_usd
    npv_law18 = sum([annual_profit_law18 / ((1 + discount_rate) ** year) for year in range(1, holiday_years + 1)]) - capital_usd
    
    return {
        "break_even_standard_years": round(break_even_standard, 1),
        "break_even_law18_years": round(break_even_law18, 1),
        "break_even_acceleration_years": round(break_even_standard - break_even_law18, 1),
        "npv_standard_usd": round(npv_standard, 2),
        "npv_law18_usd": round(npv_law18, 2),
        "total_tax_savings_over_holiday": round((annual_profit_law18 - annual_profit_standard) * holiday_years, 2)
    }
