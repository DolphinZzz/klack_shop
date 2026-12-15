import DOMPurify from 'dompurify';
import { Marked } from 'marked';

export interface ChatMarkdownImage {
  /** 单条消息内从 1 开始递增的图片序号 */
  index: number;
  /** 经 ^https?:// 校验通过的合法图片地址 */
  url: string;
  /** 纯文本图片描述（alt），展示时严禁使用 v-html */
  alt: string;
  /** 可选 title 描述 */
  title: string;
}

export interface RenderChatMarkdownOptions {
  /** 是否将合法 Markdown 图片折叠为紧凑可点击的【图N】入口（仅智能客服聊天启用） */
  collapseImages?: boolean;
}

export interface RenderChatMarkdownResult {
  html: string;
  images: ChatMarkdownImage[];
}

const CONTROL_OR_WHITESPACE_RE = /[\u0000-\u0020\u007f]/;
const HTTP_URL_PREFIX_RE = /^https?:\/\//i;
const FENCE_LINE_RE = /^\s*(```|~~~)/;

/**
 * 校验并规范化外部图片 URL，严格限定 http:// 或 https:// 协议。
 */
export function normalizeSafeHttpImageUrl(rawUrl?: string | null): string | null {
  const trimmed = (rawUrl || '').trim();
  if (!trimmed) return null;
  if (CONTROL_OR_WHITESPACE_RE.test(trimmed)) return null;
  if (!HTTP_URL_PREFIX_RE.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !parsed.hostname) {
      return null;
    }
    return trimmed;
  } catch {
    return null;
  }
}

/**
 * 判断图片 URL 是否为安全的 http(s) 地址。
 */
export function isSafeHttpImageUrl(rawUrl?: string | null): boolean {
  return normalizeSafeHttpImageUrl(rawUrl) !== null;
}

function escapeHtmlAttr(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function normalizeSafeLinkHref(rawHref?: string | null): string {
  const trimmed = (rawHref || '').trim();
  if (!trimmed) return '#';
  if (trimmed.startsWith('#')) return trimmed;
  if (trimmed.startsWith('/') && !trimmed.startsWith('//') && !trimmed.startsWith('/\\')) {
    return trimmed;
  }
  if (/^mailto:/i.test(trimmed) && !CONTROL_OR_WHITESPACE_RE.test(trimmed)) {
    return trimmed;
  }
  const safeHttp = normalizeSafeHttpImageUrl(trimmed);
  return safeHttp ?? '#';
}

/**
 * 安全处理 SSE 流式输出过程中尚未闭合的 Markdown 图片片段（例如 `![说明](https://...`），
 * 避免 marked 的 GFM autolink 将不完整 URL 误渲染成可点击的坏链接。
 * 代码围栏（``` / ~~~）内的内容不做改写。
 */
export function neutralizeIncompleteMarkdownImages(markdown: string): string {
  if (!markdown || !markdown.includes('![')) return markdown;

  const lines = markdown.split('\n');
  let inFence = false;
  let fenceMarker = '';

  const processed = lines.map(line => {
    const fenceMatch = line.match(FENCE_LINE_RE);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      if (!inFence) {
        inFence = true;
        fenceMarker = marker;
      } else if (marker === fenceMarker) {
        inFence = false;
        fenceMarker = '';
      }
      return line;
    }

    if (inFence || !line.includes('![')) {
      return line;
    }

    // 扫描行内每个 `![`，检测是否存在未闭合的 `![alt](partial_url`
    let cursor = 0;
    let inInlineCode = false;
    while (cursor < line.length) {
      const ch = line[cursor];
      if (ch === '`') {
        inInlineCode = !inInlineCode;
        cursor += 1;
        continue;
      }

      if (!inInlineCode && ch === '!' && line[cursor + 1] === '[') {
        const closeBracket = line.indexOf(']', cursor + 2);
        if (closeBracket === -1) {
          // 尚未闭合 alt 括号（如 `![说明`），不含 URL，直接原样保留即可
          break;
        }
        if (line[closeBracket + 1] === '(') {
          let depth = 1;
          let scan = closeBracket + 2;
          while (scan < line.length && depth > 0) {
            if (line[scan] === '\\' && scan + 1 < line.length) {
              scan += 2;
              continue;
            }
            if (line[scan] === '(') {
              depth += 1;
            } else if (line[scan] === ')') {
              depth -= 1;
            }
            scan += 1;
          }

          if (depth > 0) {
            // 未闭合的图片 URL 片段，安全截断该残缺片段，防止触发坏链接或误解析
            return line.slice(0, cursor).trimEnd();
          }

          cursor = scan;
          continue;
        }
      }

      cursor += 1;
    }

    return line;
  });

  return processed.join('\n');
}

function createMarkdownInstance(collapseImages: boolean, collectedImages: ChatMarkdownImage[]): Marked {
  const instance = new Marked({
    gfm: true,
    breaks: true
  });

  instance.use({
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
        if (
          collapseImages &&
          Array.isArray(token.tokens) &&
          token.tokens.length === 1 &&
          token.tokens[0]?.type === 'image'
        ) {
          return this.parser.parseInline(token.tokens);
        }
        const href = escapeHtmlAttr(normalizeSafeLinkHref(token.href));
        const title = token.title ? ` title="${escapeHtmlAttr(token.title)}"` : '';
        const text = this.parser.parseInline(token.tokens);
        return `<a href="${href}"${title} target="_blank" rel="noopener noreferrer">${text}</a>`;
      },
      image(token) {
        const safeUrl = normalizeSafeHttpImageUrl(token.href);
        if (!safeUrl) {
          return '';
        }

        const alt = (token.text || '').trim();
        const title = (token.title || '').trim();
        const itemIndex = collectedImages.length;
        const displayNo = itemIndex + 1;

        collectedImages.push({
          index: displayNo,
          url: safeUrl,
          alt,
          title
        });

        if (!collapseImages) {
          const titleAttr = title ? ` title="${escapeHtmlAttr(title)}"` : '';
          return `<img src="${escapeHtmlAttr(safeUrl)}" alt="${escapeHtmlAttr(alt)}"${titleAttr} class="kc-md-image" loading="lazy" />`;
        }

        const labelText = `【图${displayNo}】`;
        const tooltipText = alt || `点击查看图${displayNo}`;
        const ariaLabel = alt ? `点击查看图${displayNo}：${alt}` : `点击查看图${displayNo}`;

        return `<button type="button" class="kc-cs-img-trigger" data-cs-img-index="${itemIndex}" title="${escapeHtmlAttr(tooltipText)}" aria-label="${escapeHtmlAttr(ariaLabel)}"><span class="kc-cs-img-trigger-icon" aria-hidden="true"></span><span class="kc-cs-img-trigger-label">${labelText}</span></button>`;
      }
    }
  });

  return instance;
}

/**
 * 将 Markdown 文本渲染为经过 XSS 净化的富文本 HTML，并返回提取出的合法图片列表。
 */
export function renderChatMarkdownWithImages(
  content: string,
  options: RenderChatMarkdownOptions = {}
): RenderChatMarkdownResult {
  if (!content) {
    return { html: '', images: [] };
  }

  const collapseImages = Boolean(options.collapseImages);
  const prepared = collapseImages ? neutralizeIncompleteMarkdownImages(content) : content;
  const images: ChatMarkdownImage[] = [];
  const instance = createMarkdownInstance(collapseImages, images);
  const rawHtml = instance.parse(prepared) as string;

  const html = DOMPurify.sanitize(rawHtml, {
    USE_PROFILES: { html: true },
    ADD_ATTR: ['target', 'rel', 'data-cs-img-index', 'aria-label', 'aria-hidden'],
    ...(collapseImages ? { FORBID_TAGS: ['img'] } : {})
  });

  return { html, images };
}

/**
 * 将 Markdown 文本渲染为经过 XSS 净化的富文本 HTML。
 * 默认保持标准 Markdown 图片行为，仅当显式传入 `{ collapseImages: true }` 时将图片折叠为【图N】。
 */
export function renderChatMarkdown(content: string, options: RenderChatMarkdownOptions = {}): string {
  return renderChatMarkdownWithImages(content, options).html;
}
