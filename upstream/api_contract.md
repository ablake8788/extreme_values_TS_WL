# API read by step 1 "API" (TS Analysis and WL Analysis)

The app calls the API; the API reads **metadata from ScyllaDB** and **readings / leak
incidents from InfluxDB** and sends them as JSON. Field names are the column names of the
two template files, so the app treats the answer like an uploaded template file.

| Tab | Template | Data endpoint | Metadata joined by |
|-----|----------|---------------|--------------------|
| TS Analysis | `7_sensors_La-Z-Boy_4_months_with_Outside_Temperature.xlsx` | `GET /readings` | `SensorID` |
| WL Analysis | `Ladd_water_leaks_raw_template.xlsx` | `GET /incidents` | `Location` |

Examples: `samples/ts_readings.sample.json`, `samples/wl_incidents.sample.json`.

The same JSON saved as a file (every page in one file, `next_cursor` = `null`) can also be opened with
**Upload file** on the TS or WL Analysis tab.

## Rules for every call

- HTTPS, `Authorization: Bearer <token>`, read-only, answers are `application/json` (UTF-8).
- `200` for data. `401` / `403` wrong token, `404` unknown site, `429` / `502` / `503` / `504` try again
  (the app tries 3 times). No redirects.
- No data in the range: `200` with an empty list.

## GET /sites?kind=ts|wl

```json
{"sites": [{"site_id": "la-z-boy-jensen-beach", "site_name": "La-Z-Boy Jensen Beach", "customer": "La-Z-Boy",
            "data_from": "2026-05-25", "data_to": "2026-10-08"}]}
```

`data_from` / `data_to` (optional): first and last day with data. The page fills in the dates from them.

`customer` must be filled in. A client of the app sees only the sites of the customers assigned to them on
the Security tab, compared by this name; the `Customer` field in the metadata must hold the same name. Without
it, only admins can use that site.

## GET /readings and GET /incidents

| Parameter | Meaning |
|-----------|---------|
| `site_id` | one site; left out = every site the token may see |
| `from`, `to` | `YYYY-MM-DD`, **both included**, in each site's own time zone. Incidents: by their start |
| `limit` | rows a page (the app asks for 20000) |
| `cursor` | the last answer's `next_cursor`; left out on the first call |

Answer: `kind`, `metadata` (list; the same on every page is fine), `readings` or `incidents` (list),
`units` (TS only), `next_cursor` (`null` on the last page).

### TS: /readings

| Field | From | Needed |
|-------|------|--------|
| `SensorID` | both (joins them) | yes |
| `Site`, `Timezone` (IANA, e.g. `America/New_York`) | metadata, ScyllaDB | yes |
| `Customer`, `Address`, `Network Id`, `SensorCategory`, `Sensor location` | metadata, ScyllaDB | may be `null` |
| `Timestamp (UTC)` | readings, InfluxDB `_time`: seconds since 1970, or ISO text ending in `Z` | yes |
| `Day/Night` | readings, InfluxDB tag | optional |
| `AHU 1 (channel 0)`, `Outside Temperature`, ... | readings, InfluxDB: numbers or `null`, any number of columns | at least one |

`Date` and `Time` are not sent: the app makes them from the timestamp and the site's `Timezone`.
`units` gives the unit of each value column, e.g. `{"AHU 1 (channel 0)": "Fahrenheit"}`.

### WL: /incidents

| Field | From | Needed |
|-------|------|--------|
| `Location` | both (joins them) | yes |
| `FileName`, `Customer`, `Address` | metadata, ScyllaDB | may be `null` |
| `Timezone` | metadata, ScyllaDB | only if the times have an offset |
| `Incident - Start` | incidents, InfluxDB: site-local `YYYY-MM-DDThh:mm:ss`, or with an offset / `Z` | yes |
| `Incident - End` | the same; `null` = still open | yes, may be `null` |
| `Status - Sensors` | `"1503-bathroom1-leaksensor: false, 1501-...: true"` as in the template | yes |
| `Status - Sensor Groups`, `Incident - Description` | incidents, InfluxDB | may be `null` |

## What the app refuses

A reading whose `SensorID` (or incident whose `Location`) is not in `metadata`; two different metadata
entries for one key; text in a value column; milliseconds as a timestamp; a page that fails.
It shows the reason and loads nothing, so an analysis never runs on part of the data.
