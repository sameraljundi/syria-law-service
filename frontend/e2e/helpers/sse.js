/** @typedef {Record<string, unknown>} SseEvent */

/**
 * @param {string} line
 * @returns {SseEvent | null}
 */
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

/**
 * @param {string} body
 * @returns {SseEvent[]}
 */
export function parseSseBody(body) {
  /** @type {SseEvent[]} */
  const events = [];
  for (const line of body.split('\n')) {
    const ev = parseSseLine(line);
    if (ev) events.push(ev);
  }
  return events;
}

/**
 * @param {SseEvent[]} events
 * @returns {Record<string, unknown> | null}
 */
export function extractJourneyAssert(events) {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const ev = events[i];
    if (ev && ev.journey_assert) return /** @type {Record<string, unknown>} */ (ev.journey_assert);
  }
  return null;
}
