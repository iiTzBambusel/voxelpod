import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { buildAuditExportUrl } from "../src/utils/auditExport.ts";

describe("buildAuditExportUrl", () => {
  it("builds unfiltered json and csv export URLs", () => {
    assert.equal(buildAuditExportUrl({}, "json"), "/api/audit/export?format=json");
    assert.equal(buildAuditExportUrl({}, "csv"), "/api/audit/export?format=csv");
  });

  it("serializes active filters into query parameters", () => {
    const url = buildAuditExportUrl(
      {
        category: "security",
        outcome: "denied",
        serverId: "srv-alpha",
        search: "2FA rate limit",
        fromDate: "2026-12-20T00:00:00.000Z",
      },
      "csv",
    );
    const parsed = new URL(url, "http://localhost");
    assert.equal(parsed.pathname, "/api/audit/export");
    assert.equal(parsed.searchParams.get("format"), "csv");
    assert.equal(parsed.searchParams.get("category"), "security");
    assert.equal(parsed.searchParams.get("outcome"), "denied");
    assert.equal(parsed.searchParams.get("server_id"), "srv-alpha");
    assert.equal(parsed.searchParams.get("search"), "2FA rate limit");
    assert.equal(parsed.searchParams.get("from_date"), "2026-12-20T00:00:00.000Z");
  });
});
