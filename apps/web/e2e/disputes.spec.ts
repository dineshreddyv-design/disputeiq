import path from "node:path";

import { expect, test } from "./fixtures";

const FILES = path.join(__dirname, "files");

test("file a dispute with a receipt, track it, then withdraw it", async ({ page }) => {
  await page.goto("/app/transactions");
  const bigBasket = page.getByTestId("txn-row").filter({ hasText: "BigBasket" }).first();
  await bigBasket.getByRole("link", { name: /^Dispute BigBasket/ }).click();

  // Step 1: reason. Continue without one shows an error.
  await expect(page.getByText("Step 1 of 3")).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Choose the reason that fits best")).toBeVisible();
  await page.getByRole("radio", { name: /Charged twice or the wrong amount/ }).check();
  await page.getByRole("button", { name: "Continue" }).click();

  // Step 2: details. Too short, a part amount, one good and one refused file.
  await expect(page.getByText("Step 2 of 3")).toBeVisible();
  await page.getByLabel("Tell us what happened").fill("short");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Please write at least 10 characters")).toBeVisible();
  await page
    .getByLabel("Tell us what happened")
    .fill("I was charged ₹2,340 but my order total was ₹1,340. Card 4111 1111 1111 8812.");
  await page.getByRole("radio", { name: "Part of it" }).check();
  await page.getByLabel("Amount in ₹").fill("1000");
  await page
    .locator('input[type="file"]')
    .setInputFiles([path.join(FILES, "receipt.pdf"), path.join(FILES, "notes.txt")]);
  const fileList = page.getByTestId("file-list");
  await expect(fileList).toContainText("receipt.pdf");
  await expect(fileList).toContainText("Use a PDF, PNG, JPEG file");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Remove the files marked in red")).toBeVisible();
  await page.getByRole("button", { name: "Remove notes.txt" }).click();
  await page.getByRole("button", { name: "Continue" }).click();

  // Step 3: review and submit.
  await expect(page.getByText("Step 3 of 3")).toBeVisible();
  await expect(page.getByText("₹1,000.00")).toBeVisible();
  await expect(page.getByText("receipt.pdf")).toBeVisible();
  await expect(page.getByText("Card XXXX8812")).toBeVisible(); // masked here too
  await expect(page.getByText("4111")).toHaveCount(0);
  await page.screenshot({ path: "../../docs/screenshots/file-dispute-review.png" });
  await page.getByRole("button", { name: "Submit dispute" }).click();

  // Track case: case number, due date, timeline; card number masked.
  // The first visit to the case page builds it in the dev server: allow extra time.
  await expect(page).toHaveURL(/\/app\/disputes\/DSP-2026-\d{6}\?filed=1$/, { timeout: 60_000 });
  const caseId = (await page.getByTestId("case-id").textContent()) ?? "";
  await expect(page.getByRole("status")).toContainText(`Your case number is ${caseId}`);
  await expect(page.getByTestId("due-date")).not.toBeEmpty();
  await expect(page.getByTestId("timeline-step").first()).toHaveText("Dispute received");
  await expect(page.getByText("XXXX8812")).toBeVisible();
  await expect(page.getByText("4111")).toHaveCount(0);
  await expect(page.getByText("receipt.pdf")).toBeVisible();
  await page.screenshot({ path: "../../docs/screenshots/track-case.png" });

  // My disputes lists it as open; the transactions list links to it.
  await page.getByRole("link", { name: "My disputes" }).click();
  const row = page.getByTestId("case-row").filter({ hasText: caseId });
  await expect(row).toContainText("In progress");
  await page.screenshot({ path: "../../docs/screenshots/my-disputes.png" });
  await page.goto("/app/transactions");
  await page.getByRole("link", { name: new RegExp(`case ${caseId}`) }).click();
  await expect(page.getByTestId("case-id")).toHaveText(caseId);

  // Withdraw (with a confirm step, no browser pop-up).
  await page.getByRole("button", { name: "Withdraw dispute" }).click();
  await page.getByRole("button", { name: "Yes, withdraw" }).click();
  await expect(page.getByTestId("outcome")).toContainText("You withdrew this dispute");
  await expect(page.getByRole("button", { name: "Withdraw dispute" })).toHaveCount(0);
  await page.getByRole("link", { name: "My disputes" }).click();
  await expect(page.getByTestId("case-row").filter({ hasText: caseId })).toContainText("Withdrawn");
});

test("a payment that already has a dispute links to the open case", async ({ page }) => {
  const res = await page.request.get("http://127.0.0.1:8001/members/1/transactions?q=Airtel");
  const airtel = (await res.json()).items[0];
  await page.goto(`/app/disputes/new?txn=${airtel.id}`);
  await page.getByRole("link", { name: "Track case DSP-2026-001042" }).click();
  await expect(page.getByTestId("case-id")).toHaveText("DSP-2026-001042");
  await expect(page.getByTestId("timeline-step").first()).toHaveText("Dispute received");
});
