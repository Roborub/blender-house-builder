"""Generate and export houses without opening Blender's window.

    blender --background --python scripts/generate.py -- --seed 1 --count 5
    blender --background --python scripts/generate.py -- --width 10 --floors 2
"""

import argparse
import sys
from dataclasses import fields, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bpy  # noqa: E402

from house_builder.builder import build_house  # noqa: E402
from house_builder.export import ENGINES, export_house  # noqa: E402
from house_builder.params import HouseParams  # noqa: E402


def parse(argv):
    parser = argparse.ArgumentParser(prog="generate.py", description=__doc__.splitlines()[0])
    parser.add_argument("--name", default="House")
    parser.add_argument("--out", type=Path, default=ROOT / "exports")
    parser.add_argument("--engine", default="unity", choices=[e[0].lower() for e in ENGINES])
    parser.add_argument("--seed", type=int, help="random house from this seed")
    parser.add_argument("--count", type=int, default=1, help="houses to make, one per seed")
    for f in fields(HouseParams):
        flag = "--" + f.name.replace("_", "-")
        if isinstance(f.default, bool):
            parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=None)
        else:
            parser.add_argument(
                flag, type=type(f.default), help=f"{f.metadata['description']} ({f.default})"
            )
    args = parser.parse_args(argv)
    if args.count > 1 and args.seed is None:
        parser.error("--count needs --seed")
    return args


def main(argv):
    args = parse(argv)
    chosen = {f.name: getattr(args, f.name) for f in fields(HouseParams)}
    chosen = {k: v for k, v in chosen.items() if v is not None}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for i in range(args.count):
        base = HouseParams() if args.seed is None else HouseParams.random(args.seed + i)
        name = args.name if args.seed is None else f"{args.name}_{args.seed + i:03d}"
        try:
            house = build_house(replace(base, **chosen), name)
        except ValueError as error:
            sys.exit(f"{name}: {error}")
        for path in export_house(house, args.out.resolve(), args.engine.upper()):
            print(f"Wrote {path}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
