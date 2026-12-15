#!/usr/bin/env bash
set -euo pipefail

mkdir -p data

MONTHS=("$@")
if [ ${#MONTHS[@]} -eq 0 ]; then
  MONTHS=(2023-01 2023-02 2023-03 2024-01 2024-02 2024-03 2025-01 2025-02 2025-03)
fi

download_if_missing() {
  local url="$1"
  local dest="$2"
  if [ -f "$dest" ]; then
    echo "SKIP (exists): $dest ($(du -h "$dest" | cut -f1))"
    return 0
  fi
  local tmp="${dest}.tmp"
  curl -fL --retry 3 --retry-delay 5 --retry-all-errors "$url" -o "$tmp"
  mv "$tmp" "$dest"
  echo "OK: $dest ($(du -h "$dest" | cut -f1))"
}

download_if_missing \
  "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv" \
  "data/taxi_zone_lookup.csv"

for month in "${MONTHS[@]}"; do
  download_if_missing \
    "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_${month}.parquet" \
    "data/yellow_tripdata_${month}.parquet"

  download_if_missing \
    "https://d37ci6vzurychx.cloudfront.net/trip-data/fhvhv_tripdata_${month}.parquet" \
    "data/fhvhv_tripdata_${month}.parquet"

  dest_311="data/311_taxi_${month}.csv"
  if [ -f "$dest_311" ]; then
    echo "SKIP (exists): $dest_311 ($(du -h "$dest_311" | cut -f1))"
  else
    start="${month}-01T00:00:00"
    next=$(python3 -c "y,m=map(int,'${month}'.split('-')); print(f'{y+(m==12):04d}-{m%12+1:02d}-01T00:00:00')")
    tmp_311="${dest_311}.tmp"
    curl -fLG --retry 3 --retry-delay 5 --retry-all-errors \
      --data-urlencode "\$where=complaint_type in('Taxi Complaint','For Hire Vehicle Complaint','Green Taxi Complaint','Taxi Report','For Hire Vehicle Report','Green Taxi Report','Dispatched Taxi Complaint','FHV Licensee Complaint','Taxi Licensee Complaint') AND created_date >= '${start}' AND created_date < '${next}'" \
      --data-urlencode "\$limit=50000" \
      "https://data.cityofnewyork.us/resource/erm2-nwe9.csv" \
      -o "$tmp_311"
    mv "$tmp_311" "$dest_311"
    echo "OK: $dest_311 ($(du -h "$dest_311" | cut -f1))"
  fi
done
