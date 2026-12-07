# Within-opinion search architectures

Same 90 frozen judgment questions and the same writer-context check as the 23 November passage trial. The production shortlist is unchanged. A second search then reads the requested opinion. Nothing here is on by default, and the quote, blind, and attribution tables were not rerun.

The labeled sentence is present, on the labeled page, in every opinion: 90/90. The production shortlist already contains it for 81/90. The writer slots then keep 74/90 once the per-document cap is removed. The other 16 misses are 7 passages ranked below that slot cut and 9 passages the shortlist never fetched.

## What was scored

| Architecture | Labeled passage in writer context |
| --- | ---: |
| Current guarded shortlist | 70/90 |
| No per-document cap | 74/90 |
| Cross-encoder over the whole opinion, replacing the shortlist | 71/90 |
| Head, tail, holding language, and phrase hits only | 73/90 |
| Holding-language band as the only order | 74/90 |
| Unstemmed phrase coverage as the only order | 48/90 |
| Character-trigram coverage as the only order | 41/90 |
| Reciprocal-rank fusion of the cross-encoder, phrases, and trigrams | 46/90 |
| Neighboring chunks in place of the shortlist | 60/90 |
| No-cap shortlist, then the holding band in the leftover writer budget | **80/90** |

The last row is the only one that clears the 80/90 writer-context gate. The live matcher, not a packing estimate, scored it. It gained JH-01-3, JH-05-1, JH-06-1, JH-10-5, JH-12-3, and JH-13-4. It lost none of the 74. Separate-opinion coverage stayed at 10/11. The missed dissent is still Lord Burrows in Paul (JH-02-5); that passage is 77th in the holding band, so the leftover budget never reaches it.

Replacing the shortlist is the failure mode. The whole-opinion cross-encoder fixes 5 misses and drops 8 passages that the shortlist already had. Phrase rank, character trigrams, and fusion do the same kind of swap and finish well below 74. Putting those signals into the leftover budget, ahead of the holding band, also drops the six new passages and finishes at 77–79.

## What this does not move

Exact quotes, blind passes, and speaker attribution stay at the 23 November table: Ask 44/69, 30/69, and 57/69 against Codex 63/69, 57/69, and 69/69. Those numbers need a writer run on the new passages. The earlier supplied-passage diagnostic is still not a release result.

Aster remains 181/181 on the navigation path. The purpose ordering that fell from 38/40 to 36/40 stays out.

## Reproduction

Disposable database `127.0.0.1:55439/ask_bench`, deciding-passage flag on, navigation flag off. The measured run is `/tmp/ask-opinion-round/confirm_stack.py`. It keeps the production cross-encoder order of the shortlist, drops the per-document cap, and, when the question asks for a disposition rather than a reason, appends same-opinion chunks that contain holding language until the 16,000-character writer budget is full.

[Machine-readable totals](results.json)
