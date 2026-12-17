from awsd import *
d = D(1400, 930)
d.icon(70, 235, "AmazonAuroraPostgreSQLInstance", ("PostgreSQL", "live readings"))
d.icon(215, 235, "AmazonSimpleStorageServiceBucket", ("Readings archive", "2.63 M rows, gzip"))
d.arrow([(94, 235), (191, 235)]); d.badge(142, 235, 1)
d.group(300, 60, 1080, 330, "grey", "One MapReduce job", "sca-mr engine, 2 workers")
ys = [140, 190, 240, 290, 340]
labels = ["0", "1", "2", "…", "7"]
for y, l in zip(ys, labels):
    if l == "…":
        d.text(400, y + 5, "⋮", 16, 400, "middle", MUTED); d.text(575, y + 5, "⋮", 16, 400, "middle", MUTED); continue
    chip(d, 400, y, f"split {l}", w=100)
    chip(d, 575, y, f"map task {l}", w=130, h=36, sub="+ combiner")
    d.arrow([(450, y), (508, y)])
    d.arrow([(640, y), (708, y)])
d.arrow([(239, 235), (325, 235)], head=False)
d.arrow([(325, 140), (325, 340)], head=False)
for y in (140, 190, 240, 340): d.arrow([(325, y), (348, y)])
d.add('<rect x="712" y="118" width="120" height="244" rx="4" fill="#FFFFFF" stroke="#AAB7B8" stroke-width="1.2"/>')
d.lines(772, 205, ["Shuffle", "partition by key", "sort, merge"], 12.5, 600, lh=18)
for i, y in enumerate([150, 210, 270, 330]):
    d.arrow([(832, y), (888, y)])
    chip(d, 950, y, f"reduce {i}", w=120)
    d.arrow([(1010, y), (1062, y)])
    chip(d, 1135, y, f"part-r-0000{i}", w=140)
d.lines(1300, 228, ["_SUCCESS", "_COUNTERS.json"], 12, 500)
d.badge(400, 98, 2); d.badge(575, 98, 3); d.badge(772, 98, 4); d.badge(950, 98, 5)
# chain
d.group(20, 440, 1360, 260, "grey", "Three chained jobs", "same mapper and reducer code runs on Apache Spark and on Amazon EMR")
chip(d, 150, 570, "sensor_day", w=190, h=62, sub="per sensor per day", bold=True)
d.text(150, 625, "time-weighted mean, minutes above", 11, 400, "middle", MUTED)
d.text(150, 640, "watch and danger, rain, coverage", 11, 400, "middle", MUTED)
chip(d, 500, 520, "zone_daily", w=250, h=62, sub="per zone per day: SDG 11.6.1 and 11.6.2", bold=True)
chip(d, 500, 640, "hotspots", w=250, h=62, sub="per sensor per year: where to act first", bold=True)
d.arrow([(245, 570), (300, 570), (300, 520), (373, 520)])
d.arrow([(300, 570), (300, 640), (373, 640)])
d.badge(300, 570, 6)
d.icon(940, 560, "AmazonAuroraPostgreSQLInstance", ("zone_daily_stats", "2,922 zone-days"))
d.arrow([(625, 520), (880, 520), (880, 548), (916, 548)])
d.badge(880, 534, 7)
d.icon(1120, 520, "Client", ("Open data page", "/api/v1/open/daily, CSV"))
d.icon(1120, 640, "Users", ("Planners", "report.md, CSV"), size=40)
d.arrow([(964, 560), (1040, 560), (1040, 520), (1096, 520)])
d.arrow([(625, 640), (1096, 640)])
d.icon(1300, 560, "AmazonEMR", ("Amazon EMR", "Hadoop Streaming, next"), size=40, dashed=True)
steps(d, 20, 740, 1360, [
    "Each night the readings are exported from PostgreSQL to a compressed archive: 2.63 million readings over four simulated years.",
    "The archive is cut into 8 input splits. Gzip files cannot be split, so each split is its own file.",
    "Map tasks run in parallel, one per split. A combiner adds up values before they leave the task.",
    "A stable hash partitioner sends each key to one reducer; sorted spill files are merged.",
    "Reducers run in parallel and write part files and job counters. About 15 seconds on 2 cores.",
    "sensor_day feeds two jobs: zone_daily (SDG 11 indicators) and hotspots (where to act).",
    "Results load into PostgreSQL and are served as open data and CSV downloads.",
], cols=2, chars=86)
d.save("/home/claude/diag/mr")
