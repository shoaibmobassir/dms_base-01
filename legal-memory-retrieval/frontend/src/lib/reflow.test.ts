// Run: node --test src/lib/reflow.test.ts  (Node strips the types itself)
import { test } from "node:test";
import assert from "node:assert/strict";
import { joinChunks, parseDelimited, reflow, sheets, splitEmail } from "./reflow.ts";

const RESOLUTION = `     4.   Authorizes the Secretary-General to expand the size of UNMOT in
accordance with his recommendations;

     5.   Decides to extend the mandate of UNMOT until 15 May 1998;

     To use its best efforts to promote peace and national reconciliation and to
assist in the implementation of the General Agreement and, to this end, to

     (a) Provide good offices and expert advice as stipulated in the General
Agreement;

- 3 -`;

test("hard-wrapped lines become one paragraph each, numbered and lettered items keep their markers", () => {
  const out = reflow(RESOLUTION);
  assert.deepEqual(out.map((p) => p.kind), ["item", "item", "para", "item"]);
  assert.equal(out[0].marker, "4.");
  assert.equal(out[0].text, "Authorizes the Secretary-General to expand the size of UNMOT in accordance with his recommendations;");
  assert.equal(out[2].text, "To use its best efforts to promote peace and national reconciliation and to assist in the implementation of the General Agreement and, to this end, to");
  assert.equal(out[3].marker, "(a)");
});

test("page numbers are dropped and headings are recognised", () => {
  const out = reflow("ARTICLE 3\nTERMINATION\n\nEither party may end this\nAgreement on notice.\n\nPage 4 of 12\n\n3.2 Payment terms\nThe fee is pay-\nable monthly.");
  assert.deepEqual(out.map((p) => [p.kind, p.text]), [
    ["heading", "ARTICLE 3"],
    ["heading", "TERMINATION"],
    ["para", "Either party may end this Agreement on notice."],
    ["heading", "3.2 Payment terms"],
    ["para", "The fee is payable monthly."],
  ]);
});

test("overlapping chunks are joined without repeating the overlap", () => {
  const a = "The Tribunal finds that the respondent breached clause 7 by failing to give the notice required by";
  const b = "failing to give the notice required by the agreement within thirty days.";
  assert.equal(joinChunks([a, b]), "The Tribunal finds that the respondent breached clause 7 by failing to give the notice required by the agreement within thirty days.");
  assert.equal(joinChunks(["First part.", "Unrelated second part."]), "First part.\n\nUnrelated second part.");
});

test("an email's header lines are kept apart from the message", () => {
  const e = splitEmail("From: Priya Menon <p@x.int>\nTo: Helena Voss <h@x.int>\nSubject: Series B\n\nThread update.\n\nRegards,\nTeam");
  assert.deepEqual(e?.headers, [["From", "Priya Menon <p@x.int>"], ["To", "Helena Voss <h@x.int>"], ["Subject", "Series B"]]);
  assert.equal(reflow(e!.body).map((p) => p.text).join("|"), "Thread update.|Regards,\nTeam");
  assert.equal(splitEmail("Dear Sir,\nThank you."), null);
});

test("comma-separated text becomes rows, quoted cells keep their commas", () => {
  assert.deepEqual(parseDelimited('Holder,Shares,Notes\nFounders,2211592,"Subject to vesting, 4 years"\n'), [
    ["Holder", "Shares", "Notes"],
    ["Founders", "2211592", "Subject to vesting, 4 years"],
  ]);
});

test("a spreadsheet's sheets keep their names and rows", () => {
  const out = sheets("Schedule\nItem\tValue\n1\t2591000\nTerms\nKey\tValue\ncurrency\tUSD");
  assert.deepEqual(out, [
    { name: "Schedule", rows: [["Item", "Value"], ["1", "2591000"]] },
    { name: "Terms", rows: [["Key", "Value"], ["currency", "USD"]] },
  ]);
  assert.equal(sheets("A,B\n1,2")[0].name, undefined);
});
