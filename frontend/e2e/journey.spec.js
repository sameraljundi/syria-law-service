import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { test, expect } from '@playwright/test';
import { parseSseBody, extractJourneyAssert } from './helpers/sse.js';
import { readDomSnapshot, submitQuery, waitForQueryComplete, countMessages } from './helpers/ui.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '../..');
const CASES_PATH = path.join(ROOT, 'tests/fixtures/journey_cases.json');
const CAPTURES_DIR = path.join(__dirname, 'captures');
const REPORT_PATH = path.join(ROOT, 'frontend_test_results.json');

const timeoutMs = Number(process.env.QUERY_JOURNEY_TIMEOUT || '300') * 1000;
const failedOnly = ['1', 'true', 'yes'].includes(
  (process.env.FAILED_ONLY || '').toLowerCase(),
);

/** @typedef {{
 *   category: string;
 *   name: string;
 *   query: string;
 *   lang: string;
 *   session: string;
 *   sleep_before?: number;
 *   expect_intent?: string;
 *   expect_no_answer?: boolean;
 *   expect_retrieval_id?: string;
 *   expect_graph_tool?: boolean;
 *   expect_graph_facts?: boolean;
 * }} JourneyCase */

function loadCases() {
  if (!fs.existsSync(CASES_PATH)) {
    throw new Error(`Missing ${CASES_PATH} — run: python3 scripts/export_journey_cases.py`);
  }
  const payload = JSON.parse(fs.readFileSync(CASES_PATH, 'utf-8'));
  /** @type {JourneyCase[]} */
  let cases = payload.cases || [];
  if (failedOnly && fs.existsSync(REPORT_PATH)) {
    const report = JSON.parse(fs.readFileSync(REPORT_PATH, 'utf-8'));
    const failedQueries = new Set(
      (report.results || []).filter((r) => !r.ok).map((r) => r.query),
    );
    cases = cases.filter((c) => failedQueries.has(c.query));
    if (!cases.length) {
      throw new Error(`FAILED_ONLY=1 but no failed queries in ${REPORT_PATH}`);
    }
  }
  return cases;
}

function safeFilename(name) {
  return name.replace(/[^a-zA-Z0-9._-]+/g, '_');
}

function writeCapture(caseMeta, capture) {
  fs.mkdirSync(CAPTURES_DIR, { recursive: true });
  const file = path.join(CAPTURES_DIR, `${safeFilename(caseMeta.name)}.json`);
  fs.writeFileSync(file, JSON.stringify(capture, null, 2), 'utf-8');
}

test.describe.configure({ mode: 'serial' });

test.describe('Query journey (browser path)', () => {
  /** @type {import('@playwright/test').Page | null} */
  let page = null;
  let currentSession = '';

  test.beforeAll(async ({ browser }) => {
    page = await browser.newPage();
  });

  test.afterAll(async () => {
    if (page) await page.close();
  });

  const cases = loadCases();

  for (const caseMeta of cases) {
    test(`[${caseMeta.category}] ${caseMeta.name}`, async () => {
      if (!page) throw new Error('page not initialized');

      if (caseMeta.sleep_before) {
        await page.waitForTimeout(caseMeta.sleep_before * 1000);
      }

      if (caseMeta.session !== currentSession) {
        await page.goto(`/${caseMeta.lang}`);
        currentSession = caseMeta.session;
      }

      const t0 = Date.now();
      /** @type {import('@playwright/test').Response | null} */
      let queryResponse = null;

      const baseline = await countMessages(page);
      const responseHandler = (response) => {
        if (response.url().includes('/api/query') && response.request().method() === 'POST') {
          queryResponse = response;
        }
      };
      page.on('response', responseHandler);

      await submitQuery(page, caseMeta.query);

      try {
        await waitForQueryComplete(page, timeoutMs, baseline);
      } finally {
        page.off('response', responseHandler);
      }

      const elapsedMs = Date.now() - t0;
      let sseEvents = [];
      let httpStatus = 200;
      if (queryResponse) {
        httpStatus = queryResponse.status();
        const body = await queryResponse.text();
        sseEvents = parseSseBody(body);
      }

      const dom = await readDomSnapshot(page);
      const journeyAssert = extractJourneyAssert(sseEvents);

      const capture = {
        case: caseMeta,
        query: caseMeta.query,
        http_status: httpStatus,
        elapsed_ms: elapsedMs,
        sse_events: sseEvents,
        journey_assert: journeyAssert,
        dom,
        system_error: dom.system_error,
      };
      writeCapture(caseMeta, capture);

      expect(httpStatus, `${caseMeta.name} HTTP status`).toBe(200);
      expect(queryResponse, `${caseMeta.name} missing /api/query response`).not.toBeNull();
      expect(dom.system_error, `${caseMeta.name} UI error`).toBeNull();
      expect(dom.ai_message_count, `${caseMeta.name} new AI message`).toBeGreaterThan(baseline.aiCount);
      expect(dom.answer_length, `${caseMeta.name} answer visible`).toBeGreaterThan(0);
    });
  }
});
