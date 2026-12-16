export function getDialablePhoneHref(phone: string | null | undefined): string | null {
  const trimmed = phone?.trim() ?? "";
  if (!trimmed || !/^\+?[0-9\s().-]+$/.test(trimmed)) return null;

  const digits = trimmed.replace(/[^0-9]/g, "");
  if (digits.length < 3 || digits.length > 15) return null;

  return `tel:${trimmed.replace(/[^0-9+]/g, "")}`;
}
