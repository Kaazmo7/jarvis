import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import MessageContent from "./MessageContent";

describe("MessageContent", () => {
  it("renders GFM structure and fenced code controls", () => {
    const html = renderToStaticMarkup(
      <MessageContent
        text={"# Result\n\n- [x] done\n\n| A | B |\n| - | - |\n| 1 | 2 |\n\n```ts\nconst answer = 42;\n```"}
      />
    );

    expect(html).toContain("<h1>Result</h1>");
    expect(html).toContain("<table");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain("ts");
    expect(html).toContain("Copy code");
    expect(html).toContain("const answer = 42;");
  });

  it("does not render raw HTML", () => {
    const html = renderToStaticMarkup(
      <MessageContent text={'Before <script>alert("x")</script> after'} />
    );

    expect(html).not.toContain("<script");
    expect(html).toContain("alert(&quot;x&quot;)");
    expect(html).toContain("Before");
    expect(html).toContain("after");
  });
});
