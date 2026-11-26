// Local ESLint rules for NEXUS.
//  - no-physical-direction: the UI is bidirectional (ar/fa RTL, en LTR). Use logical utilities
//    (ms-/me-/ps-/pe-/start-/end-/text-start/border-s...) instead of left/right ones.
//  - no-hardcoded-color: components use design tokens only (bg-nx-*, text-nx-*), never raw colors
//    or Tailwind palette classes.

const PHYSICAL = [
  /(?:^|[\s:"'`])-?(?:ml|mr|pl|pr|left|right|rounded-l|rounded-r|rounded-tl|rounded-tr|rounded-bl|rounded-br|border-l|border-r|scroll-ml|scroll-mr|scroll-pl|scroll-pr)-[\w./[\]-]+/,
  /(?:^|[\s:"'`])(?:text-left|text-right|float-left|float-right|clear-left|clear-right|border-l|border-r|rounded-l|rounded-r)(?=$|[\s"'`])/,
];
const PHYSICAL_CSS = /\b(?:margin|padding|border)-(?:left|right)\b|(?:^|[\s;{])(?:left|right)\s*:|text-align\s*:\s*(?:left|right)/;
const PALETTE =
  /(?:^|[\s:"'`])(?:bg|text|border|ring|outline|fill|stroke|from|via|to|shadow|divide|placeholder|accent|caret|decoration)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|black|white)(?:-\d{2,3})?(?:\/\d+)?(?=$|[\s"'`])/;
const RAW_COLOR = /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|\boklch\(/;
const ARBITRARY_COLOR = /(?:bg|text|border|fill|stroke)-\[(?:#|rgb|hsl|oklch)/;

function stringsOf(node) {
  if (node.type === "Literal" && typeof node.value === "string") return [node.value];
  if (node.type === "TemplateLiteral") return node.quasis.map((q) => q.value.cooked ?? "");
  return [];
}

function makeRule(description, check) {
  return {
    meta: { type: "problem", docs: { description }, schema: [], messages: { bad: "{{msg}}" } },
    create(context) {
      const visit = (node) => {
        for (const text of stringsOf(node)) {
          const msg = check(text, node);
          if (msg) context.report({ node, messageId: "bad", data: { msg } });
        }
      };
      return { Literal: visit, TemplateLiteral: visit };
    },
  };
}

function isClassLike(node) {
  // className strings, cn(...) arguments and constant maps of classes; also style objects.
  let p = node.parent;
  for (let i = 0; i < 4 && p; i++, p = p.parent) {
    if (p.type === "JSXAttribute") return ["className", "style"].includes(p.name.name);
    if (p.type === "CallExpression" && p.callee.type === "Identifier" && p.callee.name === "cn") return true;
    if (p.type === "VariableDeclarator" || p.type === "Property") return true;
  }
  return false;
}

export default {
  rules: {
    "no-physical-direction": makeRule("Use logical (start/end) properties, not left/right", (text, node) => {
      if (!isClassLike(node)) return null;
      if (PHYSICAL.some((r) => r.test(text))) return `Physical direction class in "${text.slice(0, 60)}". Use ms-/me-/ps-/pe-/start-/end-/text-start/text-end.`;
      if (PHYSICAL_CSS.test(text)) return "Physical CSS direction. Use margin-inline-start/end, inset-inline-start/end, text-align: start/end.";
      return null;
    }),
    "no-hardcoded-color": makeRule("Use design tokens, not raw colors or palette classes", (text, node) => {
      if (!isClassLike(node)) return null;
      if (PALETTE.test(text)) return `Palette color class in "${text.slice(0, 60)}". Use a token class (bg-nx-*, text-nx-*).`;
      if (ARBITRARY_COLOR.test(text) || RAW_COLOR.test(text)) return "Raw color value. Add or use a --nx-* design token.";
      return null;
    }),
  },
};
