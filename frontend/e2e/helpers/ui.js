/**
 * @param {import('@playwright/test').Page} page
 * @returns {Promise<Record<string, unknown>>}
 */
export async function readDomSnapshot(page) {
  const errorEl = page.getByTestId('system-error');
  const hasError = await errorEl.isVisible().catch(() => false);
  const systemError = hasError ? (await errorEl.textContent())?.trim() || null : null;

  const aiMessages = page.getByTestId('ai-message');
  const userMessages = page.getByTestId('user-message');
  const count = await aiMessages.count();
  const userCount = await userMessages.count();
  if (count === 0) {
    return {
      answer_length: 0,
      answer_text: '',
      markdown_dir: null,
      extraction_step_count: 0,
      sources_count: 0,
      system_error: systemError,
      ai_message_count: 0,
      user_message_count: userCount,
    };
  }

  const last = aiMessages.last();
  const content = last.getByTestId('ai-content');
  const answerText = ((await content.textContent()) || '').trim();
  const markdownDir = await content.getAttribute('dir');

  const extractionPanel = last.getByTestId('extraction-panel');
  let extractionStepCount = 0;
  if (await extractionPanel.isVisible().catch(() => false)) {
    extractionStepCount = await last.getByTestId('extraction-step').count();
  }

  const sourcesPanel = last.getByTestId('sources-panel');
  let sourcesCount = 0;
  if (await sourcesPanel.isVisible().catch(() => false)) {
    sourcesCount = await sourcesPanel.locator('.source-item, li').count();
  }

  return {
    answer_length: answerText.length,
    answer_text: answerText,
    markdown_dir: markdownDir,
    extraction_step_count: extractionStepCount,
    sources_count: sourcesCount,
    system_error: systemError,
    ai_message_count: count,
    user_message_count: userCount,
  };
}

/**
 * @param {import('@playwright/test').Page} page
 * @returns {Promise<{ aiCount: number; userCount: number }>}
 */
export async function countMessages(page) {
  return {
    aiCount: await page.getByTestId('ai-message').count(),
    userCount: await page.getByTestId('user-message').count(),
  };
}

/**
 * @param {import('@playwright/test').Page} page
 * @param {string} query
 */
export async function submitQuery(page, query) {
  const input = page.getByTestId('query-input');
  const submit = page.getByTestId('query-submit');
  await submit.waitFor({ state: 'visible' });
  await page.waitForFunction(
    () => {
      const btn = document.querySelector('[data-testid="query-submit"]');
      return btn && !/** @type {HTMLButtonElement} */ (btn).disabled;
    },
    { timeout: 120_000 },
  );
  await input.fill(query);
  await submit.click();
}

/**
 * Wait until the current query finishes: new AI message or visible error.
 * @param {import('@playwright/test').Page} page
 * @param {number} timeoutMs
 * @param {{ aiCount: number; userCount: number }} baseline counts before submit
 */
export async function waitForQueryComplete(page, timeoutMs, baseline) {
  const aiBefore = baseline?.aiCount ?? 0;

  await page.waitForFunction(
    (before) => {
      const btn = document.querySelector('[data-testid="query-submit"]');
      const enabled = btn && !/** @type {HTMLButtonElement} */ (btn).disabled;
      if (!enabled) return false;
      const err = document.querySelector('[data-testid="system-error"]');
      if (err && err.textContent && err.textContent.includes('Failed to fetch')) return true;
      const aiMessages = document.querySelectorAll('[data-testid="ai-message"]');
      if (aiMessages.length > before) {
        const last = aiMessages[aiMessages.length - 1];
        const content = last.querySelector('[data-testid="ai-content"]');
        return content && content.textContent && content.textContent.trim().length > 0;
      }
      return false;
    },
    aiBefore,
    { timeout: timeoutMs },
  );
}
