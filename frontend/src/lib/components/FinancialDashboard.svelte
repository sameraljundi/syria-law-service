<script>
    export let data; // structured_data from financial_specialist
    $: tax = data.tax_data;
    $: roi = data.roi_data;
</script>

<div class="dashboard-container">
    <div class="summary-cards">
        <div class="card">
            <h4>Zone Designation</h4>
            <p class="value">{tax.zone_type}</p>
        </div>
        <div class="card highlight">
            <h4>Tax Holiday</h4>
            <p class="value">{tax.holiday_duration_years} Years</p>
        </div>
        <div class="card savings">
            <h4>Annual Tax Savings</h4>
            <p class="value">${tax.annual_savings_usd.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</p>
        </div>
    </div>

    <div class="comparison-section">
        <h3>ROI Projection over Tax Holiday ({tax.holiday_duration_years} Years)</h3>
        <div class="comparison-grid">
            <div class="col standard">
                <div class="col-header">Standard Tax Profile</div>
                <div class="stat-row">
                    <span>Corporate Tax Rate:</span>
                    <strong>{tax.base_rate_applied}</strong>
                </div>
                <div class="stat-row">
                    <span>Break-even Timeline:</span>
                    <strong>{roi.break_even_standard_years} years</strong>
                </div>
                <div class="stat-row">
                    <span>Net Present Value (NPV):</span>
                    <strong>${roi.npv_standard_usd.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</strong>
                </div>
            </div>
            <div class="col law18">
                <div class="col-header">Law 18 Exempt Profile</div>
                <div class="stat-row">
                    <span>Applied Tax Rate:</span>
                    <strong class="green">{tax.law18_rate_applied}</strong>
                </div>
                <div class="stat-row">
                    <span>Break-even Timeline:</span>
                    <strong class="green">{roi.break_even_law18_years} years</strong>
                </div>
                <div class="stat-row">
                    <span>Net Present Value (NPV):</span>
                    <strong class="green">${roi.npv_law18_usd.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</strong>
                </div>
            </div>
        </div>
        <div class="acceleration-banner">
            <span class="icon">🚀</span>
            Law 18 accelerates your break-even by <strong>{roi.break_even_acceleration_years} years</strong> and generates an additional <strong>${roi.total_tax_savings_over_holiday.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</strong> in pure tax savings over the holiday period.
        </div>
    </div>
</div>

<style>
    .dashboard-container {
        margin-top: 20px;
        font-family: inherit;
    }

    .summary-cards {
        display: flex;
        gap: 15px;
        margin-bottom: 20px;
    }

    .card {
        flex: 1;
        background: white;
        border: 1px solid #e1e4e8;
        border-radius: 8px;
        padding: 15px;
        box-shadow: 0 2px 4px rgba(0,0,0,0.05);
    }

    .card h4 {
        margin: 0 0 10px 0;
        color: #6c757d;
        font-size: 0.9rem;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }

    .card .value {
        margin: 0;
        font-size: 1.5rem;
        font-weight: bold;
        color: #2c3e50;
    }

    .card.highlight {
        border-color: #0066cc;
        background: #f0f7ff;
    }
    .card.highlight .value { color: #0066cc; }

    .card.savings {
        border-color: #2ecc71;
        background: #f4fdf8;
    }
    .card.savings .value { color: #27ae60; }

    .comparison-section {
        background: white;
        border: 1px solid #e1e4e8;
        border-radius: 8px;
        overflow: hidden;
    }

    .comparison-section h3 {
        margin: 0;
        padding: 15px 20px;
        background: #f8f9fa;
        border-bottom: 1px solid #e1e4e8;
        color: #2c3e50;
    }

    .comparison-grid {
        display: flex;
    }

    .col {
        flex: 1;
        padding: 20px;
    }

    .col.standard {
        border-right: 1px solid #e1e4e8;
        background: #fafafa;
    }

    .col-header {
        font-weight: bold;
        text-align: center;
        margin-bottom: 15px;
        padding-bottom: 10px;
        border-bottom: 2px solid #ccc;
        color: #495057;
    }

    .col.law18 .col-header {
        border-bottom-color: #2ecc71;
        color: #27ae60;
    }

    .stat-row {
        display: flex;
        justify-content: space-between;
        margin-bottom: 12px;
        font-size: 0.95rem;
    }

    .stat-row span { color: #6c757d; }
    .stat-row strong { color: #2c3e50; }
    .stat-row strong.green { color: #27ae60; }

    .acceleration-banner {
        background: #0066cc;
        color: white;
        padding: 15px 20px;
        font-size: 0.95rem;
        display: flex;
        align-items: center;
        gap: 10px;
    }
</style>
