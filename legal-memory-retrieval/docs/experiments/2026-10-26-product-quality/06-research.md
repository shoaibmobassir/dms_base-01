# External research and sources

Checked 26 October 2026. Sources below are primary project/vendor materials. Research findings are distinct from local experimental measurements. No plugin was installed and no external service received local demo documents.

## Google Elephant–Goldfish Model

The supplied repository is a specification/review method packaged as agent skills and a plugin. It uses context-rich drafting followed by isolated reviewers to challenge comprehension, design and implementation readiness. Its documented lifecycle includes brainstorming, drafting, review, resolution and drift checks. It is not a document renderer, an authorization engine, a legal dataset or evidence that a product works. The project is Apache-2.0 and states it is not an officially supported Google product. [Repository and README](https://github.com/google/elephant-goldfish-model), [architecture](https://raw.githubusercontent.com/google/elephant-goldfish-model/main/docs/designs/architecture.md), [license](https://raw.githubusercontent.com/google/elephant-goldfish-model/main/LICENSE).

Useful adaptation for Precentis: make claims falsifiable, separate current evidence from proposed requirements, identify ambiguities before implementation, tie acceptance criteria to actual interfaces, and verify implementation drift against an approved specification. Keep issue IDs, experiment IDs, immutable source baselines and explicit open decisions in the Markdown package. A future independent reviewer can challenge it without relying on conversation history. No Goldfish swarm was run, so no independent multi-agent-review claim is made. [Method description](https://raw.githubusercontent.com/google/elephant-goldfish-model/main/README.md).

## Legal workspace interaction patterns

Clio's official creation guide organizes core matter information around client, practice/type and responsibility, with optional templates/custom fields and an explicit conflict-check path. Its role documentation makes creation and editing capabilities configurable rather than assuming title equals access. These support a progressive matter form and a separate capability model. They do not prove that Precentis should copy Clio's feature set or screen layout. [Create Matters](https://help.clio.com/hc/en-us/articles/9285959663131-Create-Matters), [Custom role permissions](https://help.clio.com/hc/en-us/articles/40062980685467-Overview-of-Custom-Role-Permissions).

Clio also distinguishes preview/read from editing and presents document details alongside the reading experience. Retain that separation in Precentis, particularly when faithful page preview and extracted text differ. [Preview and Review Documents](https://help.clio.com/hc/en-us/articles/55223630859419-Preview-and-Review-Documents).

The repository's existing product decisions and acceptance plans already reference iManage and NetDocuments. Attempts to open specific public help pages for these products were inaccessible during this research; no detailed new claims about those pages are used here. Existing local notes are product context, not independently verified vendor documentation.

## Harvey resources: authenticity and reuse

A legitimate public Harvey resource **does exist**: the official Harvey announcement links its Legal Agent Benchmark, and the `harveyai/harvey-labs` repository describes tasks, associated documents, rubrics and an execution/evaluation harness. Its repository LICENSE is MIT. That is a benchmark for legal work, not a complete licensed fictional law-firm seed ready for Precentis. Use selected task patterns only after checking the particular task/source-document provenance and any additional terms. No Harvey materials were copied into the local demo or used to claim benchmark scores. [Official announcement](https://www.harvey.ai/blog/introducing-harveys-legal-agent-benchmark), [official repository](https://github.com/harveyai/harvey-labs), [README](https://raw.githubusercontent.com/harveyai/harvey-labs/main/README.md), [license](https://raw.githubusercontent.com/harveyai/harvey-labs/main/LICENSE).

CUAD is another useful public evaluation source: The Atticus Project identifies 510 commercial contracts, annotations for 41 clause types, and a CC BY 4.0 dataset license. It is suitable for a separately attributed evaluation slice, not for disguising real public-company contracts as invented client work. Review individual-source/provenance requirements before redistribution. Prefer purpose-written fictional work product for the actual firm story. [CUAD dataset page](https://www.atticusprojectai.org/cuad/), [repository](https://github.com/The-Atticus-Project/cuad).

## Read-only rendering approaches

This is a selection framework, not an unperformed product bake-off. Only the incumbent conversion was exercised locally on eight DOCX files.

| Approach | Fidelity / operation | License and cost evidence | Recommendation |
|---|---|---|---|
| Existing Gotenberg/LibreOffice conversion + PDF.js | Converts original Office files to a paginated PDF; source fonts, version and format complexity still affect output; cache by source hash | Gotenberg MIT; PDF.js Apache-2.0; LibreOffice has its own licenses and bundled components. Compute/operations cost was not measured. | Keep as incumbent and validate against authoring-exported references |
| Browser docx-preview / docxjs | Converts DOCX to HTML; project documents HTML limitations and options for page breaks, headers, footers and notes | Apache-2.0 repository license; no usage-fee comparison performed | Possible explicitly labeled reading copy; do not assume Word-equivalent pagination |
| Licensed commercial / hosted converter | Potential format or support benefits, but no candidate was benchmarked in this run | No verified quote or local cost/fidelity result | Consider only after a measured incumbent gap and approved region/data terms |
| Native PDF preview | Preserve original PDF bytes, render pages through the viewer; extraction remains a separate representation | Existing PDF.js path; security still requires access checks and bounded rendering | Preferred original-document path for PDF; independently test scanned/complex PDFs |

Gotenberg provides document-to-PDF conversion; its MIT license does not replace licenses of engines or other bundled software. PDF.js has its own Apache-2.0 license. [Gotenberg project](https://github.com/gotenberg/gotenberg), [Gotenberg license](https://raw.githubusercontent.com/gotenberg/gotenberg/main/LICENSE), [PDF.js](https://github.com/mozilla/pdf.js), [PDF.js license](https://raw.githubusercontent.com/mozilla/pdf.js/master/LICENSE), [LibreOffice licenses](https://www.libreoffice.org/licenses/).

The browser DOCX library expressly frames its goal as DOCX-to-HTML rendering within HTML's capabilities. That makes it a different fidelity contract from original-document PDF preview. [docxjs README](https://raw.githubusercontent.com/VolodymyrBaydalka/docxjs/master/README.md), [license](https://raw.githubusercontent.com/VolodymyrBaydalka/docxjs/master/LICENSE).

## Security and licensing scope

The local review used the available FastAPI, React and general web-security references for evidence-based authorization review. The report does not treat local HTTP development or a disabled loopback persona harness as a production vulnerability. Current production guards and real deployment settings require their own staging verification.

License labels above report observed publisher metadata; they are not a legal determination that every upstream document can be republished in a product. Preserve notices and source provenance and obtain the relevant approval for any actual redistribution or hosted handling. No legal opinion is offered about the fictional documents.
