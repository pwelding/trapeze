// Open PDFs with pdf.js in Node and fail on any pdf.js warning or error.
// Usage: node scripts/pdfjs-check.mjs <file-or-dir>...
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { getDocument, VerbosityLevel } from "pdfjs-dist/legacy/build/pdf.mjs";

const files = process.argv.slice(2).flatMap((p) =>
  statSync(p).isDirectory()
    ? readdirSync(p).filter((f) => f.endsWith(".pdf")).map((f) => join(p, f))
    : [p],
);
if (files.length === 0) {
  console.error("no PDF files given");
  process.exit(2);
}

const problems = [];
let current = "";
const capture = (orig) => (...args) => {
  const msg = args.join(" ");
  if (/warning|error/i.test(msg)) problems.push(`${current}: ${msg}`);
  else orig(...args);
};
console.log = capture(console.log.bind(console));
console.warn = capture(console.warn.bind(console));
console.error = capture(console.error.bind(console));

for (const file of files) {
  current = file;
  try {
    const data = new Uint8Array(readFileSync(file));
    const task = getDocument({
      data,
      verbosity: VerbosityLevel.WARNINGS,
      useSystemFonts: false,
      disableFontFace: true,
      isEvalSupported: false,
    });
    const doc = await task.promise;
    for (let i = 1; i <= doc.numPages; i++) {
      const page = await doc.getPage(i);
      await page.getOperatorList();
      await page.getTextContent();
    }
    process.stdout.write(`ok  ${file} (${doc.numPages} pages)\n`);
    await task.destroy();
  } catch (err) {
    problems.push(`${file}: ${err}`);
  }
}

if (problems.length) {
  process.stderr.write(problems.join("\n") + "\n");
  process.exit(1);
}
