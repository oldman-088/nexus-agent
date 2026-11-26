#!/usr/bin/env node
// Checks the web app translations:
//  1. ar, en and fa have the same keys (plural keys need every CLDR form of that language);
//  2. no empty values;
//  3. the same {{variables}} appear in every language;
//  4. every static t("...") key used in apps/web/src exists;
//  5. no user-facing literal text in JSX (simple heuristic: letters between > and <).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = new URL("..", import.meta.url).pathname;
const SRC = join(ROOT, "apps/web/src");
const LOCALES = ["ar", "en", "fa"];
const PLURAL_FORMS = { ar: ["zero", "one", "two", "few", "many", "other"], en: ["one", "other"], fa: ["one", "other"] };
const PLURAL_RE = /_(zero|one|two|few|many|other)$/;

const errors = [];
const flat = (obj, prefix = "", out = {}) => {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object") flat(v, key, out);
    else out[key] = String(v);
  }
  return out;
};
const vars = (s) => [...s.matchAll(/\{\{\s*(\w+)\s*\}\}/g)].map((m) => m[1]).sort().join(",");

const data = Object.fromEntries(LOCALES.map((l) => [l, flat(JSON.parse(readFileSync(join(SRC, "i18n/locales", `${l}.json`), "utf8")))]));

// Base keys (plural suffix removed) per language.
const bases = Object.fromEntries(LOCALES.map((l) => [l, new Set(Object.keys(data[l]).map((k) => k.replace(PLURAL_RE, "")))]));
const allBases = new Set(LOCALES.flatMap((l) => [...bases[l]]));
const pluralBases = new Set(LOCALES.flatMap((l) => Object.keys(data[l]).filter((k) => PLURAL_RE.test(k)).map((k) => k.replace(PLURAL_RE, ""))));

for (const base of allBases) {
  for (const l of LOCALES) {
    if (pluralBases.has(base)) {
      for (const form of PLURAL_FORMS[l]) if (!(`${base}_${form}` in data[l])) errors.push(`${l}: missing plural form ${base}_${form}`);
    } else if (!(base in data[l])) errors.push(`${l}: missing key ${base}`);
  }
}
for (const l of LOCALES) {
  for (const [k, v] of Object.entries(data[l])) if (!v.trim()) errors.push(`${l}: empty value ${k}`);
}
// Variables: compare the "other" form (or the plain key) with English.
for (const base of allBases) {
  const key = pluralBases.has(base) ? `${base}_other` : base;
  const ref = data.en[key];
  if (ref === undefined) continue;
  for (const l of LOCALES) {
    if (pluralBases.has(base)) {
      for (const form of PLURAL_FORMS[l]) {
        const v = data[l][`${base}_${form}`];
        // Plural forms may drop {{count}} (e.g. Arabic "tab_one" = "تبويب واحد"); other variables must stay.
        if (v !== undefined && vars(v).replace(/count,?/, "") !== vars(ref).replace(/count,?/, ""))
          errors.push(`${l}: variables differ in ${base}_${form}`);
      }
    } else if (data[l][key] !== undefined && vars(data[l][key]) !== vars(ref)) errors.push(`${l}: variables differ in ${key}`);
  }
}

// Keys used in code.
const files = [];
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(ts|tsx)$/.test(name) && !/\.test\./.test(name)) files.push(p);
  }
};
walk(SRC);
for (const file of files) {
  const text = readFileSync(file, "utf8");
  for (const m of text.matchAll(/\bt\(\s*"([^"]+)"/g)) {
    if (!allBases.has(m[1])) errors.push(`${relative(ROOT, file)}: unknown key "${m[1]}"`);
  }
  // Dynamic keys `prefix.${x}`: the prefix must exist as a group.
  for (const m of text.matchAll(/\bt\(\s*`([\w.]+)\.\$\{/g)) {
    if (![...allBases].some((k) => k.startsWith(`${m[1]}.`))) errors.push(`${relative(ROOT, file)}: unknown key group "${m[1]}"`);
  }
  if (file.endsWith(".tsx")) {
    // JSX text directly inside an element. Code islands (<Ltr>, <code>, <bdi>, <pre>) may hold literal paths/commands.
    for (const m of text.matchAll(/<([A-Za-z][\w.]*)(?:\s[^<>]*?)?>([^<>{}=;()\n]*[A-Za-z؀-ۿ][^<>{}=;()\n]*)<\//g)) {
      const tag = m[1];
      const s = m[2].trim();
      if (["Ltr", "code", "bdi", "kbd", "pre"].includes(tag)) continue;
      if (s.length > 1) errors.push(`${relative(ROOT, file)}: literal UI text "${s.slice(0, 40)}" in <${tag}> (use t())`);
    }
  }
}

if (errors.length) {
  console.error(`i18n check failed (${errors.length}):\n  ${errors.join("\n  ")}`);
  process.exit(1);
}
console.info(`i18n OK: ${LOCALES.join(", ")} · ${allBases.size} keys · ${files.length} source files`);
