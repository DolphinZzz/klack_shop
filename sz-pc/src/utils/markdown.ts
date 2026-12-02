import DOMPurify from 'dompurify';
import { Marked } from 'marked';

const renderer = new Marked({
  gfm: true,
  breaks: true
});

renderer.use({
  renderer: {
    table(token) {
      const headerCells = token.header
        .map(cell => {
          const align = cell.align ? ` style="text-align:${cell.align}"` : '';
          return `<th${align}>${this.parser.parseInline(cell.tokens)}</th>`;
        })
        .join('');

      const bodyRows = token.rows
        .map(row => {
          const cells = row
            .map(cell => {
              const align = cell.align ? ` style="text-align:${cell.align}"` : '';
              return `<td${align}>${this.parser.parseInline(cell.tokens)}</td>`;
            })
            .join('');
          return `<tr>${cells}</tr>`;
        })
        .join('');

      return `<div class="kc-md-table-wrap"><table><thead><tr>${headerCells}</tr></thead><tbody>${bodyRows}</tbody></table></div>`;
    },
    link(token) {
      const href = token.href || '#';
      const title = token.title ? ` title="${token.title.replace(/"/g, '&quot;')}"` : '';
      const text = this.parser.parseInline(token.tokens);
      return `<a href="${href}"${title} target="_blank" rel="noopener noreferrer">${text}</a>`;
    }
  }
});

/**
 * 将客服助手返回的 Markdown 文本渲染为经过 XSS 净化的富文本 HTML。
 */
export function renderChatMarkdown(content: string): string {
  if (!content) return '';
  const rawHtml = renderer.parse(content) as string;
  return DOMPurify.sanitize(rawHtml, {
    USE_PROFILES: { html: true },
    ADD_ATTR: ['target', 'rel']
  });
}
