/** The words a reader sees on a page, without its tags and style. */
export function text(html: string): string {
  return html
    .replace(/<head>.*<\/head>/s, " ")
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}
