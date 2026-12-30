/**
 * Remark AST plugin that resolves CommonMark CJK punctuation flanking limitations.
 *
 * Under strict CommonMark, markers like `译为**「忧郁的卷心菜」**，` fail left/right-flanking
 * checks because a CJK ideograph directly precedes `**` while full-width punctuation (`「`, `《`,
 * `（`, `“`) follows it. Running on parsed mdast phrasing containers guarantees fenced code blocks,
 * inline code spans, and link URLs are never altered.
 */

interface MdastNode {
  type: string;
  value?: string;
  children?: MdastNode[];
}

const PHRASING_PARENTS = new Set([
  "paragraph",
  "heading",
  "tableCell",
  "blockquote",
  "listItem",
  "emphasis",
  "strong",
  "delete",
  "link",
]);

const INLINE_TOKEN_RE =
  /\*\*\*(?!\s)((?:(?!\*\*\*)[^\n])*?[^\s*]|[^\s*])\*\*\*|\*\*(?!\s)((?:(?!\*\*)[^\n])*?[^\s*]|[^\s*])\*\*|~~(?!\s)((?:(?!~~)[^\n])*?[^\s~]|[^\s~])~~/g;

function splitTextNode(value: string): MdastNode[] | null {
  INLINE_TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  let lastIndex = 0;
  const out: MdastNode[] = [];

  while ((match = INLINE_TOKEN_RE.exec(value)) !== null) {
    if (match.index > lastIndex) {
      out.push({ type: "text", value: value.slice(lastIndex, match.index) });
    }
    if (match[1] !== undefined) {
      out.push({
        type: "strong",
        children: [{ type: "emphasis", children: [{ type: "text", value: match[1] }] }],
      });
    } else if (match[2] !== undefined) {
      out.push({
        type: "strong",
        children: [{ type: "text", value: match[2] }],
      });
    } else if (match[3] !== undefined) {
      out.push({
        type: "delete",
        children: [{ type: "text", value: match[3] }],
      });
    }
    lastIndex = match.index + match[0].length;
  }

  if (out.length === 0) return null;
  if (lastIndex < value.length) {
    out.push({ type: "text", value: value.slice(lastIndex) });
  }
  return out;
}

/**
 * Pair remaining cross-sibling `**` markers spanning inlineCode/emphasis/link nodes
 * (e.g. ``译为**「`sun` 并非 `Son`」**。``).
 */
function mergeCrossSiblingStrong(children: MdastNode[]): MdastNode[] {
  const result = [...children];
  let idx = 0;
  while (idx < result.length) {
    const openNode = result[idx];
    if (openNode.type !== "text" || !openNode.value) {
      idx++;
      continue;
    }
    const openPos = openNode.value.indexOf("**");
    if (openPos < 0) {
      idx++;
      continue;
    }
    // Opening `**` must not be followed by whitespace inside the same text node
    const afterOpen = openNode.value.slice(openPos + 2);
    if (afterOpen.length > 0 && /^\s/.test(afterOpen)) {
      idx++;
      continue;
    }

    // Search forward for closing `**` in a later text sibling
    let closeIdx = -1;
    let closePos = -1;
    for (let j = idx + 1; j < result.length; j++) {
      const cand = result[j];
      if (cand.type === "text" && cand.value) {
        const pos = cand.value.indexOf("**");
        if (pos >= 0) {
          const beforeClose = cand.value.slice(0, pos);
          if (beforeClose.length === 0 || !/\s$/.test(beforeClose)) {
            closeIdx = j;
            closePos = pos;
            break;
          }
        }
      }
    }

    if (closeIdx < 0) {
      idx++;
      continue;
    }

    const beforeOpen = openNode.value.slice(0, openPos);
    const closeNode = result[closeIdx];
    const closeVal = closeNode.value || "";
    const beforeClose = closeVal.slice(0, closePos);
    const afterClose = closeVal.slice(closePos + 2);

    const inner: MdastNode[] = [];
    if (afterOpen) inner.push({ type: "text", value: afterOpen });
    for (let k = idx + 1; k < closeIdx; k++) {
      inner.push(result[k]);
    }
    if (beforeClose) inner.push({ type: "text", value: beforeClose });

    const replacement: MdastNode[] = [];
    if (beforeOpen) replacement.push({ type: "text", value: beforeOpen });
    replacement.push({ type: "strong", children: inner });
    if (afterClose) replacement.push({ type: "text", value: afterClose });

    result.splice(idx, closeIdx - idx + 1, ...replacement);
    idx += beforeOpen ? 2 : 1;
  }
  return result;
}

function walkNode(node: MdastNode): void {
  if (!Array.isArray(node.children) || node.children.length === 0) return;

  if (PHRASING_PARENTS.has(node.type)) {
    const expanded: MdastNode[] = [];
    for (const child of node.children) {
      if (child.type === "text" && child.value && (child.value.includes("**") || child.value.includes("~~"))) {
        const pieces = splitTextNode(child.value);
        if (pieces) {
          expanded.push(...pieces);
          continue;
        }
      }
      expanded.push(child);
    }
    node.children = mergeCrossSiblingStrong(expanded);
  }

  for (const child of node.children) {
    if (child.type !== "code" && child.type !== "inlineCode") {
      walkNode(child);
    }
  }
}

export function remarkCjkEmphasis() {
  return (tree: MdastNode) => {
    walkNode(tree);
  };
}
