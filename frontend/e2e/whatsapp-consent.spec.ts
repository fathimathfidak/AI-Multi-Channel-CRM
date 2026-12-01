import { expect, test, type Page, type Route } from "@playwright/test";

const apiOrigin = "http://127.0.0.1:8001";
const frontendOrigin = "http://127.0.0.1:3187";
const consentToken = "synthetic-consent-token-00000001";
const consentPhone = "+15555550123";
const preview = {
  business_display_name: "Synthetic Fyntric Business",
  purpose: "Synthetic campaign purpose",
  message_types: "Two WhatsApp follow-up messages",
  frequency_description: "One message after 5 minutes and one after 10 minutes",
  withdrawal_instructions: "Reply STOP at any time to withdraw",
  consent_text: "Synthetic consent wording for browser tests.",
  consent_text_version: "synthetic-v1",
  phone_confirmation_hint: "Confirm the phone number associated with this request",
};

type MockOptions = {
  previewStatus?: number;
  holdPreview?: boolean;
  decisionStatus?: number;
  consumedTokens?: Set<string>;
};

async function installApiMocks(
  page: Page,
  options: MockOptions = {},
) {
  const decisions: Array<Record<string, string>> = [];
  const manualMessages: Array<Record<string, unknown>> = [];
  const generatedLinks: string[] = [];
  const consumedTokens = options.consumedTokens ?? new Set<string>();
  let releasePreview: (() => void) | undefined;
  const previewGate = new Promise<void>((resolve) => {
    releasePreview = resolve;
  });
  const corsHeaders = {
    "access-control-allow-origin": frontendOrigin,
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": "Authorization, Content-Type",
  };
  const fulfillJson = (route: Route, body: unknown, status = 200) =>
    route.fulfill({ status, headers: corsHeaders, json: body });

  await page.route(`${apiOrigin}/**`, async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    const path = url.pathname;

    if (path === "/whatsapp-consent/customer/preview") {
      if (options.holdPreview) await previewGate;
      const body = request.postDataJSON() as { token: string };
      if (
        options.previewStatus ||
        body.token.startsWith("invalid-") ||
        body.token.startsWith("expired-") ||
        consumedTokens.has(body.token)
      ) {
        return fulfillJson(
          route,
          { detail: "Consent link unavailable" },
          options.previewStatus ?? 410,
        );
      }
      return fulfillJson(route, preview);
    }

    if (path === "/whatsapp-consent/customer/decision") {
      const body = request.postDataJSON() as Record<string, string>;
      decisions.push(body);
      if (options.decisionStatus) {
        return fulfillJson(
          route,
          { detail: "Synthetic decision failure" },
          options.decisionStatus,
        );
      }
      if (body.decision === "accepted") consumedTokens.add(body.token);
      return fulfillJson(route, { decision: body.decision });
    }

    if (path === "/staff/sales-person/me") {
      return fulfillJson(route, {
        user: {
          user_id: 901,
          first_name: "Synthetic",
          last_name: "Salesperson",
          email: "synthetic@example.test",
          user_type_id: 3,
        },
      });
    }
    if (path === "/staff/sales-person/leads") {
      return fulfillJson(route, {
        leads: [
          {
            lead_id: 321,
            name: "Synthetic Customer",
            company: "Synthetic Company",
            email: "customer@example.test",
            phone: consentPhone,
          },
        ],
        total_pages: 1,
      });
    }
    if (path === "/sales-person/notifications") {
      return fulfillJson(route, { notifications: [], unread_count: 0 });
    }
    if (path === "/staff/sales-person/leads/321/whatsapp-conversations") {
      return fulfillJson(route, {
        conversations: [
          {
            connection_id: null,
            display_phone_number: null,
            label: "Legacy WhatsApp number",
            latest_message_at: null,
          },
        ],
      });
    }
    if (path === "/staff/sales-person/leads/321/message-window") {
      return fulfillJson(route, {
        has_verified_inbound: true,
        service_window_open: true,
        globally_opted_out: false,
      });
    }
    if (path === "/staff/sales-person/leads/321/whatsapp-templates") {
      return fulfillJson(route, { templates: [] });
    }
    if (path === "/staff/sales-person/leads/321/messages") {
      if (request.method() === "POST") {
        const body = request.postDataJSON() as Record<string, unknown>;
        manualMessages.push(body);
        return fulfillJson(route, {
          message: body.message,
          message_datetime: "2026-01-02T03:04:05Z",
          is_outgoing: true,
        });
      }
      return fulfillJson(route, { messages: [] });
    }
    if (path === "/whatsapp-consent/leads/321/eligible-campaigns") {
      return fulfillJson(route, {
        campaigns: [
          {
            campaign_id: 41,
            campaign_key: "synthetic-campaign",
            purpose: "Synthetic campaign purpose",
          },
        ],
      });
    }
    if (path === "/whatsapp-consent/campaigns/41/requests") {
      const link = `${page.url().split("/sales-person/")[0]}/whatsapp-consent#token=synthetic-generated-token-00000001`;
      generatedLinks.push(link);
      return fulfillJson(route, { consent_url: link, delivery: "manual_only" });
    }

    return fulfillJson(
      route,
      { detail: "Unmocked API request blocked by test" },
      404,
    );
  });

  return {
    decisions,
    manualMessages,
    generatedLinks,
    consumedTokens,
    releasePreview: () => releasePreview?.(),
  };
}

async function openConsent(page: Page, token = consentToken) {
  await page.goto(`/whatsapp-consent#token=${token}`, {
    waitUntil: "domcontentloaded",
  });
}

test("renders disclosures and local assets without granting consent on page open", async ({
  page,
}) => {
  const assets: Array<{ type: string; status: number }> = [];
  page.on("response", (response) => {
    if (response.url().includes("/_next/static/")) {
      assets.push({
        type: response.request().resourceType(),
        status: response.status(),
      });
    }
  });
  const { decisions, releasePreview } = await installApiMocks(page, {
    holdPreview: true,
  });

  await openConsent(page);
  await expect(page.locator(".whatsapp-consent-card > p[role='status']")).toContainText(
    "Loading consent details",
  );
  expect(decisions).toHaveLength(0);
  releasePreview();
  await expect(page.getByText(preview.business_display_name)).toBeVisible();
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await expect(page.getByText(preview.message_types)).toBeVisible();
  await expect(page.getByText(preview.frequency_description)).toBeVisible();
  await expect(page.getByText(preview.consent_text)).toBeVisible();
  await expect(page.getByText(preview.withdrawal_instructions)).toBeVisible();
  await expect(page.getByText("Wording version: synthetic-v1")).toBeVisible();

  const checkbox = page.getByRole("checkbox");
  await expect(checkbox).not.toBeChecked();
  await expect(page.getByRole("button", { name: "I agree" })).toBeDisabled();
  expect(decisions).toHaveLength(0);
  expect(page.url()).not.toContain(consentToken);

  await expect
    .poll(() => assets.some((asset) => asset.type === "script" && asset.status === 200))
    .toBe(true);
  await expect
    .poll(() =>
      assets.some(
        (asset) => asset.type === "stylesheet" && asset.status === 200,
      ),
    )
    .toBe(true);
});

test("explicit affirmative action records a decision and shows success", async ({
  page,
}) => {
  const { decisions, manualMessages } = await installApiMocks(page);
  await openConsent(page);
  await expect(page.getByText(preview.purpose)).toBeVisible();

  await page.locator('input[type="tel"]').fill(consentPhone);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "I agree" }).click();

  await expect(page.locator(".whatsapp-consent-card > p[role='status']")).toContainText(
    "Your consent decision has been recorded.",
  );
  expect(decisions).toEqual([
    { token: consentToken, decision: "accepted", phone_number: consentPhone },
  ]);
  expect(manualMessages).toHaveLength(0);
});

test("affirmative submission requires phone confirmation", async ({ page }) => {
  const { decisions } = await installApiMocks(page);
  await openConsent(page);
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "I agree" }).click();

  const phoneInput = page.locator('input[type="tel"]');
  await expect
    .poll(() =>
      phoneInput.evaluate((input) => (input as HTMLInputElement).validity.valid),
    )
    .toBe(false);
  expect(decisions).toHaveLength(0);
});

test("declining records no affirmative consent", async ({ page }) => {
  const { decisions } = await installApiMocks(page);
  await openConsent(page);
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await page.locator('input[type="tel"]').fill(consentPhone);
  await page.getByRole("button", { name: "Decline" }).click();

  await expect(page.locator(".whatsapp-consent-card > p[role='status']")).toContainText(
    "Your decline has been recorded. No campaign consent was granted.",
  );
  expect(decisions).toEqual([
    { token: consentToken, decision: "declined", phone_number: consentPhone },
  ]);
});

for (const token of ["invalid-synthetic-token", "expired-synthetic-token"]) {
  test(`${token.split("-")[0]} link shows a safe error`, async ({ page }) => {
    await installApiMocks(page);
    await openConsent(page, token);
    await expect(
      page.getByText("This consent link is invalid, expired, or already used.", {
        exact: true,
      }),
    ).toBeVisible();
    await expect(page.getByRole("checkbox")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "I agree" })).toHaveCount(0);
  });
}

test("a successfully used link is rejected when opened again", async ({
  page,
}) => {
  const { consumedTokens } = await installApiMocks(page);
  await openConsent(page);
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await page.locator('input[type="tel"]').fill(consentPhone);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "I agree" }).click();
  await expect(page.locator(".whatsapp-consent-card > p[role='status']")).toContainText(
    "decision has been recorded",
  );
  expect(consumedTokens.has(consentToken)).toBe(true);

  await page.goto(`/whatsapp-consent?reopen=1#token=${consentToken}`, {
    waitUntil: "domcontentloaded",
  });
  await expect(
    page.getByText("This consent link is invalid, expired, or already used.", {
      exact: true,
    }),
  ).toBeVisible();
});

test("failed decision requests show an error and never false success", async ({
  page,
}) => {
  const { decisions } = await installApiMocks(page, { decisionStatus: 503 });
  await openConsent(page);
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await page.locator('input[type="tel"]').fill(consentPhone);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "I agree" }).click();

  await expect(
    page.getByText("Your decision could not be recorded.", { exact: false }),
  ).toBeVisible();
  await expect(page.getByText("Your consent decision has been recorded.")).toHaveCount(0);
  expect(decisions).toHaveLength(1);
});

test("invalid or failed preview requests do not show a consent form", async ({
  page,
}) => {
  await installApiMocks(page, { previewStatus: 503 });
  await openConsent(page);
  await expect(
    page.getByText("This consent link is invalid, expired, or already used.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "I agree" })).toHaveCount(0);
});

test("CRM Messages copies a consent link without sending it and still supports manual replies", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.addInitScript(() => {
    window.sessionStorage.setItem("access_token", "synthetic-staff-session");
  });
  const { manualMessages, generatedLinks } = await installApiMocks(page);
  await page.goto("/sales-person/messages?lead_id=321", {
    waitUntil: "domcontentloaded",
  });

  await expect(page.getByRole("heading", { name: "Messages" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: /Synthetic Customer/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Request WhatsApp consent" }).click();
  await page.getByLabel("Approved campaign").selectOption("41");
  await page.getByRole("button", { name: "Generate copyable link" }).click();

  const linkField = page.getByLabel("One-time link");
  await expect(linkField).toHaveValue(/synthetic-generated-token/);
  await page.getByRole("button", { name: "Copy link" }).click();
  const copiedLink = await page.evaluate(() => navigator.clipboard.readText());
  expect(copiedLink).toBe(generatedLinks[0]);
  await expect(page.getByText(/Send this link manually through the CRM message composer/)).toBeVisible();

  const composer = page.getByRole("textbox", { name: "Message" });
  await composer.fill(copiedLink);
  await expect(composer).toHaveValue(copiedLink);
  expect(manualMessages).toHaveLength(0);

  await composer.fill("Synthetic manual reply");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Synthetic manual reply")).toBeVisible();
  expect(manualMessages).toEqual([{ message: "Synthetic manual reply" }]);
  expect(manualMessages.some((message) => message.message === copiedLink)).toBe(false);

  const generatedUrl = new URL(generatedLinks[0]);
  await page.goto(`${generatedUrl.pathname}${generatedUrl.hash}`, {
    waitUntil: "domcontentloaded",
  });
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await expect(page.getByRole("checkbox")).not.toBeChecked();
});

test("consent page remains usable without horizontal overflow at the configured viewport", async ({
  page,
}) => {
  await installApiMocks(page);
  await openConsent(page);
  await expect(page.getByText(preview.purpose)).toBeVisible();
  await expect(page.getByRole("checkbox")).toBeVisible();
  await expect(page.getByRole("button", { name: "Decline" })).toBeVisible();
  const hasHorizontalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(hasHorizontalOverflow).toBe(false);
});
