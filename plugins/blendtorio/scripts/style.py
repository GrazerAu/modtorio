"""Read the style-data owner; compile and check style packets.

    python scripts/style.py show my-project
    python scripts/style.py band my-project --class belt
    python scripts/style.py packet my_building --tier <tier> --write
    python scripts/style.py check                  # every bundle's packet
    python scripts/style.py check my_building

Each project's `<content>/<project>/style.json` owns its numbers and `forge/style.py`
reads them. There is no band, palette or tier list in this file, and there should be
none in `scripts/tone.py`, any skill or any reference either -- ask this command.

`check` exits 1 if any packet has gone stale, so it can be wired into a gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import style  # noqa: E402


def _print_rows(band: dict, indent: str) -> None:
    for key in style.BAND_VALUES:
        if key not in band:
            continue
        bounds = band[key]
        if bounds is None:
            note = band.get(f"{key}_note", "not measured")
            print(f"{indent}{key:22s} -- {note}")
            continue
        lo, hi = bounds
        lo_s = "-inf" if lo is None else f"{lo:g}"
        hi_s = "+inf" if hi is None else f"{hi:g}"
        print(f"{indent}{key:22s} {lo_s} .. {hi_s}")


def _print_band(name: str, asset_class: str) -> None:
    band = style.band(name, asset_class)
    print(f"  band [{asset_class}]")
    _print_rows(band, "    ")
    for part, rows in style.entries(band.get("parts", {})).items():
        print(f"    part {part}, on the {rows['pass']} pass")
        _print_rows(rows, "      ")
    if band.get("note"):
        print(f"    note: {band['note']}")
    print(f"    source: {band.get('source', '?')}")


def cmd_show(args: argparse.Namespace) -> int:
    if args.consumer is None:
        for name, profile in style.consumers().items():
            print(f"{name:20s} v{profile['version']}  "
                  f"{style.profile_hash(name)}  {profile['display_name']}  "
                  f"(builds: {profile['build_prefix']}*)")
        return 0
    profile = style.consumer(args.consumer)
    if args.json:
        print(json.dumps(profile, indent=2))
        return 0
    print(f"{profile['display_name']}  v{profile['version']}  "
          f"hash {style.profile_hash(args.consumer)}")
    print(f"  source: {profile['source']}")
    print(f"  {profile['character']}")
    print(f"  builds: {profile['build_prefix']}*")
    print("  palette")
    for key, entry in style.palette(args.consumer).items():
        rgb = ", ".join(f"{c:g}" for c in entry["linear_rgb"])
        print(f"    {key:16s} ({rgb})  {entry['use']}")
        if entry.get("note"):
            print(f"    {'':16s} {entry['note']}")
    print("  tiers")
    for key, entry in sorted(style.tiers(args.consumer).items(),
                             key=lambda kv: kv[1]["order"]):
        forbidden = (f"  FORBIDDEN: {', '.join(entry['forbidden'])}"
                     if entry.get("forbidden") else "")
        print(f"    {entry['order']} {key:16s} +{', '.join(entry['adds'])}"
              f"{forbidden}")
        print(f"      {entry['character']}")
        if entry.get("building_finish"):
            finish = style.building_finish(args.consumer, key)
            print("      " + ", ".join(f"{role}={colour['name']}"
                                      for role, colour in finish.items()))
    for asset_class in style.asset_classes(args.consumer):
        _print_band(args.consumer, asset_class)
    return 0


def cmd_band(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps(style.band(args.consumer, args.asset_class), indent=2))
        return 0
    _print_band(args.consumer, args.asset_class)
    for row in style.vanilla_reference(args.consumer, args.asset_class):
        hot = row.get("hot_saturated")
        label = f"{row['entity']} {row['part']}" if "part" in row else row["entity"]
        print(f"    vanilla  {label:22s} {row['median']:6.1f} "
              f"{row['p5']:5.1f} {row['p95']:6.1f} {row['saturation']:7.3f} "
              f"{'--' if hot is None else f'{hot:.4f}':>7s}")
    return 0


def cmd_packet(args: argparse.Namespace) -> int:
    # The class comes from review.json, where the build declares it; the old packet is not read,
    # because recompiling is how a stale class there is corrected.
    packet_file = style.packet_path(args.build)
    review = packet_file.with_name("review.json") if packet_file else None
    declared = (json.loads(review.read_text(encoding="utf-8")).get("asset_class")
                if review and review.exists() else None)
    if args.asset_class and declared and args.asset_class != declared:
        print(f"[style] --class {args.asset_class} disagrees with review.json asset_class "
              f"{declared}; the review.json value is the build's band", file=sys.stderr)
        return 2
    asset_class = args.asset_class or declared
    if not asset_class:
        print("[style] name the tone band: set review.json asset_class, or pass --class",
              file=sys.stderr)
        return 2
    packet = style.compile_packet(args.build, tier=args.tier,
                                 asset_class=asset_class,
                                 reads=args.read or [])
    print(json.dumps(packet, indent=2))
    if args.write:
        path = style.write_packet(packet)
        print(f"\n[style] wrote {style.paths.display(path)}", file=sys.stderr)
    return 0


NO_PACKET = "NO_PACKET"


def cmd_check(args: argparse.Namespace) -> int:
    if args.build:
        builds = [args.build]
    else:
        builds = style.packet_builds()
        if not builds:
            print("[style] no packets compiled yet")
            return 0
    stale = 0
    for build in builds:
        path = style.packet_path(build)
        if path is None or not path.exists():
            # Not a failure. A packet is conditional context (BRIEF s4.1) -- a
            # technical repair is supposed to have none, so a missing packet is
            # only a problem if the work touched visible form, and this command
            # cannot know that. Say so and exit clean rather than forcing every
            # build to carry one.
            print(f"[style] {NO_PACKET} {build}: none compiled. Required only "
                  f"when the work touches visible form.")
            continue
        fresh, message = style.check_packet(build)
        print(f"[style] {message}")
        stale += 0 if fresh else 1
    if stale:
        print(f"\n[style] {stale} packet(s) stale. Recompile with "
              f"`python scripts/style.py packet <build> --tier <tier> --write` "
              f"and re-judge the asset against the moved profile -- do not just "
              f"stamp the new hash on.")
        return 1
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("show", help="print a consumer profile, or list them")
    ps.add_argument("consumer", nargs="?", default=None)
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_show)

    pb = sub.add_parser("band", help="print one tonal band")
    pb.add_argument("consumer")
    pb.add_argument("--class", dest="asset_class", default="building")
    pb.add_argument("--json", action="store_true")
    pb.set_defaults(func=cmd_band)

    pp = sub.add_parser("packet", help="compile a style packet for a build")
    pp.add_argument("build")
    pp.add_argument("--tier", default=None)
    pp.add_argument("--class", dest="asset_class", default=None,
                    help="the tone band; defaults to review.json asset_class")
    pp.add_argument("--read", action="append",
                    help="a ranked read, in order; repeat the flag")
    pp.add_argument("--write", action="store_true",
                    help="save it to the bundle's packet.json")
    pp.set_defaults(func=cmd_packet)

    pc = sub.add_parser("check", help="report STYLE_PACKET_STALE for packets")
    pc.add_argument("build", nargs="?", default=None)
    pc.set_defaults(func=cmd_check)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
