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

export function formatRecoveryCodesDownload(username: string, codes: string[]): string {
  const header = [
    `VoxelPod Two-Factor Recovery Codes`,
    `Account: ${username}`,
    `Generated: ${new Date().toISOString()}`,
    "",
    "Each recovery code can be used once if you lose access to your authenticator app.",
    "Store this file in a safe place.",
    "",
  ];
  return `${header.join("\n")}${codes.join("\n")}\n`;
}
