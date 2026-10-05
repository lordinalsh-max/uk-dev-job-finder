import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

// Fails the test on any console error or failed API call.
function watchForErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("response", (response) => {
    if (response.url().includes("/api/") && response.status() >= 400) {
      errors.push(`${String(response.status())} ${response.url()}`);
    }
  });
  return errors;
}

test("dashboard, job detail and tracker", async ({ page }) => {
  const errors = watchForErrors(page);
  await page.goto("/");

  await expect(page.getByRole("link", { name: "Python Contractor" })).toBeVisible();
  await page.getByRole("link", { name: "Backend Developer - Python/GCP" }).click();

  await expect(page.getByRole("heading", { name: "Backend Developer - Python/GCP" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Kubernetes" })).toBeVisible(); // requirements

  await page.getByRole("link", { name: "Tracker" }).click();
  const applied = page.getByRole("region", { name: "Applied" });
  await expect(applied.getByRole("link", { name: "Senior Python Developer" })).toBeVisible();

  expect(errors).toEqual([]);
});

test("preferences: edit, preview and save", async ({ page }) => {
  const errors = watchForErrors(page);
  await page.goto("/preferences");

  const profile = page.getByLabel("Profile");
  await expect(profile).toHaveValue(/six years of Python/);
  await profile.fill("Seven years of Python and AWS. Led a billing migration.");
  await expect(page.getByText("Unsaved changes")).toBeVisible();

  // A higher floor filters out the £55k-£65k remote job.
  await page.getByLabel("Salary floor (£/year)").fill("70000");
  await expect(page.getByText(/vs saved/)).toBeVisible();

  await page.getByRole("button", { name: "Save and rescore" }).click();
  await expect(page.getByText(/^Saved\./)).toBeVisible();
  await expect(page.getByText("Unsaved changes")).toBeHidden();

  await page.reload();
  await expect(page.getByLabel("Profile")).toHaveValue(/Seven years/);
  expect(errors).toEqual([]);
});

test("status page", async ({ page }) => {
  const errors = watchForErrors(page);
  await page.goto("/status");

  const reed = page.getByRole("article", { name: "Reed" });
  await expect(reed.getByText("Not configured")).toBeVisible();
  await expect(reed.getByText("REED_API_KEY is not set")).toBeVisible();
  await expect(page.getByRole("article", { name: "Adzuna" }).getByText("HTTPStatusError: 503 Service Unavailable")).toBeVisible();
  expect(errors).toEqual([]);
});

test("paste the full advert for an alert-email job", async ({ page }) => {
  const errors = watchForErrors(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Platform Engineer" }).click();

  await expect(page.getByText(/came from a LinkedIn alert email/)).toBeVisible();
  await page
    .getByLabel("Advert text")
    .fill("About the job\n\nRequirements:\n- Python and FastAPI\n- Kubernetes in production\n- AWS\n\nShow less");
  await page.getByRole("button", { name: "Save advert" }).click();

  await expect(page.getByText("Pasted by you")).toBeVisible();
  // The requirements checklist and tech highlighting now come from the pasted text.
  await expect(page.getByRole("checkbox", { name: "Kubernetes in production" })).toBeVisible();
  await expect(page.locator("mark", { hasText: "FastAPI" })).toBeVisible();
  await expect(page.getByText("Show less")).toBeHidden();

  await page.getByRole("button", { name: "Revert to original" }).click();
  await page.getByRole("button", { name: "Yes, revert" }).click();
  await expect(page.getByText(/came from a LinkedIn alert email/)).toBeVisible();
  expect(errors).toEqual([]);
});
