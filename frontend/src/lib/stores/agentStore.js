import { writable } from 'svelte/store';
import { sessionToken } from './authStore.js';
import { parseSseLine } from '$lib/sse.js';

// Writable store for the active user session
export const currentUser = writable('guest');

// Persistent cross-session identity for long-term memory.
function getUserId() {
    let id = 'guest';
    currentUser.subscribe(value => { id = value; })(); // get current value synchronously
    return id.trim() || 'guest';
}

// Ensure the store is synced with localStorage so it persists across reloads
if (typeof window !== 'undefined') {
    const savedUser = window.localStorage.getItem('sovereign_current_user');
    if (savedUser) currentUser.set(savedUser);

    currentUser.subscribe(value => {
        window.localStorage.setItem('sovereign_current_user', value);
    });
}

export const agentState = writable({
    messages: [],
    status: 'Ready to assist',
    isExecuting: false,
    activeNode: null,
    threadId: null,   // one conversation (short-term memory)
    error: null,
    sessions: []      // List of past threads from backend
});

// Reactively fetch sessions when the user changes
if (typeof window !== 'undefined') {
    currentUser.subscribe(userId => {
        if (typeof fetchSessions === 'function') {
            fetchSessions();
        }
    });
}

export async function fetchSessions() {
    const userId = getUserId();
    if (!userId) return;
    
    let token = null;
    sessionToken.subscribe(val => token = val)();

    const headers = {};
    if (token) headers['Authorization'] = `Bearer ${token}`;

    try {
        const apiUrl = import.meta.env.VITE_PUBLIC_API_URL || 'http://localhost:8010';
        const res = await fetch(`${apiUrl}/api/sessions/${userId}`, { headers, cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            const sessionsList = Array.isArray(data) ? data : [];
            agentState.update(s => ({ ...s, sessions: sessionsList }));
        }
    } catch (e) {
        console.error("Failed to fetch sessions", e);
    }
}

export async function loadSession(threadId) {
    agentState.update(s => ({ ...s, isExecuting: true, status: 'Loading session...', threadId }));
    
    let token = null;
    sessionToken.subscribe(val => token = val)();

    const headers = {};
    if (token) headers['Authorization'] = `Bearer ${token}`;

    try {
        const apiUrl = import.meta.env.VITE_PUBLIC_API_URL || 'http://localhost:8010';
        const res = await fetch(`${apiUrl}/api/sessions/thread/${threadId}`, { headers, cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            agentState.update(s => ({ 
                ...s, 
                messages: data.messages || [],
                isExecuting: false,
                status: 'Ready to assist',
                error: null,
                activeNode: null
            }));
        } else {
            throw new Error("Failed to load session transcript");
        }
    } catch (e) {
        console.error("Failed to load session", e);
        agentState.update(s => ({ ...s, isExecuting: false, error: e.message }));
    }
}

function applyStreamEvent(data) {
    if (data.node === 'init') {
        agentState.update(s => ({ ...s, threadId: data.thread_id }));
        return 'continue';
    }

    if (data.node === 'error') {
        agentState.update(s => ({
            ...s,
            isExecuting: false,
            error: data.content,
            status: 'System Fault',
        }));
        return 'stop';
    }

    if (data.node === 'END') {
        agentState.update(s => {
            const tq = data.translation_quality;
            const prev = s.messages[s.messages.length - 1];
            const updatedMsg = {
                ...prev,
                ...(tq ? { translationQuality: tq } : {}),
                ...(tq?.disclaimer ? { disclaimer: tq.disclaimer } : {}),
                ...(data.structured_data ? { structuredData: data.structured_data } : {}),
                ...(prev.sources ? { sources: prev.sources } : {}),
            };
            return {
                ...s,
                isExecuting: false,
                status: 'Execution Complete',
                activeNode: 'END',
                messages: [...s.messages.slice(0, -1), updatedMsg],
            };
        });
        return 'stop';
    }

    agentState.update(s => {
        const prev = s.messages[s.messages.length - 1];
        const updatedMsg = {
            ...prev,
            node: data.node,
            content: data.content ? prev.content + data.content : prev.content,
        };
        if (data.translation_quality) {
            updatedMsg.translationQuality = data.translation_quality;
            if (data.translation_quality.disclaimer) {
                updatedMsg.disclaimer = data.translation_quality.disclaimer;
            }
        }
        if (data.structured_data) {
            updatedMsg.structuredData = data.structured_data;
        }
        if (Array.isArray(data.sources) && data.sources.length) {
            updatedMsg.sources = data.sources;
        }
        if (data.correlation_id) {
            updatedMsg.correlationId = data.correlation_id;
        }
        if (Array.isArray(data.extraction) && data.extraction.length) {
            updatedMsg.extraction = data.extraction;
        }
        if (data.plan_profile) {
            updatedMsg.planProfile = data.plan_profile;
        }
        return {
            ...s,
            status: data.status || s.status,
            activeNode: data.node,
            messages: [...s.messages.slice(0, -1), updatedMsg],
        };
    });
    return 'continue';
}

function formatUserError(err) {
    const msg = err?.message || String(err);
    if (msg.includes('Failed to fetch') || msg.includes('NetworkError')) {
        return 'Unable to reach the legal research API. Check your connection or try again in a moment.';
    }
    if (/Backend returned 5\d\d/.test(msg)) {
        return 'The server encountered an error processing your query. Please try again or rephrase your question.';
    }
    if (/Backend returned 4\d\d/.test(msg)) {
        return 'Your request could not be processed. Please sign in again or start a new chat.';
    }
    return msg;
}

export async function submitQuery(text, lang) {
    agentState.update(s => ({
        ...s,
        isExecuting: true,
        status: 'Initializing Sovereign Engine...',
        error: null,
        messages: [...s.messages, { role: 'user', content: text }]
    }));

    try {
        const apiUrl = import.meta.env.VITE_PUBLIC_API_URL || 'http://localhost:8010';

        let currentThreadId = null;
        agentState.subscribe(s => { currentThreadId = s.threadId; })();

        let token = null;
        sessionToken.subscribe(val => token = val)();

        const headers = {
            'Content-Type': 'application/json',
            'Accept-Language': lang,
            'Accept': 'text/event-stream'
        };
        if (token) headers['Authorization'] = `Bearer ${token}`;

        const payload = {
            text,
            lang,
            thread_id: currentThreadId || '',
            user_id: getUserId() || '',
        };
        const response = await fetch(`${apiUrl}/api/query`, {
            method: 'POST',
            headers,
            body: JSON.stringify(payload),
            cache: 'no-store',
            keepalive: false
        });

        if (!response.ok) throw new Error(`Backend returned ${response.status}`);
        if (!response.body) throw new Error('Streaming not supported by this browser.');

        const reader = response.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';
        let finished = false;

        agentState.update(s => ({
            ...s,
            messages: [...s.messages, { role: 'ai', content: '', node: '' }]
        }));

        const drainLines = (lines, keepPartial) => {
            const partial = keepPartial ? lines.pop() : '';
            for (const line of lines) {
                const data = parseSseLine(line);
                if (!data) continue;
                if (applyStreamEvent(data) === 'stop') {
                    finished = true;
                    break;
                }
            }
            return partial;
        };

        while (!finished) {
            const { done, value } = await reader.read();
            if (value) {
                buffer += decoder.decode(value, { stream: !done });
            }

            buffer = drainLines(buffer.split('\n'), !done);

            if (done) {
                if (buffer.trim()) {
                    drainLines([buffer], false);
                }
                break;
            }
        }
    } catch (err) {
        agentState.update(s => ({ ...s, isExecuting: false, error: formatUserError(err), status: 'System Error' }));
    } finally {
        agentState.update(s => (s.isExecuting ? { ...s, isExecuting: false } : s));
    }
}

export { parseSseLine };
