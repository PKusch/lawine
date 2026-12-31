# Outlooks as published

One file per day with what the public page said that day. A file is written once and never
changed, so the outlook can be compared with the official level afterwards.
`python -m lawine.record` does that and writes the result to `data/outlook_record.json`.

| Field | Meaning |
|---|---|
| `made` | when the page was built |
| `dates` | the five days it covers |
| `levels` | the three fields below, for each warning region |
| `shown` | the danger level on the page for each of the five days |
| `model` | what the model alone said for each of the five days |
| `official_days` | for how many of the days the level shown was the official one |

A page built in the evening already has tomorrow's bulletin. Its third day is then one day
ahead of the last official level, not two, and is graded that way.
