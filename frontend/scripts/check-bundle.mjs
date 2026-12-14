/**
 * CI security scanner ensuring the built frontend dist/ bundle contains ZERO
 * API keys, DEEPSEEK references, internal secrets, or private keys.
 */

import fs from "node:fs";
import path from "node:path";

const distDir = path.resolve(process.cwd(), "dist");

if (!fs.existsSync(distDir)) {
  console.error(`[FAIL] Built bundle directory not found: ${distDir}. Run 'npm run build' first.`);
  process.exit(1);
}

const FORBIDDEN_PATTERNS = [
  { name: "DEEPSEEK_API_KEY env name", regex: /DEEPSEEK_API_KEY/i },
  { name: "DeepSeek upstream hostname", regex: /api\.deepseek\.com/i },
  { name: "Generic DEEPSEEK identifier", regex: /\bDEEPSEEK\b/i },
  { name: "OpenAI/DeepSeek sk- key pattern", regex: /\bsk-[A-Za-z0-9_-]{16,}\b/ },
  { name: "JWT_SECRET env name", regex: /JWT_SECRET/i },
  { name: "POSTGRES_PASSWORD env name", regex: /POSTGRES_PASSWORD/i },
  { name: "REDIS_PASSWORD env name", regex: /REDIS_PASSWORD/i },
  { name: "RUSTFS_ROOT secret name", regex: /RUSTFS_ROOT/i },
  { name: "Private key PEM block", regex: /BEGIN [A-Z ]*PRIVATE KEY/ },
  { name: "Removed v1 manipulation_probability field", regex: /manipulation_probability/i },
  { name: "Forbidden Tailwind CDN URL", regex: /cdn\.tailwindcss\.com/i },
  { name: "Forbidden Google Fonts CDN URL", regex: /fonts\.googleapis\.com/i },
];

function walkFiles(dir) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...walkFiles(full));
    } else if (entry.isFile()) {
      files.push(full);
    }
  }
  return files;
}

const files = walkFiles(distDir);
const findings = [];

for (const file of files) {
  const content = fs.readFileSync(file, "utf8");
  for (const rule of FORBIDDEN_PATTERNS) {
    const match = content.match(rule.regex);
    if (match) {
      findings.push({
        file: path.relative(distDir, file),
        rule: rule.name,
        snippet: match[0].slice(0, 40),
      });
    }
  }
}

if (findings.length > 0) {
  console.error("[FAIL] Forbidden secret/key patterns detected in frontend dist/ bundle:");
  for (const f of findings) {
    console.error(`  - ${f.file}: ${f.rule} ("${f.snippet}")`);
  }
  process.exit(1);
}

console.log(`[OK] Scanned ${files.length} bundle files in dist/ — zero secrets or API keys found.`);
