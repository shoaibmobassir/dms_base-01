# X14 writer capacity simulation

Limits from the deployments' headers: Flash 250k TPM / 250 RPM, Pro 600k TPM / 600 RPM. Turn shapes from Codex's recorded timings (today) and X13 (new design). C0 today, C1 shared queue, C2 + overflow to Pro, C3 + the X13 turn shape.

| doc tokens | limiter counts | load | turns | policy | completed % | ask answered % | p50 s | p95 s | queue p95 s | 429s |
|---|---|---|---|---|---|---|---|---|---|---|
| 500 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C0 | 31.8 | 49.0 | 8.9 | 24.5 | 0.0 | 307 |
| 500 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C1 | 21.9 | 39.6 | 115.5 | 121.8 | 113.4 | 0 |
| 500 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C2 | 58.3 | 88.5 | 88.1 | 120.5 | 110.3 | 0 |
| 500 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C3 | 100.0 | 100.0 | 3.0 | 6.9 | 0.0 | 0 |
| 500 | max_tokens | burst: 24 at once | 24 | C0 | 12.5 | 16.7 | 8.7 | 13.2 | 0.0 | 44 |
| 500 | max_tokens | burst: 24 at once | 24 | C1 | 66.7 | 100.0 | 77.5 | 127.4 | 112.8 | 0 |
| 500 | max_tokens | burst: 24 at once | 24 | C2 | 100.0 | 100.0 | 48.7 | 66.3 | 41.6 | 0 |
| 500 | max_tokens | burst: 24 at once | 24 | C3 | 100.0 | 100.0 | 6.2 | 14.0 | 3.6 | 0 |
| 500 | max_tokens | steady 4/min for 10 min | 37 | C0 | 94.6 | 100.0 | 10.3 | 20.1 | 0.0 | 10 |
| 500 | max_tokens | steady 4/min for 10 min | 37 | C1 | 100.0 | 100.0 | 9.4 | 23.0 | 6.9 | 0 |
| 500 | max_tokens | steady 4/min for 10 min | 37 | C2 | 100.0 | 100.0 | 9.4 | 23.0 | 4.5 | 0 |
| 500 | max_tokens | steady 4/min for 10 min | 37 | C3 | 100.0 | 100.0 | 3.3 | 7.8 | 0.0 | 0 |
| 500 | max_tokens | steady 12/min for 10 min | 100 | C0 | 77.0 | 98.0 | 9.7 | 21.3 | 0.0 | 85 |
| 500 | max_tokens | steady 12/min for 10 min | 100 | C1 | 80.0 | 100.0 | 59.4 | 120.2 | 108.2 | 0 |
| 500 | max_tokens | steady 12/min for 10 min | 100 | C2 | 100.0 | 100.0 | 13.2 | 29.8 | 6.2 | 0 |
| 500 | max_tokens | steady 12/min for 10 min | 100 | C3 | 100.0 | 100.0 | 3.1 | 6.5 | 0.0 | 0 |
| 500 | max_tokens | steady 24/min for 10 min | 228 | C0 | 50.9 | 90.4 | 8.5 | 20.1 | 0.0 | 327 |
| 500 | max_tokens | steady 24/min for 10 min | 228 | C1 | 26.3 | 47.4 | 113.1 | 124.0 | 115.9 | 0 |
| 500 | max_tokens | steady 24/min for 10 min | 228 | C2 | 86.0 | 100.0 | 31.3 | 113.2 | 91.0 | 0 |
| 500 | max_tokens | steady 24/min for 10 min | 228 | C3 | 100.0 | 100.0 | 3.2 | 6.3 | 0.0 | 0 |
| 500 | max_tokens | steady 48/min for 10 min | 487 | C0 | 32.0 | 64.2 | 9.6 | 13.0 | 0.0 | 815 |
| 500 | max_tokens | steady 48/min for 10 min | 487 | C1 | 7.2 | 12.8 | 110.3 | 125.5 | 117.8 | 0 |
| 500 | max_tokens | steady 48/min for 10 min | 487 | C2 | 12.3 | 17.7 | 83.3 | 122.4 | 114.1 | 0 |
| 500 | max_tokens | steady 48/min for 10 min | 487 | C3 | 100.0 | 100.0 | 4.1 | 11.4 | 6.0 | 0 |
| 500 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C0 | 51.6 | 72.9 | 8.4 | 23.1 | 0.0 | 245 |
| 500 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C1 | 50.0 | 85.4 | 95.0 | 121.2 | 113.8 | 0 |
| 500 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C2 | 100.0 | 100.0 | 15.8 | 34.3 | 6.3 | 0 |
| 500 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C3 | 100.0 | 100.0 | 3.0 | 6.9 | 0.0 | 0 |
| 500 | used | burst: 24 at once | 24 | C0 | 20.8 | 25.0 | 6.7 | 13.0 | 0.0 | 41 |
| 500 | used | burst: 24 at once | 24 | C1 | 100.0 | 100.0 | 55.1 | 100.9 | 84.0 | 0 |
| 500 | used | burst: 24 at once | 24 | C2 | 100.0 | 100.0 | 23.2 | 39.7 | 13.5 | 0 |
| 500 | used | burst: 24 at once | 24 | C3 | 100.0 | 100.0 | 4.2 | 9.9 | 3.8 | 0 |
| 500 | used | steady 4/min for 10 min | 37 | C0 | 100.0 | 100.0 | 9.4 | 20.6 | 0.0 | 0 |
| 500 | used | steady 4/min for 10 min | 37 | C1 | 100.0 | 100.0 | 9.4 | 20.6 | 0.0 | 0 |
| 500 | used | steady 4/min for 10 min | 37 | C2 | 100.0 | 100.0 | 9.4 | 20.6 | 0.0 | 0 |
| 500 | used | steady 4/min for 10 min | 37 | C3 | 100.0 | 100.0 | 3.3 | 7.8 | 0.0 | 0 |
| 500 | used | steady 12/min for 10 min | 100 | C0 | 99.0 | 100.0 | 9.7 | 23.7 | 0.0 | 10 |
| 500 | used | steady 12/min for 10 min | 100 | C1 | 100.0 | 100.0 | 10.4 | 25.1 | 4.5 | 0 |
| 500 | used | steady 12/min for 10 min | 100 | C2 | 100.0 | 100.0 | 10.4 | 24.1 | 3.6 | 0 |
| 500 | used | steady 12/min for 10 min | 100 | C3 | 100.0 | 100.0 | 3.1 | 6.5 | 0.0 | 0 |
| 500 | used | steady 24/min for 10 min | 228 | C0 | 70.2 | 98.2 | 9.3 | 20.7 | 0.0 | 239 |
| 500 | used | steady 24/min for 10 min | 228 | C1 | 68.0 | 100.0 | 72.7 | 118.1 | 100.2 | 0 |
| 500 | used | steady 24/min for 10 min | 228 | C2 | 100.0 | 100.0 | 14.1 | 34.8 | 6.8 | 0 |
| 500 | used | steady 24/min for 10 min | 228 | C3 | 100.0 | 100.0 | 3.2 | 6.3 | 0.0 | 0 |
| 500 | used | steady 48/min for 10 min | 487 | C0 | 48.3 | 91.4 | 8.1 | 13.0 | 0.0 | 733 |
| 500 | used | steady 48/min for 10 min | 487 | C1 | 16.2 | 28.4 | 90.4 | 125.1 | 117.3 | 0 |
| 500 | used | steady 48/min for 10 min | 487 | C2 | 71.7 | 100.0 | 77.2 | 110.6 | 93.6 | 0 |
| 500 | used | steady 48/min for 10 min | 487 | C3 | 100.0 | 100.0 | 3.1 | 6.3 | 0.0 | 0 |
| 8000 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C0 | 9.4 | 1.0 | 20.0 | 29.7 | 0.0 | 399 |
| 8000 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C1 | 19.3 | 35.4 | 119.2 | 123.0 | 115.5 | 0 |
| 8000 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C2 | 37.0 | 57.3 | 104.1 | 123.3 | 113.9 | 0 |
| 8000 | max_tokens | burst: 8 workers x 192 turns (Codex setup) | 192 | C3 | 100.0 | 100.0 | 6.0 | 12.8 | 3.9 | 0 |
| 8000 | max_tokens | burst: 24 at once | 24 | C0 | 8.3 | 8.3 | 16.6 | 16.6 | 0.0 | 46 |
| 8000 | max_tokens | burst: 24 at once | 24 | C1 | 45.8 | 91.7 | 60.8 | 121.6 | 108.5 | 0 |
| 8000 | max_tokens | burst: 24 at once | 24 | C2 | 100.0 | 100.0 | 64.4 | 83.4 | 61.4 | 0 |
| 8000 | max_tokens | burst: 24 at once | 24 | C3 | 100.0 | 100.0 | 13.0 | 26.2 | 13.2 | 0 |
| 8000 | max_tokens | steady 4/min for 10 min | 37 | C0 | 94.6 | 100.0 | 9.9 | 22.7 | 0.0 | 12 |
| 8000 | max_tokens | steady 4/min for 10 min | 37 | C1 | 100.0 | 100.0 | 10.8 | 27.8 | 15.6 | 0 |
| 8000 | max_tokens | steady 4/min for 10 min | 37 | C2 | 100.0 | 100.0 | 10.2 | 25.7 | 2.2 | 0 |
| 8000 | max_tokens | steady 4/min for 10 min | 37 | C3 | 100.0 | 100.0 | 3.3 | 7.8 | 0.0 | 0 |
| 8000 | max_tokens | steady 12/min for 10 min | 100 | C0 | 54.0 | 66.0 | 11.3 | 27.8 | 0.0 | 164 |
| 8000 | max_tokens | steady 12/min for 10 min | 100 | C1 | 62.0 | 100.0 | 70.7 | 110.6 | 92.6 | 0 |
| 8000 | max_tokens | steady 12/min for 10 min | 100 | C2 | 100.0 | 100.0 | 15.2 | 31.1 | 6.8 | 0 |
| 8000 | max_tokens | steady 12/min for 10 min | 100 | C3 | 100.0 | 100.0 | 3.3 | 7.3 | 1.8 | 0 |
| 8000 | max_tokens | steady 24/min for 10 min | 228 | C0 | 15.4 | 24.6 | 10.3 | 21.6 | 0.0 | 493 |
| 8000 | max_tokens | steady 24/min for 10 min | 228 | C1 | 18.9 | 34.2 | 117.1 | 123.6 | 117.5 | 0 |
| 8000 | max_tokens | steady 24/min for 10 min | 228 | C2 | 64.9 | 88.6 | 69.3 | 121.5 | 111.1 | 0 |
| 8000 | max_tokens | steady 24/min for 10 min | 228 | C3 | 100.0 | 100.0 | 6.4 | 13.5 | 5.4 | 0 |
| 8000 | max_tokens | steady 48/min for 10 min | 487 | C0 | 1.4 | 2.5 | 8.3 | 27.4 | 0.0 | 1089 |
| 8000 | max_tokens | steady 48/min for 10 min | 487 | C1 | 4.1 | 7.4 | 88.4 | 127.3 | 117.8 | 0 |
| 8000 | max_tokens | steady 48/min for 10 min | 487 | C2 | 6.4 | 9.5 | 64.4 | 119.6 | 108.7 | 0 |
| 8000 | max_tokens | steady 48/min for 10 min | 487 | C3 | 100.0 | 100.0 | 8.3 | 16.7 | 8.7 | 0 |
| 8000 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C0 | 18.8 | 14.6 | 16.4 | 26.2 | 0.0 | 370 |
| 8000 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C1 | 30.2 | 55.2 | 114.6 | 124.5 | 116.9 | 0 |
| 8000 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C2 | 88.5 | 100.0 | 53.5 | 112.7 | 90.8 | 0 |
| 8000 | used | burst: 8 workers x 192 turns (Codex setup) | 192 | C3 | 100.0 | 100.0 | 5.8 | 12.5 | 3.7 | 0 |
| 8000 | used | burst: 24 at once | 24 | C0 | 8.3 | 8.3 | 12.8 | 12.8 | 0.0 | 46 |
| 8000 | used | burst: 24 at once | 24 | C1 | 83.3 | 100.0 | 74.2 | 125.2 | 113.1 | 0 |
| 8000 | used | burst: 24 at once | 24 | C2 | 100.0 | 100.0 | 38.5 | 50.1 | 28.5 | 0 |
| 8000 | used | burst: 24 at once | 24 | C3 | 100.0 | 100.0 | 10.2 | 22.2 | 9.3 | 0 |
| 8000 | used | steady 4/min for 10 min | 37 | C0 | 100.0 | 100.0 | 9.4 | 20.6 | 0.0 | 3 |
| 8000 | used | steady 4/min for 10 min | 37 | C1 | 100.0 | 100.0 | 9.4 | 21.1 | 3.3 | 0 |
| 8000 | used | steady 4/min for 10 min | 37 | C2 | 100.0 | 100.0 | 9.4 | 21.1 | 2.7 | 0 |
| 8000 | used | steady 4/min for 10 min | 37 | C3 | 100.0 | 100.0 | 3.3 | 7.8 | 0.0 | 0 |
| 8000 | used | steady 12/min for 10 min | 100 | C0 | 78.0 | 90.0 | 10.5 | 22.5 | 0.0 | 82 |
| 8000 | used | steady 12/min for 10 min | 100 | C1 | 100.0 | 100.0 | 38.2 | 95.4 | 74.9 | 0 |
| 8000 | used | steady 12/min for 10 min | 100 | C2 | 100.0 | 100.0 | 12.0 | 30.2 | 6.2 | 0 |
| 8000 | used | steady 12/min for 10 min | 100 | C3 | 100.0 | 100.0 | 3.2 | 6.5 | 0.0 | 0 |
| 8000 | used | steady 24/min for 10 min | 228 | C0 | 35.1 | 51.8 | 9.1 | 19.5 | 0.0 | 409 |
| 8000 | used | steady 24/min for 10 min | 228 | C1 | 39.9 | 71.9 | 92.8 | 123.8 | 116.6 | 0 |
| 8000 | used | steady 24/min for 10 min | 228 | C2 | 100.0 | 100.0 | 23.2 | 74.0 | 46.6 | 0 |
| 8000 | used | steady 24/min for 10 min | 228 | C3 | 100.0 | 100.0 | 5.5 | 12.8 | 5.3 | 0 |
| 8000 | used | steady 48/min for 10 min | 487 | C0 | 7.0 | 13.2 | 8.8 | 20.7 | 0.0 | 1085 |
| 8000 | used | steady 48/min for 10 min | 487 | C1 | 7.0 | 11.9 | 80.7 | 124.8 | 117.9 | 0 |
| 8000 | used | steady 48/min for 10 min | 487 | C2 | 34.5 | 53.5 | 101.5 | 124.8 | 115.1 | 0 |
| 8000 | used | steady 48/min for 10 min | 487 | C3 | 100.0 | 100.0 | 7.7 | 14.8 | 5.7 | 0 |