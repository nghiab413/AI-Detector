#!/usr/bin/env node
/**
 * CI i18n integrity checker for Phase 2.1 (`vi` <-> `en`):
 * 1. Verifies exact namespace file symmetry between `locales/vi` and `locales/en`.
 * 2. Verifies key parity (normalizing CLDR plural suffixes `_zero/_one/_two/_few/_many/_other`).
 * 3. Verifies interpolation variable parity `{{var}}` between `vi` and `en`.
 * 4. Ensures no raw `<script>` tags or `javascript:` URLs appear in locale strings.
 */

import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const LOCALES_ROOT = path.resolve(__dirname, "../src/i18n/locales");
const VI_DIR = path.join(LOCALES_ROOT, "vi");
const EN_DIR = path.join(LOCALES_ROOT, "en");

const PLURAL_SUFFIX_RE = /_(zero|one|two|few|many|other)$/;
const INTERPOLATION_RE = /\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}/g;
const DANGEROUS_HTML_RE = /<\s*script\b|javascript:/i;

function flattenJson(obj, prefix = "") {
  /** @type {Map<string, string>} */
  const out = new Map();
  for (const [k, v] of Object.entries(obj)) {
    const keyPath = prefix ? `${prefix}.${k}` : k;
    if (v !== null && typeof v === "object" && !Array.isArray(v)) {
      for (const [ck, cv] of flattenJson(v, keyPath)) {
        out.set(ck, cv);
      }
    } else if (typeof v === "string") {
      out.set(keyPath, v);
    } else {
      throw new Error(`Locale key '${keyPath}' must map to string or nested object, got ${typeof v}`);
    }
  }
  return out;
}

function extractVars(text) {
  const vars = new Set();
  for (const match of text.matchAll(INTERPOLATION_RE)) {
    if (match[1]) vars.add(match[1]);
  }
  return [...vars].sort();
}

function canonicalPluralKey(flatKey) {
  return flatKey.replace(PLURAL_SUFFIX_RE, "");
}

function main() {
  const viFiles = readdirSync(VI_DIR).filter((f) => f.endsWith(".json")).sort();
  const enFiles = readdirSync(EN_DIR).filter((f) => f.endsWith(".json")).sort();

  const errors = [];

  for (const f of viFiles) {
    if (!enFiles.includes(f)) errors.push(`Missing English namespace file: locales/en/${f}`);
  }
  for (const f of enFiles) {
    if (!viFiles.includes(f)) errors.push(`Missing Vietnamese namespace file: locales/vi/${f}`);
  }

  let totalKeysChecked = 0;

  for (const file of viFiles) {
    if (!enFiles.includes(file)) continue;
    const ns = file.replace(/\.json$/, "");
    const viData = JSON.parse(readFileSync(path.join(VI_DIR, file), "utf8"));
    const enData = JSON.parse(readFileSync(path.join(EN_DIR, file), "utf8"));

    const viFlat = flattenJson(viData);
    const enFlat = flattenJson(enData);

    /** @type {Map<string, string[]>} */
    const viCanon = new Map();
    /** @type {Map<string, string[]>} */
    const enCanon = new Map();

    for (const [k, v] of viFlat) {
      if (DANGEROUS_HTML_RE.test(v)) {
        errors.push(`[${ns}] Unsafe script/javascript content in vi.${k}`);
      }
      const canon = canonicalPluralKey(k);
      viCanon.set(canon, [...(viCanon.get(canon) ?? []), v]);
    }
    for (const [k, v] of enFlat) {
      if (DANGEROUS_HTML_RE.test(v)) {
        errors.push(`[${ns}] Unsafe script/javascript content in en.${k}`);
      }
      const canon = canonicalPluralKey(k);
      enCanon.set(canon, [...(enCanon.get(canon) ?? []), v]);
    }

    for (const canon of viCanon.keys()) {
      if (!enCanon.has(canon)) {
        errors.push(`[${ns}] Key '${canon}' exists in vi but is missing in en`);
      }
    }
    for (const canon of enCanon.keys()) {
      if (!viCanon.has(canon)) {
        errors.push(`[${ns}] Key '${canon}' exists in en but is missing in vi`);
      }
    }

    for (const [canon, viVals] of viCanon.entries()) {
      const enVals = enCanon.get(canon);
      if (!enVals) continue;
      totalKeysChecked += 1;

      const viVars = [...new Set(viVals.flatMap((v) => extractVars(v)))].sort();
      const enVars = [...new Set(enVals.flatMap((v) => extractVars(v)))].sort();
      if (JSON.stringify(viVars) !== JSON.stringify(enVars)) {
        errors.push(
          `[${ns}] Interpolation mismatch on '${canon}': vi=[${viVars.join(",")}] vs en=[${enVars.join(",")}]`,
        );
      }

      if (enVals.length > 1) {
        const hasOne = enFlat.has(`${canon}_one`);
        const hasOther = enFlat.has(`${canon}_other`);
        if (!hasOne || !hasOther) {
          errors.push(`[${ns}] Pluralized English key '${canon}' must define both _one and _other`);
        }
      }
    }
  }

  if (errors.length > 0) {
    console.error(`[FAIL] i18n check found ${errors.length} issue(s):`);
    for (const err of errors) {
      console.error(`  - ${err}`);
    }
    process.exit(1);
  }

  console.log(
    `[OK] i18n parity check passed (${viFiles.length} namespaces, ${totalKeysChecked} canonical keys verified across vi & en).`,
  );
}

main();
