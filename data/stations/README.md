# Mountain-station readings

A lasting copy of the station snapshots that the avalanche warning services publish at
`static.avalanche.report/weather_stations/`. Only the last year stays online there, so a job
saves four snapshots a day (00, 06, 12 and 18 o'clock) into one small file per day.

- `stations.csv`: each station once, with its name, warning region, operator, position and height.
- `YYYY/YYYY-MM-DD.csv.gz`: the readings. `snapshot` is the time of day, `id` matches `stations.csv`.

| Column | Meaning |
|---|---|
| LT, LT_MAX, LT_MIN | air temperature now, highest and lowest, °C |
| RH, TD | humidity %, dew point °C |
| HS, HSD24, HSD48, HSD72 | snow depth cm, and its change over 24, 48 and 72 hours |
| WG, WG_BOE, WR | wind speed and strongest gust km/h, wind direction in degrees |
| N24 | precipitation in 24 hours, mm |
| OFT | snow surface temperature, °C |
| GS_O | sunshine reaching the ground, W/m² |

The readings belong to the station operators named in `stations.csv` (among them LWD Tirol,
Hydrographischer Dienst Tirol, GeoSphere Austria, LWD Kärnten, LWD Bayern and the services of
South Tyrol and Trentino). They are raw values and have not been checked.

Not used by the model yet: one winter is too little to train on. Save started 1 January 2026,
the earliest day still online when the job was set up.
