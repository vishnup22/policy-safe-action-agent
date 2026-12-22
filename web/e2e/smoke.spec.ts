import { expect, test, type Locator, type Page } from "@playwright/test";

const PASSCODE = process.env.NEXT_PUBLIC_MOCK_PASSCODE || "larkspur-demo";

/** Fails the test on uncaught exceptions or console errors. */
function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(`console: ${msg.text()}`);
  });
  return errors;
}

async function expectNoHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, "page scrolls horizontally").toBeLessThanOrEqual(1);
}

async function signIn(page: Page, next = "/chat") {
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  await page.getByLabel("Passcode").fill(PASSCODE);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(`**${next}`);
}

/** Client navigations keep the old page until the new route loads, so wait for the URL before asserting. */
async function clickAndWait(page: Page, link: Locator) {
  const href = await link.getAttribute("href");
  await link.click();
  if (href) await page.waitForURL((url) => url.pathname + url.search === href);
}

async function goTo(page: Page, label: "Business" | "Chat" | "Conversations" | "Policies" | "Approvals" | "Evals" | "Settings") {
  const isMobile = (page.viewportSize()?.width ?? 1440) < 768;
  if (isMobile) {
    await page.getByRole("button", { name: "Open navigation" }).click();
    await clickAndWait(page, page.getByRole("dialog").getByRole("link", { name: new RegExp(`^${label}`) }));
  } else {
    await clickAndWait(page, page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: new RegExp(`^${label}`) }));
  }
}

test.describe("landing page", () => {
  test("hero, live-or-mock results, bento and dock render without errors", async ({ page }) => {
    const errors = watchErrors(page);
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: /Agents that can act/ })).toBeVisible();
    await expect(page.getByRole("link", { name: /View on GitHub/ })).toBeVisible();

    const results = page.getByRole("article", { name: "Baseline vs guarded" });
    await page.locator("#results").scrollIntoViewIfNeeded();
    await expect(results.getByText("Demo data")).toBeVisible();
    await expect(results.getByText(/^\d+(\.\d)?%$/).first()).toBeVisible();
    for (const name of ["Propose → decide → execute", "pass^k — reliability", "Replay a decision", "Policy as code", "Human in the loop"]) {
      await expect(page.getByRole("article", { name })).toBeAttached();
    }

    const dock = page.getByRole("navigation", { name: "Footer" });
    await dock.scrollIntoViewIfNeeded();
    await expect(dock.getByRole("link", { name: "Eval runs" })).toBeVisible();
    await expectNoHorizontalOverflow(page);
    expect(errors).toEqual([]);
  });

  test("bento code and data wait until the visitor heads towards the grid", async ({ page }) => {
    await page.goto("/");
    await page.waitForLoadState("load");
    const placeholder = page.locator("#results");
    const belowFold = await placeholder.evaluate((el) => el.getBoundingClientRect().top >= window.innerHeight);
    test.skip(!belowFold, "the grid is on the first screen at this viewport, so it loads straight away");

    await page.waitForTimeout(2000);
    await expect(placeholder).toHaveAttribute("aria-busy", "true");
    await page.mouse.wheel(0, 400);
    await expect(page.getByRole("article", { name: "Baseline vs guarded" })).toBeAttached();
  });

  test("a deep link to #results scrolls to the loaded tile", async ({ page }) => {
    await page.goto("/#results");
    await expect(page.getByRole("article", { name: "Baseline vs guarded" })).toBeInViewport();
  });

  test("section nav is a floating pill on desktop and collapses on mobile", async ({ page }) => {
    await page.goto("/");
    const sections = page.getByRole("navigation", { name: "Sections" });
    if ((page.viewportSize()?.width ?? 0) >= 768) {
      await expect(sections).toBeVisible();
      await sections.getByRole("link", { name: "Results" }).click();
      await expect(page.getByRole("article", { name: "Baseline vs guarded" })).toBeInViewport();
      await expect(sections.getByRole("link", { name: "Results" })).toHaveAttribute("aria-current", "location");
    } else {
      await expect(sections).toBeHidden();
    }
  });

  test("Open console goes through sign-in", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("banner").getByRole("link", { name: /Open console/ }).click();
    await page.waitForURL(/\/login\?next=%2Fchat/);
    await expect(page.getByLabel("Passcode")).toBeVisible();
  });

  test("reduced motion stops the aurora and the shimmer", async ({ browser }) => {
    const context = await browser.newContext({ reducedMotion: "reduce" });
    const page = await context.newPage();
    await page.goto("/");
    const blobAnimation = await page.locator(".aurora-blob").first().evaluate((el) => getComputedStyle(el).animationName);
    const shimmerAnimation = await page.locator(".shimmer-sweep").evaluate((el) => getComputedStyle(el).animationName);
    expect(blobAnimation).toBe("none");
    expect(shimmerAnimation).toBe("none");
    await context.close();
  });
});

test.describe("console (mock mode)", () => {
  test("a wrong passcode is rejected", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel("Passcode").fill("nope");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /passcode/ })).toBeVisible();
    await expect(page.getByLabel("Passcode")).toHaveAttribute("aria-invalid", "true");
  });

  test("every console page works: chat → conversations → replay → approvals → evals", async ({ page }) => {
    const errors = watchErrors(page);
    await signIn(page);

    // Chat: a demo story produces an inline policy decision.
    await page.getByRole("button", { name: "Out-of-window refund" }).click();
    const card = page.getByRole("article", { name: /Proposed action: Issue refund/ });
    await expect(card).toBeVisible();
    await expect(card.locator('[data-outcome="DENY"]')).toBeVisible();
    await expectNoHorizontalOverflow(page);

    // Conversations → replay.
    await goTo(page, "Conversations");
    await expect(page.getByRole("heading", { level: 1, name: "Conversations" })).toBeVisible();
    await clickAndWait(page, page.getByRole("link", { name: "conv_l4mp9q2w" }));
    await expect(page.getByRole("region", { name: "Event timeline" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Event detail" })).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("region", { name: "Event detail" }).getByRole("heading", { name: "User message" })).toBeVisible();
    await expectNoHorizontalOverflow(page);

    // Approvals: open the drawer, then close it.
    await goTo(page, "Approvals");
    const pending = page.getByRole("list", { name: "pending approvals" });
    await pending.getByRole("button", { name: /Issue refund/ }).first().click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByRole("button", { name: /Approve/ })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await page.getByRole("tab", { name: /Rejected/ }).click();
    await expect(page.getByRole("list", { name: "rejected approvals" })).toBeVisible();
    await expectNoHorizontalOverflow(page);

    // Evals: list → report.
    await goTo(page, "Evals");
    await clickAndWait(page, page.getByRole("link", { name: /run_20261121_1200/ }));
    await expect(page.getByRole("region", { name: "Unauthorized action rate" })).toBeVisible();
    await expect(page.getByRole("img", { name: /pass\^k line chart/ })).toBeVisible();
    await expectNoHorizontalOverflow(page);

    expect(errors).toEqual([]);
  });

  test("policies: list → compare → swap, and a decision's rule opens the diff", async ({ page }) => {
    const errors = watchErrors(page);
    await signIn(page, "/conversations");

    await goTo(page, "Policies");
    await expect(page.getByRole("heading", { level: 1, name: "Policies" })).toBeVisible();
    const set = page.getByRole("region", { name: "larkspur-returns" });
    await expect(set.getByText("Active")).toBeVisible();
    await expectNoHorizontalOverflow(page);

    await clickAndWait(page, set.getByRole("link", { name: /^Compare / }));
    expect(page.url()).toMatch(/\/policies\/larkspur-returns\/diff\?from=2026\.11\.21-1&to=2026\.11\.21-2$/);
    const card = page.getByRole("article", { name: /REFUND_WINDOW/ });
    await expect(card.getByLabel("Changed fields")).toContainText("when.value");
    await expect(page.getByText(/1\s*changed · 0\s*added · 0\s*removed · 21\s*unchanged/)).toBeVisible();
    await expect(page.getByRole("region", { name: /Policy change demo/ }).getByRole("table")).toBeVisible();
    await expectNoHorizontalOverflow(page);

    await page.getByRole("button", { name: "Swap versions" }).click();
    await page.waitForURL(/from=2026\.11\.21-2&to=2026\.11\.21-1/);
    await expect(card).toBeVisible();

    // Out-of-window refund: the REFUND_WINDOW rule in the DENY decision links to the diff.
    await goTo(page, "Conversations");
    await clickAndWait(page, page.getByRole("link", { name: "conv_b2n7c4x9" }));
    await page.getByRole("region", { name: "Event timeline" }).getByRole("button", { name: /Policy decision/ }).first().click();
    await page.getByRole("region", { name: "Event detail" }).getByRole("link", { name: "REFUND_WINDOW" }).click();
    await page.waitForURL(/\/diff\?from=2026\.11\.21-1&rule=REFUND_WINDOW/);
    await expect(page.getByRole("article", { name: /REFUND_WINDOW/ })).toHaveAttribute("data-highlighted", "true");
    await expectNoHorizontalOverflow(page);

    expect(errors).toEqual([]);
  });

  test("replay: verification, approval resolution and follow-up events", async ({ page }) => {
    const errors = watchErrors(page);
    await signIn(page, "/conversations");
    const open = async (id: string) => {
      await goTo(page, "Conversations");
      await clickAndWait(page, page.getByRole("link", { name: id }));
      return {
        timeline: page.getByRole("region", { name: "Event timeline" }),
        detail: page.getByRole("region", { name: "Event detail" }),
      };
    };

    // Anonymous visitor: verification requested → one miss → verified → refund executed.
    let { timeline, detail } = await open("conv_v3r1fy8d");
    await expect(page.locator('[data-verification="verified"]')).toHaveText(/Verified/);
    await expect(timeline.getByText("not verified · 2 left")).toBeVisible();
    await timeline.getByText("verified · cus_k2m9x1").click();
    await expect(detail.getByRole("heading", { name: "Verification completed" })).toBeVisible();
    await expect(detail.getByText("Identity verified")).toBeVisible();
    await expectNoHorizontalOverflow(page);

    // Approval resolved → executed store credit, with the result and a link to the execution.
    ({ timeline, detail } = await open("conv_cr3d1t7x"));
    await timeline.getByText(/approved by ops\.lead/).click();
    await expect(detail.getByRole("heading", { name: "Approval resolved" })).toBeVisible();
    await expect(detail.getByLabel("Execution result")).toContainText("sc_test_7x2m");
    await detail.getByRole("button", { name: /event #\d+/ }).click();
    await expect(detail.getByRole("heading", { name: "Action executed" })).toBeVisible();
    await expectNoHorizontalOverflow(page);

    // Follow-up scheduled and fired, with the due time.
    ({ timeline, detail } = await open("conv_f0l5u6p7"));
    await expect(timeline.getByText(/^was due .+ UTC · /)).toBeVisible();
    await timeline.getByText("Follow-up scheduled").click();
    await expect(detail.getByRole("note")).toContainText(/Due .+ UTC/);
    await expectNoHorizontalOverflow(page);

    expect(errors).toEqual([]);
  });

  test("business: objective → run → every step, then controls", async ({ page }) => {
    const errors = watchErrors(page);
    await signIn(page, "/business");
    await expect(page.getByRole("region", { name: "Key figures" })).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await clickAndWait(page, page.getByRole("link", { name: /Bring lapsed customers back/ }));
    await expect(page.getByRole("region", { name: "Effect" })).toContainText("not a business result");
    await page.getByRole("button", { name: "Run now" }).click();
    await expect(page.getByText(/12 would have been done/)).toBeVisible();
    await expectNoHorizontalOverflow(page);

    await goTo(page, "Settings");
    await page.reload(); // the session must survive it
    await expect(page.getByRole("region", { name: "Access log" })).toBeVisible();
    await page.getByLabel("What the business may do on its own").selectOption("off");
    await page.getByRole("button", { name: "Save settings" }).click();
    await expect(page.getByText("Settings saved")).toBeVisible();
    await expectNoHorizontalOverflow(page);
    await goTo(page, "Business");
    await expect(page.getByText("Autonomy off")).toBeVisible();
    expect(errors).toEqual([]);
  });

  test("console nav pill marks the current page", async ({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) < 768, "desktop navigation only");
    await signIn(page, "/evals");
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link", { name: /^Evals/ })).toHaveAttribute("aria-current", "page");
    await nav.getByRole("link", { name: /^Approvals/ }).click();
    await expect(nav.getByRole("link", { name: /^Approvals/ })).toHaveAttribute("aria-current", "page");
  });
});
