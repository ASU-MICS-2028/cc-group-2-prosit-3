"""The MapReduce jobs. ``sensor_day`` reads raw readings; the others read its output."""
from . import hotspots, sensor_day, zone_daily

JOBS = {j.JOB.name: j.JOB for j in (sensor_day, zone_daily, hotspots)}
