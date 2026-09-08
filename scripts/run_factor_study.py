import argparse
from pathlib import Path

from quant_lab.research.experiment import load_frozen_dataset
from quant_lab.research.factor_study import SPLITS, run_factor_study


def main():
    parser = argparse.ArgumentParser(description='Bounded factor research; no Holdout unlock')
    parser.add_argument('--factor', choices=['momentum', 'reversal'], default='momentum')
    parser.add_argument('--split', choices=list(SPLITS), default='development')
    parser.add_argument('--lookback', type=int, default=20)
    parser.add_argument('--skip', type=int, default=1)
    args = parser.parse_args()
    root = Path.cwd()
    panel, manifest = load_frozen_dataset(root, SPLITS[args.split][1])
    destination = run_factor_study(panel, args.factor, {'lookback': args.lookback, 'skip': args.skip}, args.split,
        output_root=root / 'outputs/factor_studies', project_root=root, dataset_hash=manifest['content_hash'])
    print(f'report_path={destination}')


if __name__ == '__main__':
    main()
