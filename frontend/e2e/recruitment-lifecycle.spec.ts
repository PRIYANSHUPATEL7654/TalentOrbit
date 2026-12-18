import { expect, test, type Browser, type Page } from "@playwright/test";

import {
  answerAll,
  control,
  leaveWindow,
  linkFor,
  resetEverything,
  signUp,
  startAssessment,
} from "./helpers";

/**
 * One complete recruitment cycle through the real UI:
 * admin bootstrap → HR sign-up and approval → job creation → Gmail sync of
 * three applications → assessments (pass, pass, integrity termination) →
 * offers → first acceptance takes the only position, second acceptance gets
 * "position unavailable" → HR dashboard, offers and CSV report.
 */
test.describe.configure({ mode: "serial" });

const ADMIN = { name: "Ada Admin", email: "admin@talentorbit.test" };
const HR = { name: "Hana Recruiter", email: "hr@talentorbit.test" };
const ASHA = { name: "Asha Rao", email: "asha@candidates.test" };
const RAVI = { name: "Ravi Kumar", email: "ravi@candidates.test" };
const TARA = { name: "Tara Singh", email: "tara@candidates.test" };

let hrPage: Page;

async function newPage(browser: Browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on("dialog", (dialog) => void dialog.accept());
  return page;
}

test.beforeAll(async ({ request }) => {
  await resetEverything(request);
});

test("admin approves a newly registered HR user", async ({ browser, request }) => {
  const admin = await newPage(browser);
  await signUp(admin, ADMIN.name, ADMIN.email);
  await expect(admin.getByRole("heading", { name: "Account awaiting approval" })).toBeVisible();
  // The very first administrator is bootstrapped outside the UI (scripts/bootstrap_admin.py in production).
  await control(request, "/users/activate", { email: ADMIN.email, role: "admin" });

  hrPage = await newPage(browser);
  await signUp(hrPage, HR.name, HR.email);
  await expect(hrPage.getByRole("heading", { name: "Account awaiting approval" })).toBeVisible();

  await admin.reload();
  await expect(admin.getByRole("heading", { name: "HR account management" }).first()).toBeVisible();
  const row = admin.getByRole("row", { name: new RegExp(HR.email) });
  await row.getByRole("button", { name: "Approve" }).click();
  await expect(row.getByText("Active", { exact: true })).toBeVisible();
  await admin.context().close();

  await hrPage.reload();
  await expect(hrPage.getByRole("heading", { name: "Recruitment workspace" })).toBeVisible();
});

test("HR creates a job opening with validation", async () => {
  await hrPage.getByRole("button", { name: "Jobs" }).click();
  await hrPage.getByRole("button", { name: "Create job opening" }).click();

  await hrPage.getByRole("button", { name: "Create opening" }).click();
  await expect(hrPage.getByRole("alert")).toContainText(/title/i);

  await hrPage.getByLabel("Job title *").fill("Backend Engineer");
  await hrPage.getByLabel(/Required skills/).fill("Python, FastAPI, SQL");
  await hrPage.getByLabel("Job description *").fill("Build and maintain FastAPI services for recruitment automation.");
  await hrPage.getByLabel("Total positions *").fill("1");
  await hrPage.getByLabel("Assessment questions").fill("5");
  await hrPage.getByLabel("Duration (minutes)").fill("30");
  await hrPage.getByRole("button", { name: "Create opening" }).click();

  await expect(hrPage.getByText("Job opening created.", { exact: false })).toBeVisible();
  await expect(hrPage.getByRole("heading", { name: "Backend Engineer" })).toBeVisible();
  await expect(hrPage.getByText("0/1 filled")).toBeVisible();
});

test("Gmail sync screens applications and sends assessment invitations", async ({ request }) => {
  await control(request, "/gmail/connect", { email: HR.email });
  for (const candidate of [ASHA, RAVI, TARA]) {
    await control(request, "/inbox/applications", candidate);
  }

  await hrPage.getByRole("button", { name: "Overview" }).click();
  await hrPage.getByRole("button", { name: "Refresh" }).click();
  await expect(hrPage.getByText("careers@talentorbit.test")).toBeVisible();
  await hrPage.getByRole("button", { name: /sync/i }).first().click();
  await expect(hrPage.getByText(/Synchronization complete/)).toBeVisible({ timeout: 60_000 });

  await hrPage.getByRole("button", { name: "Candidates" }).click();
  for (const candidate of [ASHA, RAVI, TARA]) {
    const row = hrPage.getByRole("row", { name: new RegExp(candidate.email) });
    await expect(row.getByText("Assessment Invited")).toBeVisible();
  }
});

test("integrity violations terminate an assessment after three events", async ({ browser, request }) => {
  const page = await newPage(browser);
  await startAssessment(page, await linkFor(request, "assessment", TARA.email));

  await leaveWindow(page);
  await expect(page.getByRole("alertdialog")).toContainText("1 of 3");
  await page.getByRole("button", { name: "Return to the assessment" }).click();

  await page.waitForTimeout(3_500); // server counts events at most once every 3 s
  await leaveWindow(page);
  await expect(page.getByRole("alertdialog")).toContainText("Final warning");
  await page.getByRole("button", { name: "Return to the assessment" }).click();

  await page.waitForTimeout(3_500);
  await leaveWindow(page);
  await expect(page.getByText(/submitted automatically/i)).toBeVisible();
  await page.context().close();
});

test("two candidates pass, one warning does not fail them, and both receive offers", async ({ browser, request }) => {
  for (const candidate of [ASHA, RAVI]) {
    const page = await newPage(browser);
    await startAssessment(page, await linkFor(request, "assessment", candidate.email));
    if (candidate === ASHA) {
      await leaveWindow(page);
      await expect(page.getByRole("alertdialog")).toContainText("1 of 3");
      await page.getByRole("button", { name: "Return to the assessment" }).click();
    }
    await answerAll(page, request, candidate.email);
    // Refresh mid-assessment: answers and timer are restored from the server.
    await page.reload();
    await expect(page.getByRole("button", { name: /Question 5, answered/ })).toBeVisible();
    await page.getByRole("button", { name: "Finish and submit" }).click();
    await expect(page.getByRole("heading", { name: "Assessment submitted" })).toBeVisible();
    await expect(page.getByText(/you passed/)).toBeVisible();
    await page.context().close();
  }
  await linkFor(request, "offer", ASHA.email);
  await linkFor(request, "offer", RAVI.email);
});

test("first acceptance gets the only position; the second is told it is unavailable", async ({ browser, request }) => {
  const asha = await newPage(browser);
  await asha.goto(await linkFor(request, "offer", ASHA.email));
  await expect(asha.getByRole("heading", { name: "Backend Engineer" })).toBeVisible();
  await asha.getByRole("button", { name: "Accept offer" }).click();
  await expect(asha.getByText(/your position has been confirmed/i)).toBeVisible();

  const ravi = await newPage(browser);
  await ravi.goto(await linkFor(request, "offer", RAVI.email));
  await ravi.getByRole("button", { name: "Accept offer" }).click();
  await expect(ravi.getByText(/all positions for this role were filled/i)).toBeVisible();

  // Links cannot be reused to change the outcome.
  await asha.reload();
  await expect(asha.getByRole("button", { name: "Accept offer" })).toHaveCount(0);
});

test("HR sees the real outcome in dashboard, offers and reports", async () => {
  await hrPage.getByRole("button", { name: "Refresh" }).click();

  await hrPage.getByRole("button", { name: "Offers" }).click();
  await expect(hrPage.getByRole("row", { name: new RegExp(ASHA.email) }).getByText("Accepted")).toBeVisible();
  await expect(hrPage.getByRole("row", { name: new RegExp(RAVI.email) }).getByText("Position Unavailable")).toBeVisible();

  await hrPage.getByRole("button", { name: "Candidates" }).click();
  await expect(hrPage.getByRole("row", { name: new RegExp(ASHA.email) }).getByText("Hired")).toBeVisible();
  await expect(hrPage.getByRole("row", { name: new RegExp(TARA.email) }).getByText("Assessment Terminated")).toBeVisible();

  await hrPage.getByRole("button", { name: "Jobs" }).click();
  await expect(hrPage.getByText("1/1 filled")).toBeVisible();
  await expect(hrPage.getByText("All positions filled")).toBeVisible();

  await hrPage.getByRole("button", { name: "Reports" }).click();
  const download = hrPage.waitForEvent("download");
  await hrPage.getByRole("button", { name: "Download CSV" }).nth(1).click();
  const file = await download;
  const csv = await (await file.createReadStream()).toArray();
  const text = Buffer.concat(csv).toString("utf-8");
  expect(text).toContain(ASHA.email);
  expect(text).toContain(RAVI.email);
});
