import argparse
import csv
from collections import defaultdict


PATTERNS = ["Masuk", "Keluar", "Berbalik", "Dua orang rapat"]


def main():
    parser = argparse.ArgumentParser(description="Hitung akurasi FSM untuk Tabel IX")
    parser.add_argument("--input", default="../data/fsm_trials.csv", help="Path CSV hasil uji lintasan")
    args = parser.parse_args()

    total_by_pattern = defaultdict(int)
    correct_by_pattern = defaultdict(int)
    confusion = defaultdict(lambda: defaultdict(int))

    with open(args.input, mode="r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            exp = row["expected"].strip()
            pred = row["predicted"].strip()
            pat = row.get("pattern", exp).strip()

            total_by_pattern[pat] += 1
            if exp == pred:
                correct_by_pattern[pat] += 1
            confusion[exp][pred] += 1

    print(f"{'Pola gerak':<16} {'Uji':>5} {'Benar':>7} {'Akurasi (%)':>12}")
    print("-" * 44)

    sum_n = 0
    sum_ok = 0
    for pat in PATTERNS:
        n = total_by_pattern[pat]
        ok = correct_by_pattern[pat]
        acc = (ok / n * 100.0) if n > 0 else 0.0
        sum_n += n
        sum_ok += ok
        print(f"{pat:<16} {n:>5} {ok:>7} {acc:>11.2f}%")

    overall_acc = (sum_ok / sum_n * 100.0) if sum_n > 0 else 0.0
    print("-" * 44)
    print(f"{'Keseluruhan':<16} {sum_n:>5} {sum_ok:>7} {overall_acc:>11.2f}%")

    print("\nConfusion Matrix (expected -> predicted):")
    for exp, preds in sorted(confusion.items()):
        print(f"  {exp}: {dict(preds)}")


if __name__ == "__main__":
    main()