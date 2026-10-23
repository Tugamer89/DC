#!/bin/sh

./plot_queue_w.py out.csv --n 10 --d 1 2 5 10 --max-t 100_000 --log-scale
./plot_queue_w.py out.csv --n 10 --d 1 2 5 10 --lambd 0.5 0.9 0.95 0.99 --max-t 100_000 --log-scale