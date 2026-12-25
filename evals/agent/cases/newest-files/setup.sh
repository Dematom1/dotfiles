#!/bin/bash
mkdir -p reports
i=0
for name in north south east west harbor depot; do
  printf 'id,total\n%s,%s\n' "$i" "$((i * 7))" > "reports/$name.csv"
  touch -t "2026110${i}0900" "reports/$name.csv"
  i=$((i + 1))
done
touch -t 202611200900 reports/south.csv
printf 'id,name,total\r\n1,a,2\r\n' > header.csv
