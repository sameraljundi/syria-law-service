/** SSE line parsing shared by agentStore and Playwright helpers. */

export function parseSseLine(line) {
    if (!line.startsWith('data: ')) return null;
    const dataStr = line.slice(6).trim();
    if (!dataStr) return null;
    try {
        return JSON.parse(dataStr);
    } catch {
        return null;
    }
}

export function parseSseBuffer(buffer) {
    const events = [];
    for (const line of buffer.split('\n')) {
        const data = parseSseLine(line);
        if (data) events.push(data);
    }
    return events;
}

/**
 * Apply one SSE event to a minimal message/state snapshot (for tests).
 * Returns 'stop' when stream ends, 'continue' otherwise.
 */
export function applyStreamEventToState(data, state) {
    if (data.node === 'init') {
        state.threadId = data.thread_id;
        return 'continue';
    }

    if (data.node === 'error') {
        state.error = data.content;
        state.isExecuting = false;
        return 'stop';
    }

    if (data.node === 'END') {
        state.isExecuting = false;
        return 'stop';
    }

    if (!state.messages.length) {
        state.messages.push({ role: 'ai', content: '', node: '' });
    }
    const prev = state.messages[state.messages.length - 1];
    const updatedMsg = {
        ...prev,
        node: data.node,
        content: data.content ? prev.content + data.content : prev.content,
    };
    if (Array.isArray(data.sources) && data.sources.length) {
        updatedMsg.sources = data.sources;
    }
    if (Array.isArray(data.extraction) && data.extraction.length) {
        updatedMsg.extraction = data.extraction;
    }
    if (data.journey_assert) {
        updatedMsg.journeyAssert = data.journey_assert;
    }
    state.messages[state.messages.length - 1] = updatedMsg;
    state.activeNode = data.node;
    state.status = data.status || state.status;
    return 'continue';
}

export function drainSseLines(lines, keepPartial, state) {
    const partial = keepPartial ? lines.pop() : '';
    let finished = false;
    for (const line of lines) {
        const data = parseSseLine(line);
        if (!data) continue;
        if (applyStreamEventToState(data, state) === 'stop') {
            finished = true;
            break;
        }
    }
    return { partial, finished };
}
