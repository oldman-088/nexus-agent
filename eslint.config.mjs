import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";
import nexus from "./tools/eslint-rules/index.mjs";

export default tseslint.config(
  {
    ignores: [
      "**/dist/**",
      "**/node_modules/**",
      "research/**",
      ".venv/**",
      "**/generated/**",
      "test-results/**",
      "playwright-report/**",
      "apps/desktop/out/**",
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    languageOptions: { ecmaVersion: 2023, sourceType: "module", globals: { ...globals.browser, ...globals.node } },
    rules: {
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      "no-console": ["error", { allow: ["warn", "error", "info"] }],
      "no-eval": "error",
      "no-new-func": "error",
      "no-implied-eval": "error",
    },
  },
  {
    files: ["apps/web/src/**/*.{ts,tsx}"],
    plugins: { "react-hooks": reactHooks, nexus },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "nexus/no-physical-direction": "error",
      "nexus/no-hardcoded-color": "error",
      "no-restricted-syntax": [
        "error",
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: "Render text, or sanitize with DOMPurify in lib/sanitize.ts." },
      ],
    },
  },
  {
    files: ["apps/web/src/features/agents/avatarColors.ts"],
    rules: { "nexus/no-hardcoded-color": "off" },
  },
  {
    // The one component allowed to inject HTML: it only receives output of lib/sanitize.ts (DOMPurify).
    files: ["apps/web/src/components/ui/Markdown.tsx"],
    rules: { "no-restricted-syntax": "off" },
  },
  {
    // The userscript panel lives in a shadow root on third-party pages: it keeps its own small
    // stylesheet (no tokens), but must still be direction-safe. The mock site is a test fixture.
    files: ["integrations/userscript/src/**/*.ts"],
    plugins: { nexus },
    rules: { "nexus/no-physical-direction": "error" },
  },
);
