/** Structured log line without secrets (quality standard, item 17). */
export function log(message: string, fields: Record<string, string>): void {
  console.error(JSON.stringify({ level: "error", message, ...fields }));
}
