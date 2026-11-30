import { createHighlighterCore, type HighlighterCore, type ThemedToken, type ThemeRegistration } from "shiki/core";
import { createJavaScriptRegexEngine } from "shiki/engine/javascript";

// A quiet code theme in the map's palette: greys and parchment, amber only for function names.
const fogTheme: ThemeRegistration = {
  name: "fog",
  type: "dark",
  colors: { "editor.background": "#0E1116", "editor.foreground": "#C9CED6" },
  tokenColors: [
    { scope: ["comment", "punctuation.definition.comment", "string.quoted.docstring"], settings: { foreground: "#7D8798", fontStyle: "italic" } },
    { scope: ["keyword", "storage", "storage.type", "keyword.control", "keyword.operator.logical", "constant.language"], settings: { foreground: "#8A97A8" } },
    { scope: ["string", "constant.character.escape"], settings: { foreground: "#D8CBA8" } },
    { scope: ["constant.numeric"], settings: { foreground: "#D8CBA8" } },
    { scope: ["entity.name.function", "meta.function-call.generic", "support.function"], settings: { foreground: "#F2B84B" } },
    { scope: ["entity.name.type", "entity.name.class", "support.type", "support.class"], settings: { foreground: "#E7E2D8" } },
    { scope: ["variable.parameter", "variable.parameter.function.language.special.self"], settings: { foreground: "#BFB49C" } },
    { scope: ["meta.function.decorator", "entity.name.function.decorator", "punctuation.definition.decorator"], settings: { foreground: "#8A97A8" } },
  ],
};

let highlighter: Promise<HighlighterCore> | null = null;

function get(): Promise<HighlighterCore> {
  highlighter ??= createHighlighterCore({
    themes: [fogTheme],
    langs: [import("@shikijs/langs/python")],
    engine: createJavaScriptRegexEngine(),
  });
  return highlighter;
}

export async function tokenize(code: string): Promise<ThemedToken[][]> {
  const h = await get();
  return h.codeToTokensBase(code, { lang: "python", theme: "fog" });
}
