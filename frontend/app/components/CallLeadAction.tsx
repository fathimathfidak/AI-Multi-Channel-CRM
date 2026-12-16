import { getDialablePhoneHref } from "../../lib/phone";

type CallLeadActionProps = {
  phone: string | null | undefined;
  leadName: string | null | undefined;
};

function PhoneIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="currentColor"
    >
      <path d="M6.62 10.79a15.05 15.05 0 0 0 6.59 6.59l2.2-2.2a1 1 0 0 1 1.01-.24c1.12.37 2.33.57 3.58.57a1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.46.57 3.59a1 1 0 0 1-.25 1.01l-2.2 2.19z" />
    </svg>
  );
}

export default function CallLeadAction({
  phone,
  leadName,
}: CallLeadActionProps) {
  const href = getDialablePhoneHref(phone);
  const name = leadName?.trim() || "lead";

  if (!href) {
    return (
      <button
        type="button"
        className="lead-detail-call"
        aria-label={`Call ${name} (unavailable)`}
        title="Phone number is unavailable or invalid"
        disabled
      >
        <PhoneIcon />
      </button>
    );
  }

  return (
    <a
      className="lead-detail-call"
      href={href}
      aria-label={`Call ${name}`}
      title={`Call ${name}`}
    >
      <PhoneIcon />
    </a>
  );
}
