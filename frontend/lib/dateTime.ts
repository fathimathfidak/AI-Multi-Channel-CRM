const explicitTimeZone = /(?:Z|[+-]\d{2}:\d{2})$/i;
export const CRM_TIME_ZONE = "Asia/Kolkata";
export const STANDARDIZED_TIMESTAMP_CONVENTION = "utc-v1";

export type TimestampMetadata = Record<string, string>;

export function parseApiDateTime(value: string): Date {
  return new Date(explicitTimeZone.test(value) ? value : `${value}Z`);
}

export function parseLegacyDateTime(value: string): Date {
  const localDateTime = value.includes("T") ? value : value.replace(" ", "T");
  return new Date(localDateTime);
}

export function isStandardizedTimestamp(
  metadata: TimestampMetadata | undefined,
  field: string,
): boolean {
  return metadata?.[field] === STANDARDIZED_TIMESTAMP_CONVENTION;
}

export function formatISTDateTime(
  value: string,
  options: Intl.DateTimeFormatOptions = {
    dateStyle: "medium",
    timeStyle: "short",
  },
  locale = "en-IN",
): string {
  return new Intl.DateTimeFormat(locale, {
    ...options,
    timeZone: CRM_TIME_ZONE,
  }).format(parseApiDateTime(value));
}

export function formatISTTaskDateTime(value: string): string {
  return formatTaskDateTime(parseApiDateTime(value), CRM_TIME_ZONE);
}

export function formatLegacyTaskDateTime(value: string): string {
  return formatTaskDateTime(parseLegacyDateTime(value));
}

function formatTaskDateTime(date: Date, timeZone?: string): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    ...(timeZone ? { timeZone } : {}),
  }).formatToParts(date);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("day")} ${part("month")} ${part("year")}, ${part("hour")}:${part("minute")} ${part("dayPeriod")}`;
}

export function formatLegacyDateTime(
  value: string,
  options: Intl.DateTimeFormatOptions = {
    dateStyle: "medium",
    timeStyle: "short",
  },
  locale = "en-IN",
): string {
  return new Intl.DateTimeFormat(locale, options).format(
    parseLegacyDateTime(value),
  );
}

export function formatISTTime(value: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    hour: "numeric",
    minute: "2-digit",
    timeZone: CRM_TIME_ZONE,
  }).format(parseApiDateTime(value));
}

export function formatISTDate(value: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeZone: CRM_TIME_ZONE,
  }).format(parseApiDateTime(value));
}

export function getISTCalendarDate(value: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone: CRM_TIME_ZONE,
  }).formatToParts(parseApiDateTime(value));
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

export function getCurrentISTMonthYear(now = new Date()): { month: number; year: number } {
  const parts = new Intl.DateTimeFormat("en-CA", {
    month: "2-digit",
    year: "numeric",
    timeZone: CRM_TIME_ZONE,
  }).formatToParts(now);
  return {
    month: Number(parts.find((item) => item.type === "month")?.value),
    year: Number(parts.find((item) => item.type === "year")?.value),
  };
}

export function getCurrentISTDateTimeLocal(now = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: CRM_TIME_ZONE,
  }).formatToParts(now);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}T${part("hour")}:${part("minute")}`;
}

export function toISTDateTimeLocal(value: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: CRM_TIME_ZONE,
  }).formatToParts(parseApiDateTime(value));
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}T${part("hour")}:${part("minute")}`;
}

export function toBrowserDateTimeLocal(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function datetimeLocalToUtcIso(value: string): string {
  const match = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?$/.exec(value);
  if (!match) {
    throw new RangeError("Enter a valid date and time.");
  }
  const localValue = `${match[1]}:${match[2] ?? "00"}${match[3] ? `.${match[3]}` : ""}+05:30`;
  const instant = new Date(localValue);
  if (Number.isNaN(instant.getTime()) || toISTDateTimeLocal(instant.toISOString()) !== match[1]) {
    throw new RangeError("Enter a valid date and time.");
  }
  return instant.toISOString();
}
