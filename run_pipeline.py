"""CLI: python run_pipeline.py --enquiry enquiries/example_2_Customer_enquiry.xlsx --index data/obo_article_index.npz"""
import argparse
from pathlib import Path
from engine.pipeline import run_pipeline

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--enquiry', type=Path, required=True)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('output/end_to_end'))
    parser.add_argument('--assembly-library', type=Path)
    parser.add_argument('--quantity-policies', type=Path)
    args = parser.parse_args()
    result = run_pipeline(args.enquiry, args.index, args.output,
                          assembly_library_path=args.assembly_library,
                          quantity_policy_path=args.quantity_policies,
                          progress=lambda msg: print(msg, flush=True))
    print(f"Completed: {len(result['requirements'])} requirements, {len(result['offer'])} review rows")
