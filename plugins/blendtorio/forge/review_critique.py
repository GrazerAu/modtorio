"""Bind an independent critique to a prepared review packet (`forge review --critique`).

The critique is advice: it grants no acceptance and blocks none (review-gate.md,
Critique loop). `forge.review_flow` re-exports this module."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from . import entities, paths
from .review_gate import (digest, read_state, reset_critique_rounds, save_state, target_identity,
                          upgrade_state)
from .sources import sha256
from .review_packet import (_DECISION_TAG, _OWNER_TAG, _config, _expected_native_request,
                            _item_build, _latest_packet, _text, _validate_packet_images, _words,
                            names, reference_images)


CRITIQUE_STAGES = ("form", "full")
CRITIQUE_VERDICTS = ("present", "approve with fixes", "revise", "input failure")
CRITIQUE_EFFORT = ("small", "moderate", "large")
CRITIQUE_PASSES = ("present", "approve with fixes")
REFERENCE_VERDICTS = ("faithful", "drifted", "departed")
"""A critique's verdict on one design reference image (review-gate.md § Critique loop):
`faithful` keeps every element of it the brief keeps, `drifted` still reads as it but has
weakened or lost elements, `departed` no longer reads as it."""
# C11: critiques per stage that may end without a passing verdict before the loop stops.
MAX_CRITIQUE_ROUNDS = 3
NO_CRITIQUE = "no critique recorded"
CRITIQUE_SCHEMA = 3
"""A bound critique record's schema. 3 adds `references`; schema 2 records, bound before it,
still read (`critiques`)."""


def _critique_name(stage: str) -> str:
    return f"critique-{stage}.json"


REFERENCE_KEYS = ("image", "verdict", "kept_elements", "weakened_elements", "lost_elements")
"""A critique's entry for one design reference image (review-gate.md § Critique loop)."""


def _excused(element: str, owner_items: list[str] | None) -> bool | None:
    """Whether an owner item excuses `element`: the element ends with an owner tag, and the owner
    item carrying that tag names the element's text as whole words (`names`). None when the
    element carries no owner tag, or, without `owner_items`, when the tag cannot yet be checked."""
    tag = _OWNER_TAG.search(element)
    if tag is None:
        return None
    if owner_items is None:
        return True
    text = element[:tag.start()]
    for item in owner_items:
        own = _DECISION_TAG.search(item)
        if own and _words(own.group(0)) == _words(tag.group(0)) and names(item[:own.start()],
                                                                          text):
            return True
    return False


def _validate_references(data: dict, prepared: dict | None) -> None:
    """The critique's `references`: one entry per design reference image of the request, each
    with `REFERENCE_KEYS`. `faithful` lists what it kept and nothing weakened or lost;
    `drifted` lists what it kept and at least one element weakened or lost; `departed` at least
    one weakened or lost. A lost element is named, as whole words, in a tier 1 finding's text, a
    weakened one in a tier 1 or 2 finding's, unless the element ends with the owner tag of an
    owner item that names it (`_excused`). With `prepared`, every element, its owner tag
    stripped, is also named as whole words in the brief the request names; without it neither
    the brief nor the owner items are checked yet. An `input failure` critique need not cover
    every reference."""
    rows = data["references"]
    if not isinstance(rows, list):
        raise ValueError("critique references must be a list")
    owner_items = None if prepared is None else prepared.get("brief_decisions", {}).get("owner", [])
    for row in rows:
        if (not isinstance(row, dict) or set(row) != set(REFERENCE_KEYS)
                or not _text(row["image"]) or row["verdict"] not in REFERENCE_VERDICTS
                or not all(isinstance(row[key], list) and all(map(_text, row[key]))
                           for key in REFERENCE_KEYS[2:])):
            raise ValueError("each critique reference has an image, a verdict "
                             f"({', '.join(REFERENCE_VERDICTS)}) and kept_elements, "
                             "weakened_elements and lost_elements as lists of text")
        changed = row["weakened_elements"] + row["lost_elements"]
        if row["verdict"] == "faithful" and (changed or not row["kept_elements"]):
            raise ValueError(f"critique reference {row['image']}: faithful lists the elements it "
                             "kept and none weakened or lost")
        if row["verdict"] != "faithful" and not changed:
            raise ValueError(f"critique reference {row['image']}: {row['verdict']} lists each "
                             "element weakened or lost")
        if row["verdict"] == "drifted" and not row["kept_elements"]:
            raise ValueError(f"critique reference {row['image']}: drifted lists the elements it "
                             "kept; a candidate that kept none has departed")
        for key, tiers in (("lost_elements", (1,)), ("weakened_elements", (1, 2))):
            texts = [finding["text"] for finding in data["findings"] if finding["tier"] in tiers]
            for element in row[key]:
                excused = _excused(element, owner_items)
                if excused is False:
                    raise ValueError(f"critique reference {row['image']}: {element!r} cites an "
                                     "owner tag whose owner item does not name it")
                if excused is None and not any(names(text, element) for text in texts):
                    raise ValueError(
                        f"critique reference {row['image']}: {key[:-9]} element {element!r} is "
                        f"named in no tier {' or '.join(map(str, tiers))} finding's text and no "
                        "owner item excuses it")
    if prepared is None:
        return
    try:
        brief = Path(prepared["brief"]).read_text(encoding="utf-8") if rows else ""
    except (KeyError, OSError) as exc:
        raise ValueError(f"the request's brief cannot be read to check reference elements: {exc}")
    for row in rows:
        for key in REFERENCE_KEYS[2:]:
            for element in row[key]:
                tag = _OWNER_TAG.search(element)
                if not names(brief, element[:tag.start()] if tag else element):
                    raise ValueError(f"critique reference {row['image']}: {key[:-9]} element "
                                     f"{element!r} is not named, as whole words, in the brief")
    expected = [Path(name).as_posix()
                for name in reference_images(prepared.get("design_references", []))]

    def matches(image: str) -> list[str]:
        given = Path(image).as_posix().removeprefix("./")
        return [name for name in expected if name == given or name.endswith("/" + given)]

    seen = []
    for row in rows:
        found = matches(row["image"])
        if len(found) != 1 or found[0] in seen:
            raise ValueError(f"critique reference {row['image']} names no single design reference "
                             "image of the request, or repeats one")
        seen.append(found[0])
    missing = [name for name in expected if name not in seen]
    if missing and data["verdict"] != "input failure":
        raise ValueError("critique references give no verdict for "
                         + ", ".join(Path(name).name for name in missing))


def _validate_critique(data, packet: Path | None = None, prepared: dict | None = None,
                       manifest: dict | None = None) -> dict:
    """An independent critique as `review-gate.md` § Critique loop reports it."""
    keys = {"stage", "verdict", "findings", "input_failures", "reviewer", "references"}
    if isinstance(data, dict) and "covers_by_eye" in data:
        keys.add("covers_by_eye")
        notes = data["covers_by_eye"]
        if not isinstance(notes, dict) or not all(_text(k) and _text(v) for k, v in notes.items()):
            raise ValueError("covers_by_eye needs a written observation for each place")
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError(f"a critique has exactly {sorted(keys)}")
    if data["stage"] not in CRITIQUE_STAGES:
        raise ValueError(f"critique stage must be one of {list(CRITIQUE_STAGES)}")
    if data["verdict"] not in CRITIQUE_VERDICTS:
        raise ValueError(f"critique verdict must be one of {list(CRITIQUE_VERDICTS)}")
    if not _text(data["reviewer"]):
        raise ValueError("critique reviewer must name who critiqued")
    if not isinstance(data["findings"], list):
        raise ValueError("critique findings must be a list")
    if not isinstance(data["input_failures"], list) or not all(map(_text, data["input_failures"])):
        raise ValueError("critique input_failures must list missing evidence as text")
    if bool(data["input_failures"]) != (data["verdict"] == "input failure"):
        raise ValueError("critique input failures require the input failure verdict")
    for row in data["findings"]:
        region = row.get("region") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or set(row) != {"tier", "image", "region", "text",
                                                      "effort", "owner_approval_required",
                                                      "owner_approval_reason"}
                or row["tier"] not in (1, 2, 3) or type(row["tier"]) is not int
                or not all(_text(row[k]) for k in ("image", "text", "owner_approval_reason"))
                or row["effort"] not in CRITIQUE_EFFORT
                or type(row["owner_approval_required"]) is not bool
                or not ((isinstance(region, str) and region.strip())
                        or (isinstance(region, list) and len(region) == 4
                            and all(type(v) is int for v in region)))):
            raise ValueError("each critique finding has tier 1, 2 or 3, an image, a region "
                             "(text or [left, top, right, bottom]), text, effort "
                             "(small, moderate or large), an owner approval boolean and reason")
        if packet is not None and prepared is not None:
            supplied = {Path(name).resolve() for name in prepared.get("images", [])}
            supplied.update(Path(row["image"]).resolve() for row in prepared.get("exemplars", [])
                            if isinstance(row, dict) and isinstance(row.get("image"), str))
            image_path = (packet / row["image"]).resolve()
            if (Path(row["image"]).is_absolute() or not paths.within(image_path, packet)
                    or image_path not in supplied or not image_path.is_file()
                    or manifest is None or row["image"] not in manifest.get("content_sha256", {})
                    or digest(image_path) != manifest["content_sha256"][row["image"]]):
                raise ValueError(f"critique finding names an image outside the prepared request: {row['image']}")
            if isinstance(region, list):
                try:
                    with Image.open(image_path) as image:
                        width, height = image.size
                except OSError as exc:
                    raise ValueError(f"critique region image is unreadable: {row['image']}") from exc
                left, top, right, bottom = region
                if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                    raise ValueError(f"critique region lies outside {row['image']} ({width}x{height})")
    if data["verdict"] in ("present", "approve with fixes") and any(
            row["tier"] == 1 for row in data["findings"]):
        raise ValueError("an open tier 1 finding makes the critique verdict revise")
    if prepared is not None and data["verdict"] != "input failure":
        places = set(prepared.get("covers_by_eye", ()))
        if set(data.get("covers_by_eye", {})) != places:
            raise ValueError("covers_by_eye must record exactly the requested places " + ", ".join(sorted(places)))
    _validate_references(data, prepared)
    return data


def _critique_cap(build: str, stage: str, state: dict) -> None:
    """Refuse a critique once `stage` has spent its rounds (review-gate.md § Critique
    loop). Owner acceptance, promotion or a passing critique clears the count."""
    rounds = state["critique_rounds"][stage]
    if rounds >= MAX_CRITIQUE_ROUNDS:
        raise ValueError(
            f"critique cap reached for the {stage} stage of {build}: {rounds}/"
            f"{MAX_CRITIQUE_ROUNDS} rounds ended without present or approve with fixes. Stop "
            f"revising. If a last good capture exists, write comparison.png against it with "
            f"python scripts/review.py {build} --revision <rev> --out <dir> --baseline "
            f"<good>/manifest.json, then escalate the open findings to the owner. Owner "
            f"acceptance (forge review --accept-owner) or an owner-recorded reset of "
            f"critique_rounds.{stage} in review-state.json clears the cap.")


def critiques(packet: Path) -> dict:
    """Which critiques are recorded for this packet's current manifest: per stage its verdict,
    finding counts by tier and reviewer, or `NO_CRITIQUE`."""
    manifest_path = packet / "manifest.json"
    current = digest(manifest_path) if manifest_path.is_file() else None
    out = {}
    for stage in CRITIQUE_STAGES:
        path = packet / _critique_name(stage)
        record = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        if not record or record.get("manifest_sha256") != current:
            out[stage] = NO_CRITIQUE
            continue
        tiers = [row["tier"] for row in record["findings"]]
        out[stage] = {"verdict": record["verdict"], "reviewer": record["reviewer"],
                      "findings": {f"tier_{t}": tiers.count(t) for t in (1, 2, 3)},
                      "recorded_at": record["recorded_at"]}
    return out


def critique_review(build: str, critique_path: Path, packet: Path | None = None,
                    when: str | None = None) -> dict:
    """Bind an independent critique to a prepared review packet, the latest by default, and
    store it there as `critique-<stage>.json`. The critique is advice: it grants no acceptance
    and blocks none. It refuses a packet whose manifest, candidate bytes or evidence changed
    after it was prepared, as a native capture does."""
    import datetime
    if _item_build(build):
        from . import item_review
        raw_item = json.loads(Path(critique_path).read_text(encoding="utf-8"))
        stage = raw_item.get("stage") if isinstance(raw_item, dict) else None
        state = upgrade_state(read_state(build))
        if stage in CRITIQUE_STAGES:
            if state["stage"] == "promoted":
                reset_critique_rounds(state, stage)
            _critique_cap(build, stage, state)
        existing_manifest = None
        if stage in CRITIQUE_STAGES:
            item_root = (paths.out_dir(build) / "review").resolve()
            try:
                target_pkt = Path(packet).resolve() if packet else _latest_packet(item_root, build, stage)
                prev_file = target_pkt / _critique_name(stage)
                if prev_file.is_file():
                    existing_manifest = json.loads(prev_file.read_text(encoding="utf-8")).get("manifest_sha256")
            except (ValueError, OSError):
                existing_manifest = None
        result = item_review.critique_review(build, critique_path, packet, when)
        if stage in CRITIQUE_STAGES:
            bound_pkt = Path(result["packet"])
            new_manifest = digest(bound_pkt / "manifest.json") if (bound_pkt / "manifest.json").is_file() else None
            verdict = result.get("verdict")
            if verdict in CRITIQUE_PASSES:
                state["critique_rounds"][stage] = 0
                state["stage"] = "full"
                save_state(build, state)
            elif existing_manifest is None or existing_manifest != new_manifest:
                state["critique_rounds"][stage] += 1
                state["stage"] = stage
                save_state(build, state)
            result["stage"] = state["stage"]
            result["critique_rounds"] = dict(state["critique_rounds"])
        return result
    spec = entities.load(build).SPEC
    review_root = (paths.out_dir(spec.id) / "review").resolve()
    # An explicit folder is refused before the critique is read: a preview or other folder outside
    # the review root never holds a packet a critique can bind to.
    packet = Path(packet).resolve() if packet else None
    if packet is not None and not paths.within(packet, review_root):
        raise ValueError(f"review packet must be inside {review_root}")
    raw_critique = json.loads(Path(critique_path).read_text(encoding="utf-8"))
    if not isinstance(raw_critique, dict) or raw_critique.get("stage") not in CRITIQUE_STAGES:
        raise ValueError(f"critique stage must be one of {list(CRITIQUE_STAGES)}")
    critique = _validate_critique(raw_critique)
    state = upgrade_state(read_state(build))
    if state["stage"] == "promoted":
        reset_critique_rounds(state, critique["stage"])
    _critique_cap(build, critique["stage"], state)
    packet = packet or _latest_packet(review_root, build, critique["stage"])
    if not (packet / "manifest.json").is_file() or not (packet / "native-review-request.json").is_file():
        raise ValueError(f"no prepared review packet at {packet}")
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    if manifest.get("build") != build:
        raise ValueError("review packet belongs to another build")
    if manifest.get("stage", "full") != critique["stage"]:
        raise ValueError("critique stage differs from the packet stage")
    form = critique["stage"] == "form"
    config = _config(build, form=True) if form else _config(build)
    target = target_identity(build, spec, form=True) if form else target_identity(build, spec)
    if manifest.get("target") != target:
        raise ValueError("review target changed since the packet was prepared; run forge review again")
    if prepared != _expected_native_request(packet, config, manifest):
        raise ValueError("prepared reviewer request differs from canonical review packet")
    critique = _validate_critique(raw_critique, packet, prepared, manifest)
    manifest_hash = digest(packet / "manifest.json")
    if prepared.get("manifest_sha256") != manifest_hash:
        raise ValueError("prepared review manifest changed")
    if sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review packet source changed")
    _validate_packet_images(packet, manifest)
    critique_file = packet / _critique_name(critique["stage"])
    prev_manifest = None
    if critique_file.is_file():
        try:
            prev_manifest = json.loads(critique_file.read_text(encoding="utf-8")).get("manifest_sha256")
        except (OSError, ValueError):
            prev_manifest = None
    when = when or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    record = {"schema": CRITIQUE_SCHEMA, **critique, "build": build, "review_key": manifest["key"],
              "manifest_sha256": manifest_hash,
              "source_sha256": manifest["source_sha256"],
              "critique_sha256": digest(Path(critique_path)), "recorded_at": when}
    critique_file.write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    if critique["verdict"] in CRITIQUE_PASSES:
        # A passing form critique moves the build on to its full review.
        state["critique_rounds"][critique["stage"]] = 0
        state["stage"] = "full"
    elif prev_manifest != manifest_hash:
        # Re-recording a critique on the same unchanged packet does not consume another round.
        state["critique_rounds"][critique["stage"]] += 1
        state["stage"] = critique["stage"]
    save_state(build, state)
    return {"recorded": critique["stage"], "verdict": critique["verdict"], "packet": str(packet),
            "stage": state["stage"], "critique_rounds": dict(state["critique_rounds"]),
            "critiques": critiques(packet)}


def _critique_status(build: str, spec) -> dict | None:
    """Report the most recent prepared packet for each stage and its candidate freshness."""
    root = (paths.out_dir(spec.id) / "review").resolve()
    result = {}
    for stage in ("full", "form"):
        try:
            packet = _latest_packet(root, build, stage)
            manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
            candidate = paths.resolve(paths.record_base(build), manifest["candidate"])
        except (ValueError, KeyError, OSError, LookupError):
            continue
        current = candidate.is_file() and sha256(candidate) == manifest["source_sha256"]
        try:
            target_current = target_identity(build, spec, form=(stage == "form")) == manifest.get("target")
        except (OSError, ValueError, LookupError):
            target_current = False
        if not result:
            result = {"packet": paths.display(packet), "candidate": manifest["candidate"],
                      "candidate_current": current, "target_current": target_current,
                      **dict.fromkeys(CRITIQUE_STAGES, NO_CRITIQUE)}
        summaries = critiques(packet) if current and target_current else dict.fromkeys(
            CRITIQUE_STAGES, NO_CRITIQUE + " for the current candidate and review inputs")
        if stage == "full":
            result.update(summaries)  # Includes form records made before separate form packets.
        else:
            result["form"] = summaries["form"]
            result["form_packet"] = paths.display(packet)
    return result or None
