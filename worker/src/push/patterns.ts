// The patterns of schemas/storefront-push/v1.schema.json, character by character; a test compares
// them with the published file. JavaScript and Python must read each one the same way, so none uses
// `\s`, `\S` or `\d`, and each ends in END: in Python `$` alone lets a final line break pass.
const END = String.raw`$(?!\n)`;

const LEAP_YEAR = "(?:[0-9]{2}(?:0[48]|[2468][048]|[13579][26])|(?:[02468][048]|[13579][26])00)";
const DAY_OF_ANY_YEAR = [
  "(?:0[13578]|1[02])-(?:0[1-9]|[12][0-9]|3[01])",
  "(?:0[469]|11)-(?:0[1-9]|[12][0-9]|30)",
  "02-(?:0[1-9]|1[0-9]|2[0-8])",
].join("|");
const DATE = `(?:[0-9]{4}-(?:${DAY_OF_ANY_YEAR})|${LEAP_YEAR}-02-29)`;
const TIME = String.raw`(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,9})?`;

const HOST = String.raw`(?:[A-Za-z0-9-]+\.)+[A-Za-z][A-Za-z0-9-]*`;
const PORT = "(?::[1-5]?[0-9]{1,4})?";
const PATH = String.raw`(?:[/?#][^\u0000-\u0020\u007f-\u00a0]*)?`;

export const PATTERNS = {
  schema_version: String.raw`^1\.[0-9]+\.[0-9]+${END}`,
  publication_id: `^sf-[0-9a-f]{32}${END}`,
  destination_id: `^[a-z0-9][a-z0-9_-]{0,63}${END}`,
  pushed_at: `^${DATE}T${TIME}Z${END}`,
  https_url: `^https://${HOST}${PORT}${PATH}${END}`,
  currency: `^[A-Z]{3}${END}`,
} as const;
