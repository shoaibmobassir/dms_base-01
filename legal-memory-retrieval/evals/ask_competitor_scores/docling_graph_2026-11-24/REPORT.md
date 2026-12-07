# Docling Graph on the judgment benchmark

[Docling Graph 1.9.2](https://github.com/docling-project/docling-graph) (MIT) was run on four frozen judgments: Abbey, Tesco, Paul, and Ontario. That is 20 of the 90 judgment questions. Extraction used the existing DeepSeek-V4-Flash deployment through Docling Graph’s pipeline. The graph was not added to the product, and the pilot flags stay off.

A hit requires the labeled sentence on the labeled page. Speaker names were used only to check a requested dissent or concurrence.

## Result

| Run | Labeled sentence on the labeled page |
| --- | ---: |
| Direct extraction, one call per judgment | 2/20 |
| Dense extraction on Paul (178 holdings, 179 nodes) | 1/5 |
| Best graph combination on these 20 questions | 3/20 |
| Holding-band writer context on the same 20 | 15/20 |

The three graph hits are JH-05-1, JH-01-1, and JH-02-4. The first two were already in the holding-band context. JH-02-4 is the only question the graph found and the holding band missed. Both still miss JH-01-2, JH-02-1, JH-02-5, and JH-14-2. JH-02-5 is Lord Burrows’s dissent in Paul. Dense extraction copied 178 statements from that judgment, including other dissent sentences, and did not copy the labeled one.

Direct extraction returned 1 holding for Abbey, 8 for Tesco, 4 for Paul, and 2 for Ontario. The Paul disposition it did copy was the right sentence on page 42. The label is page 44, so it does not count. Dense mode grounded 158 of 179 Paul nodes to verbatim chunk text. The markdown input has no page geometry, so Docling’s bounding-box provenance did not attach. The page number is the one the model wrote.

## Peer scores

This run does not beat Codex, Claude Code, or Cursor.

| | Exact quote | Blind pass | Attribution |
| --- | ---: | ---: | ---: |
| Ask, 23 November, 69 shared cases | 44/69 | 30/69 | 57/69 |
| Codex | 63/69 | 57/69 | 69/69 |
| Claude Code | 56/69 | 17/69 | 68/69 |

Claude Code still has 21 replies missing from that comparison. Cursor never completed a scored run on this benchmark. The graph sample is 3/20 on the same page-and-sentence test the holding band scores 15/20. That is below the passage selector already measured at 80/90, and it does not move the quote, blind, or attribution table.

## What improved

Nothing on the release scores. The graph does name the speaker on the statements it extracts, which is the right shape for attribution, but the extracted statement is usually not the labeled sentence. A larger graph did not fix that: Paul went from 4 holdings to 178 and gained one labeled sentence.
