import { expect, test } from "./fixtures";

test("transactions list: filter to UPI and open the dispute form", async ({ page }) => {
  await page.goto("/app/transactions");
  await expect(page.getByRole("heading", { name: "Transactions" })).toBeVisible();

  // Rahul's list opens like the mockup.
  const rows = page.getByTestId("txn-row");
  await expect(rows.first()).toContainText("Swiggy");
  await expect(rows.first()).toContainText("₹486.00");
  await expect(rows.nth(1)).toContainText("BigBasket");
  await expect(rows.nth(1)).toContainText("Credit ••8812");
  await expect(rows.nth(3)).toContainText("Refunded 4 Nov");
  await expect(rows.nth(4)).toContainText("₹10,000.00");
  await expect(rows.nth(5)).toContainText("Dispute open");

  // Screenshot for the README.
  await page.screenshot({ path: "../../docs/screenshots/transactions.png" });

  // Filter to UPI.
  const upi = page.getByRole("button", { name: "UPI", exact: true });
  await upi.click();
  await expect(upi).toHaveAttribute("aria-pressed", "true");
  await expect(rows.first()).toContainText("Swiggy");
  await expect(rows.filter({ hasText: /Credit ••|Debit ••/ })).toHaveCount(0);
  await expect(rows.filter({ hasText: "· UPI" })).toHaveCount(await rows.count());

  // Tap Dispute on an eligible row and land on the dispute form for that payment.
  const firstRow = rows.first();
  const txnId = await firstRow.getAttribute("data-txn-id");
  await firstRow.getByRole("link", { name: /^Dispute Swiggy/ }).click();
  await expect(page).toHaveURL(new RegExp(`/app/disputes/new\\?txn=${txnId}$`));
  await expect(page.getByRole("heading", { name: "File a dispute" })).toBeVisible();
  await expect(page.getByTestId("txn-summary")).toContainText("Swiggy");
  await expect(page.getByTestId("txn-summary")).toContainText("₹486.00");
});
