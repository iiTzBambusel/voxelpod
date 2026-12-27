import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatRecoveryCodesDownload,
  formatSetupKey,
  isValidRecoveryCode,
  isValidTotpCode,
  normalizeMfaCode,
} from "../src/utils/mfa.ts";

describe("mfa helpers", () => {
  it("groups setup keys in blocks of 4 uppercase characters", () => {
    assert.equal(formatSetupKey("jbswy3dpehpk3pxp"), "JBSW Y3DP EHPK 3PXP");
    assert.equal(formatSetupKey("abcd efgh"), "ABCD EFGH");
  });

  it("normalizes and validates TOTP and recovery codes", () => {
    assert.equal(normalizeMfaCode(" 123 456 "), "123456");
    assert.equal(normalizeMfaCode("abcde-fghij"), "ABCDEFGHIJ");

    assert.equal(isValidTotpCode("123456"), true);
    assert.equal(isValidTotpCode("123 456"), true);
    assert.equal(isValidTotpCode("12345"), false);
    assert.equal(isValidTotpCode("12345a"), false);

    assert.equal(isValidRecoveryCode("ABCDE-FGHJK"), true);
    assert.equal(isValidRecoveryCode("abcdefghjk"), true);
    assert.equal(isValidRecoveryCode("1234"), false);
  });

  it("formats downloadable recovery codes text", () => {
    const text = formatRecoveryCodesDownload("AdminUser", ["ABCDE-FGHJK", "23456-789AB"]);
    assert.ok(text.includes("Account: AdminUser"));
    assert.ok(text.includes("ABCDE-FGHJK"));
    assert.ok(text.includes("23456-789AB"));
  });
});
