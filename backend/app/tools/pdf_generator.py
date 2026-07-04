from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

def generate_investment_brief(tax_data, kyc_data, filepath="investment_brief.pdf"):
    c = canvas.Canvas(filepath, pagesize=letter)
    c.drawString(100, 750, "Project Investment Feasibility Brief")
    c.drawString(100, 730, f"Annual Tax Savings: {tax_data['annual_savings_usd']}")
    # Add more rows as needed...
    c.save()
    return filepath