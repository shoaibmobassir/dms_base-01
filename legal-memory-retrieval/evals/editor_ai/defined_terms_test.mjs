// Cases for the Word editor's defined-terms check (frontend/src/genoffice/defined-terms.ts). Run from frontend/:
//   node ../evals/editor_ai/defined_terms_test.mjs
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'

const { createServer } = await import(pathToFileURL(createRequire(`${process.cwd()}/`).resolve('vite')).href)
const server = await createServer({ configFile: 'vite.config.ts', server: { middlewareMode: true }, appType: 'custom', logLevel: 'error' })
let failed = 0
const test = (name, fn) => {
  try {
    fn()
    console.log(`ok   ${name}`)
  } catch (err) {
    failed++
    console.log(`FAIL ${name}\n     ${err.message.split('\n').join('\n     ')}`)
  }
}

try {
  const { checkDefinedTerms, describeTermReport } = await server.ssrLoadModule('src/genoffice/defined-terms.ts')
  const kinds = (r, kind) => r.findings.filter((f) => f.kind === kind)

  const contract = [
    'SHARE PURCHASE AGREEMENT',
    'This agreement is made between Harlow Marine Ltd (the "Seller") and Orion Traders LLP (the “Buyer”).',
    '1. Definitions',
    '"Completion Date" means 30 June 2026.',
    '"Purchase Price" means INR 4,00,00,000.',
    '"Escrow Agent" means Varma & Co.',
    '2. The Buyer shall pay the Purchase Price on the Completion Date.',
    '3. The Seller shall deliver the shares. The purchase price is not subject to adjustment save under clause 7.',
    '4. The Disclosure Letter qualifies the warranties. The Disclosure Letter is final.',
    '5. "Completion Date" means 1 July 2026.',
  ]
  const r = checkDefinedTerms(contract)

  test('both definition forms are found, straight and curly quotes', () => {
    const terms = new Set(r.defined.map((d) => d.term))
    for (const t of ['Seller', 'Buyer', 'Completion Date', 'Purchase Price', 'Escrow Agent']) assert.ok(terms.has(t), t)
  })
  test('a term defined twice is reported with both blocks', () => {
    assert.deepEqual(kinds(r, 'defined_twice').map((f) => [f.term, f.blocks]), [['Completion Date', [3, 9]]])
  })
  test('a defined term never used is reported', () => {
    assert.deepEqual(kinds(r, 'unused').map((f) => f.term), ['Escrow Agent'])
  })
  test('a multi-word term in lower case is reported', () => {
    assert.deepEqual(kinds(r, 'lowercase_use').map((f) => [f.term, f.blocks]), [['Purchase Price', [7]]])
  })
  test('a capitalised term used twice but never defined is reported', () => {
    assert.ok(kinds(r, 'capitalised_not_defined').some((f) => f.term === 'Disclosure Letter'))
  })
  test('a reference to a clause that does not exist is reported', () => {
    assert.ok(r.referencesChecked)
    assert.deepEqual(kinds(r, 'missing_reference').map((f) => [f.term, f.blocks]), [['7', [7]]])
  })
  test('nothing is reported for a clean contract', () => {
    const clean = checkDefinedTerms([
      'Between Alpha Ltd (the "Supplier") and Beta Ltd (the "Customer").',
      '1. "Services" means the services in the Schedule.',
      '2. The Supplier shall provide the Services to the Customer.',
      '3. The Customer shall pay for the Services within 30 days, as set out in clause 2.',
    ])
    assert.deepEqual(clean.findings, [])
  })
  test('months and courts are not taken for undefined terms', () => {
    const rr = checkDefinedTerms(['The hearing is in the High Court in March.', 'The High Court sits each March.'])
    assert.deepEqual(kinds(rr, 'capitalised_not_defined'), [])
  })
  test('automatic numbering: references are not checked, and the report says so', () => {
    const rr = checkDefinedTerms(['Definitions', 'The parties agree as set out in clause 9.'])
    assert.equal(rr.referencesChecked, false)
    assert.match(describeTermReport(rr), /not checked/)
  })
  test('the description names the kind and the blocks', () => {
    assert.match(describeTermReport(r), /\[defined_twice\] "Completion Date" is defined 2 times\. Blocks: 3, 9\./)
  })
} finally {
  await server.close()
}
process.exitCode = failed ? 1 : 0
