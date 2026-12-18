import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const BACKEND = "http://127.0.0.1:8001";
const EMULATOR = "http://127.0.0.1:9099";
const PROJECT = "demo-talentorbit";

export async function resetEverything(request: APIRequestContext) {
  expect((await request.post(`${BACKEND}/__e2e/reset`)).ok()).toBeTruthy();
  expect((await request.delete(`${EMULATOR}/emulator/v1/projects/${PROJECT}/accounts`)).ok()).toBeTruthy();
}

/** Call the E2E control API and fail with the server's message if it errors. */
export async function control(request: APIRequestContext, path: string, data?: unknown) {
  const response = await request.post(`${BACKEND}/__e2e${path}`, { data });
  if (!response.ok()) throw new Error(`${path} -> ${response.status()}: ${await response.text()}`);
  return response.json();
}

export async function signUp(page: Page, name: string, email: string, password = "Password123!") {
  await page.goto("/");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByPlaceholder("Your full name").fill(name);
  await page.getByPlaceholder("you@company.com").fill(email);
  await page.getByPlaceholder("At least 6 characters").fill(password);
  await page.getByRole("button", { name: "Create account" }).first().click();
}

export async function signIn(page: Page, email: string, password = "Password123!") {
  await page.goto("/");
  await page.getByPlaceholder("you@company.com").fill(email);
  await page.getByPlaceholder("At least 6 characters").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).first().click();
}

type SentEmail = { to: string; subject: string; body: string };

export async function sentEmails(request: APIRequestContext): Promise<SentEmail[]> {
  return (await request.get(`${BACKEND}/__e2e/sent`)).json();
}

/** Path of the newest /assessment/ or /offer/ link emailed to an address. */
export async function linkFor(request: APIRequestContext, kind: "assessment" | "offer", to: string) {
  await expect
    .poll(async () => (await sentEmails(request)).filter((m) => m.to.includes(to) && m.body.includes(`/${kind}/`)).length)
    .toBeGreaterThan(0);
  const mails = (await sentEmails(request)).filter((m) => m.to.includes(to) && m.body.includes(`/${kind}/`));
  const match = mails[mails.length - 1].body.match(new RegExp(`/${kind}/([A-Za-z0-9_-]+)`));
  return `/${kind}/${match![1]}`;
}

export async function startAssessment(page: Page, path: string) {
  await page.goto(path);
  await expect(page.getByRole("heading", { name: /assessment integrity policy/i })).toBeVisible();
  await expect(page.getByText(/never use your camera or microphone/i)).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /start assessment/i }).click();
  await expect(page.getByText(/Question 1 of/)).toBeVisible();
}

export async function answerAll(page: Page, request: APIRequestContext, email: string, correct = true) {
  const answers: number[] = await (await request.get(`${BACKEND}/__e2e/answers/${encodeURIComponent(email)}`)).json();
  for (let i = 0; i < answers.length; i++) {
    await page.getByRole("button", { name: new RegExp(`^Question ${i + 1}(,|$)`) }).click();
    const choice = correct ? answers[i] : (answers[i] + 1) % 4;
    await page.getByRole("radio").nth(choice).check();
  }
}

/** Fire a window blur the way a real tab/window switch does. */
export async function leaveWindow(page: Page) {
  await page.evaluate(() => window.dispatchEvent(new Event("blur")));
}
