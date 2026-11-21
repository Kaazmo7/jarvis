import MarkdownIt from "./vendor/markdown-it/markdown-it.esm.min.js";

// Replies may contain arbitrary model output. Keep raw HTML escaped and leave
// destinations as selectable text so rendering history never navigates or loads media.
const markdown = new MarkdownIt({ html: false, linkify: false }).disable([
  "autolink", "link", "image", "reference",
]);

markdown.renderer.rules.table_open = () => '<div class="markdown-table"><table>\n';
markdown.renderer.rules.table_close = () => "</table></div>\n";

export function renderMarkdown(source) {
  return markdown.render(source);
}
