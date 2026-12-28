import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError } from "../src/api/client.ts";
import { translateApiError } from "../src/i18n/apiErrors.ts";
import {
  RAW_LOCALES,
  detectBrowserLocale,
  formatNumber,
  resolveLocale,
  translate,
} from "../src/i18n/index.ts";

function extractPlaceholders(text: string): string[] {
  return Array.from(text.matchAll(/\{\{([a-zA-Z0-9_]+)\}\}/g), (m) => m[1]).sort();
}

function extractRichTags(text: string): string[] {
  return Array.from(text.matchAll(/<([a-zA-Z0-9_]+)>.*?<\/\1>/g), (m) => m[1]).sort();
}

describe("i18n locale catalogs", () => {
  it("keeps EN and DE namespaces, keys, placeholders, and rich-text tags in exact parity", () => {
    const enNamespaces = Object.keys(RAW_LOCALES.en).sort();
    const deNamespaces = Object.keys(RAW_LOCALES.de).sort();
    assert.deepEqual(deNamespaces, enNamespaces);

    for (const ns of enNamespaces) {
      const enObj = RAW_LOCALES.en[ns as keyof typeof RAW_LOCALES.en] as Record<string, string>;
      const deObj = RAW_LOCALES.de[ns as keyof typeof RAW_LOCALES.de] as Record<string, string>;

      const enKeys = Object.keys(enObj).sort();
      const deKeys = Object.keys(deObj).sort();
      assert.deepEqual(deKeys, enKeys, `Key mismatch in namespace '${ns}'`);

      for (const key of enKeys) {
        const enVal = enObj[key];
        const deVal = deObj[key];
        assert.equal(typeof enVal, "string");
        assert.equal(typeof deVal, "string");
        assert.ok(enVal.trim().length > 0, `Empty EN string for ${ns}.${key}`);
        assert.ok(deVal.trim().length > 0, `Empty DE string for ${ns}.${key}`);
        assert.deepEqual(
          extractPlaceholders(deVal),
          extractPlaceholders(enVal),
          `Placeholder mismatch for ${ns}.${key}`,
        );
        assert.deepEqual(
          extractRichTags(deVal),
          extractRichTags(enVal),
          `Rich-text tag mismatch for ${ns}.${key}`,
        );
      }
    }
  });

  it("uses flat keys without leading 'errors.' prefix in errors.json", () => {
    for (const locale of ["en", "de"] as const) {
      for (const key of Object.keys(RAW_LOCALES[locale].errors)) {
        assert.equal(
          key.startsWith("errors."),
          false,
          `Key '${key}' in ${locale}/errors.json must not start with 'errors.'`,
        );
      }
    }
  });
});

describe("locale detection, interpolation, and number formatting", () => {
  it("detects German and falls back to English for unsupported languages", () => {
    assert.equal(detectBrowserLocale(["de-AT", "en-US"]), "de");
    assert.equal(detectBrowserLocale(["en-GB", "de-DE"]), "en");
    assert.equal(detectBrowserLocale(["fr-FR"]), "en");
    assert.equal(detectBrowserLocale([]), "en");

    assert.equal(resolveLocale("auto", ["de-DE"]), "de");
    assert.equal(resolveLocale("en", ["de-DE"]), "en");
    assert.equal(resolveLocale("de", ["en-US"]), "de");
  });

  it("interpolates numeric parameters raw without thousand separators", () => {
    const templateResult = translate("de", "errors.http.generic", { status: 25565 });
    assert.ok(templateResult.includes("25565"));
    assert.equal(templateResult.includes("25.565"), false);
  });

  it("formats quantities per locale via formatNumber", () => {
    assert.equal(formatNumber("de", 1234), "1.234");
    assert.equal(formatNumber("en", 1234), "1,234");
  });
});

describe("translateApiError", () => {
  const tEn = (key: string, params?: Record<string, string | number | boolean>) =>
    translate("en", key, params);
  const tDe = (key: string, params?: Record<string, string | number | boolean>) =>
    translate("de", key, params);

  it("translates known backend error_code values in EN and DE", () => {
    const err = new ApiError(401, "Invalid credentials.", undefined, {
      code: "auth.invalid_credentials",
      hasJsonDetail: true,
    });
    assert.equal(translateApiError(err, tEn), "Invalid credentials.");
    assert.equal(translateApiError(err, tDe), "Ungültige Anmeldedaten.");
  });

  it("interpolates Retry-After seconds for rate-limited responses", () => {
    const err = new ApiError(429, "Too many login attempts.", 42, {
      code: "auth.rate_limited",
      hasJsonDetail: true,
    });
    assert.equal(
      translateApiError(err, tDe),
      "Zu viele Anmeldeversuche. Bitte versuche es in 42 s erneut.",
    );
  });

  it("formats validation.failed without '[object Object]'", () => {
    const err = new ApiError(422, "username: Field required", undefined, {
      code: "validation.failed",
      hasJsonDetail: true,
      validationDetails: "username: Field required",
    });
    const out = translateApiError(err, tDe);
    assert.equal(out, "Eingabe ungültig: username: Field required");
    assert.equal(out.includes("[object Object]"), false);
  });

  it("falls back to localized HTTP status for non-JSON proxy errors", () => {
    const err = new ApiError(502, "Request failed with HTTP 502", undefined, {
      hasJsonDetail: false,
    });
    assert.equal(translateApiError(err, tDe), "Upstream- oder Proxy-Fehler (502).");
  });

  it("falls back to backend detail when error_code is unknown", () => {
    const err = new ApiError(400, "Custom backend detail", undefined, {
      code: "custom.unknown_code",
      hasJsonDetail: true,
    });
    assert.equal(translateApiError(err, tDe), "Custom backend detail");
  });

  it("translates TypeError network failures", () => {
    assert.equal(
      translateApiError(new TypeError("Failed to fetch"), tDe),
      "Netzwerkfehler. Bitte prüfe deine Verbindung zu VoxelPod.",
    );
  });
});
