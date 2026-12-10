// Render a JSON document spec to .docx.  node render.js spec.json out.docx "Footer text"
const fs = require("fs");
const D = require("docx");
const { Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType, BorderStyle, ImageRun, AlignmentType,
  HeadingLevel, Footer, PageNumber, PageOrientation, LevelFormat, TableLayoutType, HeightRule } = D;

const [, , specPath, outPath, footText] = process.argv;
const spec = JSON.parse(fs.readFileSync(specPath, "utf8"));
const NAVY = "0F4A96", MUTED = "555555", RULE = "C9D3DE", SOFT = "EEF3F9", WARN = "FFF4E5", WARNLINE = "D97706";
const M = 1080, PW = 11906, PH = 16838;
const FONT = "Calibri", MONO = "Consolas";

function tr(r, size, extra = {}) {
  if (r.br) return new TextRun({ break: 1 });
  return new TextRun({ text: r.t, bold: !!r.b || extra.bold, italics: !!r.i, font: r.mono ? MONO : FONT, size: r.mono ? Math.max(size - 3, 14) : size,
    color: r.color || extra.color });
}
const para = (runs, o = {}) => new Paragraph({ children: runs.map(r => tr(r, o.size || 22, o)), spacing: { after: o.after ?? 100, before: o.before ?? 0, line: o.line },
  heading: o.heading, keepNext: o.keepNext, alignment: o.align, numbering: o.numbering });

function pngSize(p) { const b = fs.readFileSync(p); return [b.readUInt32BE(16), b.readUInt32BE(20)]; }

const cellBorder = { top: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" }, left: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" }, right: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" },
  bottom: { style: BorderStyle.SINGLE, size: 4, color: RULE } };
const headBorder = { ...cellBorder, bottom: { style: BorderStyle.SINGLE, size: 10, color: NAVY } };

function table(item, tw) {
  const widths = item.widths.map(w => Math.floor(w * tw));
  const sum = widths.reduce((a, b) => a + b, 0);
  widths[widths.length - 1] += tw - sum;
  const size = item.small ? 15 : 18;
  return new Table({
    width: { size: tw, type: WidthType.DXA }, columnWidths: widths, layout: TableLayoutType.FIXED,
    rows: item.rows.map((row, i) => new TableRow({ tableHeader: i === 0, cantSplit: true,
      children: row.map((c, j) => new TableCell({ width: { size: widths[j], type: WidthType.DXA }, borders: i === 0 ? headBorder : cellBorder,
        margins: { top: 30, bottom: 40, left: 60, right: 80 },
        children: [new Paragraph({ spacing: { after: 0 }, children: c.map(r => tr(r, size, i === 0 ? { color: NAVY, bold: true } : {})) })] })) })),
  });
}

function placeholder(s, tw) {
  const lw = Math.floor(tw * 0.24), rw = tw - lw;
  const box = { top: { style: BorderStyle.SINGLE, size: 6, color: WARNLINE }, bottom: { style: BorderStyle.SINGLE, size: 6, color: WARNLINE },
    left: { style: BorderStyle.SINGLE, size: 6, color: WARNLINE }, right: { style: BorderStyle.SINGLE, size: 6, color: WARNLINE } };
  const fields = [["1. Screenshot number", s.n], ["2. Title", s.title], ["3. What it proves", s.shows + " (" + s.task + ")"], ["4. Application / window", s.where],
    ["5. Exact command", s.cmd], ["6. Exact input", s.inp], ["7. Expected output", s.exp], ["8. Part of the screen", s.portion], ["9. Where to paste", s.paste], ["10. Suggested caption", s.caption]];
  const cell = (w, kids, o = {}) => new TableCell({ width: { size: w, type: WidthType.DXA }, borders: box, columnSpan: o.span, shading: o.fill ? { type: ShadingType.CLEAR, color: "auto", fill: o.fill } : undefined,
    margins: { top: 30, bottom: 30, left: 80, right: 80 }, verticalAlign: o.va, children: kids });
  const small = (t, o = {}) => new Paragraph({ spacing: { after: 0 }, keepNext: true, keepLines: true, alignment: o.align, children: [new TextRun({ text: t, font: o.mono ? MONO : FONT, size: o.size || 17, bold: o.bold, color: o.color })] });
  const rows = [new TableRow({ cantSplit: true, children: [cell(tw, [small(`${s.n}  ${s.title}   [SCREENSHOT PENDING – paste a real screenshot]`, { bold: true, size: 19, color: "7A3E00" })], { span: 2, fill: WARN })] })];
  for (const [k, v] of fields) rows.push(new TableRow({ cantSplit: true, children: [cell(lw, [small(k, { bold: true })], { fill: "FAFAFA" }), cell(rw, [small(v, { mono: k.startsWith("5.") })])] }));
  rows.push(new TableRow({ cantSplit: true, height: { value: 2300, rule: HeightRule.ATLEAST }, children: [cell(tw, [small("Paste screenshot " + s.n + " here (delete this line).", { align: AlignmentType.CENTER, color: "999999", size: 20 })], { span: 2, va: D.VerticalAlign.CENTER })] }));
  return [new Paragraph({ spacing: { before: 120, after: 0 }, keepNext: true, children: [] }), new Table({ width: { size: tw, type: WidthType.DXA }, columnWidths: [lw, rw], layout: TableLayoutType.FIXED, rows }),
    new Paragraph({ spacing: { before: 40, after: 160 }, children: [new TextRun({ text: `Figure ${s.n}. ${s.caption}`, font: FONT, size: 18, color: MUTED, italics: true })] })];
}

function render(items, tw) {
  const out = [];
  for (const it of items) {
    switch (it.type) {
      case "title": out.push(para(it.runs, { size: 38, bold: true, color: NAVY, after: 60, heading: HeadingLevel.TITLE })); break;
      case "subtitle": out.push(para(it.runs, { size: 20, color: MUTED, after: 120 })); break;
      case "h1": out.push(para(it.runs, { heading: HeadingLevel.HEADING_1, keepNext: true })); break;
      case "h2": out.push(para(it.runs, { heading: HeadingLevel.HEADING_2, keepNext: true })); break;
      case "h3": out.push(para(it.runs, { heading: HeadingLevel.HEADING_3, keepNext: true })); break;
      case "p": out.push(para(it.runs, { after: 100, line: 252 })); break;
      case "bullet": out.push(para(it.runs, { after: 40, numbering: { reference: "bul", level: 0 } })); break;
      case "num": out.push(para(it.runs, { after: 40, numbering: { reference: it.ref || "num", level: 0 } })); break;
      case "cap": out.push(para(it.runs, { size: 18, color: MUTED, after: it.figure ? 140 : 50, before: it.figure ? 40 : 80, keepNext: !it.figure })); break;
      case "ref": out.push(para(it.runs, { size: 19, after: 40 })); break;
      case "table": out.push(table(it, tw), new Paragraph({ spacing: { after: 100 }, children: [] })); break;
      case "fig": {
        const [w, h] = pngSize(it.path); const wp = Math.round(it.width * tw / 1440 * 96);
        out.push(new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 60, after: 0 }, children: [new ImageRun({ type: "png", data: fs.readFileSync(it.path), transformation: { width: wp, height: Math.round(wp * h / w) } })] }));
        break; }
      case "code": for (const [i, l] of it.lines.entries()) out.push(new Paragraph({ shading: { type: ShadingType.CLEAR, color: "auto", fill: SOFT }, spacing: { after: 0, line: 220 }, keepLines: true,
        keepNext: i < it.lines.length - 1 && it.lines.length < 40, children: [new TextRun({ text: l || " ", font: MONO, size: it.size || 13 })] }));
        out.push(new Paragraph({ spacing: { after: 120 }, children: [] })); break;
      case "pagebreak": out.push(new Paragraph({ pageBreakBefore: true, spacing: { after: 0 }, children: [] })); break;
      case "placeholder": out.push(...placeholder(it.shot, tw)); break;
      case "mainend": out.push(new Paragraph({ spacing: { after: 0 }, children: [new TextRun({ text: "End of main part.", font: FONT, size: 16, color: "FFFFFF" })] })); break;
    }
  }
  return out;
}

// split into sections at landscape / portrait markers
const groups = [{ land: false, items: [] }];
for (const it of spec) {
  if (it.type === "landscape" || it.type === "portrait") groups.push({ land: it.type === "landscape", items: [] });
  else groups[groups.length - 1].items.push(it);
}
const footer = new Footer({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [new TextRun({ text: (footText || "") + "    Page ", font: FONT, size: 17, color: MUTED }),
  new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 17, color: MUTED })] })] });
const doc = new Document({
  creator: "Group 139", title: footText || "ServiceMate",
  styles: { default: { document: { run: { font: FONT, size: 22 } } },
    paragraphStyles: [
      { id: "Title", name: "Title", basedOn: "Normal", run: { font: FONT, size: 38, bold: true, color: NAVY }, paragraph: { spacing: { before: 0, after: 60 }, keepNext: true } },
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 29, bold: true, color: NAVY }, paragraph: { spacing: { before: 200, after: 80 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 23, bold: true, color: "191919" }, paragraph: { spacing: { before: 120, after: 50 }, keepNext: true, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 22, bold: true, color: NAVY }, paragraph: { spacing: { before: 100, after: 40 }, keepNext: true, outlineLevel: 2 } }] },
  numbering: { config: [
    { reference: "bul", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 500, hanging: 260 } } } }] },
    ...Array.from({ length: 20 }, (_, i) => ({ reference: i ? "num" + i : "num", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 500, hanging: 320 } } } }] }))] },
  sections: groups.filter(g => g.items.length).map(g => ({
    properties: { page: { size: { width: PW, height: PH, orientation: g.land ? PageOrientation.LANDSCAPE : PageOrientation.PORTRAIT }, margin: { top: 1000, bottom: 1000, left: M, right: M } } },
    footers: { default: footer },
    children: render(g.items, (g.land ? PH : PW) - 2 * M),
  })),
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync(outPath, b); console.log("wrote", outPath); });
