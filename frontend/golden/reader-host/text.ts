/** Text for the import fixtures (golden runner): a paragraph's markup with its tags removed.
 * Tags are removed again until none is left (one pass over `<<i>b>` would leave `<b>`), and any
 * `<` still there is escaped, so the result is text in XML whatever the input (CodeQL
 * js/incomplete-multi-character-sanitization). The fixture's own paragraphs need one pass, so the
 * FB2 and MOBI fixtures are what they were. */
export function withoutTags(markup: string): string {
  let text = markup;
  for (let previous = ""; previous !== text;) {
    previous = text;
    text = text.replace(/<[^>]+>/g, "");
  }
  return text.replace(/</g, "&lt;");
}
