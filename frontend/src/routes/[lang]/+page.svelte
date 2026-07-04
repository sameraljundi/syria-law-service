<script>
    import { onMount } from 'svelte';
    import { page } from '$app/stores';
    import { agentState, submitQuery, fetchSessions, loadSession, currentUser } from '$lib/stores/agentStore.js';
    import { authUser, signOut, handleGoogleCallback } from '$lib/stores/authStore.js';
    import { marked } from 'marked';
    import FormationStepper from '$lib/components/FormationStepper.svelte';
    import FinancialDashboard from '$lib/components/FinancialDashboard.svelte';
    import SessionHistory from '$lib/components/SessionHistory.svelte';

    onMount(() => {
        fetchSessions();
    });

    // Configure marked to handle chat-style line breaks and GitHub Flavored Markdown
    marked.setOptions({
        breaks: true,
        gfm: true
    });

    // Reactively determine the language and layout direction from the URL
    $: lang = $page.params.lang || 'en';
    $: isRTL = lang === 'ar';

    let queryText = '';

    function handleSend() {
        if (!queryText.trim() || $agentState.isExecuting) return;
        submitQuery(queryText, lang);
        queryText = ''; // Clear input
        // Refresh sessions list after a moment to capture the new title
        setTimeout(fetchSessions, 2000);
    }

    function startNewChat() {
        agentState.update(s => ({ ...s, threadId: null, messages: [], activeNode: null, error: null, structuredData: null }));
    }

    async function sendFeedback(msg, rating) {
        const apiUrl = import.meta.env.VITE_PUBLIC_API_URL || 'http://localhost:8010';
        try {
            await fetch(`${apiUrl}/api/feedback`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    rating,
                    session_id: $agentState.threadId,
                    correlation_id: msg.correlationId || null,
                    reason: rating < 0 ? 'incomplete' : null,
                    query_text: msg.query || msg.userQuery || null,
                }),
            });
        } catch (e) {
            console.warn('feedback failed', e);
        }
    }

    // Sync current user ID with agentStore when auth changes
    $: {
        if ($authUser) {
            currentUser.set($authUser.email); // Use email as the consistent user_id
        } else {
            currentUser.set('guest');
        }
    }

    onMount(() => {
        // Expose callback globally for Google script
        window.handleGoogleCredentialResponse = async (response) => {
            try {
                await handleGoogleCallback(response);
                startNewChat();
                setTimeout(fetchSessions, 100);
            } catch (e) {
                console.error("Failed to handle Google callback", e);
            }
        };

        // Initialize Google Sign-In button if available
        const initGoogleButton = () => {
            if (window.google && document.getElementById('g_id_onload')) {
                const clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID;
                if (clientId) {
                    window.google.accounts.id.initialize({
                        client_id: clientId,
                        callback: window.handleGoogleCredentialResponse
                    });
                    window.google.accounts.id.renderButton(
                        document.getElementById("googleSignInBtn"),
                        { theme: "outline", size: "large", type: "standard", shape: "pill", width: 250 }
                    );
                }
            } else {
                setTimeout(initGoogleButton, 100);
            }
        };
        initGoogleButton();
    });
</script>

<main dir={isRTL ? 'rtl' : 'ltr'} class="dashboard">
    
    <aside class="execution-panel">
        <h2>Sovereign Status</h2>
        <div class="status-indicator">
            <span class="pulse" class:active={$agentState.isExecuting}></span>
            <p class="status-text" data-testid="status-bar">{$agentState.status}</p>
        </div>
        
        <div class="node-tracker">
            <h3>Active Sub-Agent:</h3>
            <div class="badge">
                {$agentState.activeNode ? $agentState.activeNode.replace('_', ' ').toUpperCase() : 'AWAITING INPUT'}
            </div>
        </div>

        {#if $agentState.error}
            <div class="error-box" data-testid="system-error">
                <p>SYSTEM FAULT: {$agentState.error}</p>
            </div>
        {/if}

        <div class="sidebar-section user-profile">
            <h3>👤 {isRTL ? 'المستخدم الحالي' : 'Current User'}</h3>
            
            {#if $authUser}
                <div class="authenticated-profile">
                    <img src={$authUser.picture} alt="Profile" class="profile-pic" referrerpolicy="no-referrer" />
                    <div class="profile-info">
                        <strong>{$authUser.name}</strong>
                        <span class="profile-email">{$authUser.email}</span>
                    </div>
                </div>
                <button class="sign-out-btn" on:click={signOut}>
                    {isRTL ? 'تسجيل الخروج' : 'Sign Out'}
                </button>
            {:else}
                <div class="guest-profile">
                    <p><em>{isRTL ? 'تتصفح كضيف' : 'Browsing as Guest'}</em></p>
                    <div id="g_id_onload"></div>
                    <div id="googleSignInBtn" class="google-btn-container"></div>
                </div>
            {/if}
        </div>

        <div class="sidebar-section">
            <button class="new-chat-btn" on:click={startNewChat} disabled={$agentState.isExecuting}>
                ➕ {isRTL ? 'محادثة جديدة' : 'New Chat'}
            </button>
        </div>

        <div class="sidebar-section">
            <h3>{isRTL ? 'استعلامات البدء السريع:' : 'Quick Start Queries'}</h3>
            <div class="suggestions-vertical">
                <button class="suggestion-btn" on:click={() => { queryText = 'What are the requirements for opening a foreign joint stock company in a border zone with $5M capital?'; handleSend(); }} disabled={$agentState.isExecuting}>
                    🏢 Company Formation
                </button>
                <button class="suggestion-btn" on:click={() => { queryText = 'What are the tax benefits of opening a power generation plant in Adra Industrial City with a $10m investment?'; handleSend(); }} disabled={$agentState.isExecuting}>
                    💰 Calculate Tax & ROI
                </button>
                <button class="suggestion-btn" on:click={() => { queryText = 'Can you summarize the telecom sector investment handbook?'; handleSend(); }} disabled={$agentState.isExecuting}>
                    📡 Telecom Sector Guide
                </button>
                <button class="suggestion-btn" on:click={() => { queryText = 'What are the employer obligations under the Syrian Employment Law?'; handleSend(); }} disabled={$agentState.isExecuting}>
                    💼 Employment Law
                </button>
                <button class="suggestion-btn" on:click={() => { queryText = 'What are the minimum capital requirements for an insurance company in Syria?'; handleSend(); }} disabled={$agentState.isExecuting}>
                    🛡️ Insurance Law
                </button>
                <button class="suggestion-btn" on:click={() => { queryText = 'كيف يمكنني تأسيس شركة محدودة المسؤولية برأس مال 50000 دولار؟'; handleSend(); }} disabled={$agentState.isExecuting}>
                    🇸🇾 تأسيس شركة باللغة العربية
                </button>
            </div>
        </div>

        <SessionHistory {lang} on:newChat={startNewChat} />

        <div class="legal-footer" role="contentinfo" data-testid="legal-disclaimer">
            <p>
                {#if isRTL}
                    للإرشاد العام فقط — ليست استشارة قانونية. تحقق من المصادر الرسمية.
                {:else}
                    General research only — not legal advice. Verify official sources.
                {/if}
            </p>
        </div>
    </aside>

    <section class="chat-interface">
        <header>
            <h1>Sovereign Legal AI</h1>
            <p>Target Framework: {lang.toUpperCase()}</p>
        </header>

       <div class="messages-container" data-testid="messages-container">
            {#each $agentState.messages as msg}
                <div class="message {msg.role}" data-testid={msg.role === 'ai' ? 'ai-message' : 'user-message'}>
                    <strong>{msg.role === 'user' ? 'Investor' : 'System'}:</strong>
                    
                    {#if msg.role === 'user'}
                        <p>{msg.content || '...'}</p>
                    {:else}
                        {#if msg.disclaimer}
                            <div class="translation-disclaimer" role="note">
                                <span class="disclaimer-icon" aria-hidden="true">ℹ️</span>
                                <div>
                                    {#if msg.translationQuality?.tier}
                                        <strong class="disclaimer-tier">
                                            {lang === 'ar' ? 'جودة الترجمة' : 'Translation quality'}:
                                            {msg.translationQuality.tier.replace(/_/g, ' ')}
                                        </strong>
                                    {/if}
                                    <p>{msg.disclaimer}</p>
                                </div>
                            </div>
                        {/if}
                        <div class="markdown-content" dir={isRTL ? 'rtl' : 'ltr'} data-testid="ai-content">
                            {@html marked.parse((msg.content || '').replace(/\\n/g, '\n'))}
                        </div>

                        {#if msg.extraction?.length}
                            <details class="extraction-panel" data-testid="extraction-panel">
                                <summary>
                                    {isRTL ? 'كيف بُنيت هذه الإجابة' : 'How this answer was built'}
                                    {#if msg.planProfile}
                                        <span class="profile-pill">{msg.planProfile}</span>
                                    {/if}
                                </summary>
                                <ol class="extraction-steps">
                                    {#each msg.extraction as step}
                                        <li data-testid="extraction-step">
                                            <div class="extraction-step-head">
                                                <strong>{step.label}</strong>
                                                {#if step.duration_ms != null}
                                                    <span class="extraction-meta">{Math.round(step.duration_ms)} ms</span>
                                                {/if}
                                            </div>
                                            {#if step.detail}
                                                <p class="extraction-detail">{step.detail}</p>
                                            {/if}
                                            <p class="extraction-meta-line">
                                                {#if step.tool}<span>tool: {step.tool}</span>{/if}
                                                {#if step.agent}<span>agent: {step.agent}</span>{/if}
                                                {#if step.hits != null}<span>hits: {step.hits}</span>{/if}
                                            </p>
                                        </li>
                                    {/each}
                                </ol>
                            </details>
                        {/if}

                        {#if msg.sources?.length}
                            <div class="sources-panel" role="doc-bibliography" data-testid="sources-panel">
                                <h4>{isRTL ? 'المصادر المسترجعة' : 'Retrieved sources'}</h4>
                                <ul class="sources-list">
                                    {#each msg.sources as src}
                                        <li class="source-item">
                                            <div class="source-header">
                                                <strong>{src.title || src.law_id}</strong>
                                                {#if src.law_number}
                                                    <span class="source-meta">
                                                        {isRTL ? 'قانون' : 'Law'} {src.law_number}
                                                    </span>
                                                {/if}
                                                {#if src.article}
                                                    <span class="source-meta">
                                                        · {isRTL ? 'مادة' : 'Art.'} {src.article}
                                                    </span>
                                                {/if}
                                            </div>
                                            {#if src.snippet}
                                                <p class="source-snippet" dir={isRTL ? 'rtl' : 'ltr'}>{src.snippet}</p>
                                            {/if}
                                        </li>
                                    {/each}
                                </ul>
                            </div>
                        {/if}

                        {#if msg.role !== 'user'}
                            <div class="feedback-row" aria-label={isRTL ? 'تقييم الإجابة' : 'Rate this answer'}>
                                <button type="button" class="feedback-btn" on:click={() => sendFeedback(msg, 1)} title={isRTL ? 'مفيد' : 'Helpful'}>👍</button>
                                <button type="button" class="feedback-btn" on:click={() => sendFeedback(msg, -1)} title={isRTL ? 'غير مفيد' : 'Not helpful'}>👎</button>
                            </div>
                        {/if}
                        
                        {#if msg.structuredData}
                            {#if msg.structuredData.type === 'formation_stepper'}
                                <FormationStepper data={msg.structuredData.data} />
                            {:else if msg.structuredData.type === 'financial_roi'}
                                <FinancialDashboard data={msg.structuredData} />
                            {/if}
                        {/if}
                    {/if}
                    
                </div>
            {/each}
        </div>

        <div class="input-area">
            <textarea 
                data-testid="query-input"
                bind:value={queryText} 
                placeholder="Describe your intended capital setup or query..."
                on:keydown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSend(); } }}
                disabled={$agentState.isExecuting}
            ></textarea>
            <button data-testid="query-submit" on:click={handleSend} disabled={$agentState.isExecuting}>
                Execute
            </button>
        </div>
    </section>
</main>

<style>
    /* Absolute baseline styling for MVP presentation */
    :global(body) {
        margin: 0;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        background-color: #f4f5f7;
        color: #1a1a1a;
    }

    .dashboard {
        display: flex;
        height: 100vh;
        gap: 20px;
        padding: 20px;
        box-sizing: border-box;
    }

    .execution-panel {
        flex: 1;
        background: #2c3e50;
        color: white;
        padding: 20px;
        border-radius: 12px;
        display: flex;
        flex-direction: column;
        gap: 20px;
    }

    .legal-footer {
        margin-top: auto;
        padding-top: 12px;
        border-top: 1px solid #e0e0e0;
        font-size: 0.72rem;
        line-height: 1.35;
        color: #666;
    }

    .legal-footer p {
        margin: 0;
    }

    .chat-interface {
        flex: 3;
        background: white;
        border-radius: 12px;
        display: flex;
        flex-direction: column;
        box-shadow: 0 4px 6px rgba(0,0,0,0.05);
        overflow: hidden;
    }

    header {
        padding: 20px;
        border-bottom: 1px solid #eee;
        background: #fafafa;
    }

    h1, h2, h3 { margin: 0; }
    h1 { font-size: 1.5rem; }
    
    .messages-container {
        flex: 1;
        padding: 20px;
        overflow-y: auto;
        display: flex;
        flex-direction: column;
        gap: 15px;
    }

    .message {
        padding: 15px;
        border-radius: 8px;
        max-width: 80%;
    }

    .message.user {
        background: #e3f2fd;
        align-self: flex-start;
    }

    .message.ai {
        background: #f1f3f5;
        align-self: flex-end;
        border: 1px solid #dee2e6;
    }

    .input-area {
        padding: 20px;
        border-top: 1px solid #eee;
        display: flex;
        gap: 10px;
    }

    textarea {
        flex: 1;
        padding: 12px;
        border: 1px solid #ccc;
        border-radius: 6px;
        resize: none;
        height: 50px;
        font-family: inherit;
    }

    button {
        padding: 0 30px;
        background: #0066cc;
        color: white;
        border: none;
        border-radius: 6px;
        cursor: pointer;
        font-weight: bold;
    }

    button:disabled { background: #999; cursor: not-allowed; }

    .sidebar-section {
        margin-top: 20px;
        border-top: 1px solid rgba(255,255,255,0.1);
        padding-top: 15px;
    }

    .sidebar-section h3 {
        font-size: 1rem;
        margin-bottom: 10px;
        color: #ecf0f1;
        font-weight: 600;
    }

    .suggestions-vertical {
        display: flex;
        flex-direction: column;
        gap: 8px;
    }

    .suggestion-btn {
        background: rgba(255,255,255,0.1);
        color: white;
        border: 1px solid rgba(255,255,255,0.2);
        padding: 8px 12px;
        border-radius: 6px;
        text-align: left;
        font-size: 0.85rem;
        cursor: pointer;
        transition: all 0.2s ease;
    }

    .suggestion-btn:hover {
        background: #3498db;
        border-color: #3498db;
    }

    .new-chat-btn {
        width: 100%;
        background: #27ae60;
        color: white;
        border: none;
        padding: 10px;
        border-radius: 6px;
        font-weight: bold;
        cursor: pointer;
        transition: background 0.2s;
        margin-bottom: 10px;
    }

    .new-chat-btn:hover {
        background: #2ecc71;
    }

    .user-profile {
        background: rgba(0, 0, 0, 0.2);
        padding: 10px;
        border-radius: 6px;
    }

    .history-list {
        list-style: none;
        padding: 0;
        margin: 0;
        display: flex;
        flex-direction: column;
        gap: 5px;
        max-height: 200px;
        overflow-y: auto;
    }

    .history-btn {
        background: transparent;
        color: #bdc3c7;
        border: none;
        padding: 5px 0;
        font-size: 0.8rem;
        text-align: left;
        cursor: pointer;
        width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        transition: color 0.2s;
    }

    .history-btn:hover, .history-btn.active {
        color: white;
        background: rgba(255,255,255,0.1);
        border-radius: 4px;
        padding-left: 5px;
    }

    .pulse {
        display: inline-block;
        width: 10px;
        height: 10px;
        background: #e74c3c;
        border-radius: 50%;
        margin-right: 10px;
    }
    
    .pulse.active { background: #2ecc71; box-shadow: 0 0 8px #2ecc71; }
    
    .badge {
        display: inline-block;
        background: #34495e;
        padding: 8px 12px;
        border-radius: 4px;
        font-family: monospace;
        margin-top: 10px;
    }
    
    .error-box {
        background: #e74c3c;
        padding: 15px;
        border-radius: 6px;
        font-weight: bold;
    }
    
    /* =========================================
       NEW GLOBAL STYLES FOR MARKDOWN INJECTION
       ========================================= */
    .markdown-content {
        white-space: pre-wrap; /* Preserves structural breaks across the bridge */
        word-break: break-word;
    }
    
    :global(.markdown-content h3) {
        font-size: 1.25rem;
        font-weight: 700;
        margin-top: 1.25rem;
        margin-bottom: 0.5rem;
        color: #2c3e50;
        border-bottom: 1px solid #ccc;
        padding-bottom: 4px;
        display: block; /* Forces header onto its own line */
    }
    
    :global(.markdown-content p) {
        margin-top: 0;
        margin-bottom: 1rem;
        line-height: 1.6;
    }

    :global(.markdown-content ul) {
        margin-top: 0.5rem;
        margin-bottom: 1rem;
        padding-left: 1.5rem;
        list-style-type: disc; /* Recovers standard bullet pointers */
    }

    :global(.markdown-content li) {
        margin-bottom: 0.5rem;
        line-height: 1.5;
        display: list-item; /* Forces item to respect layout rules */
    }

    :global(.markdown-content strong) {
        color: #1a1a1a;
        font-weight: 700;
    }

    .translation-disclaimer {
        margin-bottom: 12px;
        padding: 10px 12px;
        background: #fff8e1;
        border: 1px solid #ffe082;
        border-radius: 6px;
        display: flex;
        gap: 8px;
        align-items: flex-start;
        font-size: 0.875rem;
        line-height: 1.5;
        color: #5d4037;
    }

    .disclaimer-tier {
        display: block;
        margin-bottom: 4px;
        font-size: 0.75rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: #e65100;
    }

    .translation-disclaimer p {
        margin: 0;
    }

    .disclaimer-icon {
        flex-shrink: 0;
    }

    .sources-panel {
        margin-top: 14px;
        padding: 12px 14px;
        background: #f5f7fa;
        border: 1px solid #dce3ec;
        border-radius: 6px;
        font-size: 0.875rem;
    }

    .sources-panel h4 {
        margin: 0 0 10px;
        font-size: 0.8rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: #546e7a;
    }

    .feedback-row {
        display: flex;
        gap: 0.5rem;
        margin-top: 0.5rem;
    }

    .feedback-btn {
        background: transparent;
        border: 1px solid #cbd5e0;
        border-radius: 6px;
        padding: 0.15rem 0.5rem;
        cursor: pointer;
        font-size: 1rem;
    }

    .feedback-btn:hover {
        background: #edf2f7;
    }

    .sources-list {
        margin: 0;
        padding: 0;
        list-style: none;
    }

    .source-item + .source-item {
        margin-top: 10px;
        padding-top: 10px;
        border-top: 1px solid #e0e6ed;
    }

    .source-header {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        align-items: baseline;
    }

    .source-meta {
        color: #607d8b;
        font-size: 0.8rem;
    }

    .source-snippet {
        margin: 6px 0 0;
        padding: 8px 10px;
        background: #fff;
        border-radius: 4px;
        border-inline-start: 3px solid #90a4ae;
        color: #37474f;
        line-height: 1.55;
        white-space: pre-wrap;
        font-size: 0.82rem;
    }

    .authenticated-profile {
        display: flex;
        align-items: center;
        gap: 12px;
        margin-bottom: 12px;
    }

    .profile-pic {
        width: 40px;
        height: 40px;
        border-radius: 50%;
        border: 2px solid #ccc;
    }

    .profile-info {
        display: flex;
        flex-direction: column;
    }

    .profile-email {
        font-size: 0.8rem;
        color: #666;
    }

    .sign-out-btn {
        width: 100%;
        padding: 8px;
        background: #f44336;
        color: white;
        border: none;
        border-radius: 4px;
        cursor: pointer;
    }

    .sign-out-btn:hover {
        background: #d32f2f;
    }

    .guest-profile {
        text-align: center;
        margin-bottom: 10px;
    }

    .google-btn-container {
        display: flex;
        justify-content: center;
        margin-top: 10px;
    }

    .extraction-panel {
        margin-top: 12px;
        border: 1px solid #e2e8f0;
        border-radius: 8px;
        background: #f8fafc;
        padding: 8px 12px;
    }
    .extraction-panel summary {
        cursor: pointer;
        font-weight: 600;
        font-size: 0.9rem;
        color: #334155;
        display: flex;
        align-items: center;
        gap: 8px;
        list-style: none;
    }
    .extraction-panel summary::-webkit-details-marker { display: none; }
    .profile-pill {
        font-size: 0.7rem;
        font-weight: 600;
        text-transform: uppercase;
        background: #e2e8f0;
        color: #475569;
        padding: 2px 8px;
        border-radius: 999px;
    }
    .extraction-steps {
        margin: 10px 0 4px;
        padding-inline-start: 1.2rem;
        display: flex;
        flex-direction: column;
        gap: 8px;
    }
    .extraction-steps li {
        background: white;
        border: 1px solid #eef2f7;
        border-radius: 6px;
        padding: 8px 10px;
    }
    .extraction-step-head {
        display: flex;
        justify-content: space-between;
        gap: 8px;
        align-items: baseline;
    }
    .extraction-detail {
        margin: 4px 0 0;
        font-size: 0.85rem;
        color: #475569;
    }
    .extraction-meta, .extraction-meta-line {
        font-size: 0.75rem;
        color: #94a3b8;
    }
    .extraction-meta-line {
        margin: 4px 0 0;
        display: flex;
        flex-wrap: wrap;
        gap: 10px;
    }
</style>