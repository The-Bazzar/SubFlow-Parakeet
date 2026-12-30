import { describe, expect, it } from "vitest";
import { remarkCjkEmphasis } from "../remarkCjkEmphasis";

interface Node {
  type: string;
  value?: string;
  children?: Node[];
}

function runPlugin(children: Node[]): Node[] {
  const tree: Node = {
    type: "root",
    children: [{ type: "paragraph", children }],
  };
  remarkCjkEmphasis()(tree);
  return tree.children![0].children!;
}

describe("remarkCjkEmphasis", () => {
  it("parses CJK bold adjacent to full-width quotes and punctuation", () => {
    const out = runPlugin([{ type: "text", value: "两处统一译为**「忧郁的卷心菜」**，保留拟人冷幽默。" }]);
    expect(out).toEqual([
      { type: "text", value: "两处统一译为" },
      { type: "strong", children: [{ type: "text", value: "「忧郁的卷心菜」" }] },
      { type: "text", value: "，保留拟人冷幽默。" },
    ]);
  });

  it("handles nested quotes and multiple bold spans in one line", () => {
    const out = runPlugin([
      {
        type: "text",
        value: "译为**「『你真刻薄』念起来不如『格林奇』顺口」**，再译为**「啃2号木铅笔」**。",
      },
    ]);
    const strongs = out.filter((n) => n.type === "strong");
    expect(strongs).toHaveLength(2);
    expect(strongs[0].children?.[0].value).toBe("「『你真刻薄』念起来不如『格林奇』顺口」");
    expect(strongs[1].children?.[0].value).toBe("「啃2号木铅笔」");
  });

  it("handles cross-sibling bold spans containing inlineCode without altering code spans", () => {
    const out = runPlugin([
      { type: "text", value: "须忠实译出**「" },
      { type: "inlineCode", value: "sun" },
      { type: "text", value: " 并非 " },
      { type: "inlineCode", value: "Son" },
      { type: "text", value: "」**。" },
    ]);
    expect(out).toHaveLength(3);
    expect(out[0]).toEqual({ type: "text", value: "须忠实译出" });
    expect(out[1].type).toBe("strong");
    expect(out[1].children?.some((c) => c.type === "inlineCode" && c.value === "sun")).toBe(true);
    expect(out[2]).toEqual({ type: "text", value: "。" });
  });

  it("leaves inlineCode and fenced code untouched and supports strikethrough & bold-italic", () => {
    const tree: Node = {
      type: "root",
      children: [
        { type: "code", value: "译为**「代码块内不转换」**" },
        {
          type: "paragraph",
          children: [
            { type: "inlineCode", value: "**「行内代码不转换」**" },
            { type: "text", value: "与~~「删除线」~~以及***「粗斜体」***。" },
          ],
        },
      ],
    };
    remarkCjkEmphasis()(tree);
    expect(tree.children![0].value).toBe("译为**「代码块内不转换」**");
    const pChildren = tree.children![1].children!;
    expect(pChildren[0]).toEqual({ type: "inlineCode", value: "**「行内代码不转换」**" });
    expect(pChildren.some((c) => c.type === "delete")).toBe(true);
    expect(pChildren.some((c) => c.type === "strong" && c.children?.[0].type === "emphasis")).toBe(true);
  });
});
