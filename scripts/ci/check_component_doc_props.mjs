#!/usr/bin/env node
// TS Compiler API Markdown JSX prop/export/segment checker (#1099). Exits 4 if `typescript` absent.
import fs from "node:fs"; import path from "node:path"; import { createRequire } from "node:module"; import { fileURLToPath } from "node:url";
const req = createRequire(import.meta.url);
const loadTs = (b) => { for (const d of [b, process.cwd(), path.dirname(fileURLToPath(import.meta.url))]) { if (!d) continue; try { return req(req.resolve("typescript", { paths: [d] })); } catch {} } return null; };
const av = process.argv.slice(2), docs = []; let entry = "";
for (let i = 0; i < av.length; i++) { if (av[i] === "--entry") entry = av[++i] || ""; else if (av[i] === "--doc") docs.push(av[++i]); else if (!av[i].startsWith("--")) docs.push(av[i]); }
if (!entry || !docs.length) { console.log(JSON.stringify({ status: "error", error: "usage: --entry <index.ts> <doc.md...>" })); process.exit(2); }
const ep = path.resolve(entry), ts = loadTs(path.dirname(ep));
if (!ts) { console.log(JSON.stringify({ status: "skipped", reason: "typescript not installed" })); process.exit(4); }
const prog = ts.createProgram([ep], { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.ReactJSX, noEmit: true, skipLibCheck: true });
const sf0 = prog.getSourceFile(ep); if (!sf0) throw new Error(`missing entry: ${ep}`);
const tc = prog.getTypeChecker(), comps = new Map(), sym = tc.getSymbolAtLocation(sf0);
for (const ex of sym ? tc.getExportsOfModule(sym) : []) {
  const n = ex.getName(); if (!/^[A-Z]/.test(n)) continue;
  const ty = tc.getTypeOfSymbolAtLocation(ex, ex.valueDeclaration || sf0), sigs = ty.getCallSignatures();
  const pt = sigs.length && sigs[0].parameters.length ? tc.getTypeOfSymbolAtLocation(sigs[0].parameters[0], sigs[0].declaration || sf0) : ty.aliasTypeArguments?.[0];
  const reqs = new Set(), opts = new Set();
  for (const p of pt ? pt.getProperties() : []) ((p.flags & ts.SymbolFlags.Optional) ? opts : reqs).add(p.getName());
  comps.set(n, { reqs, opts });
}
const errs = [], builtin = new Set(["key", "ref", "children"]), fre = /```(?:tsx|jsx)\r?\n([\s\S]*?)```/g;
for (const doc of docs) {
  const txt = fs.readFileSync(doc, "utf8"); let m;
  while ((m = fre.exec(txt))) {
    const base = txt.slice(0, m.index).split(/\r?\n/).length + 1, sf = ts.createSourceFile("s.tsx", m[1], ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
    const visit = (n) => {
      if (ts.isVariableDeclaration(n) && n.name.getText(sf) === "SEGMENTS" && n.initializer && ts.isArrayLiteralExpression(n.initializer)) {
        let prev = null;
        for (const el of n.initializer.elements) {
          if (!ts.isObjectLiteralExpression(el)) continue; let fr = NaN, du = NaN;
          for (const p of el.properties) if (ts.isPropertyAssignment(p)) { const k = p.name.getText(sf).replace(/['"]/g, ""); if (k === "from") fr = Number(p.initializer.getText(sf)); if (k === "dur") du = Number(p.initializer.getText(sf)); }
          const ln = base + sf.getLineAndCharacterOfPosition(el.getStart(sf)).line;
          if (Number.isFinite(fr) && prev !== null && fr !== prev) errs.push({ file: doc, line: ln, component: "SEGMENTS", error: `non-contiguous: from=${fr}, want ${prev}` });
          if (Number.isFinite(fr) && Number.isFinite(du)) prev = fr + du;
        }
      } else if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
        const tag = n.tagName.getText(sf), ln = base + sf.getLineAndCharacterOfPosition(n.getStart(sf)).line;
        if (/^[A-Z]/.test(tag)) {
          const sp = comps.get(tag);
          if (!sp) errs.push({ file: doc, line: ln, component: tag, error: `unexported '${tag}'` });
          else {
            const seen = new Set(); let spread = false;
            for (const a of n.attributes.properties) {
              if (ts.isJsxSpreadAttribute(a)) { spread = true; continue; }
              const k = a.name.getText(sf); seen.add(k);
              if (!builtin.has(k) && !sp.reqs.has(k) && !sp.opts.has(k)) errs.push({ file: doc, line: ln, component: tag, prop: k, error: `unknown prop '${k}' on <${tag}>` });
            }
            if (!spread) for (const r of sp.reqs) if (!seen.has(r)) errs.push({ file: doc, line: ln, component: tag, prop: r, error: `missing required '${r}' on <${tag}>` });
          }
        }
      }
      ts.forEachChild(n, visit);
    };
    visit(sf);
  }
}
console.log(JSON.stringify({ status: errs.length ? "fail" : "pass", components: [...comps.keys()].sort(), errors: errs }));
process.exit(errs.length ? 1 : 0);
