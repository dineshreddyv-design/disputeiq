import { test as base, expect } from "@playwright/test";

/** The app calls the API on port 8000; in tests those calls go to the test-only API on 8001. */
const APP_API = "http://localhost:8000";
const TEST_API = "http://127.0.0.1:8001";

export const test = base.extend({
  page: async ({ page }, provide) => {
    await page.route(`${APP_API}/**`, (route) =>
      route.continue({ url: route.request().url().replace(APP_API, TEST_API) }),
    );
    await provide(page);
  },
});

export { expect };
