<script>
    export let data; // The structured stepper_data dict from the backend
</script>

<div class="stepper-container">
    <div class="stepper-header">
        <h3>Formation Checklist: {data.company_type}</h3>
        <div class="meta-info">
            <span class="meta-pill">Nationality: {data.investor_nationality}</span>
            <span class="meta-pill">Min Capital: ${data.minimum_capital_usd.toLocaleString()}</span>
            <span class="meta-pill {data.capital_meets_requirement ? 'pass' : 'fail'}">
                {data.capital_meets_requirement ? 'Capital Req Met' : 'Capital Too Low'}
            </span>
            <span class="meta-pill time">Est. Time: {data.total_est_days} days</span>
        </div>
    </div>

    <div class="stepper-body">
        {#each data.steps as step, index}
            <div class="step-item">
                <div class="step-number">{step.step}</div>
                <div class="step-content">
                    <h4>{step.title}</h4>
                    <p class="ministry">Authority: {step.ministry}</p>
                    <p class="duration">~{step.est_days} days</p>
                </div>
            </div>
        {/each}
    </div>
</div>

<style>
    .stepper-container {
        background: #ffffff;
        border: 1px solid #e1e4e8;
        border-radius: 8px;
        padding: 20px;
        margin-top: 15px;
        box-shadow: 0 2px 4px rgba(0,0,0,0.05);
    }

    .stepper-header h3 {
        margin-top: 0;
        color: #2c3e50;
        border-bottom: 2px solid #f0f2f5;
        padding-bottom: 10px;
    }

    .meta-info {
        display: flex;
        flex-wrap: wrap;
        gap: 10px;
        margin: 15px 0;
    }

    .meta-pill {
        background: #f1f3f5;
        padding: 5px 10px;
        border-radius: 15px;
        font-size: 0.85rem;
        font-weight: 600;
        color: #495057;
    }

    .meta-pill.pass { background: #d4edda; color: #155724; }
    .meta-pill.fail { background: #f8d7da; color: #721c24; }
    .meta-pill.time { background: #cce5ff; color: #004085; }

    .stepper-body {
        margin-top: 20px;
        display: flex;
        flex-direction: column;
        gap: 15px;
    }

    .step-item {
        display: flex;
        gap: 15px;
        align-items: flex-start;
    }

    .step-number {
        background: #0066cc;
        color: white;
        width: 30px;
        height: 30px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: bold;
        flex-shrink: 0;
    }

    .step-content {
        background: #f8f9fa;
        padding: 12px 15px;
        border-radius: 6px;
        flex: 1;
        border-left: 4px solid #0066cc;
    }

    .step-content h4 {
        margin: 0 0 5px 0;
        color: #2c3e50;
    }

    .step-content p {
        margin: 0;
        font-size: 0.9rem;
        color: #6c757d;
    }

    .duration {
        font-weight: bold;
        color: #e67e22 !important;
        margin-top: 5px !important;
    }
</style>
