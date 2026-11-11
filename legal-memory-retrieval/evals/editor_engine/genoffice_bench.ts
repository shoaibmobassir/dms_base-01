// GenOffice docx-engine twin of evals/editor_engine/bench.mjs (Folio): open, round-trip save, and tracked edits
// (one paragraph, one table cell) by "Bench Editor"; output layout matches so validate.py judges both alike.
import fs from 'node:fs'
import path from 'node:path'
import { parseDocx, saveDocx, type SaveBlock } from '../src/index'
import { generateTableModelXml } from '../src/generate'

const [IN, OUT] = process.argv.slice(2)
const AUTHOR = 'Bench Editor'
let nextId = 90000
const rev = () => ({ author: AUTHOR, date: new Date().toISOString().replace(/\.\d+Z$/, 'Z'), id: String(nextId++) })
const words = (t: string) => t.split(/\s+/).filter((w) => /^[A-Za-z]{4,}$/.test(w))
const textOf = (runs: any[]) => (runs || []).map((r) => r.text || '').join('')

/** Split the run holding the first whole occurrence of `w` into before / deleted w / inserted wEDITED / after. */
function trackReplace(runs: any[], w: string): any[] | null {
  for (let i = 0; i < runs.length; i++) {
    const r = runs[i]
    if (r.ins || r.del || typeof r.text !== 'string') continue
    const m = new RegExp(`(^|[^A-Za-z])${w}(?![A-Za-z])`).exec(r.text)
    if (!m) continue
    const at = m.index + m[1].length
    const pieces = []
    if (at > 0) pieces.push({ ...r, text: r.text.slice(0, at) })
    pieces.push({ ...r, text: w, del: rev() })
    pieces.push({ ...r, text: `${w}EDITED`, ins: rev() })
    if (at + w.length < r.text.length) pieces.push({ ...r, text: r.text.slice(at + w.length) })
    return [...runs.slice(0, i), ...pieces, ...runs.slice(i + 1)]
  }
  return null
}

const results: any[] = []
for (const f of fs.readdirSync(IN).filter((x) => x.endsWith('.docx')).sort()) {
  const bytes = fs.readFileSync(path.join(IN, f))
  const row: any = { file: f }
  try {
    let t = performance.now()
    const parsed: any = await parseDocx(bytes)
    row.open_ms = Math.round(performance.now() - t)
    const visible = parsed.blocks.filter((b: any) => !b.hidden)
    row.blocks = visible.length
    const kinds: Record<string, number> = {}
    for (const b of visible) kinds[b.type] = (kinds[b.type] || 0) + 1
    row.kinds = kinds
    // round trip, no edits
    t = performance.now()
    const rt = await saveDocx(parsed, visible.map((b: any) => ({ kind: 'original', docxIndex: b.docxIndex }) as SaveBlock))
    row.roundtrip_save_ms = Math.round(performance.now() - t)
    fs.writeFileSync(path.join(OUT, f.replace('.docx', '.roundtrip.docx')), Buffer.from(rt))
    // tracked edits
    const parsed2: any = await parseDocx(bytes)
    const vis2 = parsed2.blocks.filter((b: any) => !b.hidden)
    const edits: any[] = []
    const replaced = new Map<number, any>()
    const para = vis2.find((b: any) => b.type === 'paragraph' && words(textOf(b.runs)).length >= 6)
    if (para) {
      const w = words(textOf(para.runs))[0]
      const runs = trackReplace(para.runs, w)
      if (runs) {
        const { originalXml, ...rest } = para
        replaced.set(para.docxIndex, { ...rest, runs })
        edits.push({ label: 'paragraph', find: w, block_text: textOf(para.runs).slice(0, 120) })
      }
    }
    const table = vis2.find((b: any) => b.type === 'table' && b.table?.rows?.some((r: any[]) => r.some((c: any) => words((c.paras || []).join(' ')).length)))
    if (table) {
      const model = structuredClone(table.table)
      outer: for (const r of model.rows) for (const c of r) {
        const w = words((c.paras || []).join(' '))[0]
        if (!w || !c.richParas?.length) continue
        for (const p of c.richParas) {
          const runs = trackReplace(p.runs, w)
          if (runs) {
            p.runs = runs
            // tables are saved as XML built from the edited model (the path GenOffice's editor uses)
            replaced.set(table.docxIndex, { xml: generateTableModelXml(model, table.originalXml) })
            edits.push({ label: 'table_cell', find: w, block_text: (c.paras || []).join(' ').slice(0, 120) })
            break outer
          }
        }
      }
    }
    row.edits = edits
    t = performance.now()
    const blocks: SaveBlock[] = vis2.map((b: any) =>
      replaced.has(b.docxIndex)
        ? (replaced.get(b.docxIndex).xml
            ? ({ kind: 'xml', xml: replaced.get(b.docxIndex).xml, docxIndex: b.docxIndex } as SaveBlock)
            : ({ kind: 'generated', block: replaced.get(b.docxIndex), docxIndex: b.docxIndex } as SaveBlock))
        : ({ kind: 'original', docxIndex: b.docxIndex } as SaveBlock))
    const saved = await saveDocx(parsed2, blocks)
    row.edit_save_ms = Math.round(performance.now() - t)
    fs.writeFileSync(path.join(OUT, f.replace('.docx', '.edited.docx')), Buffer.from(saved))
  } catch (e: any) {
    row.error = String(e?.message || e).slice(0, 300)
  }
  results.push(row)
  console.log(JSON.stringify(row))
}
fs.writeFileSync(path.join(OUT, 'folio.json'), JSON.stringify(results, null, 2)) // the name validate.py reads
