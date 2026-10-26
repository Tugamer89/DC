#/bin/sh

for LAMBD in 0.5 0.9 0.95 0.99; do
 for D in 1 2 5 10; do
  echo $LAMBD $D
  ./queue_sim.py --lambd $LAMBD --d $D --n 100 --max-t 100_000 --warmup 10_000 --monitor-interval 2 --csv-qlen qlen_out.csv
 done
done
