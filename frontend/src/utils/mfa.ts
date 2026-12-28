export function formatSetupKey(secret: string): string {
  const cleaned = secret.replace(/\s+/g, "").toUpperCase();
  return cleaned.match(/.{1,4}/g)?.join(" ") ?? cleaned;
}

export function normalizeMfaCode(raw: string): string {
  return raw.replace(/[\s-]+/g, "").toUpperCase();
}

export function isValidTotpCode(raw: string): boolean {
  return /^\d{6}$/.test(normalizeMfaCode(raw));
}

export function isValidRecoveryCode(raw: string): boolean {
  return /^[A-Z2-9]{8,16}$/.test(normalizeMfaCode(raw));
}

export interface RecoveryCodesDownloadLabels {
  title: string;
  accountPrefix: string;
  generatedPrefix: string;
  line1: string;
  line2: string;
}

export function formatRecoveryCodesDownload(
  username: string,
  codes: string[],
  labels?: RecoveryCodesDownloadLabels,
): string {
  const header = [
    labels?.title ?? "VoxelPod Two-Factor Recovery Codes",
    `${labels?.accountPrefix ?? "Account"}: ${username}`,
    `${labels?.generatedPrefix ?? "Generated"}: ${new Date().toISOString()}`,
    "",
    labels?.line1 ?? "Each recovery code can be used once if you lose access to your authenticator app.",
    labels?.line2 ?? "Store this file in a safe place.",
    "",
  ];
  return `${header.join("\n")}${codes.join("\n")}\n`;
}
