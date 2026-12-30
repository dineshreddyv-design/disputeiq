import type { APIRequestContext, Page } from "@playwright/test";

import { expect, test } from "./fixtures";

const API = "http://127.0.0.1:8001";

// The workbench is a desktop tool for bank staff: test it at laptop size.
test.use({
  viewport: { width: 1366, height: 900 },
  isMobile: false,
  hasTouch: false,
  deviceScaleFactor: 1,
});

/** File a dispute for Rahul straight through the API (the form itself is covered elsewhere). */
async function fileDispute(
  request: APIRequestContext,
  merchant: string,
  rupees: number,
  reason: string,
  description: string,
): Promise<string> {
  const list = await request.get(`${API}/members/1/transactions?q=${merchant}&limit=50`);
  const txn = (await list.json()).items.find(
    (t: { amount_paise: number; dispute_eligibility: { status: string } }) =>
      t.amount_paise === rupees * 100 && t.dispute_eligibility.status === "ELIGIBLE",
  );
  expect(txn, `an eligible ${merchant} ₹${rupees} payment`).toBeTruthy();
  const res = await request.post(`${API}/members/1/disputes`, {
    data: {
      transaction_id: txn.id,
      reason_code: reason,
      description,
      idempotency_key: `e2e-${merchant.replace(/\W/g, "")}-${rupees}-${Date.now()}`,
    },
  });
  expect(res.status()).toBe(201);
  return (await res.json()).case_id;
}

async function signIn(
  page: Page,
  who: "Analyst" | "Second analyst" | "Ops" | "Customer" | "Second customer",
) {
  await page.goto("/");
  await page.getByRole("button", { name: new RegExp(`^${who}\\b`) }).click();
}

async function openFromQueue(page: Page, caseId: string, screenshot?: string) {
  await page.goto("/review");
  // The worker moves new cases within a few seconds; reload until the case is in the queue.
  await expect(async () => {
    await page.reload();
    await expect(page.getByRole("link", { name: caseId })).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 45_000 });
  if (screenshot) await page.screenshot({ path: screenshot });
  await page.getByRole("link", { name: caseId }).click();
  await expect(page.getByTestId("review-case-id")).toHaveText(caseId);
}

test("₹99 failed UPI payment is credited automatically", async ({ page, request }) => {
  const caseId = await fileDispute(
    request,
    "Zepto",
    99,
    "FAILED_TXN",
    "The UPI payment failed but ₹99 left my account.",
  );
  await page.goto(`/app/disputes/${caseId}`);
  await expect(page.getByTestId("outcome")).toContainText("Resolved in your favour", {
    timeout: 45_000,
  });
  await expect(page.getByTestId("credited")).toHaveText("₹99.00");
  await expect(page.getByTestId("timeline").getByText("₹99.00 credited")).toBeVisible();
  await page.screenshot({ path: "../../docs/screenshots/auto-credit.png" });
});

test("₹30,000 dispute: analyst approves, customer sees the credit", async ({ page, request }) => {
  const caseId = await fileDispute(
    request,
    "Croma",
    30000,
    "NOT_RECEIVED",
    "The TV I ordered was never delivered and the store stopped answering.",
  );
  await signIn(page, "Analyst");
  await expect(page.getByTestId("signed-in-as")).toContainText("Asha Rao");
  await openFromQueue(page, caseId, "../../docs/screenshots/review-queue.png");

  // The analyst sees the facts, the model's label and the rules' decision.
  await expect(page.getByText("Croma").first()).toBeVisible();
  await expect(page.getByText("goods not received")).toBeVisible();
  await expect(page.getByTestId("rule-decision").first()).toContainText("Tier 2");
  await expect(page.getByText("Amount above the Tier 1 limit")).toBeVisible();
  await page.screenshot({ path: "../../docs/screenshots/analyst-case.png", fullPage: true });

  await page.getByLabel("Note for the audit log").fill("Merchant confirmed non-delivery.");
  await page.getByRole("button", { name: "Approve and credit ₹30,000.00" }).click();
  await expect(page.getByRole("status")).toContainText("Approved and credited");
  await expect(page.getByTestId("audit-trail")).toContainText("case decided");

  await page.goto(`/app/disputes/${caseId}`);
  await expect(page.getByTestId("outcome")).toContainText("₹30,000.00 has been credited");
});

test("Tier 3 needs a second analyst (maker-checker)", async ({ page, request }) => {
  const caseId = await fileDispute(
    request,
    "Netflix",
    649,
    "NOT_RECEIVED",
    "This charge was not authorised by me and I have no Netflix account.",
  );
  await signIn(page, "Analyst");
  await openFromQueue(page, caseId);
  await expect(page.getByText("needs two different analysts")).toBeVisible();
  await page.getByRole("button", { name: "Propose approval" }).click();
  await expect(page.getByRole("status")).toContainText("second analyst");
  await expect(page.getByTestId("blocked-reason")).toContainText("a second analyst must confirm");

  await signIn(page, "Second analyst");
  await page.goto(`/review/${caseId}`);
  await expect(page.getByTestId("proposal")).toContainText("Asha Rao proposed: approve");
  await page.getByRole("button", { name: "Confirm and credit ₹649.00" }).click();
  await expect(page.getByRole("status")).toContainText("Approved and credited");
});

test("an Ombudsman mention stops an automatic credit and needs two analysts", async ({
  page,
  request,
}) => {
  // Without the mention, this refund would be approved automatically.
  const caseId = await fileDispute(
    request,
    "Amazon.in",
    10000,
    "CREDIT_NOT_PROCESSED",
    "My refund never arrived. I will write to the Ombudsman next.",
  );
  await signIn(page, "Analyst");
  await openFromQueue(page, caseId);
  await expect(page.getByTestId("mentions")).toContainText("Ombudsman involved");
  await expect(page.getByTestId("rule-decision").first()).toContainText("Tier 3");
  await expect(page.getByText("needs two different analysts")).toBeVisible();
});

test("analyst asks for information, customer replies, analyst declines", async ({
  page,
  request,
}) => {
  const caseId = await fileDispute(
    request,
    "Uber",
    312,
    "NOT_RECEIVED",
    "The driver never came but I was charged for the ride.",
  );
  await signIn(page, "Analyst");
  await openFromQueue(page, caseId);
  await page.getByLabel("Message template").selectOption({ label: "Order details" });
  await page.getByRole("button", { name: "Send to customer" }).click();
  await expect(page.getByRole("status")).toContainText("Message sent");

  // The customer sees the question and answers it.
  await page.goto(`/app/disputes/${caseId}`);
  const ask = page.getByTestId("info-request");
  await expect(ask).toContainText("Please send your order confirmation");
  await page.screenshot({ path: "../../docs/screenshots/info-request.png" });
  await page.getByLabel("Your reply").fill("Ride ID 4411. The app showed the driver cancelled.");
  await page.getByRole("button", { name: "Send reply" }).click();
  await expect(ask).toHaveCount(0);

  // Back with the analyst, who declines with a reason the customer can read.
  await page.goto(`/review/${caseId}`);
  await expect(page.getByTestId("audit-trail")).toContainText("customer replied");
  await page.getByText("Decline", { exact: true }).click();
  await page.getByLabel("Reason (the customer sees a plain version)").selectOption({
    label: "Payment succeeded and the merchant was paid",
  });
  await page.getByRole("button", { name: "Decline", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Declined");

  await page.goto(`/app/disputes/${caseId}`);
  await expect(page.getByTestId("outcome")).toContainText(
    "the payment went through and the merchant received it",
  );
});

test("late cases: small compensation is automatic, large needs an analyst", async ({ page }) => {
  // Priya's first case was 6 days late: the deadline check pays ₹600 with no one stepping in.
  await signIn(page, "Second customer");
  await page.getByText("IRCTC").click();
  await expect(page.getByTestId("case-id")).toHaveText("DSP-2026-001041");
  const notice = page.getByTestId("late-notice");
  await expect(async () => {
    await page.reload();
    await expect(notice).toContainText("also credited ₹600.00 compensation", { timeout: 5_000 });
  }).toPass({ timeout: 30_000 });
  await expect(page.getByTestId("credited")).toHaveText("₹1,450.00");
  await page.screenshot({ path: "../../docs/screenshots/late-compensation.png" });

  // Her other case was 35 days late: ₹3,500 is above the automatic limit.
  await signIn(page, "Analyst");
  await expect(page.getByTestId("signed-in-as")).toContainText("Asha Rao");
  await page.goto("/review?view=compensation");
  await expect(page.getByTestId("queue-row")).toHaveCount(1);
  await page.getByTestId("queue-row").getByRole("link").click();
  const panel = page.getByTestId("compensation-panel");
  await expect(panel).toContainText("35 days late");
  await page.screenshot({ path: "../../docs/screenshots/compensation-approval.png" });
  await panel.getByRole("button", { name: "Approve ₹3,500.00 compensation" }).click();
  await expect(panel).toContainText("Paid.");
  await page.goto("/review?view=compensation");
  await expect(page.getByText("No cases match")).toBeVisible();
});

test("ops dashboard and sign-in rules", async ({ page }) => {
  await page.goto("/ops");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.getByText("Sign in to the workbench")).toBeVisible();

  await signIn(page, "Ops");
  await expect(page.getByRole("heading", { name: "Ops dashboard" })).toBeVisible();
  await expect(page.getByTestId("auto-resolution")).toContainText("On");
  await expect(page.getByTestId("stat-tile")).toHaveCount(6);
  await expect(page.getByRole("meter")).toBeVisible();
  await expect(page.getByTestId("paused-merchants")).toBeVisible();
  await page.screenshot({ path: "../../docs/screenshots/ops-dashboard.png", fullPage: true });

  // Ops can read a case but has no decision buttons.
  await page.goto("/review?view=all");
  await page.getByTestId("queue-row").first().getByRole("link").click();
  await expect(page.getByTestId("blocked-reason")).toContainText("Only analysts");
});
