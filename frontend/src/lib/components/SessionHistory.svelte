<script>
    export let lang = 'en';
    import { agentState, loadSession, fetchSessions, currentUser } from '$lib/stores/agentStore.js';
    import { createEventDispatcher } from 'svelte';

    const dispatch = createEventDispatcher();
    
    // Formatting date helper
    function formatDate(isoString) {
        if (!isoString) return '';
        const d = new Date(isoString);
        return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    }

    async function deleteSession(threadId) {
        try {
            const apiUrl = import.meta.env.VITE_PUBLIC_API_URL || 'http://localhost:8010';
            const res = await fetch(`${apiUrl}/api/sessions/${threadId}`, { method: 'DELETE' });
            if (res.ok) {
                // Remove it locally without fetching again
                agentState.update(s => ({
                    ...s,
                    sessions: s.sessions.filter(sess => sess.thread_id !== threadId)
                }));
                // If the deleted session was active, clear chat
                let currentThread = null;
                agentState.subscribe(s => { currentThread = s.threadId; })();
                if (currentThread === threadId) {
                    dispatch('newChat');
                }
            }
        } catch (e) {
            console.error("Failed to delete session", e);
        }
    }
</script>

<div class="session-history">
    <div class="history-header">
        <h3>💬 Chat History</h3>
    </div>

    <div class="sessions-list">
        {#if $agentState.sessions.filter(s => s.lang === lang).length === 0}
            <p class="empty-state">No past sessions found for {$currentUser}.</p>
        {:else}
            {#each $agentState.sessions.filter(s => s.lang === lang) as session}
                <div class="session-item" class:active={$agentState.threadId === session.thread_id}>
                    <button class="session-loader" on:click={() => loadSession(session.thread_id)}>
                        <span class="session-title">{session.title}</span>
                        <span class="session-date">{formatDate(session.updated_at)}</span>
                    </button>
                    <button class="delete-btn" on:click={() => deleteSession(session.thread_id)} title="Delete Chat">
                        &times;
                    </button>
                </div>
            {/each}
        {/if}
    </div>
</div>

<style>
    .session-history {
        margin-top: 1.5rem;
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 12px;
        overflow: hidden;
        display: flex;
        flex-direction: column;
        max-height: 400px; /* Ensures it scrolls inside the aside */
    }

    .history-header {
        padding: 1rem;
        background: rgba(255, 255, 255, 0.02);
        border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    }

    .history-header h3 {
        margin: 0;
        font-size: 0.95rem;
        color: var(--accent-gold);
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }

    .sessions-list {
        overflow-y: auto;
        padding: 0.5rem;
        display: flex;
        flex-direction: column;
        gap: 0.25rem;
        flex-grow: 1;
    }

    .sessions-list::-webkit-scrollbar {
        width: 4px;
    }

    .sessions-list::-webkit-scrollbar-thumb {
        background: rgba(255, 255, 255, 0.2);
        border-radius: 4px;
    }

    .empty-state {
        color: rgba(255, 255, 255, 0.4);
        font-size: 0.85rem;
        text-align: center;
        padding: 1rem;
    }

    .session-item {
        display: flex;
        align-items: center;
        border-radius: 8px;
        transition: all 0.2s ease;
        background: transparent;
    }

    .session-item:hover {
        background: rgba(255, 255, 255, 0.05);
    }

    .session-item.active {
        background: rgba(212, 175, 55, 0.15); /* Accent gold transparent */
        border: 1px solid rgba(212, 175, 55, 0.3);
    }

    .session-loader {
        flex-grow: 1;
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        padding: 0.75rem 0.5rem;
        background: none;
        border: none;
        cursor: pointer;
        text-align: left;
        gap: 0.25rem;
        overflow: hidden;
    }

    .session-title {
        font-size: 0.85rem;
        color: #e2e8f0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        width: 100%;
        font-weight: 500;
    }

    .session-date {
        font-size: 0.7rem;
        color: rgba(255, 255, 255, 0.5);
    }

    .delete-btn {
        background: none;
        border: none;
        color: rgba(255, 255, 255, 0.3);
        font-size: 1.25rem;
        padding: 0 0.75rem;
        cursor: pointer;
        transition: color 0.2s;
    }

    .delete-btn:hover {
        color: #ef4444; /* red hover */
    }
</style>
