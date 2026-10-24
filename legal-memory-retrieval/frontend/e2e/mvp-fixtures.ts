import { request as requestFactory, test as base, type APIRequestContext } from "@playwright/test";

export { expect } from "@playwright/test";
export type { APIRequestContext, Browser, Page } from "@playwright/test";

// API setup needs a caller on a multi-firm seed. A global extraHTTPHeaders value also
// overrides every browser persona, making access tests exercise the wrong lawyer.
export const test = base.extend({
  request: async ({ baseURL }, use) => {
    const member = process.env.E2E_DEV_MEMBER;
    const context: APIRequestContext = await requestFactory.newContext({
      baseURL,
      extraHTTPHeaders: member ? { "X-Member-Id": member } : {},
    });
    try {
      await use(context);
    } finally {
      await context.dispose();
    }
  },
});
